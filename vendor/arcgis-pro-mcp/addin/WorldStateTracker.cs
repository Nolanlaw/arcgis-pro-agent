using System.Collections.Concurrent;
using System.Collections.Immutable;
using System.Diagnostics;
using System.Text.Json;
using ArcGIS.Core.Events;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Events;
using ArcGIS.Desktop.Editing.Events;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Layouts.Events;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Mapping.Events;

namespace ProConnector;

internal sealed record WorldSnapshot(DateTimeOffset ObservedAtUtc, long ProjectGen, string? ProjectPath, string? ActiveMapUri,
    int LayerCount, int LayoutCount, bool Stale, ImmutableDictionary<string, string> Revisions,
    ImmutableDictionary<string, string> LayoutPaths);

internal static class WorldStateTracker
{
    private sealed record CachedContext(WorldSnapshot World, ProTools.ContextObservation Value);
    private static readonly List<Action> unsubscribe = [];
    private static readonly ConcurrentDictionary<(bool Digests, string Purpose), CachedContext> contexts = new();
    // Only touched on the MCT. A layer tag changes on layout-independent definition/data edits.
    private static readonly Dictionary<string, (string Tag, string Digest)> layerDigests = new();
    private static long digestGeneration = -1;
    private static long revision;
    private static int refreshQueued;
    private static volatile bool started;
    private static WorldSnapshot current = Empty(0);
    internal static WorldSnapshot Snapshot => Volatile.Read(ref current);

    private static WorldSnapshot Empty(long generation) => new(DateTimeOffset.UtcNow, generation, null, null, 0, 0, true,
        ImmutableDictionary<string, string>.Empty, ImmutableDictionary<string, string>.Empty);

    private static string NewTag() => $"{ProTools.InstanceHandle}:{Interlocked.Increment(ref revision)}";

    internal static void Start()
    {
        started = true;
        void Watch(SubscriptionToken token, Action<SubscriptionToken> remove) => unsubscribe.Add(() => remove(token));
        Watch(LayersAddedEvent.Subscribe(e => MembersChanged(e.Layers, true), true), LayersAddedEvent.Unsubscribe);
        Watch(LayersRemovedEvent.Subscribe(e => MembersChanged(e.Layers, true), true), LayersRemovedEvent.Unsubscribe);
        Watch(LayersMovedEvent.Subscribe(e => MembersChanged(e.Layers, true), true), LayersMovedEvent.Unsubscribe);
        Watch(MapMemberPropertiesChangedEvent.Subscribe(e => MembersChanged(e.MapMembers), true), MapMemberPropertiesChangedEvent.Unsubscribe);
        Watch(MapPropertyChangedEvent.Subscribe(e => MarkChanged(e.Maps.Select(map => map.URI)), true), MapPropertyChangedEvent.Unsubscribe);
        Watch(MapSelectionChangedEvent.Subscribe(e => MarkChanged([e.Map.URI]), true), MapSelectionChangedEvent.Unsubscribe);
        Watch(MapViewCameraChangedEvent.Subscribe(e => MarkChanged([e.MapView?.Map?.URI]), true), MapViewCameraChangedEvent.Unsubscribe);
        Watch(ActiveMapViewChangedEvent.Subscribe(e => MarkChanged([], structural: true), true), ActiveMapViewChangedEvent.Unsubscribe);
        Watch(EditCompletedEvent.Subscribe(e => {
            ProTools.ObserveEditCompletion(e);
            MembersChanged(e.Members.Concat(e.InvalidateAllMembers));
            return Task.CompletedTask;
        }, true), EditCompletedEvent.Unsubscribe);
        Watch(LayoutEvent.Subscribe(e => MarkChanged([e.Layout?.URI]), true), LayoutEvent.Unsubscribe);
        Watch(LayoutViewEvent.Subscribe(e => MarkChanged([e.LayoutView?.Layout?.URI]), true), LayoutViewEvent.Unsubscribe);
        Watch(ElementEvent.Subscribe(e => {
            var layout = e.Container as Layout ?? (e.Container as GroupElement)?.GetParent(true) as Layout;
            if (layout != null) MarkChanged([layout.URI]);
        }, true), ElementEvent.Unsubscribe);
        Watch(ProjectItemsChangedEvent.Subscribe(e => {
            var items = e.ProjectItemsCollection?.AsEnumerable() ?? (e.ProjectItem is { } item ? new[] { item } : []);
            MarkChanged(items.Where(item => item is LayoutProjectItem or MapProjectItem).Select(item => item.Path), structural: true);
            ProTools.ScheduleHistoryRefresh();
        }, true), ProjectItemsChangedEvent.Unsubscribe);
        Watch(ProjectOpenedEvent.Subscribe(_ => ProjectChanged(), true), ProjectOpenedEvent.Unsubscribe);
        Watch(ProjectClosedEvent.Subscribe(_ => ProjectChanged(), true), ProjectClosedEvent.Unsubscribe);
        Watch(ProjectSavedEvent.Subscribe(_ => MarkChanged([], structural: true), true), ProjectSavedEvent.Unsubscribe);
        Watch(GPExecuteToolEvent.Subscribe(e => { if (!e.IsStarting) ProTools.ScheduleHistoryRefresh(); }, true), GPExecuteToolEvent.Unsubscribe);
        ScheduleRefresh();
        ProTools.ScheduleHistoryRefresh();
    }

    internal static void Stop()
    {
        started = false;
        foreach (var remove in unsubscribe) remove();
        unsubscribe.Clear();
    }

    private static void ProjectChanged()
    {
        ImmutableInterlocked.Update(ref current, world => Empty(world.ProjectGen + 1));
        ScheduleRefresh();
        ProTools.ScheduleHistoryRefresh();
    }

    private static void MembersChanged(IEnumerable<MapMember> members, bool structural = false) =>
        MarkChanged(members.SelectMany(member => new[] { member.URI, member.Map?.URI }), structural);

    internal static void MarkChanged(IEnumerable<string?> resourceUris, bool structural = false)
    {
        var resources = resourceUris.OfType<string>().Where(uri => uri.Length > 0).Distinct().ToArray();
        ImmutableInterlocked.Update(ref current, world => {
            var tag = NewTag();
            var revisions = world.Revisions.SetItem("project", tag);
            foreach (var uri in resources) {
                revisions = revisions.SetItem(uri, tag);
                if (world.LayoutPaths.TryGetValue(uri, out var alias)) revisions = revisions.SetItem(alias, tag);
            }
            return world with { Revisions = revisions, ObservedAtUtc = DateTimeOffset.UtcNow, Stale = world.Stale || structural };
        });
        if (structural) ScheduleRefresh();
    }

    private static void ScheduleRefresh()
    {
        if (!started || Interlocked.Exchange(ref refreshQueued, 1) != 0) return;
        _ = RefreshAsync();
    }

    private static async Task RefreshAsync()
    {
        var initial = Snapshot;
        var failed = false;
        try { await QueuedTask.Run(Refresh); }
        catch (Exception error) { failed = true; Trace.WriteLine("ProConnector snapshot: " + error.Message); }
        finally { Interlocked.Exchange(ref refreshQueued, 0); }
        var world = Snapshot;
        if (world.Stale && (!failed || !ReferenceEquals(initial, world))) ScheduleRefresh();
    }

    private static bool Refresh()
    {
        var start = Snapshot;
        var project = Project.Current;
        var views = project?.GetItems<MapProjectItem>().Select(item => item.GetMap()).ToArray() ?? [];
        var layers = views.SelectMany(map => map.GetLayersAsFlattenedList()).ToArray();
        var tables = views.SelectMany(map => map.GetStandaloneTablesAsFlattenedList());
        var layouts = project?.GetItems<LayoutProjectItem>().ToArray() ?? [];
        var aliases = ImmutableDictionary.CreateBuilder<string, string>();
        foreach (var item in layouts) {
            var uri = item.GetLayout().URI;
            aliases[uri] = item.Path;
            aliases[item.Path] = uri;
        }
        var resources = views.Select(map => map.URI).Concat(layers.Select(layer => layer.URI))
            .Concat(tables.Select(table => table.URI)).Concat(aliases.Keys).Append("project");
        var tags = ImmutableDictionary.CreateBuilder<string, string>();
        foreach (var uri in resources) {
            if (tags.ContainsKey(uri)) continue;
            string? tag = start.Revisions.GetValueOrDefault(uri);
            if (aliases.TryGetValue(uri, out var alias)) {
                tag ??= start.Revisions.GetValueOrDefault(alias) ?? NewTag();
                tags[alias] = tag;
            }
            tags[uri] = tag ?? NewTag();
        }
        var next = new WorldSnapshot(DateTimeOffset.UtcNow, start.ProjectGen, project?.Path, MapView.Active?.Map?.URI,
            layers.Length, layouts.Length, false, tags.ToImmutable(), aliases.ToImmutable());
        return ReferenceEquals(Interlocked.CompareExchange(ref current, next, start), start);
    }

    internal static void CheckEtags(JsonElement request, WorldSnapshot? snapshot = null)
    {
        if (!request.TryGetProperty("expectedEtags", out var expected)) return;
        var world = snapshot ?? Snapshot;
        foreach (var pair in expected.EnumerateObject()) {
            if (pair.Value.ValueKind != JsonValueKind.String) throw new ArgumentException("INVALID_REQUEST: ETags are strings");
            if (world.Revisions.TryGetValue(pair.Name, out var actual) && actual == pair.Value.GetString()) continue;
            var detail = "STALE_ETAG: " + pair.Name;
            if (ProTools.Optional(request, "action") == "patch_cim")
                AgentCompanionState.RecordConflict(detail, pair.Name, null, ProTools.Optional(request, "operationKey"));
            throw new InvalidOperationException(detail);
        }
    }

    internal static object Describe(JsonElement request)
    {
        var world = Snapshot;
        CheckEtags(request, world);
        var dock = AgentCompanionState.Snapshot;
        return new { observedAtUtc = world.ObservedAtUtc, stale = world.Stale, freshness = world.Stale ? "stale" : "current",
            projectGen = world.ProjectGen, projectPath = world.ProjectPath, activeMapUri = world.ActiveMapUri,
            layerCount = world.LayerCount, layoutCount = world.LayoutCount, revisions = world.Revisions,
            activeOperations = dock.ActiveOperations.Values.ToArray(), dockPaneState = new { isPaused = dock.IsPaused,
                pauseReason = dock.PauseReason, isVisible = dock.IsVisible } };
    }

    private static bool Cacheable(JsonElement request) =>
        ProTools.Optional(request, "contextPurpose") is null or "inspect_context" &&
        !new[] { "layerUri", "inputLayerUris", "targetLayerUris", "targetTableUris", "mapUri", "layoutUri", "objectIds", "snapshotAllRows" }
            .Any(key => request.TryGetProperty(key, out _));

    private static (bool, string) CacheKey(JsonElement request) =>
        (ProTools.IncludeCimDigests(request), ProTools.Optional(request, "contextPurpose") ?? "");

    internal static ProTools.ContextObservation? Cached(JsonElement request)
    {
        var world = Snapshot;
        if (!Cacheable(request) || world.Stale || !contexts.TryGetValue(CacheKey(request), out var cached) ||
            !ReferenceEquals(cached.World, world)) return null;
        ProTools.GuardObservedProject(request, world);
        CheckEtags(request, world);
        return cached.Value;
    }

    internal static void Remember(JsonElement request, WorldSnapshot start, ProTools.ContextObservation context)
    {
        if (Cacheable(request) && !start.Stale && ReferenceEquals(start, Snapshot))
            contexts[CacheKey(request)] = new CachedContext(start, context);
    }

    internal static string LayerDigest(Layer layer, WorldSnapshot world)
    {
        if (digestGeneration != world.ProjectGen) {
            layerDigests.Clear();
            digestGeneration = world.ProjectGen;
        }
        if (!world.Revisions.TryGetValue(layer.URI, out var tag)) return ProTools.Hash(layer.GetDefinition().ToJson());
        if (layerDigests.TryGetValue(layer.URI, out var cached) && cached.Tag == tag) return cached.Digest;
        var digest = ProTools.Hash(layer.GetDefinition().ToJson());
        layerDigests[layer.URI] = (tag, digest);
        return digest;
    }
}

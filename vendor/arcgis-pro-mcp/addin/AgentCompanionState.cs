using System.Collections.Immutable;
using System.Text.Json;
using System.Windows;

namespace ProConnector;

internal static class AgentCompanionState
{
    internal sealed record Activity(string OperationKey, string Action, string Lane, string? ToolName,
        string? ResourceUri, DateTimeOffset StartedUtc, string Phase, string? Message, double? Progress);
    internal sealed record Entry(DateTimeOffset AtUtc, string Kind, string Detail, string? ResourceUri,
        string? Pointer, string? OperationKey);
    internal sealed record State(bool IsPaused, string? PauseReason, bool IsVisible, string? PlanSummary,
        ImmutableDictionary<string, Activity> ActiveOperations, ImmutableList<Entry> RecentEvents,
        ImmutableList<Entry> Conflicts, ImmutableDictionary<string, Entry> UnknownOutcomes);

    private static State current = new(false, null, false, null, ImmutableDictionary<string, Activity>.Empty,
        ImmutableList<Entry>.Empty, ImmutableList<Entry>.Empty, ImmutableDictionary<string, Entry>.Empty);
    internal static State Snapshot => Volatile.Read(ref current);
    internal static event Action? Changed;

    private static void Update(Func<State, State> change)
    {
        if (ImmutableInterlocked.Update(ref current, change)) Changed?.Invoke();
    }

    private static ImmutableList<Entry> Append(ImmutableList<Entry> entries, Entry entry) =>
        (entries.Count >= 100 ? entries.RemoveAt(0) : entries).Add(entry);

    private static Entry Event(string kind, string detail, string? resourceUri = null, string? pointer = null,
        string? operationKey = null) => new(DateTimeOffset.UtcNow, kind, detail, resourceUri, pointer, operationKey);

    private static State AddEvent(State state, Entry item) => state with { RecentEvents = Append(state.RecentEvents, item) };

    internal static void SetPaused(bool paused, string? reason = null)
    {
        var item = Event(paused ? "paused" : "resumed", reason ?? (paused ? "Paused in Agent Companion" : "Agent writes resumed"));
        Update(state => AddEvent(state with { IsPaused = paused, PauseReason = paused ? item.Detail : null }, item));
    }

    internal static void SetVisible(bool visible) => Update(state => state with { IsVisible = visible });

    internal static void ThrowIfPaused()
    {
        var state = Snapshot;
        if (state.IsPaused) throw new InvalidOperationException("HUMAN_PAUSED_IN_DOCKPANE: " + state.PauseReason);
    }

    internal static void RecordConflict(string detail, string? resourceUri, string? pointer, string? operationKey)
    {
        var item = Event("conflict", detail, resourceUri, pointer, operationKey);
        Update(state => AddEvent(state with { Conflicts = Append(state.Conflicts, item) }, item));
    }

    internal static string? TargetUri(JsonElement request) =>
        ProTools.Optional(request, "layerUri") ?? ProTools.Optional(request, "mapUri") ?? ProTools.Optional(request, "layoutUri");

    internal static Operation Track(JsonElement request, string lane, string? operationKey = null, string? toolName = null)
    {
        var key = operationKey ?? ProTools.Optional(request, "operationKey") ?? Guid.NewGuid().ToString();
        var action = ProTools.S(request, "action");
        var activity = new Activity(key, action, lane, toolName, TargetUri(request), DateTimeOffset.UtcNow, "preparing", null, null);
        var item = Event("started", toolName ?? action, activity.ResourceUri, operationKey: key);
        Update(state => AddEvent(state with { ActiveOperations = state.ActiveOperations.SetItem(key, activity) }, item));
        return new Operation(key, toolName ?? action, activity.ResourceUri);
    }

    internal sealed class Operation(string key, string name, string? resourceUri) : IDisposable
    {
        private string outcome = "failed";
        internal void Complete(string status = "succeeded") => outcome = status;
        public void Dispose()
        {
            var item = Event(outcome, name, resourceUri, operationKey: key);
            Update(state => AddEvent(state with { ActiveOperations = state.ActiveOperations.Remove(key) }, item));
        }
    }

    internal static void Progress(string key, string phase, string? message, double? position)
    {
        Update(state => state.ActiveOperations.TryGetValue(key, out var job)
            ? state with { ActiveOperations = state.ActiveOperations.SetItem(key, job with {
                Phase = phase, Message = message ?? job.Message, Progress = position ?? job.Progress }) }
            : state);
    }

    internal static string[] CancelActive(string? key = null)
    {
        var targets = key == null ? ProTools.Cancellations.Select(item => item.Key).ToArray() : new[] { key };
        return targets.Where(ProTools.RequestCancellation).ToArray();
    }

    internal static object Status()
    {
        var state = Snapshot;
        return new { isPaused = state.IsPaused, pauseReason = state.PauseReason, isVisible = state.IsVisible,
            planSummary = state.PlanSummary, activeOperations = state.ActiveOperations.Values.ToArray(),
            recentEvents = state.RecentEvents, conflicts = state.Conflicts, unknownOutcomes = state.UnknownOutcomes.Values.ToArray() };
    }

    internal static object Control(JsonElement request)
    {
        var command = ProTools.S(request, "command");
        var key = ProTools.Optional(request, "targetOperationKey");
        switch (command) {
            case "show": case "hide":
                // Dispatcher requests cannot wait for WPF while the user is in a modal operation.
                _ = Application.Current.Dispatcher.BeginInvoke(new Action(() => {
                    try { AgentCompanionDockPaneViewModel.SetVisibility(command == "show"); }
                    catch (Exception error) { Update(state => AddEvent(state, Event("pane_error", error.Message))); }
                }));
                return new { command, queued = true, state = Status() };
            case "pause": SetPaused(true, ProTools.Optional(request, "reason")); break;
            case "resume": SetPaused(false); break;
            case "cancel_active": return new { command, cancelRequested = CancelActive(key), state = Status() };
            case "publish_plan":
                var summary = ProTools.S(request, "summary");
                Update(state => AddEvent(state with { PlanSummary = summary }, Event("plan", summary)));
                break;
            case "record_conflict":
                RecordConflict(ProTools.S(request, "detail"), ProTools.Optional(request, "resourceUri"),
                    ProTools.Optional(request, "pointer"), ProTools.Optional(request, "operationKey"));
                break;
            case "clear_conflicts": Update(state => state with { Conflicts = ImmutableList<Entry>.Empty }); break;
            case "record_unknown_outcome":
            case "resolve_unknown_outcome":
                var target = ProTools.S(request, "targetOperationKey");
                bool resolve = command == "resolve_unknown_outcome";
                var detail = resolve ? ProTools.Optional(request, "detail") ?? "Outcome reconciled" : ProTools.S(request, "detail");
                var item = Event(resolve ? "outcome_resolved" : "outcome_unknown", detail, operationKey: target);
                Update(state => AddEvent(state with { UnknownOutcomes = resolve
                    ? state.UnknownOutcomes.Remove(target) : state.UnknownOutcomes.SetItem(target, item) }, item));
                break;
            default: throw new ArgumentException("INVALID_REQUEST: Unknown Agent Companion command");
        }
        return new { command, state = Status() };
    }
}

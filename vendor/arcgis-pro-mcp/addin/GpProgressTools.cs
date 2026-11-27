using System.Collections.Concurrent;
using System.Collections.Immutable;
using System.Text.Json;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework.Threading.Tasks;

namespace ProConnector;

internal static partial class ProTools
{
    internal sealed class GpOperationEventRecord
    {
        public long Sequence { get; set; }
        public string TimestampUtc { get; set; } = "";
        public string EventName { get; set; } = "";
        public string Phase { get; set; } = "";
        public string? Message { get; set; }
        public string? MessageType { get; set; }
        public int? ErrorCode { get; set; }
        public double? ProgressPos { get; set; }
    }

    internal sealed class GpOperationState
    {
        public string OperationKey { get; set; } = "";
        public string ToolName { get; set; } = "";
        public string StartedUtc { get; set; } = "";
        public string? CompletedUtc { get; set; }
        public volatile bool IsRunning = true;
        public string ExecutionStatus { get; set; } = "running";
        public int? ErrorCode { get; set; }
        public string? ReturnValue { get; set; }
        public string? HistoryId { get; set; }
        public string? ExecutionEventId { get; set; }
        private sealed record EventLog(long LastSequence, ImmutableList<GpOperationEventRecord> Events);
        private EventLog log = new(0, ImmutableList<GpOperationEventRecord>.Empty);
        private const int MaxEvents = 1000;

        public void AddEvent(string eventName, string phase, string? message = null, string? messageType = null, int? errorCode = null, double? progressPos = null)
        {
            ImmutableInterlocked.Update(ref log, previous => {
                var record = new GpOperationEventRecord
                {
                    Sequence = previous.LastSequence + 1,
                    TimestampUtc = DateTimeOffset.UtcNow.ToString("O"),
                    EventName = eventName,
                    Phase = phase,
                    Message = message,
                    MessageType = messageType,
                    ErrorCode = errorCode,
                    ProgressPos = progressPos
                };
                var events = previous.Events.Count >= MaxEvents ? previous.Events.RemoveAt(0) : previous.Events;
                return new EventLog(record.Sequence, events.Add(record));
            });
            AgentCompanionState.Progress(OperationKey, phase, message, progressPos);
        }

        public (List<GpOperationEventRecord> events, long nextSequence, bool hasMore) GetEvents(long afterSequence, int limit)
        {
            var observed = Volatile.Read(ref log);
            var page = observed.Events.Where(e => e.Sequence > afterSequence).Take(limit).ToList();
            var nextSeq = page.Count > 0 ? page[^1].Sequence : afterSequence;
            return (page, nextSeq, observed.LastSequence > nextSeq);
        }
    }

    internal static readonly ConcurrentDictionary<string, GpOperationState> GpOperations = new();

    internal static void PruneOldGpOperations()
    {
        if (GpOperations.Count <= 100) return;
        var completed = GpOperations.Where(p => !p.Value.IsRunning).Take(20).Select(p => p.Key).ToList();
        foreach (var key in completed)
        {
            GpOperations.TryRemove(key, out _);
        }
    }

    private static object GetOperationEvents(JsonElement r)
    {
        var key = S(r, "operationKey");
        var afterSequence = r.TryGetProperty("afterSequence", out var pSeq) ? pSeq.GetInt64() : 0L;
        var limit = I(r, "limit", 100);
        if (limit is < 1 or > 500) limit = 100;

        if (!GpOperations.TryGetValue(key, out var state))
        {
            return new
            {
                operationKey = key,
                isRunning = false,
                executionStatus = "not_found",
                events = Array.Empty<object>(),
                nextSequence = afterSequence,
                hasMore = false
            };
        }

        var (events, nextSeq, hasMore) = state.GetEvents(afterSequence, limit);
        return new
        {
            operationKey = key,
            isRunning = state.IsRunning,
            executionStatus = state.ExecutionStatus,
            startedUtc = state.StartedUtc,
            completedUtc = state.CompletedUtc,
            errorCode = state.ErrorCode,
            returnValue = state.ReturnValue,
            historyId = state.HistoryId,
            executionEventId = state.ExecutionEventId,
            events = events.Select(e => new
            {
                sequence = e.Sequence,
                timestampUtc = e.TimestampUtc,
                eventName = e.EventName,
                phase = e.Phase,
                message = e.Message,
                messageType = e.MessageType,
                errorCode = e.ErrorCode,
                progressPos = e.ProgressPos
            }).ToArray(),
            nextSequence = nextSeq,
            eventsTruncated = events.Count > 0 && events[0].Sequence > afterSequence + 1,
            hasMore = hasMore
        };
    }

    internal sealed record GpMessage(string Type, string Text);
    internal sealed record GpHistoryItem(string? Id, string ToolPath, string Timestamp, string? ReturnValue,
        bool IsFailed, bool IsCanceled, int ErrorCode, ImmutableArray<GpMessage> Messages);
    private sealed record HistorySnapshot(long ProjectGen, string? ProjectPath, long Revision, DateTimeOffset ObservedAtUtc,
        ImmutableArray<GpHistoryItem> Items);
    private static HistorySnapshot history = new(-1, null, 0, DateTimeOffset.MinValue, []);
    private static long historyRevision;
    private static int historyQueued;

    internal static void ScheduleHistoryRefresh()
    {
        Interlocked.Increment(ref historyRevision);
        QueueHistoryRefresh();
    }

    private static void QueueHistoryRefresh()
    {
        if (Interlocked.Exchange(ref historyQueued, 1) == 0) _ = RefreshHistoryAsync();
    }

    private static async Task RefreshHistoryAsync()
    {
        var start = Interlocked.Read(ref historyRevision);
        try { await QueuedTask.Run(() => RefreshGpHistory(start)); }
        catch (Exception error) { System.Diagnostics.Trace.WriteLine("ProConnector GP history: " + error.Message); }
        finally { Interlocked.Exchange(ref historyQueued, 0); }
        if (Interlocked.Read(ref historyRevision) != start) QueueHistoryRefresh();
    }

    private static void RefreshGpHistory(long revision)
    {
        var generation = WorldStateTracker.Snapshot.ProjectGen;
        var project = Project.Current;
        var items = project?.GetItems<Item>().OfType<IGPHistoryItem>()
            .OrderByDescending(h => h.TimeStamp)
            .Take(500).Select(h => {
                var result = h.GPResult;
                return new GpHistoryItem((h as Item)?.ID, h.ToolPath, h.TimeStamp.ToString("O"), result?.ReturnValue,
                    result?.IsFailed ?? false, result?.IsCanceled ?? false, result?.ErrorCode ?? 0,
                    result?.Messages?.Select(m => new GpMessage(m.Type.ToString(), m.Text)).ToImmutableArray() ?? []);
            })
            .ToImmutableArray() ?? [];
        if (generation == WorldStateTracker.Snapshot.ProjectGen)
            Volatile.Write(ref history, new HistorySnapshot(generation, project?.Path, revision, DateTimeOffset.UtcNow, items));
    }

    private static object GetGpHistory(JsonElement r)
    {
        var world = WorldStateTracker.Snapshot;
        GuardObservedProject(r, world);
        var limit = I(r, "limit", 50);
        if (limit is < 1 or > 500) limit = 50;
        var observed = Volatile.Read(ref history);
        if (world.ProjectGen != observed.ProjectGen)
            return new { history = Array.Empty<GpHistoryItem>(), count = 0, stale = true, observedAtUtc = (DateTimeOffset?)null };
        var items = observed.Items.Take(limit).ToArray();
        return new { history = items, count = items.Length, stale = observed.Revision != Interlocked.Read(ref historyRevision),
            observedAtUtc = (DateTimeOffset?)observed.ObservedAtUtc };
    }
}

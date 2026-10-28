using System.Collections.Concurrent;
using System.Globalization;
using System.Text.Json;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;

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
        public bool IsRunning { get; set; } = true;
        public string ExecutionStatus { get; set; } = "running";
        public int? ErrorCode { get; set; }
        public string? ReturnValue { get; set; }
        public string? HistoryId { get; set; }
        public string? ExecutionEventId { get; set; }
        public long LastSequence { get; set; }

        private readonly object _lock = new();
        private readonly List<GpOperationEventRecord> _events = new();
        private const int MaxEvents = 1000;

        public void AddEvent(string eventName, string phase, string? message = null, string? messageType = null, int? errorCode = null, double? progressPos = null)
        {
            lock (_lock)
            {
                var record = new GpOperationEventRecord
                {
                    Sequence = ++LastSequence,
                    TimestampUtc = DateTimeOffset.UtcNow.ToString("O"),
                    EventName = eventName,
                    Phase = phase,
                    Message = message,
                    MessageType = messageType,
                    ErrorCode = errorCode,
                    ProgressPos = progressPos
                };
                if (_events.Count >= MaxEvents)
                {
                    _events.RemoveAt(0);
                }
                _events.Add(record);
            }
        }

        public (List<GpOperationEventRecord> events, long nextSequence, bool hasMore) GetEvents(long afterSequence, int limit)
        {
            lock (_lock)
            {
                var filtered = _events.Where(e => e.Sequence > afterSequence).ToList();
                var page = filtered.Take(limit).ToList();
                var hasMore = filtered.Count > limit;
                var nextSeq = page.Count > 0 ? page.Max(e => e.Sequence) : afterSequence;
                return (page, nextSeq, hasMore);
            }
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
        GuardProject(r);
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

    private static object GetGpHistory(JsonElement r)
    {
        GuardProject(r);
        var limit = I(r, "limit", 50);
        if (limit is < 1 or > 500) limit = 50;
        if (Project.Current == null) return new { history = Array.Empty<object>(), count = 0, note = "Project is not open or not loaded" };

        var items = Project.Current.GetItems<Item>().OfType<IGPHistoryItem>()
            .OrderByDescending(h => h.TimeStamp)
            .Take(limit)
            .Select(h => new
            {
                id = (h as Item)?.ID,
                toolPath = h.ToolPath,
                timestamp = h.TimeStamp.ToString("O"),
                returnValue = h.GPResult?.ReturnValue,
                isFailed = h.GPResult?.IsFailed ?? false,
                isCanceled = h.GPResult?.IsCanceled ?? false,
                errorCode = h.GPResult?.ErrorCode ?? 0,
                messages = h.GPResult?.Messages?.Select(m => new { type = m.Type.ToString(), text = m.Text }).ToArray()
            })
            .ToArray();

        return new { history = items, count = items.Length };
    }
}

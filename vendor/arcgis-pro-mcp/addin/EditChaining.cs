using System.Text.Json;
using ArcGIS.Desktop.Editing;
using ArcGIS.Desktop.Editing.Events;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private sealed record EditChain(string Group, long ProjectGen, string MapUri, EditOperation Operation);
    private static EditChain? lastEdit;

    internal static void ObserveEditCompletion(EditCompletedEventArgs e)
    {
        var chain = Volatile.Read(ref lastEdit);
        if (chain != null && !ReferenceEquals(e.EventToken, chain.Operation.EventToken))
            Interlocked.CompareExchange(ref lastEdit, null, chain);
    }

    private static EditOperation NewEditOperation(JsonElement request, string name)
    {
        var group = Optional(request, "chainGroup");
        if (group is { Length: 0 or > 200 }) throw new ArgumentException("INVALID_REQUEST: chainGroup must contain 1..200 characters");
        EditOperation operation;
        if (B(request, "chainWithPrevious")) {
            var previous = Volatile.Read(ref lastEdit);
            if (group == null || previous == null || previous.Group != group || previous.MapUri != View().Map.URI ||
                previous.ProjectGen != WorldStateTracker.Snapshot.ProjectGen)
                throw new InvalidOperationException("CHAIN_NOT_AVAILABLE: Previous edit must be in the same chain, map and open project with no intervening edits");
            operation = previous.Operation.CreateChainedOperation();
        } else {
            operation = new EditOperation();
        }
        operation.Name = name;
        operation.SelectNewFeatures = false;
        operation.SelectModifiedFeatures = false;
        operation.EventToken = new object();
        return operation;
    }

    private static void ExecuteEditOperation(JsonElement request, EditOperation operation, FeatureLayer layer)
    {
        AgentCompanionState.ThrowIfPaused();
        if (!operation.Execute()) throw new InvalidOperationException(operation.ErrorMessage);
        var group = Optional(request, "chainGroup");
        Volatile.Write(ref lastEdit, group == null ? null : new(group, WorldStateTracker.Snapshot.ProjectGen, View().Map.URI, operation));
        WorldStateTracker.MarkChanged([layer.URI, layer.Map?.URI]);
    }
}

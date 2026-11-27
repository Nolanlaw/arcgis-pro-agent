using System.Globalization;
using System.Text.Json;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static object GpCatalog() => new { tools = new object[] {
        new { name = "buffer", sdkTool = "analysis.Buffer", inputs = "exactly 1 feature layer", parameters = "distance > 0, distanceUnit, outputPath" },
        new { name = "clip", sdkTool = "analysis.Clip", inputs = "exactly 2: input then clip polygon", parameters = "outputPath" },
        new { name = "intersect", sdkTool = "analysis.Intersect", inputs = "2–10 feature layers; license may impose a lower limit", parameters = "outputPath" },
        new { name = "project", sdkTool = "worker.reproject", inputs = "explicit frozen file dataset", parameters = "use companion worker.reproject with explicit CRS and transformation; legacy SDK route disabled" },
        new { name = "copy_features", sdkTool = "management.CopyFeatures", inputs = "exactly 1 feature layer", parameters = "outputPath" }
    }, notes = "Current input selections and definition queries may affect results. Outputs persist immediately; saving the APRX is separate. Existing outputs are never overwritten." };

    private static async Task<object> RunGeoprocessing(JsonElement r, SemaphoreSlim writers, CancellationToken stop)
    {
        Confirm(r);
        var tool = S(r, "tool");
        if (tool == "project") throw new InvalidOperationException("USE_CHECKED_REPROJECT: freeze intended selection/query scope, then use worker.reproject with explicit CRS and transformation");
        if (!new[] { "buffer", "clip", "intersect", "copy_features" }.Contains(tool)) throw new ArgumentException("Geoprocessing tool is not allowed");
        var key = Optional(r, "operationKey") ?? Guid.NewGuid().ToString();
        using var cancel = CancellationTokenSource.CreateLinkedTokenSource(stop);
        if (!Cancellations.TryAdd(key, cancel)) throw new InvalidOperationException("INVALID_REQUEST: Operation is already running");
        using var activity = AgentCompanionState.Track(r, "G", key, tool);
        try {
        var prepared = await PrepareGp(r, writers, cancel.Token, () => {
            var uris = r.GetProperty("inputLayerUris").EnumerateArray().Select(e => e.GetString()).ToArray();
            if (uris.Length is < 1 or > 10) throw new ArgumentException("Provide 1–10 input layers");
            var layers = uris.Select(uri => View().Map.GetLayersAsFlattenedList().SingleOrDefault(l => l.URI == uri) as FeatureLayer
                ?? throw new ArgumentException("Input feature layer URI not found")).ToArray();
            if (tool is "buffer" or "copy_features" && layers.Length != 1) throw new ArgumentException("This tool requires exactly one input");
            if (tool == "clip" && layers.Length != 2 || tool == "intersect" && layers.Length < 2) throw new ArgumentException("This tool requires at least two inputs (Clip: exactly two)");
            var output = NewOutput(S(r, "outputPath"));
            string sdkTool; IReadOnlyList<string> values;
            if (tool == "buffer") {
                var distance = D(r, "distance"); Range(distance, double.Epsilon, 10000000, "distance");
                var unit = S(r, "distanceUnit"); if (!new[] { "Meters", "Kilometers", "Feet" }.Contains(unit)) throw new ArgumentException("Unsupported distance unit");
                sdkTool = "analysis.Buffer";
                values = Geoprocessing.MakeValueArray(layers[0], output, distance.ToString("R", CultureInfo.InvariantCulture) + " " + unit);
            } else if (tool == "clip") {
                sdkTool = "analysis.Clip"; values = Geoprocessing.MakeValueArray(layers[0], layers[1], output);
            } else if (tool == "intersect") {
                sdkTool = "analysis.Intersect"; values = Geoprocessing.MakeValueArray(layers, output);
            } else { sdkTool = "management.CopyFeatures"; values = Geoprocessing.MakeValueArray(layers[0], output); }
            return (sdkTool, values, output);
        });
        AgentCompanionState.ThrowIfPaused();
        AgentCompanionState.Progress(key, "executing", null, null);
        var result = await Geoprocessing.ExecuteToolAsync(prepared.sdkTool, prepared.values,
            Geoprocessing.MakeEnvironmentArray(overwriteoutput: false), cancel.Token, (name, value) => {
                if (name == "OnProgressMessage") AgentCompanionState.Progress(key, "executing", value?.ToString(), null);
                if (name == "OnProgressPos" && value is IConvertible position)
                    AgentCompanionState.Progress(key, "executing", null, position.ToDouble(CultureInfo.InvariantCulture));
            }, GPExecuteToolFlags.AddToHistory | GPExecuteToolFlags.GPThread | GPExecuteToolFlags.RefreshProjectItems);
        ScheduleHistoryRefresh();
        if (result.IsCanceled) { activity.Complete("cancelled"); return new { operationKey = key, tool, executionStatus = "cancelled", outputPath = prepared.output }; }
        if (result.IsFailed) throw new InvalidOperationException($"Geoprocessing failed ({result.ErrorCode}): " + string.Join("; ", result.Messages.Select(m => m.Text)));
        activity.Complete();
        return new { operationKey = key, tool, outputPath = prepared.output, returnValue = result.ReturnValue, persisted = true, addedToMap = false,
            messages = result.Messages.Select(m => new { type = m.Type.ToString(), text = m.Text }).ToArray() };
        } finally { Cancellations.TryRemove(key, out _); }
    }
}

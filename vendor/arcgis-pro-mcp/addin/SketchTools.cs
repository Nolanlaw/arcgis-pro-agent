using System.Text.Json;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Editing.Attributes;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static async Task<object> BeginSketchAsync(JsonElement r)
    {
        Confirm(r);
        var before = await QueuedTask.Run(async () => {
            Guard(r);
            var view = View();
            var shape = await view.GetCurrentSketchAsync();
            if (FrameworkApplication.CurrentTool != S(r,"expectedToolId") || Hash(shape?.ToJson() ?? "null") != S(r,"expectedSketchDigest"))
                throw new InvalidOperationException("STALE_CONTEXT: Active tool or sketch changed");
            if (shape != null && !shape.IsEmpty) throw new ArgumentException("INVALID_REQUEST: Clear or finish the existing sketch explicitly before starting another tool");
            return FrameworkApplication.CurrentTool;
        });
        var kind = Enum.Parse<SketchGeometryType>(S(r,"geometryType"));
        await UI(async () => {
            GuardProject(r);
            await FrameworkApplication.SetCurrentToolAsync(AgentSketchTool.ToolId);
            if (FrameworkApplication.CurrentTool != AgentSketchTool.ToolId || AgentSketchTool.Current == null)
                throw new InvalidOperationException("Unable to activate the agent sketch tool");
            await AgentSketchTool.Current!.BeginAsync(kind);
            return (object)new { started = true };
        });
        var observed = await SketchAsync(r,false);
        return new { previousToolId = before, current = observed, saved = false, featureCommitted = false };
    }

    // Public MappingExtensions API, following Esri's Apache-2.0 ReplaceSketch
    // sample. This operates the active sketch; feature persistence is separate.
    private static async Task<object> SketchAsync(JsonElement r, bool write)
    {
        return await QueuedTask.Run(async () => {
            if (write) { Guard(r); Confirm(r); } else GuardProject(r);
            var view = View();
            var tool = FrameworkApplication.CurrentTool;
            var before = await view.GetCurrentSketchAsync();
            var beforeJson = before?.ToJson();
            var beforeDigest = Hash(beforeJson ?? "null");
            if (!write) return (object)new {
                toolId = tool, mapUri = view.Map.URI, geometryJson = beforeJson,
                sketchDigest = beforeDigest, sketchType = view.GetSketchType().ToString(),
                note = "Current sketch only; no feature has been committed or saved."
            };
            if (tool != S(r,"expectedToolId") || beforeDigest != S(r,"expectedSketchDigest"))
                throw new InvalidOperationException("STALE_CONTEXT: Active tool or sketch changed; read the sketch again");
            var mode = S(r,"mode");
            if (mode == "clear") await view.ClearSketchAsync();
            else if (mode == "replace") {
                var geometry = GeometryEngine.Instance.ImportFromJson(JsonImportFlags.JsonImportDefaults,S(r,"geometryJson"));
                if (geometry == null || geometry.IsEmpty || geometry.SpatialReference == null ||
                    !geometry.SpatialReference.IsEqual(view.Map.SpatialReference))
                    throw new ArgumentException("INVALID_REQUEST: Sketch geometry must be nonempty and use the map CRS");
                await view.SetCurrentSketchAsync(geometry);
            } else throw new ArgumentException("INVALID_REQUEST: Unknown sketch operation");
            var after = await view.GetCurrentSketchAsync();
            if (mode == "replace" && (after == null || after.IsEmpty))
                throw new InvalidOperationException("SKETCH_REPLACE_NO_EFFECT: The active tool has no writable sketch; start an explicit agent sketch or a native construction sketch first");
            var afterJson = after?.ToJson();
            return (object)new {
                toolId = tool, mapUri = view.Map.URI, beforeGeometryJson = beforeJson,
                geometryJson = afterJson, sketchDigest = Hash(afterJson ?? "null"),
                saved = false, featureCommitted = false,
                note = "Sketch replacement/clear returned. Verify geometry and use the active tool's explicit finish operation to commit; pending edits remain unsaved."
            };
        });
    }
}

internal sealed class AgentSketchTool : MapTool
{
    internal const string ToolId = "LocalProConnector_AgentSketchTool";
    internal static AgentSketchTool? Current;
    public AgentSketchTool()
    {
        Current = this;
        IsSketchTool = true;
        SketchType = SketchGeometryType.Polygon;
        SketchOutputMode = SketchOutputMode.Map;
    }
    internal async Task BeginAsync(SketchGeometryType kind)
    {
        SketchType = kind;
        await StartSketchAsync();
    }
    protected override Task<bool> OnSketchCompleteAsync(Geometry geometry) => Task.FromResult(true);
}

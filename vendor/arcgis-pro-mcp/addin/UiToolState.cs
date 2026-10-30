using System.Collections.Concurrent;
using System.IO;
using System.Text.Json;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework.Threading.Tasks;

namespace ProConnector;

internal static partial class ProTools {
    private sealed record UiToolBinding(string Project,string Output,DateTimeOffset Opened,string[] PreviousHistoryIds);
    private static readonly ConcurrentDictionary<string,UiToolBinding> UiToolBindings=new();
    private static void BindUiTool(JsonElement r) {
        if(Optional(r,"expectedOutputPath") is not string output)return;
        if(File.Exists(output)||Directory.Exists(output))throw new ArgumentException("INVALID_REQUEST: UI output already exists");
        var existing=Project.Current.GetItems<Item>().OfType<IGPHistoryItem>().Select(h=>(h as Item)?.ID??"").ToArray();
        UiToolBindings[S(r,"operationKey")]=new UiToolBinding(Project.Current.Path,Path.GetFullPath(output),DateTimeOffset.UtcNow,existing);
    }
    private static async Task<object> UiToolResult(JsonElement r) {
        var key=S(r,"uiOperationKey");
        var observed=UiResults.TryGetValue(key,out var current)?current:new{state="not_found"};
        if(!UiToolBindings.TryGetValue(key,out var binding))return observed;
        var state=JsonSerializer.SerializeToElement(observed);
        if(state.TryGetProperty("state",out var value)&&value.GetString()=="completed")return observed;
        return await QueuedTask.Run<object>(()=>{
            GuardProject(r);
            if(!Project.Current.Path.Equals(binding.Project,StringComparison.OrdinalIgnoreCase))
                return new{state="context_changed",executionStatus="unknown",note="Original UI project is no longer open"};
            var candidates=Project.Current.GetItems<Item>().OfType<IGPHistoryItem>().Where(h=>
                !binding.PreviousHistoryIds.Contains((h as Item)?.ID??"")&&h.GPResult!=null&&
                !h.GPResult.IsFailed&&!h.GPResult.IsCanceled&&
                string.Equals(h.GPResult.ReturnValue,binding.Output,StringComparison.OrdinalIgnoreCase)).ToArray();
            if(candidates.Length!=1)return observed;
            var match=candidates[0];
            var result=new{state="completed",executionStatus="succeeded",source="project_gp_history",historyId=(match as Item)?.ID,
                returnValue=match.GPResult.ReturnValue,toolPath=match.ToolPath,timestamp=match.TimeStamp.ToString("O"),openedUtc=binding.Opened.ToString("O"),
                messages=match.GPResult.Messages.Select(m=>new{type=m.Type.ToString(),text=m.Text}).ToArray(),
                resultVerified=false,note="A new native history result matches the explicitly declared new output. Independently inspect its data."};
            UiResults[key]=result;return result;
        });
    }
}

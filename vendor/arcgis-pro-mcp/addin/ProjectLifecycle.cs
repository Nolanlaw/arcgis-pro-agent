using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework;

namespace ProConnector;

internal static partial class ProTools
{
    // Only the start-page operation uses this observation. Normal map/data
    // operations still require the ordinary fully loaded project context.
    private static object StartupContext()
    {
        var state=new {software="ArcGISPro",protocol="arcgis-pro-agent/v1",instanceHandle=InstanceHandle,
            processId=Environment.ProcessId,contextPurpose="open_project",hasProject=Project.Current!=null,
            projectPath=Project.Current?.Path,hasEdits=Project.Current?.HasEdits??false,
            modalActive=FrameworkApplication.Current.MainWindow?.IsEnabled==false,
            targets=Array.Empty<object>(),layers=Array.Empty<object>()};
        return new {fingerprint=Hash(JsonSerializer.Serialize(state)),state};
    }

    private static Task<object> OpenProjectAsync(JsonElement request) => UI(async () => {
        GuardProject(request);
        if(!B(request,"confirmStartPageOnly"))throw new ArgumentException("INVALID_REQUEST: confirmStartPageOnly is required");
        if(Project.Current!=null)throw new InvalidOperationException("STALE_PROJECT: preserve the loaded project; opening is start-page only");
        if(FrameworkApplication.Current.MainWindow?.IsEnabled==false)throw new InvalidOperationException("UI_MODAL_ACTIVE: do not dismiss dialogs automatically");
        var observation=JsonSerializer.SerializeToElement(StartupContext());
        if(S(request,"expectedFingerprint")!=observation.GetProperty("fingerprint").GetString())
            throw new InvalidOperationException("STALE_CONTEXT: start-page state changed");
        var source=Path.GetFullPath(S(request,"projectPath"));
        if(!Path.GetExtension(source).Equals(".aprx",StringComparison.OrdinalIgnoreCase)||!File.Exists(source))
            throw new ArgumentException("INVALID_REQUEST: existing local APRX required");
        var info=new FileInfo(source);
        if(info.Length>128L*1024*1024)throw new ArgumentException("INVALID_REQUEST: APRX exceeds128MiB");
        var sha=Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(source))).ToLowerInvariant();
        if(sha!=S(request,"projectDigest"))throw new InvalidOperationException("STALE_INPUT: APRX source bytes changed");
        var key=S(request,"operationKey");
        UiResults[key]=new {state="running",executionStatus="running",action="open_project",source};
        try {
            var opened=await Project.OpenAsync(source);
            if(opened==null||Project.Current==null||!Path.GetFullPath(Project.Current.Path).Equals(source,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("PROJECT_OPEN_NOT_CONFIRMED: inspect the current native project before any retry");
            var result=new {opened=true,path=Project.Current.Path,sourceDigest=sha,hasEdits=Project.Current.HasEdits,
                saved=false,sourceProjectSaved=false};
            UiResults[key]=new {state="completed",executionStatus="succeeded",action="open_project",result};
            return result;
        } catch(Exception ex) {
            UiResults[key]=new {state="failed",executionStatus="failed",action="open_project",error=ex.Message};throw;
        }
    });
}

using System.IO;
using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Presentations;
using ArcGIS.Desktop.Reports;
using ArcGIS.Desktop.TaskAssistant;

namespace ProConnector;

// Uses the public Esri SDK factories demonstrated in the Apache-2.0 community
// samples at 08a4f95ba92340ff62e2b2cd64aa8c9a4ba36938. See THIRD_PARTY_NOTICES.
internal static class ProjectObjectTools
{
    internal static readonly string[] Actions = ["list_project_objects", "get_project_object", "set_project_object_cim",
        "create_presentation", "presentation_add_page", "presentation_update_page", "presentation_export",
        "open_project_object", "presentation_map_activation", "report_add_subreport", "task_import", "task_export", "task_info"];

    private static Presentation Presentation(JsonElement r) => Project.Current.GetItems<PresentationProjectItem>()
        .Select(i => i.GetPresentation()).SingleOrDefault(p => p.URI == ProTools.S(r,"objectUri"))
        ?? throw new ArgumentException("Presentation URI not found");
    private static Report Report(JsonElement r) => Project.Current.GetItems<ReportProjectItem>()
        .Select(i => i.GetReport()).SingleOrDefault(p => p.URI == ProTools.S(r,"objectUri"))
        ?? throw new ArgumentException("Report URI not found");
    // CIMPresentation stores page references. The referenced definitions must
    // participate in comparison, otherwise timing-only changes are invisible.
    private static string PresentationState(Presentation p) => JsonSerializer.Serialize(new {
        definition=p.GetDefinition().ToJson(),pages=p.GetAllPages().Select(page=>page.GetDefinition().ToJson()).ToArray()});
    internal static object Snapshot() => new {
        reports=Project.Current.GetItems<ReportProjectItem>().Select(i=>{
            var p=i.GetReport();return new {name=p.Name,uri=p.URI,digest=ProTools.Hash(p.GetDefinition().ToJson())};}).ToArray(),
        presentations=Project.Current.GetItems<PresentationProjectItem>().Select(i=>{
            var p=i.GetPresentation();return new {name=p.Name,uri=p.URI,pages=p.PageCount,digest=ProTools.Hash(PresentationState(p))};}).ToArray(),
        tasks=Project.Current.GetItems<TaskProjectItem>().Select(i=>new {name=i.Name,guid=i.TaskItemGuid,isOpen=i.IsOpen}).ToArray()
    };
    private static object Read(JsonElement r) {
        var kind=ProTools.S(r,"kind");
        var json=kind switch {"report"=>Report(r).GetDefinition().ToJson(),"presentation"=>Presentation(r).GetDefinition().ToJson(),
            _=>throw new ArgumentException("Expected report or presentation")};
        return new {kind,objectUri=ProTools.S(r,"objectUri"),cimJson=json,
            digest=ProTools.Hash(kind=="presentation"?PresentationState(Presentation(r)):json),
            pages=kind=="presentation"?Pages(Presentation(r)):null};
    }
    private static void Compare(JsonElement r,string json) {
        if(ProTools.Hash(json)!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: project object changed; read it again");
    }
    private static object[] Pages(Presentation p) => p.GetAllPages().Select((v,i)=>(object)new {
        index=i,type=v.PageType.ToString(),holdTime=v.HoldTime,automatic=v.IsAutomaticAdvancement,
        transitionJson=v.Transition?.ToJson(),cimJson=v.GetDefinition().ToJson()}).ToArray();
    private static object PageInfo(Presentation p) => new {name=p.Name,uri=p.URI,pages=Pages(p),saved=false};

    internal static async Task<object> DispatchAsync(string action,JsonElement r) {
        if(action=="presentation_map_activation") {
            await QueuedTask.Run(()=>ProTools.Guard(r));
            return await ProTools.UI(async ()=>{
                ProTools.GuardProject(r);
                var view=PresentationView.Active;
                if(view?.Presentation.URI!=ProTools.S(r,"objectUri")||view.ActivePage is not MapPresentationPage page)
                    throw new InvalidOperationException("STALE_VIEW: activate the explicit presentation map page first; current view is preserved");
                var activate=ProTools.B(r,"activate");
                if(activate)await view.ActivateMapPageAsync();else await view.DeactivateMapPageAsync();
                return await QueuedTask.Run<object>(()=>new {objectUri=view.Presentation.URI,mapUri=page.MapURI,activated=page.IsActivated});
            });
        }
        if(action=="task_info") return await QueuedTask.Run<object>(async ()=>{
            ProTools.GuardProject(r);
            var task=Project.Current.GetItems<TaskProjectItem>().SingleOrDefault(i=>i.TaskItemGuid.ToString()==ProTools.S(r,"taskGuid"))
                ??throw new ArgumentException("Task GUID not found");
            var info=await task.GetTaskItemInfoAsync();
            return new {name=info.Name,description=info.Description,guid=info.Guid,tasks=info.GetTasks().Select(t=>new {t.Name,t.Guid}).ToArray(),isOpen=task.IsOpen};
        });
        if(action is "task_import" or "task_export") {
            await QueuedTask.Run(()=>{ProTools.Guard(r);ProTools.Confirm(r);});
            if(action=="task_import") await QueuedTask.Run(async ()=>{
                var file=ProTools.S(r,"path");
                if(!Path.IsPathFullyQualified(file)||!File.Exists(file)||!Path.GetExtension(file).Equals(".esriTasks",StringComparison.OrdinalIgnoreCase))throw new ArgumentException("INVALID_REQUEST: a reviewed local .esriTasks file is required");
                TaskItemInfo info;
                try {info=await TaskAssistantFactory.Instance.GetTaskItemInfoAsync(file);}
                catch(Exception ex){throw new ArgumentException("INVALID_REQUEST: unreadable task file: "+ex.Message);}
                if(Project.Current.GetItems<TaskProjectItem>().Any(i=>i.TaskItemGuid==info.Guid))throw new ArgumentException("INVALID_REQUEST: task GUID already exists; inspect the imported item instead of importing again");
            });
            return await ProTools.UI(async ()=>{
                ProTools.GuardProject(r);
                if(action=="task_import") {
                    var file=ProTools.S(r,"path");
                    if(!Path.IsPathFullyQualified(file)||!File.Exists(file)||Path.GetExtension(file)!=".esriTasks")throw new ArgumentException("A reviewed local .esriTasks file is required");
                    var guid=await TaskAssistantFactory.Instance.OpenTaskFileAsync(file);
                    return new {guid,saved=false};
                }
                var task=Project.Current.GetItems<TaskProjectItem>().SingleOrDefault(i=>i.TaskItemGuid.ToString()==ProTools.S(r,"taskGuid"))
                    ??throw new ArgumentException("Task GUID not found");
                var output=ProTools.S(r,"outputPath");
                if(!Path.IsPathFullyQualified(output)||Directory.Exists(output)||File.Exists(output))throw new ArgumentException("Task export requires a new local directory");
                Directory.CreateDirectory(output);
                var exported=await TaskAssistantFactory.Instance.ExportTaskItemAsync(task.TaskItemGuid,output);
                return new {taskGuid=task.TaskItemGuid,path=exported,exists=File.Exists(exported)};
            });
        }
        if(action=="open_project_object") {
            await QueuedTask.Run(()=>ProTools.Guard(r));
            var kind=ProTools.S(r,"kind");
            if(kind=="report") {
                var report=await QueuedTask.Run(()=>Report(r));
                return await ProTools.UI(async ()=>{ProTools.GuardProject(r);await ProApp.Panes.CreateReportPaneAsync(report);return new {opened=true,kind,objectUri=report.URI};});
            }
            var presentation=await QueuedTask.Run(()=>Presentation(r));
            return await ProTools.UI(async ()=>{
                ProTools.GuardProject(r);
                var pane=await ProApp.Panes.CreatePresentationPaneAsync(presentation);
                for(var i=0;i<100;i++){
                    if(pane.PresentationView.IsReady&&pane.PresentationView.ActivePage!=null&&PresentationView.Active?.Presentation.URI==presentation.URI)
                        return new {opened=true,viewReady=true,kind,objectUri=presentation.URI};
                    await Task.Delay(100);
                }
                return new {opened=true,viewReady=false,kind,objectUri=presentation.URI};
            });
        }
        return await QueuedTask.Run<object>(()=>{
            if(action=="list_project_objects"){ProTools.GuardProject(r);return Snapshot();}
            if(action=="get_project_object"){ProTools.GuardProject(r);return Read(r);}
            ProTools.Guard(r);ProTools.Confirm(r);
            if(action=="create_presentation") {
                var name=ProTools.S(r,"name");
                if(Project.Current.GetItems<PresentationProjectItem>().Any(i=>i.Name.Equals(name,StringComparison.OrdinalIgnoreCase)))throw new ArgumentException("Presentation name already exists");
                var p=PresentationFactory.Instance.CreatePresentation(name);
                p.SetAspectRatio(ProTools.I(r,"width",16),ProTools.I(r,"height",9));
                return PageInfo(p);
            }
            if(action=="set_project_object_cim") {
                var kind=ProTools.S(r,"kind");var before=JsonSerializer.SerializeToElement(Read(r));var original=before.GetProperty("cimJson").GetString()!;
                var beforeDigest=before.GetProperty("digest").GetString()!;
                if(beforeDigest!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: project object changed; read it again");
                var definition=CIMObject.FromJson(ProTools.S(r,"cimJson"));
                if(kind=="report")Report(r).SetDefinition(definition as CIMReport??throw new ArgumentException("Expected CIMReport"));
                else Presentation(r).SetDefinition(definition as CIMPresentation??throw new ArgumentException("Expected CIMPresentation"));
                return new {beforeCimJson=original,beforeDigest,after=Read(r),saved=false};
            }
            if(action=="report_add_subreport") {
                var report=Report(r);Compare(r,report.GetDefinition().ToJson());
                var child=Project.Current.GetItems<ReportProjectItem>().SingleOrDefault(i=>i.GetReport().URI==ProTools.S(r,"subreportUri"))
                    ??throw new ArgumentException("Subreport URI not found");
                if(child.GetReport().URI==report.URI)throw new ArgumentException("A report cannot contain itself");
                report.AddSubReport(child,ProTools.I(r,"insertIndex",-1),true);
                return Read(r);
            }
            var target=Presentation(r);
            if(action=="presentation_export") {
                var format=ProTools.S(r,"format");var output=ProTools.NewOutput(ProTools.S(r,"outputPath"),format=="prsx"?".prsx":".pdf");
                if(format=="prsx")target.SaveAsFile(output,false);
                else target.Export(new PDFFormat {OutputFileName=output,Resolution=ProTools.I(r,"dpi",150)},new PresentationExportOptions());
                return new {outputPath=output,exists=File.Exists(output),pages=target.PageCount};
            }
            Compare(r,PresentationState(target));
            if(r.TryGetProperty("holdTime",out _))ProTools.Range(ProTools.D(r,"holdTime"),0,3600,"holdTime");
            if(r.TryGetProperty("transitionDuration",out _))ProTools.Range(ProTools.D(r,"transitionDuration"),0,60,"transitionDuration");
            if(ProTools.Optional(r,"transition") is string requestedTransition && !Enum.TryParse<PresentationTransitionType>(requestedTransition,out _))throw new ArgumentException("Unsupported transition");
            PresentationPage page;
            if(action=="presentation_add_page") {
                var kind=ProTools.S(r,"pageType");var index=ProTools.I(r,"insertIndex",-1);
                if(index < -1||index>target.PageCount)throw new ArgumentOutOfRangeException("insertIndex");
                switch(kind) {
                    case "blank":page=target.AddBlankPage(BlankPageTemplateType.Blank,index);break;
                    case "map":
                        var map=Project.Current.GetItems<MapProjectItem>().Select(i=>i.GetMap()).SingleOrDefault(m=>m.URI==ProTools.S(r,"mapUri"))??throw new ArgumentException("Map URI not found");
                        page=target.AddMapPage(map,index);break;
                    case "image":page=target.AddImagePage(ProTools.S(r,"path"),index);break;
                    case "video":page=target.AddVideoPage(ProTools.S(r,"path"),index);break;
                    default:throw new ArgumentException("Unsupported page type");
                }
                if(ProTools.Optional(r,"text") is string text) {
                    var symbol=SymbolFactory.Instance.ConstructTextSymbol(ColorFactory.Instance.BlackRGB,24,"Arial","Regular");
                    PresentationElementFactory.Instance.CreateTextGraphicElement(page,TextType.PointText,MapPointBuilderEx.CreateMapPoint(1,1),symbol,text,"Title");
                }
            } else if(action=="presentation_update_page") {
                var index=ProTools.I(r,"pageIndex",-1);
                if(index<0||index>=target.PageCount)throw new ArgumentOutOfRangeException("pageIndex");
                page=target.GetPage(index);
            } else throw new ArgumentException("Unsupported project action");
            if(r.TryGetProperty("holdTime",out _))page.SetHoldTime(ProTools.D(r,"holdTime"));
            if(r.TryGetProperty("automatic",out var automatic))page.SetAutomaticAdvancement(automatic.GetBoolean());
            if(ProTools.Optional(r,"transition") is string transition)page.SetTransition(new CIMPresentationTransition {
                TransitionType=Enum.Parse<PresentationTransitionType>(transition),Duration=ProTools.D(r,"transitionDuration",0.5)});
            return PageInfo(target);
        });
    }
}

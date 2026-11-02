using System.IO;
using System.Globalization;
using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Mapping.Events;

namespace ProConnector;

internal static class AnimationTools
{
    internal static readonly string[] Actions=["animation_read","animation_create","animation_keyframe","animation_remove_keyframe","animation_view_filter","animation_export"];
    private static object Position(Camera c)=>new{x=c.X,y=c.Y,z=double.IsFinite(c.Z)?(double?)c.Z:null,heading=c.Heading,pitch=c.Pitch,roll=c.Roll,scale=c.Scale};
    private static object? Time(TimeRange? t)=>t==null?null:new{start=t.Start?.ToString("O"),end=t.End?.ToString("O")};
    private static object Frame(Keyframe f)
    {
        object value=f switch {
            CameraKeyframe k=>Position(k.Camera),
            TimeKeyframe k=>Time(k.Time)!,
            RangeKeyframe k=>new{min=k.Range.Min,max=k.Range.Max},
            LayerKeyframe k=>new{layerUri=k.Layer.URI,visible=k.IsVisible,transparency=k.Transparency},
            _=>throw new ArgumentException("Unsupported animation frame")
        };
        return new{seconds=f.TrackTime.TotalSeconds,value};
    }
    private static object Read(Animation a)
    {
        var tracks=a.Tracks.Select(t=>new{kind=t.GetType().Name,frames=t.Keyframes.Select(Frame).ToArray()}).ToArray();
        return new{name=a.CurrentAnimationName,names=a.AnimationNames,durationSeconds=a.Duration.TotalSeconds,currentSeconds=ProTools.View().Animation?.CurrentTime.TotalSeconds,tracks,digest=ProTools.Hash(JsonSerializer.Serialize(tracks))};
    }
    private static DateTime Date(JsonElement r,string key)=>DateTime.Parse(ProTools.S(r,key),CultureInfo.InvariantCulture,DateTimeStyles.RoundtripKind).ToUniversalTime();
    internal static Task<object> DispatchAsync(string action,JsonElement r)=>action=="animation_export"?ExportAsync(r):QueuedTask.Run<object>(()=>{
        ProTools.GuardProject(r);var view=ProTools.View();
        if(view.Map.URI!=ProTools.S(r,"mapUri"))throw new InvalidOperationException("STALE_MAP: activate the explicit map before changing animation or view filters");
        var a=view.Map.Animation;
        if(action=="animation_read")return new{animation=Read(a),time=Time(view.Time),range=view.Range==null?null:new{min=view.Range.Min,max=view.Range.Max},rangeNames=view.RangeNames,activeRangeName=view.ActiveRangeName};
        ProTools.Guard(r);ProTools.Confirm(r);
        if(action=="animation_view_filter"){
            if(r.TryGetProperty("time",out var time)){
                if(view.Time==null)throw new ArgumentException("INVALID_REQUEST: map has no time-enabled layers");
                view.Time=time.ValueKind==JsonValueKind.Null?null:new TimeRange(Date(time,"start"),Date(time,"end"));
            }
            if(r.TryGetProperty("range",out var range)){
                if(ProTools.Optional(r,"rangeName") is string name){if(!view.RangeNames.Contains(name))throw new ArgumentException("INVALID_REQUEST: named range is not available in this view");view.SetActiveRangeName(name);}
                if(view.RangeNames.Count==0)throw new ArgumentException("INVALID_REQUEST: map has no range-enabled layers");
                view.Range=range.ValueKind==JsonValueKind.Null?null:new RangeExtent(ProTools.D(range,"min"),ProTools.D(range,"max"));
            }
            var ids=new List<long>();
            if(r.TryGetProperty("layerUri",out _)){using var cursor=ProTools.Feature(r).Search(new QueryFilter(),view.Time,view.Range);while(cursor.MoveNext()){using var row=cursor.Current;if(ids.Count>=1000)throw new ArgumentException("Filter readback exceeds1000 rows; inspect a smaller test range");ids.Add(row.GetObjectID());}}
            return new{time=Time(view.Time),range=view.Range==null?null:new{min=view.Range.Min,max=view.Range.Max},visibleObjectIds=ids};
        }
        var before=JsonSerializer.SerializeToElement(Read(a));
        if(before.GetProperty("digest").GetString()!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: animation keyframes changed");
        if(action=="animation_create"){
            var definition=view.Map.GetDefinition();var name=ProTools.S(r,"name");var namedTracks=definition.AnimationViewTracks??[];
            if(namedTracks.Any(t=>t.Name==name))throw new ArgumentException("INVALID_REQUEST: named animation already exists");
            definition.AnimationViewTracks=[..namedTracks,new CIMViewTrack{Name=name,Keyframes=[],ReferenceResolutionWidth=640,ReferenceResolutionHeight=360,FrameRate=10,ExportType="video/mp4",DataRateFactor=1}];
            definition.AnimationActiveTrackName=name;view.Map.SetDefinition(definition);return Read(view.Map.Animation);
        }
        if(string.IsNullOrWhiteSpace(a.CurrentAnimationName))throw new ArgumentException("INVALID_REQUEST: create a named animation before adding or removing keyframes");
        // Esri's AnimationTools community sample edits disconnected tracks, then
        // assigns that exact list back. Editing connected Tracks only changes
        // cached playback values and can leave the saved CIM without keyframes.
        var kind=ProTools.S(r,"kind");var tracks=a.GetDisconnectedTracks();var track=tracks.Single(t=>t.GetType().Name==kind+"Track");
        if(action=="animation_remove_keyframe"){
            int index=ProTools.I(r,"index");if(index<0||index>=track.Keyframes.Count)throw new ArgumentException("INVALID_REQUEST: keyframe index out of range");track.DeleteKeyframe(index);a.Tracks=tracks;return Read(a);
        }
        var at=TimeSpan.FromMilliseconds(Math.Round(ProTools.D(r,"seconds")*1000));var p=r.GetProperty("value");
        if(track.Keyframes.Any(k=>k.TrackTime==at&&(kind!="Layer"||((LayerKeyframe)k).Layer.URI==ProTools.S(p,"layerUri"))))throw new ArgumentException("INVALID_REQUEST: a keyframe already exists at this time; compare and remove it explicitly first");
        var transition=Enum.Parse<AnimationTransition>(ProTools.S(r,"transition"));
        switch(kind){
            case "Camera":var camera=view.Camera;camera.X=ProTools.D(p,"x");camera.Y=ProTools.D(p,"y");if(p.TryGetProperty("z",out _))camera.Z=ProTools.D(p,"z");camera.Heading=ProTools.D(p,"heading");camera.Pitch=ProTools.D(p,"pitch",-90);camera.Roll=ProTools.D(p,"roll");camera.Scale=ProTools.D(p,"scale",1000);((CameraTrack)track).CreateKeyframe(camera,at,transition);break;
            case "Time":((TimeTrack)track).CreateKeyframe(new TimeRange(Date(p,"start"),Date(p,"end")),at,transition);break;
            case "Range":((RangeTrack)track).CreateKeyframe(new ArcGIS.Desktop.Mapping.Range{Min=ProTools.D(p,"min"),Max=ProTools.D(p,"max")},at,transition);break;
            case "Layer":var layer=view.Map.GetLayersAsFlattenedList().Single(l=>l.URI==ProTools.S(p,"layerUri"));((LayerTrack)track).CreateKeyframe(layer,at,ProTools.B(p,"visible"),ProTools.D(p,"transparency"),transition);break;
        }
        // SDK Track edits are detached from CIM until the track collection is
        // assigned back. Without this commit an exported movie can look right
        // while saving/reopening the project silently loses every keyframe.
        a.Tracks=tracks;
        return Read(a);
    });
    private static async Task<object> ExportAsync(JsonElement r)
    {
        // Waiting for the UI/export event inside QueuedTask would retain the MCT
        // operation while native completion itself may need the MCT. Capture the
        // bound state there, then release it before starting/awaiting the export.
        var state=await QueuedTask.Run(()=>{
            ProTools.Guard(r);ProTools.Confirm(r);var view=ProTools.View();
            if(view.Map.URI!=ProTools.S(r,"mapUri"))throw new InvalidOperationException("STALE_MAP: active animation map changed");
            var a=view.Map.Animation;var observed=JsonSerializer.SerializeToElement(Read(a));
            if(observed.GetProperty("digest").GetString()!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: animation keyframes changed");
            if(a.Duration.TotalSeconds<=0)throw new ArgumentException("INVALID_REQUEST: animation has no duration");
            return (view,name:a.CurrentAnimationName,duration:a.Duration.TotalSeconds);
        });
        var output=ProTools.S(r,"outputPath");if(!Path.IsPathFullyQualified(output)||File.Exists(output))throw new ArgumentException("INVALID_REQUEST: a new absolute animation output file is required");
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        var done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        // Event callbacks need no thread-affine SDK getters. The exact new output
        // path identifies this export; no other export's completion is consumed.
        Action<AnimationExportFinishedEventArgs> finished=e=>{if(!string.IsNullOrEmpty(e.Path)&&Path.GetFullPath(e.Path).Equals(Path.GetFullPath(output),StringComparison.OrdinalIgnoreCase))done.TrySetResult(e.ErrorMessage??"");};
        AnimationExportFinishedEvent.Subscribe(finished,true);
        try{
            var settings=new AnimationExportParameters{FilePath=output,FrameRate=ProTools.I(r,"fps",10),ResolutionWidth=ProTools.I(r,"width",640),ResolutionHeight=ProTools.I(r,"height",360),StartFrame=0,EndFrame=-1,Quality=1};
            var started=(bool)await ProTools.UI(()=>Task.FromResult<object>(state.view.Animation.BeginExport(state.name,settings)));
            if(!started)throw new InvalidOperationException("Native animation export did not start");
            var error=await done.Task;if(!string.IsNullOrEmpty(error))throw new InvalidOperationException(error);
            var file=new FileInfo(output);if(!file.Exists||file.Length==0)throw new IOException("Native animation export did not produce a nonempty file");
            return new{path=output,bytes=file.Length,durationSeconds=state.duration,fps=settings.FrameRate,width=settings.ResolutionWidth,height=settings.ResolutionHeight,completion="native_export_finished_event",verification="Inspect media frames and metadata independently"};
        }finally{AnimationExportFinishedEvent.Unsubscribe(finished);}
    }
}

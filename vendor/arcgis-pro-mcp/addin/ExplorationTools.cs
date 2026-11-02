using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

// Public Mapping SDK APIs. Exploratory graphics belong to a map view and do
// not edit source geometry. Readback always comes from the native collection.
internal static class ExplorationTools
{
    internal static readonly string[] Actions=["exploration_list","exploration_create","exploration_remove","surface_line_of_sight"];
    private static Camera Camera(JsonElement p,Map map)=>new(){X=ProTools.D(p,"x"),Y=ProTools.D(p,"y"),Z=ProTools.D(p,"z"),Heading=ProTools.D(p,"heading"),Pitch=ProTools.D(p,"pitch"),Roll=ProTools.D(p,"roll"),SpatialReference=map.SpatialReference};
    private static object Position(Camera p)=>new{x=p.X,y=p.Y,z=p.Z,heading=p.Heading,pitch=p.Pitch,roll=p.Roll,wkid=p.SpatialReference?.Wkid};
    private static object Read(ExploratoryAnalysis item)
    {
        object parameters=item switch {
            LineOfSight v=>new{observer=Position(v.GetObserver()),targets=v.Targets.Select(Position).ToArray(),minimumDistance=v.MinimumDistance,maximumDistance=v.MaximumDistance},
            Viewshed v=>new{observer=Position(v.GetObserver()),horizontalAngle=v.HorizontalAngle,verticalAngle=v.VerticalAngle,minimumDistance=v.MinimumDistance,maximumDistance=v.MaximumDistance},
            ViewDome v=>new{observer=Position(v.GetObserver()),minimumDistance=v.MinimumDistance,maximumDistance=v.MaximumDistance},
            SliceRectangle v=>new{transform=Position(v.GetTransform()),width=v.Width,height=v.Height,cullDirection=v.CullDirection.ToString()},
            SliceSphere v=>new{transform=Position(v.GetTransform()),radius=v.Radius,cullDirection=v.CullDirection.ToString()},
            SliceCylinder v=>new{transform=Position(v.GetTransform()),radius=v.Radius,height=v.Height,cullDirection=v.CullDirection.ToString()},
            SliceBox v=>new{transform=Position(v.GetTransform()),width=v.Width,height=v.Height,depth=v.Depth,cullDirection=v.CullDirection.ToString()},
            _=>throw new ArgumentException("Unsupported native exploratory object")
        };
        return new{id=item.ID.ToString(),kind=item.GetType().Name,parameters,digest=ProTools.Hash(JsonSerializer.Serialize(parameters))};
    }
    internal static Task<object> DispatchAsync(string action,JsonElement r)=>QueuedTask.Run<object>(async()=>{
        ProTools.GuardProject(r);var view=ProTools.View();
        if(view.Map.URI!=ProTools.S(r,"mapUri"))throw new InvalidOperationException("STALE_MAP: activate the explicit map before using its exploratory objects");
        if(action=="surface_line_of_sight"){
            var layer=ProTools.Layer(r) as RasterLayer??throw new ArgumentException("INVALID_REQUEST: requires an explicit raster surface layer");
            MapPoint Point(string key){var p=r.GetProperty(key);return MapPointBuilderEx.CreateMapPoint(ProTools.D(p,"x"),ProTools.D(p,"y"),ProTools.D(p,"z"),view.Map.SpatialReference);}
            var args=new LineOfSightParams(Point("observer"),Point("target"),0,0,view.Map.SpatialReference);
            if(!layer.CanGetLineOfSight(args))throw new ArgumentException("INVALID_REQUEST: surface cannot evaluate the supplied sight line");
            var result=layer.GetLineOfSight(args);
            return new{targetVisible=result.IsTargetVisibleFromObserverPoint,obstructionJson=result.ObstructionPoint?.ToJson(),visibleJson=result.VisibleLine?.ToJson(),invisibleJson=result.InvisibleLine?.ToJson()};
        }
        if(view.Map.MapType==MapType.Map)throw new ArgumentException("INVALID_REQUEST: exploratory graphics require an active 3D scene");
        if(action=="exploration_list")return new{mapUri=view.Map.URI,objects=view.GetExploratoryAnalysisCollection().Select(Read).ToArray(),persistence="view_lifetime_only"};
        ProTools.Guard(r);ProTools.Confirm(r);
        if(action=="exploration_remove"){
            var item=view.GetExploratoryAnalysisCollection().SingleOrDefault(x=>x.ID.ToString()==ProTools.S(r,"analysisId"))??throw new InvalidOperationException("STALE_OBJECT: exploratory analysis is no longer present");
            var current=JsonSerializer.SerializeToElement(Read(item));
            if(current.GetProperty("digest").GetString()!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: exploratory parameters changed");
            await view.RemoveExploratoryAnalysisAsync(item);return new{removed=true,id=ProTools.S(r,"analysisId"),remaining=view.GetExploratoryAnalysisCollection().Count};
        }
        var p=r.GetProperty("parameters");var camera=Camera(p.GetProperty("position"),view.Map);var kind=ProTools.S(r,"kind");
        double min=ProTools.D(p,"minimumDistance"),max=ProTools.D(p,"maximumDistance",1000);
        if(min<0||max<=min)throw new ArgumentException("INVALID_REQUEST: maximumDistance must exceed nonnegative minimumDistance");
        ExploratoryAnalysis created=kind switch {
            "LineOfSight"=>new LineOfSight(camera,p.GetProperty("targets").EnumerateArray().Select(x=>Camera(x,view.Map)).ToList(),min,max),
            "Viewshed"=>new Viewshed(camera,ProTools.D(p,"verticalAngle",90),ProTools.D(p,"horizontalAngle",90),min,max),
            "ViewDome"=>new ViewDome(camera,min,max),
            "SliceRectangle"=>new SliceRectangle(camera,ProTools.D(p,"width"),ProTools.D(p,"height"),Enum.Parse<SliceRectangleCullDirection>(ProTools.S(p,"cullDirection"))),
            "SliceSphere"=>new SliceSphere(camera,ProTools.D(p,"radius"),Enum.Parse<SliceVolumeCullDirection>(ProTools.S(p,"cullDirection"))),
            "SliceCylinder"=>new SliceCylinder(camera,ProTools.D(p,"radius"),ProTools.D(p,"height"),Enum.Parse<SliceVolumeCullDirection>(ProTools.S(p,"cullDirection"))),
            "SliceBox"=>new SliceBox(camera,ProTools.D(p,"width"),ProTools.D(p,"height"),ProTools.D(p,"depth"),Enum.Parse<SliceVolumeCullDirection>(ProTools.S(p,"cullDirection"))),
            _=>throw new ArgumentException("INVALID_REQUEST: unknown exploratory type")
        };
        await view.AddExploratoryAnalysisAsync(created);
        var actual=view.GetExploratoryAnalysisCollection().Single(x=>x.ID==created.ID);
        return new{mapUri=view.Map.URI,created=Read(actual),persistence="view_lifetime_only",sourceDataModified=false};
    });
}

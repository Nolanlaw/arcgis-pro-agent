using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Mapping.Voxel;

namespace ProConnector;

internal static class VoxelTools
{
    internal static readonly string[] Actions=["voxel_read","voxel_set_view","voxel_add_surface","voxel_remove_surface"];
    private static Coordinate3D Vector(JsonElement p)=>new(ProTools.D(p,"x"),ProTools.D(p,"y"),ProTools.D(p,"z"));
    private static object XYZ(Coordinate3D p)=>new{x=p.X,y=p.Y,z=p.Z};
    private static object XYZ((double X,double Y,double Z) p)=>new{x=p.X,y=p.Y,z=p.Z};
    private static object Plane(VoxelVolume volume,string name,Coordinate3D position,Coordinate3D normal,bool visible)=>new{name,positionVoxel=XYZ(position),positionWorld=XYZ(volume.VoxelCoordinateToWorld(position)),normalVoxel=XYZ(normal),normalWorld=XYZ(volume.VoxelNormalToWorld(normal)),visible};
    private static object Read(VoxelLayer layer)
    {
        var volumes=layer.GetVolumes().Select(v=>new{size=XYZ(v.GetVolumeSize()),slices=v.GetSlices().Select(s=>Plane(v,s.Name,s.VoxelPosition,s.Normal,s.IsVisible)).ToArray(),sections=v.GetSections().Select(s=>Plane(v,s.Name,s.VoxelPosition,s.Normal,s.IsVisible)).ToArray()}).ToArray();
        var profiles=layer.GetVariableProfiles().Select(p=>new{variable=p.Variable,description=p.Description,dataType=p.DataType.ToString(),canCreateIsosurface=p.CanCreateIsosurface,isosurfaces=p.GetIsosurfaces().Select(s=>new{name=s.Name,value=s.Value,visible=s.IsVisible}).ToArray()}).ToArray();
        var data=new{layerUri=layer.URI,visualization=layer.Visualization.ToString(),selectedVariable=layer.SelectedVariableProfile?.Variable,volumes,profiles};
        // Readiness can change after a renderer finishes loading. It is reported
        // independently, and is not a user edit to the stored surface parameters.
        var stable=new{data.layerUri,data.visualization,data.selectedVariable,volumes,profiles=profiles.Select(p=>new{p.variable,p.description,p.dataType,p.isosurfaces}).ToArray()};
        return new{data,digest=ProTools.Hash(JsonSerializer.Serialize(stable))};
    }
    internal static Task<object> DispatchAsync(string action,JsonElement r)=>QueuedTask.Run<object>(()=>{
        ProTools.GuardProject(r);var layer=ProTools.Layer(r) as VoxelLayer??throw new ArgumentException("INVALID_REQUEST: exact layer must be a voxel layer");
        if(action=="voxel_read")return Read(layer);
        ProTools.Guard(r);ProTools.Confirm(r);var before=JsonSerializer.SerializeToElement(Read(layer));
        if(before.GetProperty("digest").GetString()!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: voxel exploration changed");
        if(action=="voxel_set_view"){
            var profile=layer.GetVariableProfiles().SingleOrDefault(p=>p.Variable==ProTools.S(r,"variable"))??throw new ArgumentException("INVALID_REQUEST: variable not found");
            layer.SetSelectedVariableProfile(profile);layer.SetVisualization(Enum.Parse<VoxelVisualization>(ProTools.S(r,"visualization")));
            return new{state=Read(layer),sourceDataModified=false,saved=false};
        }
        var kind=ProTools.S(r,"kind");var name=ProTools.S(r,"name");var volumes=layer.GetVolumes();
        var index=ProTools.I(r,"volumeIndex");if(index<0||index>=volumes.Count)throw new ArgumentException("INVALID_REQUEST: voxel volume index out of range");var volume=volumes[index];
        if(kind=="Isosurface"){
            var variable=ProTools.S(r,"variable");var profile=layer.GetVariableProfiles().SingleOrDefault(p=>p.Variable==variable)??throw new ArgumentException("INVALID_REQUEST: variable not found");
            var existing=profile.GetIsosurfaces().SingleOrDefault(s=>s.Name==name);
            if(action=="voxel_remove_surface"){if(existing==null)throw new InvalidOperationException("STALE_OBJECT: isosurface missing");profile.DeleteIsosurface(existing);}
            else{if(existing!=null)throw new ArgumentException("INVALID_REQUEST: isosurface name exists");if(profile.DataType!=VoxelVariableDataType.Continuous)throw new ArgumentException("INVALID_REQUEST: isosurface requires a continuous variable");if(!profile.CanCreateIsosurface)throw new ArgumentException("INVALID_REQUEST: native profile is not ready or its isosurface limit is reached; inspect voxel_read after loading the Surface view");profile.CreateIsosurface(new IsosurfaceDefinition{Name=name,Value=ProTools.D(r,"value"),IsVisible=true});}
        }else if(kind=="Slice"){
            var existing=volume.GetSlices().SingleOrDefault(s=>s.Name==name);
            if(action=="voxel_remove_surface"){if(existing==null)throw new InvalidOperationException("STALE_OBJECT: slice missing");volume.DeleteSlice(existing);}
            else{if(existing!=null)throw new ArgumentException("INVALID_REQUEST: slice name exists");volume.CreateSlice(new SliceDefinition{Name=name,VoxelPosition=volume.WorldCoordinateToVoxel(Vector(r.GetProperty("position"))),Normal=volume.WorldNormalToVoxel(Vector(r.GetProperty("normal"))),IsVisible=true});}
        }else{
            var existing=volume.GetSections().SingleOrDefault(s=>s.Name==name);
            if(action=="voxel_remove_surface"){if(existing==null)throw new InvalidOperationException("STALE_OBJECT: section missing");volume.DeleteSection(existing);}
            else{if(existing!=null)throw new ArgumentException("INVALID_REQUEST: section name exists");volume.CreateSection(new SectionDefinition{Name=name,VoxelPosition=volume.WorldCoordinateToVoxel(Vector(r.GetProperty("position"))),Normal=volume.WorldNormalToVoxel(Vector(r.GetProperty("normal"))),IsVisible=true});}
        }
        return new{state=Read(layer),sourceDataModified=false,saved=false};
    });
}

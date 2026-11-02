using System.Globalization;
using System.Text.Json;
using ArcGIS.Core.Data;
using ArcGIS.Core.Data.Parcels;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Editing;
using ArcGIS.Desktop.Editing.Attributes;
using ArcGIS.Desktop.Extensions;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static ParcelLayer? ParcelOwner(FeatureClass table) {
        if(!table.IsControllerDatasetSupported())return null;
        var controllers=table.GetControllerDatasets();
        try {
            var names=controllers.OfType<ParcelFabric>().Select(p=>p.GetName()).ToHashSet(StringComparer.OrdinalIgnoreCase);
            if(names.Count==0)return null;
            using var source=table.GetDatastore();var sourcePath=source.GetPath();var matches=new List<ParcelLayer>();
            foreach(var layer in View().Map.GetLayersAsFlattenedList().OfType<ParcelLayer>()) {
                using var fabric=layer.GetParcelFabric();using var store=fabric.GetDatastore();
                if(names.Contains(fabric.GetName())&&sourcePath!=null&&sourcePath.Equals(store.GetPath()))matches.Add(layer);
            }
            return matches.Count==1?matches[0]:throw new ArgumentException("INVALID_REQUEST: load the unique matching parcel fabric layer before merging parcel features");
        } finally {foreach(var dataset in controllers)dataset.Dispose();}
    }

    private static object QueryGeometry(JsonElement r) {
        GuardProject(r);
        var ids=Ids(r);if(ids.Length is <1 or >20)throw new ArgumentException("INVALID_REQUEST: Provide 1..20 explicit object IDs");
        var layer=Layer(r) as FeatureLayer??throw new ArgumentException("INVALID_REQUEST: Requires a feature layer");
        var rows=new List<object>();var found=new HashSet<long>();var size=0;
        using var cursor=layer.Search(new QueryFilter{ObjectIDs=ids});
        while(cursor.MoveNext()) {
            using var feature=(Feature)cursor.Current;var geometryJson=feature.GetShape().ToJson();size+=geometryJson.Length;
            if(size>4*1024*1024)throw new InvalidOperationException("Geometry response exceeds 4 MiB; request fewer rows");
            found.Add(feature.GetObjectID());rows.Add(new {summary=GeometrySummary(feature),geometryJson});
        }
        return new {rows,missingObjectIds=ids.Where(i=>!found.Contains(i)).Select(i=>i.ToString(CultureInfo.InvariantCulture)).ToArray(),
            scope="Explicit IDs satisfying the layer definition query, including current pending edits"};
    }

    private static object SnappingState()=>new {enabled=Snapping.IsEnabled,
        modes=Enum.GetValues<SnapMode>().Where(Snapping.GetSnapMode).Select(m=>m.ToString()).Order().ToArray()};

    private static object SetSnapping(JsonElement r) {
        Confirm(r);GuardProject(r);
        var before=SnappingState();var expected=r.GetProperty("expected");
        var current=JsonSerializer.SerializeToElement(before);
        var expectedModes=expected.GetProperty("modes").EnumerateArray().Select(e=>e.GetString()).Order().ToArray();
        if(current.GetProperty("enabled").GetBoolean()!=expected.GetProperty("enabled").GetBoolean()||
            !current.GetProperty("modes").EnumerateArray().Select(e=>e.GetString()).SequenceEqual(expectedModes))
            throw new InvalidOperationException("STALE_CONTEXT: Snapping settings changed; inspect again");
        var modes=r.GetProperty("modes").EnumerateArray().Select(e=>Enum.Parse<SnapMode>(e.GetString()!)).ToArray();
        Snapping.SetSnapModes(modes);Snapping.IsEnabled=B(r,"enabled");
        return new {before,after=SnappingState(),savedIntoUserPreferences=true};
    }

    private static object GeometrySummary(Feature feature) {
        var shape=feature.GetShape();
        return new {objectId=feature.GetObjectID().ToString(CultureInfo.InvariantCulture),
            geometryDigest=Hash(shape.ToJson()),type=shape.GeometryType.ToString(),
            area=shape is Polygon polygon ? (double?)polygon.Area : null,
            length=shape is Multipart part ? (double?)part.Length : null};
    }

    private static object EditGeometry(JsonElement r) {
        Guard(r); Confirm(r);
        if(!Project.Current.IsEditingEnabled)throw new InvalidOperationException("Enable editing in Pro first");
        var layer=Layer(r) as FeatureLayer??throw new ArgumentException("INVALID_REQUEST: Requires a feature layer");
        var ids=Ids(r);var mode=S(r,"mode");
        if(ids.Length is <1 or >100 || ids.Distinct().Count()!=ids.Length)
            throw new ArgumentException("INVALID_REQUEST: Provide 1..100 unique object IDs");
        using var table=layer.GetFeatureClass();using var definition=table.GetDefinition();
        var before=new List<object>();
        using(var cursor=layer.Search(new QueryFilter{ObjectIDs=ids})) {
            while(cursor.MoveNext()){using var feature=(Feature)cursor.Current;before.Add(GeometrySummary(feature));}
        }
        if(before.Count!=ids.Length)throw new InvalidOperationException("STALE_CONTEXT: A target row is absent or excluded by the definition query");
        Geometry? geometry=null;
        if(mode is "modify" or "split" or "reshape") {
            geometry=GeometryEngine.Instance.ImportFromJson(JsonImportFlags.JsonImportDefaults,S(r,"geometryJson"));
            if(geometry is null || geometry.IsEmpty || geometry.SpatialReference is null ||
                !geometry.SpatialReference.IsEqual(definition.GetSpatialReference()))
                throw new ArgumentException("INVALID_REQUEST: Nonempty geometry must match target CRS");
            if(mode=="modify"&&(ids.Length!=1||geometry.GeometryType!=definition.GetShapeType()))
                throw new ArgumentException("INVALID_REQUEST: Modify requires one target and a matching shape type");
            if(mode is "split" or "reshape" && geometry is not Polyline)
                throw new ArgumentException("INVALID_REQUEST: Split and reshape require a polyline cut");
            if(mode=="reshape"&&ids.Length!=1)throw new ArgumentException("INVALID_REQUEST: Reshape requires one target");
        }
        var operation=new EditOperation{Name="Agent: "+mode+" geometry",SelectNewFeatures=false,SelectModifiedFeatures=false};
        switch(mode) {
            case "modify":operation.Modify(layer,ids[0],geometry!);break;
            case "delete":operation.Delete(layer,ids);break;
            case "split":operation.Split(layer,ids,geometry!);break;
            case "reshape":operation.Reshape(layer,ids[0],geometry!);break;
            case "merge":
                var source=long.Parse(S(r,"attributeSourceId"),CultureInfo.InvariantCulture);
                if(ids.Length<2||!ids.Contains(source))throw new ArgumentException("INVALID_REQUEST: Merge needs two IDs and an included attribute source");
                var parcel=ParcelOwner(table);
                if(parcel!=null) {
                    if(definition.GetShapeType()!=GeometryType.Polygon)throw new ArgumentException("INVALID_REQUEST: record-aware parcel merge requires parcel polygons");
                    var record=parcel.GetActiveRecord()??throw new ArgumentException("INVALID_REQUEST: activate a parcel record before merging parcels");
                    var shapes=new List<Geometry>();
                    using(var rows=layer.Search(new QueryFilter{ObjectIDs=ids}))while(rows.MoveNext()){using var feature=(Feature)rows.Current;if(feature["RetiredByRecord"]!=DBNull.Value&&feature["RetiredByRecord"]!=null)throw new ArgumentException("INVALID_REQUEST: historical parcels cannot be merged");shapes.Add(feature.GetShape());}
                    using var attributeCursor=layer.Search(new QueryFilter{ObjectIDs=[source]});
                    if(!attributeCursor.MoveNext())throw new InvalidOperationException("STALE_CONTEXT: merge attribute source is absent");
                    using var attributesRow=attributeCursor.Current;
                    var values=definition.GetFields().Where(f=>f.IsEditable&&f.FieldType is not (FieldType.OID or FieldType.Geometry or FieldType.GlobalID)&&f.Name is not ("CreatedByRecord" or "RetiredByRecord"))
                        .ToDictionary(f=>f.Name,f=>attributesRow[f.Name],StringComparer.OrdinalIgnoreCase);
                    values["CreatedByRecord"]=record.Guid;values["RetiredByRecord"]=DBNull.Value;
                    var selection=SelectionSet.FromDictionary(new Dictionary<MapMember,List<long>>{{layer,ids.ToList()}});
                    operation.RetireFeaturesToRecord(parcel,selection,record);
                    operation.Create(layer,GeometryEngine.Instance.Union(shapes),values);
                } else {
                    var inspector=new Inspector();inspector.Load(layer,source);operation.Merge(layer,ids,inspector);
                }
                break;
            default:throw new ArgumentException("INVALID_REQUEST: Unknown geometry operation");
        }
        var countBefore=table.GetCount();
        if(!operation.Execute())throw new InvalidOperationException(operation.ErrorMessage);
        var after=new List<object>();
        using(var cursor=layer.Search(new QueryFilter{ObjectIDs=ids})) {
            while(cursor.MoveNext()){using var feature=(Feature)cursor.Current;after.Add(GeometrySummary(feature));}
        }
        return new {mode,before,survivingTargets=after,countBefore,countAfter=table.GetCount(),saved=false,
            verification_status="unverified",note="One native undoable edit. Inspect actual geometries, then explicitly save edits if intended; saving affects all pending edits."};
    }
}

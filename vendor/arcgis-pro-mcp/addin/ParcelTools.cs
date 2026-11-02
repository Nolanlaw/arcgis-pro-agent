using System.Globalization;
using System.Text.Json;
using ArcGIS.Core.Data;
using ArcGIS.Desktop.Editing;
using ArcGIS.Desktop.Extensions;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static class ParcelTools
{
    internal static readonly string[] Actions=["parcel_read","parcel_record_create","parcel_activate_record","parcel_build"];
    private static object? Record(ParcelRecord? r)=>r==null?null:new{name=r.Name,globalId=r.Guid.ToString("D"),objectId=r.ObjectID.ToString(CultureInfo.InvariantCulture)};
    private static async Task<object> Read(ParcelLayer p)
    {
        var records=await p.GetRecordsLayerAsync();
        var layers=records.Select(layer=>{using var table=layer.GetTable();return new{layerUri=layer.URI,name=layer.Name,recordCount=table.GetCount()};}).ToArray();
        var state=new{layerUri=p.URI,activeRecord=Record(p.GetActiveRecord()),recordLayers=layers,parcelTypes=await p.GetParcelTypeNamesAsync()};
        return new{state,digest=ProTools.Hash(JsonSerializer.Serialize(state))};
    }
    internal static Task<object> DispatchAsync(string action,JsonElement r)=>QueuedTask.Run<object>(async()=>{
        ProTools.GuardProject(r);var parcel=ProTools.Layer(r) as ParcelLayer??throw new ArgumentException("INVALID_REQUEST: explicit layer must be a parcel fabric layer");
        if(action=="parcel_read")return await Read(parcel);
        ProTools.Guard(r);ProTools.Confirm(r);var before=JsonSerializer.SerializeToElement(await Read(parcel));
        if(before.GetProperty("digest").GetString()!=ProTools.S(r,"expectedDigest"))throw new InvalidOperationException("STALE_OBJECT: parcel record context changed");
        if(action=="parcel_activate_record"){
            if(r.GetProperty("recordGlobalId").ValueKind==JsonValueKind.Null)parcel.ClearActiveRecord();
            else{
                var record=await parcel.GetRecordAsync(Guid.Parse(ProTools.S(r,"recordGlobalId")))??throw new ArgumentException("INVALID_REQUEST: record is not part of the explicit parcel fabric");
                if(!parcel.SetActiveRecord(record))throw new InvalidOperationException("Native parcel record activation failed");
            }
            return await Read(parcel);
        }
        if(action=="parcel_record_create"){
            var name=ProTools.S(r,"name");var candidates=await parcel.GetRecordsLayerAsync();var records=candidates.SingleOrDefault(l=>l.URI==ProTools.S(r,"recordsLayerUri"))??throw new ArgumentException("INVALID_REQUEST: records layer is not part of the explicit fabric");
            using(var cursor=records.Search(new QueryFilter{WhereClause="Name = '"+name.Replace("'","''")+"'"}))if(cursor.MoveNext())throw new ArgumentException("INVALID_REQUEST: parcel record name already exists");
            var op=new EditOperation{Name="Agent: create parcel record",SelectNewFeatures=false};var handle=op.Create(records,new Dictionary<string,object>{{"Name",name}});
            if(!op.Execute())throw new InvalidOperationException(op.ErrorMessage);
            var oid=handle.ObjectID??throw new InvalidOperationException("Created parcel row must be reconciled before any retry");
            var created=await parcel.GetRecordAsync(oid)??throw new InvalidOperationException("Created parcel row must be reconciled before any retry");
            return new{created=Record(created),current=await Read(parcel),saved=false};
        }
        var active=parcel.GetActiveRecord()??throw new ArgumentException("INVALID_REQUEST: activate a parcel record before building");
        var operation=new EditOperation{Name="Agent: build parcels by explicit active record",SelectNewFeatures=false};operation.BuildParcelsByRecord(parcel,active.Guid);
        if(operation.IsEmpty)return new{current=await Read(parcel),changed=false,saved=false};
        if(!operation.Execute())throw new InvalidOperationException(operation.ErrorMessage);
        return new{current=await Read(parcel),changed=true,saved=false};
    });
}

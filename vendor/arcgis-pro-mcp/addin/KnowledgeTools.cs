using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;
using ArcGIS.Core.Data;
using ArcGIS.Core.Data.DDL;
using ArcGIS.Core.Data.DDL.Knowledge;
using ArcGIS.Core.Data.Knowledge;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

// Public Pro 3.7 Core.Data.Knowledge/SchemaBuilder and MapFactory APIs.
// Patterns: Esri ProSnippets-KnowledgeGraph (4/30/2026); no private runtime API.
internal static class KnowledgeTools
{
    internal static readonly string[] Actions=["knowledge_create","knowledge_read","knowledge_query","knowledge_link_chart"];
    private static string Ident(string value) => Regex.IsMatch(value,@"^[A-Za-z][A-Za-z0-9_]{0,62}$")&&!value.StartsWith("ESRI_",StringComparison.OrdinalIgnoreCase)?value:throw new ArgumentException("INVALID_REQUEST: invalid graph type/property identifier");
    private static string Id(JsonElement row) => Ident(ProTools.S(row,"type"))+"\0"+ProTools.S(row,"key");
    private static string Canon(JsonElement value) => value.ValueKind==JsonValueKind.Object?JsonSerializer.Serialize(value.EnumerateObject().OrderBy(p=>p.Name,StringComparer.Ordinal).ToDictionary(p=>p.Name,p=>Canon(p.Value))):value.GetRawText();
    private static object? Primitive(JsonElement value) => value.ValueKind switch {JsonValueKind.Null=>null,JsonValueKind.String=>value.GetString(),JsonValueKind.Number=>value.GetDouble(),JsonValueKind.True=>(short)1,JsonValueKind.False=>(short)0,_=>throw new ArgumentException("Graph properties must be scalar values")};
    private static FieldType PropType(JsonElement value)=>value.ValueKind switch {JsonValueKind.Number=>FieldType.Double,JsonValueKind.True or JsonValueKind.False=>FieldType.SmallInteger,JsonValueKind.String or JsonValueKind.Null=>FieldType.String,_=>throw new ArgumentException("Graph properties must be scalar values")};
    private static List<KnowledgeGraphPropertyDescription> Properties(IEnumerable<JsonElement> rows,bool entity)
    {
        var fields=new SortedDictionary<string,FieldType>(StringComparer.OrdinalIgnoreCase);
        foreach(var row in rows)foreach(var p in row.GetProperty("properties").EnumerateObject()) {
            var name=Ident(p.Name);
            if(name.Equals("AgentKey",StringComparison.OrdinalIgnoreCase)||name.Equals("AgentLabel",StringComparison.OrdinalIgnoreCase))throw new ArgumentException("Reserved graph property");
            if(p.Value.ValueKind==JsonValueKind.Null)continue;
            var type=PropType(p.Value);
            if(fields.TryGetValue(name,out var prior)&&prior!=type)throw new ArgumentException("Conflicting property types: "+name);
            fields[name]=type;
        }
        foreach(var row in rows)foreach(var p in row.GetProperty("properties").EnumerateObject())if(!fields.ContainsKey(p.Name))fields[Ident(p.Name)]=FieldType.String;
        var result=fields.Select(p=>new KnowledgeGraphPropertyDescription(p.Key,p.Value)).ToList();
        result.Insert(0,new KnowledgeGraphPropertyDescription("AgentKey",FieldType.String));
        if(entity)result.Insert(1,new KnowledgeGraphPropertyDescription("AgentLabel",FieldType.String));
        return result;
    }
    private static object? Value(object? value)
    {
        if(value==null||value==DBNull.Value)return null;
        if(value is KnowledgeGraphObjectValue o)return o.GetKeys().ToDictionary(k=>k,k=>Value(o[k]));
        if(value is KnowledgeGraphArrayValue a)return Enumerable.Range(0,checked((int)a.GetSize())).Select(i=>Value(a[(ulong)i])).ToArray();
        if(value is ArcGIS.Core.Geometry.Geometry g)return JsonSerializer.Deserialize<JsonElement>(g.ToJson());
        if(value is string or bool or byte or short or int or long or float or double or decimal or Guid or DateTime or DateTimeOffset)return value;
        throw new ArgumentException("Unsupported graph query result type: "+value.GetType().Name+"; return its properties explicitly");
    }
    private static KnowledgeGraph Open(JsonElement r)
    {
        var path=ProTools.S(r,"path");
        if(!Path.IsPathFullyQualified(path)||Path.GetExtension(path)!=".knowledgegraph"||!File.Exists(path))throw new ArgumentException("An existing local .knowledgegraph file is required");
        return new KnowledgeGraph(new KnowledgeGraphConnectionProperties(new Uri(path)));
    }
    private static object Read(KnowledgeGraph kg,int limit)
    {
        var model=kg.GetDataModel();var types=model.GetEntityTypes().Keys.Concat(model.GetRelationshipTypes().Keys).Order().ToArray();var data=new List<object>();
        foreach(var type in types){
            using var table=kg.OpenDataset<Table>(type);using var def=table.GetDefinition();
            var fields=def.GetFields().Where(f=>f.FieldType is not (FieldType.Geometry or FieldType.Blob or FieldType.Raster)).Select(f=>f.Name).ToArray();
            var rows=new List<Dictionary<string,object?>>();using var cursor=table.Search(new QueryFilter{SubFields=string.Join(",",fields)},false);
            while(rows.Count<limit&&cursor.MoveNext()){using var row=cursor.Current;rows.Add(fields.ToDictionary(f=>f,f=>Value(row[f])));}
            data.Add(new{name=type,kind=model.GetEntityTypes().ContainsKey(type)?"entity":"relationship",count=table.GetCount(),fields=def.GetFields().Select(f=>new{name=f.Name,type=f.FieldType.ToString()}).ToArray(),rows,truncated=table.GetCount()>rows.Count});
        }
        var json=JsonSerializer.Serialize(data);return new{types=data,digest=ProTools.Hash(json),spatialReference=kg.GetSpatialReference().Wkid};
    }
    internal static Task<object> DispatchAsync(string action,JsonElement r)=>QueuedTask.Run<object>(async()=>{
        ProTools.GuardProject(r);
        if(action=="knowledge_read"){using var kg=Open(r);return Read(kg,r.GetProperty("limit").GetInt32());}
        if(action=="knowledge_query"){
            using var kg=Open(r);var query=ProTools.S(r,"query");
            if(!Regex.IsMatch(query,@"^\s*MATCH\b",RegexOptions.IgnoreCase)||Regex.IsMatch(query,@";|\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|CALL|LOAD|DROP)\b",RegexOptions.IgnoreCase))throw new ArgumentException("Only a read-only MATCH query is accepted");
            var rows=new List<object?>();var limit=r.GetProperty("limit").GetInt32();using var cursor=kg.SubmitQuery(new KnowledgeGraphQueryFilter{QueryText=query});
            while(await cursor.WaitForRowsAsync())while(cursor.MoveNext()){
                using var row=cursor.Current;
                if(rows.Count>=limit)throw new ArgumentException("Query result exceeds explicit limit; add a LIMIT clause");
                rows.Add(Enumerable.Range(0,checked((int)row.GetCount())).Select(i=>Value(row[i])).ToArray());
            }
            return new{rows,count=rows.Count};
        }
        ProTools.Guard(r);ProTools.Confirm(r);
        if(action=="knowledge_link_chart"){
            using var kg=Open(r);var name=ProTools.S(r,"name");
            if(Project.Current.GetItems<MapProjectItem>().Any(i=>i.Name==name))throw new ArgumentException("Map name already exists");
            var model=kg.GetDataModel();var dict=model.GetEntityTypes().Keys.Concat(model.GetRelationshipTypes().Keys).ToDictionary(k=>k,k=>new List<long>());
            foreach(var type in dict.Keys){using var table=kg.OpenDataset<Table>(type);using var cursor=table.Search(null,false);while(cursor.MoveNext()){using var row=cursor.Current;dict[type].Add(row.GetObjectID());}}
            var ids=KnowledgeGraphLayerIDSet.FromDictionary(kg,dict);var map=MapFactory.Instance.CreateLinkChart(name,kg,ids);
            var actual=map.GetLayersAsFlattenedList().OfType<KnowledgeGraphLayer>().Single().GetIDSet().ToOIDDictionary();
            return new{mapUri=map.URI,name=map.Name,kind=map.MapType.ToString(),ids=actual,saved=false};
        }
        var output=ProTools.S(r,"outputPath");
        if(!Path.IsPathFullyQualified(output)||Path.GetExtension(output)!=".knowledgegraph"||File.Exists(output)||Directory.Exists(output))throw new ArgumentException("A new local .knowledgegraph path is required");
        var entities=r.GetProperty("entities").EnumerateArray().ToArray();var relations=r.GetProperty("relationships").EnumerateArray().ToArray();
        JsonElement[] Unique(JsonElement[] items){var rows=new Dictionary<string,JsonElement>();foreach(var item in items){var key=Id(item);if(rows.TryGetValue(key,out var prior)&&Canon(prior)!=Canon(item))throw new ArgumentException("INVALID_REQUEST: Conflicting duplicate graph key");rows[key]=item;}return rows.Values.ToArray();}
        var es=Unique(entities);var rs=Unique(relations);var keys=es.Select(Id).ToHashSet();
        foreach(var row in rs)if(!keys.Contains(Id(row.GetProperty("source")))||!keys.Contains(Id(row.GetProperty("target"))))throw new ArgumentException("INVALID_REQUEST: Relationship endpoint is missing");
        var eg=es.GroupBy(x=>ProTools.S(x,"type")).ToArray();var rg=rs.GroupBy(x=>ProTools.S(x,"type")).ToArray();
        if(eg.Select(g=>g.Key).Intersect(rg.Select(g=>g.Key),StringComparer.OrdinalIgnoreCase).Any())throw new ArgumentException("Entity and relationship type names must differ");
        var entitySchema=eg.Select(g=>new KnowledgeGraphEntityTypeDescription(g.Key,Properties(g,true))).ToArray();var relationSchema=rg.Select(g=>new KnowledgeGraphRelationshipTypeDescription(g.Key,Properties(g,false))).ToArray();
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        using var graph=SchemaBuilder.CreateFileKnowledgeGraph(new KnowledgeGraphConnectionProperties(new Uri(output)));
        var builder=new SchemaBuilder(graph);foreach(var d in entitySchema)builder.Create(d);foreach(var d in relationSchema)builder.Create(d);
        if(!builder.Build())throw new InvalidOperationException(string.Join("; ",builder.ErrorMessages));
        var identifiers=new Dictionary<string,object>();var propInfo=graph.GetPropertyNameInfo();
        graph.ApplyEdits(()=>{
            foreach(var row in es){using var table=graph.OpenDataset<Table>(ProTools.S(row,"type"));using var buffer=table.CreateRowBuffer();buffer["AgentKey"]=ProTools.S(row,"key");buffer["AgentLabel"]=ProTools.S(row,"label");foreach(var p in row.GetProperty("properties").EnumerateObject())buffer[p.Name]=Primitive(p.Value)??DBNull.Value;using var created=table.CreateRow(buffer);identifiers[Id(row)]=created[propInfo.IDPropertyName];}
            foreach(var row in rs){using var table=graph.OpenDataset<Table>(ProTools.S(row,"type"));using var buffer=table.CreateRowBuffer();buffer["AgentKey"]=ProTools.S(row,"key");buffer[propInfo.OriginIDPropertyName]=identifiers[Id(row.GetProperty("source"))];buffer[propInfo.DestinationIDPropertyName]=identifiers[Id(row.GetProperty("target"))];foreach(var p in row.GetProperty("properties").EnumerateObject())buffer[p.Name]=Primitive(p.Value)??DBNull.Value;using var created=table.CreateRow(buffer);}
        });
        return new{path=output,entities=es.Length,relationships=rs.Length,duplicatesRemoved=entities.Length+relations.Length-es.Length-rs.Length,state=Read(graph,1000),saved=true};
    });
}

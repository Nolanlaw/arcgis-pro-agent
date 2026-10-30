using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static class LayoutAuthoringTools
{
    internal static readonly string[] Actions = ["create_map", "create_layout", "list_layout_elements",
        "layout_add_map_frame", "layout_add_text", "layout_add_legend", "layout_update_element", "layout_remove_element"];

    private static Layout Layout(JsonElement r) => Project.Current.GetItems<LayoutProjectItem>()
        .SingleOrDefault(item => item.Path == ProTools.S(r, "layoutUri"))?.GetLayout()
        ?? throw new ArgumentException("Layout URI not found");
    private static Element Element(Layout layout, string name) {
        var elements = layout.GetElementsAsFlattenedList().Where(e => e.Name == name).ToArray();
        return elements.Length == 1 ? elements[0] : throw new ArgumentException("Element name is missing or ambiguous");
    }
    private static void NewName(Layout layout, string name) {
        if (layout.GetElementsAsFlattenedList().Any(e => e.Name.Equals(name, StringComparison.OrdinalIgnoreCase)))
            throw new ArgumentException("Element name already exists");
    }
    private static Envelope Box(JsonElement r) {
        var value = r.GetProperty("envelope");
        var xmin = ProTools.D(value,"xmin"); var ymin = ProTools.D(value,"ymin");
        var xmax = ProTools.D(value,"xmax"); var ymax = ProTools.D(value,"ymax");
        if (xmax <= xmin || ymax <= ymin) throw new ArgumentException("Envelope must have positive dimensions");
        return EnvelopeBuilderEx.CreateEnvelope(xmin,ymin,xmax,ymax);
    }
    private static object Info(Element element) {
        var box = element.GetBounds();
        var text = element is GraphicElement graphic ? graphic.GetGraphic() switch {
            CIMTextGraphic point => point.Text, CIMParagraphTextGraphic paragraph => paragraph.Text, _ => null
        } : null;
        return new {name = element.Name, type = element.GetType().Name, visible = element.IsVisible,
            locked = element.IsLocked, envelope = new {xmin=box.XMin,ymin=box.YMin,xmax=box.XMax,ymax=box.YMax},
            text};
    }

    internal static Task<object> DispatchAsync(string action, JsonElement r) => QueuedTask.Run<object>(() => {
        if (action == "list_layout_elements") {
            ProTools.GuardProject(r);
            var existing = Layout(r);
            return new {layoutUri=ProTools.S(r,"layoutUri"),name=existing.Name,pageJson=existing.GetPage().ToJson(),
                elements=existing.GetElementsAsFlattenedList().Select(Info).ToArray()};
        }
        ProTools.Guard(r); ProTools.Confirm(r);
        if (action == "create_map") {
            var name = ProTools.S(r,"name");
            if (Project.Current.GetItems<MapProjectItem>().Any(i => i.Name.Equals(name,StringComparison.OrdinalIgnoreCase)))
                throw new ArgumentException("Map name already exists");
            var scene = ProTools.S(r,"mapType") == "Scene";
            var map = MapFactory.Instance.CreateMap(name,scene?MapType.Scene:MapType.Map,
                scene?MapViewingMode.SceneLocal:MapViewingMode.Map,Basemap.None);
            return new {name=map.Name,uri=map.URI,type=map.MapType.ToString(),saved=false};
        }
        if (action == "create_layout") {
            var name=ProTools.S(r,"name");
            if (Project.Current.GetItems<LayoutProjectItem>().Any(i => i.Name.Equals(name,StringComparison.OrdinalIgnoreCase)))
                throw new ArgumentException("Layout name already exists");
            double width=ProTools.D(r,"width"),height=ProTools.D(r,"height");
            if (width<=0||height<=0) throw new ArgumentException("Page dimensions must be positive");
            var units=ProTools.S(r,"pageUnits") switch {
                "inches"=>LinearUnit.Inches,"millimeters"=>LinearUnit.Millimeters,
                _=>throw new ArgumentException("Unsupported page units")};
            var layout=LayoutFactory.Instance.CreateLayout(width,height,units);
            layout.SetName(name);
            var item=Project.Current.GetItems<LayoutProjectItem>().Single(i=>i.Name==name);
            return new {name=layout.Name,uri=item.Path,width,height,pageUnits=ProTools.S(r,"pageUnits"),saved=false};
        }
        var target=Layout(r);
        if (action == "layout_update_element") {
            var element=Element(target,ProTools.S(r,"elementName"));
            var before=Info(element);
            string? updatedName=r.TryGetProperty("newName",out var name)?name.GetString():null;
            if(updatedName!=null && !updatedName.Equals(element.Name,StringComparison.OrdinalIgnoreCase)) NewName(target,updatedName);
            var bounds=r.TryGetProperty("envelope",out _)?Box(r):null;
            CIMGraphic? textContent=null;
            if(r.TryGetProperty("text",out var text)) {
                if(element is not GraphicElement graphic) throw new ArgumentException("INVALID_REQUEST: Element is not a graphic");
                var content=graphic.GetGraphic();
                if(content is not CIMTextGraphic && content is not CIMParagraphTextGraphic)
                    throw new ArgumentException("INVALID_REQUEST: Element is not a text graphic");
                textContent=content;
            }
            if(updatedName!=null)element.SetName(updatedName);
            if(textContent!=null) {
                if(textContent is CIMTextGraphic point) point.Text=text.GetString();
                if(textContent is CIMParagraphTextGraphic paragraph) paragraph.Text=text.GetString();
                ((GraphicElement)element).SetGraphic(textContent);
            }
            if(bounds!=null)element.SetGeometry(bounds);
            if(r.TryGetProperty("visible",out var visible))element.SetVisible(visible.GetBoolean());
            if(r.TryGetProperty("locked",out var locked))element.SetLocked(locked.GetBoolean());
            return new {layoutUri=ProTools.S(r,"layoutUri"),before,after=Info(element),saved=false};
        }
        if(action == "layout_remove_element") {
            var element=Element(target,ProTools.S(r,"elementName"));var before=Info(element);
            target.DeleteElement(element);
            return new {layoutUri=ProTools.S(r,"layoutUri"),removed=before,saved=false};
        }
        var newName=ProTools.S(r,"name");NewName(target,newName);
        var envelope=Box(r);
        Element added;
        switch(action) {
            case "layout_add_map_frame":
                var map=Project.Current.GetItems<MapProjectItem>().Select(i=>i.GetMap()).SingleOrDefault(m=>m.URI==ProTools.S(r,"mapUri"))
                    ??throw new ArgumentException("Map URI not found");
                added=ElementFactory.Instance.CreateMapFrameElement(target,envelope,map,newName);break;
            case "layout_add_text":
                var size=ProTools.D(r,"fontSize",12);ProTools.Range(size,0.1,500,"fontSize");
                var symbol=SymbolFactory.Instance.ConstructTextSymbol(ColorFactory.Instance.BlackRGB,size,"Arial","Regular");
                added=ElementFactory.Instance.CreateTextGraphicElement(target,TextType.RectangleParagraph,envelope,symbol,
                    r.GetProperty("text").GetString(),newName);break;
            case "layout_add_legend":
                var frame=Element(target,ProTools.S(r,"mapFrameName")) as MapFrame??throw new ArgumentException("Requires a map-frame element");
                added=ElementFactory.Instance.CreateMapSurroundElement(target,envelope,new LegendInfo{MapFrameName=frame.Name},newName);break;
            default:throw new ArgumentException("Unsupported layout authoring action");
        }
        return new {layoutUri=ProTools.S(r,"layoutUri"),element=Info(added),saved=false};
    });
}

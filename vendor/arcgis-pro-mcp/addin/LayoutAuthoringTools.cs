using System.IO;
using System.Text.Json;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static class LayoutAuthoringTools
{
    internal static readonly string[] Actions = ["create_map", "create_layout", "list_layout_elements",
        "layout_add_map_frame", "layout_add_text", "layout_add_legend", "layout_update_element", "layout_remove_element",
        "layout_add_scale_bar", "layout_add_north_arrow", "layout_add_picture", "layout_add_table_frame"];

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
        var text = element is GraphicElement graphic ? graphic.GetGraphic() as CIMTextGraphicBase : null;
        var symbol = text?.Symbol?.Symbol as CIMTextSymbol;
        var rgb = symbol?.Symbol?.GetColor() as CIMRGBColor;
        return new {name = element.Name, type = element.GetType().Name, visible = element.IsVisible,
            locked = element.IsLocked, envelope = new {xmin=box.XMin,ymin=box.YMin,xmax=box.XMax,ymax=box.YMax},
            text = text?.Text, fontName = symbol?.FontFamilyName, fontSize = symbol?.Height, fontStyle = symbol?.FontStyleName,
            color = rgb == null ? null : $"#{(int)rgb.R:X2}{(int)rgb.G:X2}{(int)rgb.B:X2}", horizontalAlignment = symbol?.HorizontalAlignment.ToString()};
    }

    private static void ApplyTypography(JsonElement request, CIMTextSymbol symbol)
    {
        if (ProTools.Optional(request, "fontName") is string family) {
            if (string.IsNullOrWhiteSpace(family) || family.Length > 255) throw new ArgumentException("INVALID_REQUEST: Supply a font family name");
            symbol.FontFamilyName = family;
        }
        if (request.TryGetProperty("fontSize", out _)) {
            var size = ProTools.D(request, "fontSize");
            ProTools.Range(size, 0.1, 500, "fontSize");
            symbol.Height = size;
        }
        if (ProTools.Optional(request, "fontStyle") is string style) {
            if (style is not ("Regular" or "Bold" or "Italic" or "Bold Italic")) throw new ArgumentException("INVALID_REQUEST: Unsupported fontStyle");
            symbol.FontStyleName = style;
        }
        if (ProTools.Optional(request, "color") is string hex) {
            var color = ProTools.Color(hex);
            if (symbol.Symbol == null) symbol.Symbol = SymbolFactory.Instance.ConstructPolygonSymbol(color);
            else symbol.Symbol.SetColor(color);
        }
        if (ProTools.Optional(request, "horizontalAlignment") is string alignment) symbol.HorizontalAlignment = alignment switch {
            "Left" => HorizontalAlignment.Left, "Center" => HorizontalAlignment.Center, "Right" => HorizontalAlignment.Right,
            _ => throw new ArgumentException("INVALID_REQUEST: Unsupported horizontalAlignment")
        };
    }

    private static T? SurroundStyle<T>(JsonElement request, Func<StyleProjectItem, string, IEnumerable<T>> search,
        string? defaultItem = null) where T : StyleItem
    {
        var styleName = ProTools.Optional(request, "styleName");
        var itemName = ProTools.Optional(request, "styleItemName");
        if ((styleName == null) != (itemName == null)) throw new ArgumentException("INVALID_REQUEST: Supply both style names or neither");
        if (itemName == null && defaultItem == null) return null;
        var requested = itemName ?? defaultItem!;
        var style = Project.Current.GetItems<StyleProjectItem>().SingleOrDefault(s => s.Name.Equals(styleName ?? "ArcGIS 2D", StringComparison.OrdinalIgnoreCase));
        var selected = style == null ? null : search(style, requested).SingleOrDefault(item => item.Name.Equals(requested, StringComparison.OrdinalIgnoreCase));
        return itemName != null && selected == null ? throw new ArgumentException("INVALID_REQUEST: Style item not found") : selected;
    }

    private static TableFrameInfo TableFrameProperties(JsonElement request, MapFrame frame)
    {
        var layerUri = ProTools.Optional(request, "layerUri");
        var tableUri = ProTools.Optional(request, "tableUri");
        if ((layerUri == null) == (tableUri == null)) throw new ArgumentException("INVALID_REQUEST: Supply exactly one layerUri or tableUri");
        var map = frame.Map ?? throw new ArgumentException("INVALID_REQUEST: The map frame does not have a map");
        using var table = (layerUri == null ? map.GetStandaloneTablesAsFlattenedList().SingleOrDefault(item => item.URI == tableUri)?.GetTable()
            : map.GetLayersAsFlattenedList().OfType<FeatureLayer>().SingleOrDefault(item => item.URI == layerUri)?.GetTable())
            ?? throw new ArgumentException("INVALID_REQUEST: Data URI not found in the map frame's map");
        using var definition = table.GetDefinition();
        var fields = request.TryGetProperty("fields", out var supplied) ? supplied.EnumerateArray().Select(field => ProTools.FindField(definition, field.GetString()!)).ToArray()
            : definition.GetFields().Where(field => field.FieldType is not (FieldType.Geometry or FieldType.Raster or FieldType.Blob)).Take(12).ToArray();
        if (fields.Length is < 1 or > 50 || fields.Any(field => field.FieldType is FieldType.Geometry or FieldType.Raster or FieldType.Blob))
            throw new ArgumentException("INVALID_REQUEST: Supply 1..50 scalar fields for the table frame");
        return new TableFrameInfo { MapFrameName = frame.Name, MapMemberUri = layerUri ?? tableUri,
            FieldNames = fields.Select(field => field.Name).Distinct().ToArray(),
            TableFrameStyleItem = SurroundStyle<TableFrameStyleItem>(request, (style, name) => style.SearchTableFrames(name)) };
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
            CIMTextGraphicBase? textContent = null;
            var hasText = r.TryGetProperty("text", out var text);
            var hasStyle = new[] { "fontName", "fontSize", "fontStyle", "color", "horizontalAlignment" }.Any(key => r.TryGetProperty(key, out _));
            if (hasText || hasStyle) {
                textContent = (element as GraphicElement)?.GetGraphic() as CIMTextGraphicBase
                    ?? throw new ArgumentException("INVALID_REQUEST: Element is not a text graphic");
                if (hasText) textContent.Text = text.GetString();
                if (hasStyle) ApplyTypography(r, textContent.Symbol?.Symbol as CIMTextSymbol
                    ?? throw new ArgumentException("INVALID_REQUEST: Element has no editable text symbol"));
            }
            var visible = r.TryGetProperty("visible", out var visibility) ? visibility.GetBoolean() : (bool?)null;
            var locked = r.TryGetProperty("locked", out var lockValue) ? lockValue.GetBoolean() : (bool?)null;
            AgentCompanionState.ThrowIfPaused();
            if(updatedName!=null)element.SetName(updatedName);
            if(textContent!=null) ((GraphicElement)element).SetGraphic(textContent);
            if(bounds!=null)element.SetGeometry(bounds);
            if(visible.HasValue)element.SetVisible(visible.Value);
            if(locked.HasValue)element.SetLocked(locked.Value);
            WorldStateTracker.MarkChanged([target.URI]);
            return new {layoutUri=ProTools.S(r,"layoutUri"),before,after=Info(element),saved=false};
        }
        if(action == "layout_remove_element") {
            var element=Element(target,ProTools.S(r,"elementName"));var before=Info(element);
            target.DeleteElement(element);
            WorldStateTracker.MarkChanged([target.URI]);
            return new {layoutUri=ProTools.S(r,"layoutUri"),removed=before,saved=false};
        }
        var newName=ProTools.S(r,"name");NewName(target,newName);
        var envelope=Box(r);
        Element added;
        switch(action) {
            case "layout_add_map_frame":
                var map=Project.Current.GetItems<MapProjectItem>().Select(i=>i.GetMap()).SingleOrDefault(m=>m.URI==ProTools.S(r,"mapUri"))
                    ??throw new ArgumentException("Map URI not found");
                var createdFrame=ElementFactory.Instance.CreateMapFrameElement(target,envelope,map,newName);
                if (r.TryGetProperty("cameraExtent", out var camExt)) {
                    var cxmin = ProTools.D(camExt, "xmin"); var cymin = ProTools.D(camExt, "ymin");
                    var cxmax = ProTools.D(camExt, "xmax"); var cymax = ProTools.D(camExt, "ymax");
                    var cwkid = ProTools.I(camExt, "wkid");
                    if (cxmax <= cxmin || cymax <= cymin || cwkid <= 0) throw new ArgumentException("INVALID_REQUEST: cameraExtent requires positive dimensions and wkid");
                    var camSr = SpatialReferenceBuilder.CreateSpatialReference(cwkid);
                    createdFrame.SetCamera(EnvelopeBuilderEx.CreateEnvelope(cxmin, cymin, cxmax, cymax, camSr));
                }
                added=createdFrame;break;
            case "layout_add_text":
                var symbol=SymbolFactory.Instance.ConstructTextSymbol(ColorFactory.Instance.BlackRGB,12,"Arial","Regular");
                ApplyTypography(r, symbol);
                added=ElementFactory.Instance.CreateTextGraphicElement(target,TextType.RectangleParagraph,envelope,symbol,
                    r.GetProperty("text").GetString(),newName);break;
            case "layout_add_picture":
                var path = ProTools.S(r, "path");
                if (!Path.IsPathFullyQualified(path) || path.StartsWith("\\\\") || !File.Exists(path))
                    throw new ArgumentException("INVALID_REQUEST: Supply an existing local picture file");
                added = ElementFactory.Instance.CreatePictureGraphicElement(target, envelope, new Uri(Path.GetFullPath(path)).AbsoluteUri, newName);
                break;
            case "layout_add_legend":
            case "layout_add_scale_bar":
            case "layout_add_north_arrow":
            case "layout_add_table_frame":
                var frame=Element(target,ProTools.S(r,"mapFrameName")) as MapFrame??throw new ArgumentException("Requires a map-frame element");
                MapSurroundInfo surround = action switch {
                    "layout_add_scale_bar" => new ScaleBarInfo { MapFrameName = frame.Name,
                        ScaleBarStyleItem = SurroundStyle<ScaleBarStyleItem>(r, (style, name) => style.SearchScaleBars(name), "Double Alternating Scale Bar 1") },
                    "layout_add_north_arrow" => new NorthArrowInfo { MapFrameName = frame.Name,
                        NorthArrowStyleItem = SurroundStyle<NorthArrowStyleItem>(r, (style, name) => style.SearchNorthArrows(name), "ArcGIS North 10") },
                    "layout_add_table_frame" => TableFrameProperties(r, frame),
                    _ => new LegendInfo { MapFrameName = frame.Name }
                };
                added=ElementFactory.Instance.CreateMapSurroundElement(target,envelope,surround,newName);
                if (action == "layout_add_legend" && r.TryGetProperty("layerUris", out var wantedUris) && added is Legend legendElement) {
                    var keep = wantedUris.EnumerateArray().Select(e => e.GetString()).Where(s => !string.IsNullOrWhiteSpace(s)).ToHashSet(StringComparer.OrdinalIgnoreCase);
                    if (legendElement.GetDefinition() is CIMLegend cimLegend && cimLegend.Items != null) {
                        cimLegend.AutoAdd = false;
                        cimLegend.Items = cimLegend.Items.Where(it => it.Layer != null && keep.Contains(it.Layer)).ToArray();
                        legendElement.SetDefinition(cimLegend);
                    }
                }
                if (action == "layout_add_scale_bar" && added is MapSurround scaleSurround && scaleSurround.GetDefinition() is CIMScaleBar cimBar) {
                    cimBar.Units = LinearUnit.Meters;
                    cimBar.Divisions = 2;
                    cimBar.Subdivisions = 1;
                    cimBar.DivisionsBeforeZero = 0;
                    cimBar.UnitLabel = "m";
                    cimBar.BarHeight = 4.0;
                    scaleSurround.SetDefinition(cimBar);
                }
                break;
            default:throw new ArgumentException("Unsupported layout authoring action");
        }
        WorldStateTracker.MarkChanged([target.URI]);
        return new {layoutUri=ProTools.S(r,"layoutUri"),element=Info(added),saved=false};
    });
}

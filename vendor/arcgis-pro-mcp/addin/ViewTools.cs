using System.Text.Json;
using System.IO;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Layouts;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private static double? Finite(double value) => double.IsFinite(value) ? value : null;
    private static object CameraInfo(Camera c) => new { x = Finite(c.X), y = Finite(c.Y), z = Finite(c.Z), heading = Finite(c.Heading), pitch = Finite(c.Pitch), roll = Finite(c.Roll), scale = Finite(c.Scale), spatialReference = c.SpatialReference?.Wkid };
    private static object ViewTool(JsonElement r, string action)
    {
        if (action is "export_map" or "export_layout") return Export(r, action);
        var view = View();
        if (action == "get_camera") return new { viewingMode = view.ViewingMode.ToString(), camera = CameraInfo(view.Camera) };
        if (action == "set_camera") {
            var camera = view.Camera; var before = CameraInfo(camera);
            if (r.TryGetProperty("x", out _)) camera.X = D(r, "x");
            if (r.TryGetProperty("y", out _)) camera.Y = D(r, "y");
            if (r.TryGetProperty("z", out _)) camera.Z = D(r, "z");
            if (r.TryGetProperty("heading", out _)) { var value = D(r, "heading"); Range(value, -360, 360, "heading"); camera.Heading = value; }
            if (r.TryGetProperty("pitch", out _)) { var value = D(r, "pitch"); Range(value, -90, 90, "pitch"); camera.Pitch = value; }
            if (r.TryGetProperty("roll", out _)) { var value = D(r, "roll"); Range(value, -180, 180, "roll"); camera.Roll = value; }
            if (r.TryGetProperty("scale", out _)) { var value = D(r, "scale"); Range(value, double.Epsilon, double.MaxValue, "scale"); camera.Scale = value; }
            if (!view.ZoomTo(camera, TimeSpan.Zero)) throw new InvalidOperationException("Camera change failed");
            return new { before, after = CameraInfo(view.Camera) };
        }
        if (action == "zoom_to") {
            var target = S(r, "target");
            if (target == "selection" && Feature(r).SelectionCount == 0) throw new InvalidOperationException("No selected features in specified layer");
            var result = target switch {
                "full" => view.ZoomToFullExtent(TimeSpan.Zero),
                "layer" => view.ZoomTo(Layer(r), false, TimeSpan.Zero),
                "selection" => view.ZoomTo(Feature(r), true, TimeSpan.Zero),
                _ => throw new ArgumentException("Unknown zoom target")
            };
            if (!result) throw new InvalidOperationException("Zoom failed; check selection, data source, and extent");
            return new { zoomed = true, target, camera = CameraInfo(view.Camera) };
        }
        if (action == "set_vertical_exaggeration") {
            if (view.Map.MapType == ArcGIS.Core.CIM.MapType.Map) throw new ArgumentException("Requires a scene");
            var surface = view.Map.GetElevationSurfaceLayers().SingleOrDefault(s => s.URI == S(r, "surfaceUri")) ?? throw new ArgumentException("Surface URI not found");
            var factor = D(r, "factor"); Range(factor, double.Epsilon, 100, "factor");
            var before = surface.VerticalExaggeration; surface.SetVerticalExaggeration(factor);
            return new { uri = surface.URI, before, factor = surface.VerticalExaggeration };
        }
        throw new ArgumentException("Unknown view action");
    }

    private static object Export(JsonElement r, string action)
    {
        var format = S(r, "format");
        var preview = B(r, "preview");
        if (preview && format is not ("png" or "jpeg")) throw new ArgumentException("INVALID_REQUEST: Preview requires PNG or JPEG");
        if (format != "pdf" && new[] { "compressVectorGraphics", "geoRefInfo", "layersAndAttributes" }.Any(key => r.TryGetProperty(key, out _)) ||
            format is not ("pdf" or "svg") && r.TryGetProperty("embedFonts", out _))
            throw new ArgumentException("INVALID_REQUEST: The selected export format does not support these options");
        var outputPath = S(r, "outputPath");
        var extension = Path.GetExtension(outputPath).ToLowerInvariant();
        var validExtension = format switch { "jpeg" => extension is ".jpg" or ".jpeg", "tiff" => extension is ".tif" or ".tiff", _ => extension == "." + format };
        if (!validExtension) throw new ArgumentException("INVALID_REQUEST: Output extension must match the export format");
        var path = NewOutput(outputPath);
        var dpi = I(r, "dpi", 150);
        Range(dpi, 72, 600, "dpi");
        if (preview) dpi = Math.Min(dpi, 96);
        bool Option(string key) => !r.TryGetProperty(key, out var value) || value.GetBoolean();
        ExportFormat output = format switch {
            "png" => new PNGFormat(),
            "jpeg" => new JPEGFormat { ImageCompressionQuality = preview ? 70 : 90 },
            "tiff" => new TIFFFormat(),
            "svg" => new SVGFormat { DoEmbedFonts = Option("embedFonts") },
            "pdf" => new PDFFormat {
                DoEmbedFonts = Option("embedFonts"), DoCompressVectorGraphics = Option("compressVectorGraphics"),
                HasGeoRefInfo = Option("geoRefInfo"), LayersAndAttributes = Optional(r, "layersAndAttributes") switch {
                    null or "LayersOnly" => LayersAndAttributes.LayersOnly, "None" => LayersAndAttributes.None,
                    "LayersAndAttributes" => LayersAndAttributes.LayersAndAttributes,
                    _ => throw new ArgumentException("INVALID_REQUEST: Unknown PDF layersAndAttributes value")
                }
            },
            _ => throw new ArgumentException("INVALID_REQUEST: Export format must be png, pdf, svg, jpeg or tiff")
        };
        output.OutputFileName = path;
        output.Resolution = dpi;
        if (action == "export_map") {
            var width = I(r, "width", 1920); var height = I(r, "height", 1080);
            Range(width, 100, 10000, "width"); Range(height, 100, 10000, "height");
            var scale = preview ? Math.Min(1, 1200d / Math.Max(width, height)) : 1;
            output.Width = (int)Math.Round(width * scale);
            output.Height = (int)Math.Round(height * scale);
            View().Export(output);
        } else {
            var item = Project.Current.GetItems<LayoutProjectItem>().SingleOrDefault(i => i.Path == S(r, "layoutUri")) ?? throw new ArgumentException("Layout URI not found");
            item.GetLayout().Export(output);
        }
        var file = new FileInfo(path);
        if (!file.Exists || file.Length == 0) throw new InvalidOperationException("Export did not create a usable output file");
        return new { outputPath = path, format, dpi, bytes = file.Length, preview };
    }
}

import * as z from 'zod/v4';

const name = z.string().trim().min(1).max(256);
const id = z.string().regex(/^[A-Za-z][A-Za-z0-9_.-]{0,63}$/);
const file = z.string().min(1).max(4096);
const positive = z.number().positive();
const integer = z.number().int().positive();
export const cartographyTemplates = ['geological_atlas', 'thematic_statistical_atlas'];
export const pageUnits = ['millimeters', 'centimeters', 'inches', 'points'];
export const hexColor = z.string().regex(/^#[a-f0-9]{6}$/i);
export const pageBox = z.strictObject({ x: z.number(), y: z.number(), width: positive, height: positive });
export const essentialElements = Object.freeze({
  geological_atlas: ['map_frame', 'title', 'legend', 'scale_bar', 'crs_statement'],
  thematic_statistical_atlas: ['map_frame', 'title', 'legend', 'scale_bar', 'crs_statement'],
});

export const scalePolicySchema = z.discriminatedUnion('mode', [
  z.strictObject({ mode: z.literal('publication_fixed'), denominator: integer,
    standardDenominators: z.array(integer).min(1).max(50).optional() }),
  z.strictObject({ mode: z.literal('fit_to_extent'), denominator: positive.optional() }),
]);
export function isPublicationScale({ denominator, standardDenominators }) {
  if (standardDenominators) return standardDenominators.includes(denominator);
  if (!Number.isSafeInteger(denominator) || denominator < 1) return false;
  return [1, 2, 2.5, 5].includes(denominator / 10 ** Math.floor(Math.log10(denominator)));
}

const style = z.strictObject({ asset: id, item: name });
const swatch = { label: name, color: hexColor, style: style.optional(), pattern: name.optional() };
const renderer = z.discriminatedUnion('type', [
  z.strictObject({ type: z.literal('unique_value'), field: name,
    classes: z.array(z.strictObject({ value: z.union([name, z.number()]), ...swatch })).min(1).max(256) }),
  z.strictObject({ type: z.literal('graduated'), field: name, minimum: z.number(),
    breaks: z.array(z.strictObject({ upperBound: z.number(), ...swatch })).min(2).max(50) }),
  z.strictObject({ type: z.literal('proportional'), field: name, color: hexColor,
    minSizePt: positive, maxSizePt: positive, style: style.optional() }),
]);
const maplex = z.strictObject({
  className: name.default('Default'), expression: z.string().min(1).max(4096), fontSizePt: positive.optional(),
  linePlacement: z.enum(['CenteredCurvedOnLine', 'CenteredStraightOnLine', 'CenteredPerpendicularOnLine']).optional(),
  lineFeature: z.enum(['General', 'River', 'Street', 'Contour']).optional(),
  allowStacking: z.boolean().optional(),
});
const layer = z.strictObject({
  id, name, uri: name.optional(), templateAsset: id.optional(), source: file.optional(),
  role: z.enum(['attitudes', 'faults', 'lithology', 'section', 'thematic', 'reference', 'basemap']),
  renderer: renderer.optional(), maplex: maplex.optional(),
  rotationField: name.optional(), rotationType: z.enum(['geographic', 'arithmetic']).default('geographic'),
  legend: z.boolean().default(true),
});
const dynamicPart = z.union([
  z.string().max(4096),
  z.strictObject({ tag: z.enum(['project_name', 'page_name', 'page_number', 'scale']), mapFrame: id.optional() }),
]);
const element = { id, name, bbox: pageBox, useTemplateElement: z.boolean().default(false) };
const text = { ...element, text: z.string().min(1).max(4096), fontSizePt: positive.max(500).optional() };
const surround = { ...element, mapFrame: id, style: style.optional() };
const elements = z.discriminatedUnion('type', [
  z.strictObject({ type: z.literal('map_frame'), ...element }),
  z.strictObject({ type: z.literal('inset_map'), ...element, mapUri: name }),
  ...['title', 'text', 'crs_statement'].map(type => z.strictObject({ type: z.literal(type), ...text })),
  z.strictObject({ type: z.literal('dynamic_text'), ...element,
    parts: z.array(dynamicPart).min(1).max(40), fontSizePt: positive.max(500).optional() }),
  z.strictObject({ type: z.literal('legend'), ...surround, layers: z.array(id).min(1).max(100).optional() }),
  z.strictObject({ type: z.literal('north_arrow'), ...surround }),
  z.strictObject({ type: z.literal('scale_bar'), ...surround }),
  z.strictObject({ type: z.literal('neatline'), ...element, style: style.optional() }),
  z.strictObject({ type: z.literal('chart_frame'), ...surround, layer: id, chart: z.strictObject({
    name, type: z.enum(['bar', 'line', 'scatter', 'histogram']), title: name.optional(),
    xField: name, yField: name.optional(), aggregation: z.enum(['COUNT', 'SUM', 'MEAN', 'MEDIAN', 'MIN', 'MAX']).optional(),
  }), dynamic: z.boolean().default(false) }),
]);
const nativeAssets = z.strictObject({ id, path: file.regex(/\.(lyrx|stylx|pagx)$/i) });
const series = z.discriminatedUnion('kind', [
  z.strictObject({ kind: z.literal('spatial'), mapFrame: id, indexLayer: id, nameField: name, sortField: name.optional() }),
  z.strictObject({ kind: z.literal('bookmark'), mapFrame: id, bookmarks: z.array(name).min(1).max(256).optional() }),
]);
const commonExport = { path: file, dpi: integer.min(36).max(2400).default(300), scope: z.enum(['layout', 'series']).default('layout') };
const exportsSchema = z.discriminatedUnion('format', [
  z.strictObject({ format: z.literal('pdf'), ...commonExport,
    embedFonts: z.boolean().default(true), compressVectorGraphics: z.boolean().default(true),
    geoReference: z.boolean().default(true), outputAsImage: z.boolean().default(false), embedColorProfile: z.boolean().default(true) }),
  z.strictObject({ format: z.literal('svg'), ...commonExport, embedFonts: z.boolean().default(true),
    compress: z.boolean().default(false) }),
  z.strictObject({ format: z.literal('png'), ...commonExport, transparent: z.boolean().default(false) }),
  z.strictObject({ format: z.literal('aix'), ...commonExport, embedFonts: z.boolean().default(true),
    compressVectorGraphics: z.boolean().default(true), embedColorProfile: z.boolean().default(true) }),
  z.strictObject({ format: z.literal('geotiff'), ...commonExport, mapFrame: id,
    compression: z.enum(['LZW', 'DEFLATE', 'NONE']).default('LZW') }),
]);

export const cartographySpecSchema = z.strictObject({
  template: z.enum(cartographyTemplates),
  page: z.strictObject({ width: positive, height: positive, units: z.enum(pageUnits).default('millimeters') }),
  layout: z.strictObject({ name, uri: name.optional(), templateAsset: id.optional(), colorModel: z.enum(['RGB', 'CMYK']).default('RGB') }),
  map: z.strictObject({ uri: name, crs: name }),
  assets: z.array(nativeAssets).max(100).default([]),
  layers: z.array(layer).min(1).max(100),
  elements: z.array(elements).min(1).max(256),
  scale: scalePolicySchema,
  grids: z.array(z.strictObject({ name, mapFrame: id, kind: z.enum(['measured', 'graticule', 'reference']), style })).max(24).default([]),
  font: z.strictObject({ family: name, style: name.default('Regular'),
    scripts: z.array(z.enum(['Latin', 'CJK'])).min(1).default(['Latin', 'CJK']),
    embedding: z.enum(['required', 'preferred']).default('required') }).default({
    family: 'Noto Sans CJK SC', style: 'Regular', scripts: ['Latin', 'CJK'], embedding: 'required',
  }),
  mapSeries: series.optional(),
  exports: z.array(exportsSchema).min(1).max(24),
});

const escapeXml = value => value.replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[ch]);
const set = (path, value) => ({ op: 'add', path, value });
const index = (values, key, label) => {
  const out = new Map(values.map(value => [value[key], value]));
  if (out.size !== values.length) throw Error('Duplicate ' + label);
  return out;
};

function compileExport(request, frameName, font, hasSeries) {
  const { format, path, dpi, scope, embedFonts } = request;
  const suffix = format === 'geotiff' ? /\.tiff?$/i : format === 'svg' && request.compress ? /\.svgz$/i : new RegExp('\\.' + format + '$', 'i');
  if (!suffix.test(path)) throw Error('Export file extension must match ' + format);
  if (scope === 'series' && (!hasSeries || ['svg', 'aix'].includes(format))) {
    throw Error('Series export requires a map series and PDF, PNG, or TIFF; export SVG and AIX per layout page');
  }
  if (embedFonts === false && font.embedding === 'required') throw Error('Export must request font embedding');
  if (request.outputAsImage && (embedFonts || request.geoReference)) {
    throw Error('Rasterized PDF cannot embed text fonts or georeference vector content');
  }
  const result = { format, path, scope };
  let properties = { resolution: dpi };
  if (format === 'pdf') {
    const { compressVectorGraphics, geoReference, embedColorProfile, outputAsImage } = request;
    result.proSdk = { class: 'PDFFormat', properties: {
      OutputFileName: path, Resolution: dpi, DoEmbedFonts: embedFonts, DoCompressVectorGraphics: compressVectorGraphics,
      HasGeoRefInfo: geoReference, DoFullRasterization: outputAsImage, HasColorProfile: embedColorProfile,
    } };
    properties = { ...properties, embedFonts, compressVectorGraphics, georefInfo: geoReference, embedColorProfile, outputAsImage };
    result.arcPyLegacy = { method: 'exportToPDF', arguments: { out_pdf: path, resolution: dpi,
      embed_fonts: embedFonts, compress_vector_graphics: compressVectorGraphics, georef_info: geoReference,
      output_as_image: outputAsImage, ...(scope === 'layout' && { embed_color_profile: embedColorProfile }),
    } };
  } else if (format === 'svg') {
    Object.assign(properties, { embedFonts, compressToSVGZ: request.compress });
  } else if (format === 'png') {
    Object.assign(properties, { transparentBackground: request.transparent,
      colorMode: request.transparent ? '32-BIT_WITH_ALPHA' : '24-BIT_TRUE_COLOR' });
  } else if (format === 'aix') {
    Object.assign(properties, { embedFonts, compressVectorGraphics: request.compressVectorGraphics,
      embedColorProfile: request.embedColorProfile });
  } else {
    Object.assign(properties, { geoTIFFTags: true, geoReferenceMapFrame: { resolveMapFrame: frameName(request.mapFrame) },
      tiffCompression: request.compression });
  }
  result.arcPy = { factory: 'CreateExportFormat', format: format === 'geotiff' ? 'TIFF' : format.toUpperCase(),
    path, method: 'export', properties };
  return result;
}

export function compileCartographyPlan(request) {
  const spec = cartographySpecSchema.parse(request);
  const { template, page, layout, map, scale, font, mapSeries, grids } = spec;
  const assetList = spec.assets.map(asset => ({ ...asset, type: asset.path.split('.').at(-1).toLowerCase() }));
  const assets = index(assetList, 'id', 'asset ID');
  const layers = index(spec.layers, 'id', 'layer ID');
  const byElement = index(spec.elements, 'id', 'element ID');
  index(spec.elements, 'name', 'element name');
  index(spec.exports.map(item => ({ path: item.path.replaceAll('\\', '/').toLowerCase() })), 'path', 'export path');
  const asset = (ref, type) => {
    const entry = assets.get(ref);
    if (entry?.type !== type) throw Error('Expected a declared .' + type + ' asset for ' + ref);
    return entry;
  };
  const verifyStyle = ref => { if (ref) asset(ref.asset, 'stylx'); };
  const frameName = ref => {
    const item = byElement.get(ref);
    if (!item || !['map_frame', 'inset_map'].includes(item.type)) throw Error('Unknown map-frame ID ' + ref);
    return item.name;
  };
  const missing = essentialElements[template].filter(type => !spec.elements.some(item => item.type === type));
  if (missing.length) throw Error('Missing required atlas elements ' + missing.join(', '));
  if (spec.elements.filter(item => item.type === 'map_frame').length !== 1) throw Error('Declare exactly one primary map frame');
  if (scale.mode === 'publication_fixed' && !isPublicationScale(scale)) throw Error('Nonstandard fixed publication scale');
  const pagx = layout.templateAsset && asset(layout.templateAsset, 'pagx');
  const nativeSteps = [{ operation: pagx ? 'import_layout_template' : 'create_layout', layout, page,
    ...(pagx && { asset: pagx.id }) }];
  const cimPatches = [];
  if (spec.layers.some(item => item.maplex)) {
    // A native executor only installs a new engine if the map is still using the Standard engine.
    nativeSteps.push({ operation: 'ensure_maplex', mapUri: map.uri });
  }
  for (const item of spec.layers) {
    if (item.templateAsset) asset(item.templateAsset, 'lyrx');
    if (!item.uri && !item.templateAsset && !item.source) throw Error('Bind layer ' + item.id + ' to a URI, template or data source');
    if (item.rotationField && item.role !== 'attitudes') throw Error('A geological orientation field belongs to the attitudes layer');
    const render = item.renderer;
    if (render?.type === 'unique_value') index(render.classes, 'value', 'class value in ' + item.id);
    if (render?.type === 'graduated') {
      let lower = render.minimum;
      for (const entry of render.breaks) {
        if (entry.upperBound <= lower) throw Error('Graduated breaks must increase in ' + item.id);
        lower = entry.upperBound;
      }
    }
    if (render?.type === 'proportional' && render.maxSizePt < render.minSizePt) throw Error('Invalid proportional size range');
    verifyStyle(render?.style);
    for (const entry of render?.classes ?? render?.breaks ?? []) verifyStyle(entry.style);
    nativeSteps.push({ operation: 'bind_layer', mapUri: map.uri, layer: item });
    if (item.maplex) {
      const { className, expression, fontSizePt, linePlacement, lineFeature, allowStacking } = item.maplex;
      nativeSteps.push({ operation: 'ensure_label_class', layer: item.id, className, font, fontSizePt });
      cimPatches.push({ target: { kind: 'CIMLabelClass', layer: item.id, name: className }, patch: [
        set('/expressionEngine', 'Arcade'), set('/expression', expression), set('/visibility', true),
        ...(linePlacement ? [set('/maplexLabelPlacementProperties/linePlacementMethod', linePlacement)] : []),
        ...(lineFeature ? [set('/maplexLabelPlacementProperties/lineFeatureType', lineFeature)] : []),
        ...(allowStacking === undefined ? [] : [set('/maplexLabelPlacementProperties/canStackLabel', allowStacking)]),
      ] });
    }
  }
  if (mapSeries) {
    frameName(mapSeries.mapFrame);
    if (mapSeries.kind === 'spatial' && !layers.has(mapSeries.indexLayer)) throw Error('Unknown spatial series index layer');
  }
  const legendLayers = spec.layers.filter(item => item.legend && item.role !== 'basemap').map(item => item.id);
  const elementManifest = spec.elements.map(item => {
    const { bbox, type } = item;
    if (bbox.x < 0 || bbox.y < 0 || bbox.x + bbox.width > page.width || bbox.y + bbox.height > page.height) {
      throw Error('Cartography element exceeds page bounds: ' + item.id);
    }
    if (item.useTemplateElement && !pagx && !layout.uri) throw Error('Bind a native layout for existing template elements');
    verifyStyle(item.style);
    const manifest = { ...item };
    if (item.mapFrame) manifest.mapFrameName = frameName(item.mapFrame);
    if (type === 'map_frame') Object.assign(manifest, { mapUri: map.uri, scale });
    if (type === 'legend') {
      manifest.layers = item.layers ?? legendLayers;
      if (!manifest.layers.length || manifest.layers.some(ref => !layers.has(ref)) || new Set(manifest.layers).size !== manifest.layers.length) {
        throw Error('Legend must refer to distinct declared layers');
      }
    }
    if (type === 'dynamic_text') manifest.text = item.parts.map(part => {
      if (typeof part === 'string') return escapeXml(part);
      if (part.tag === 'scale') return '<dyn type="mapFrame" name="' + escapeXml(frameName(part.mapFrame ?? spec.elements.find(e => e.type === 'map_frame').id)) + '" property="scale"/>';
      if (part.tag === 'project_name') return '<dyn type="project" property="name"/>';
      if (!mapSeries) throw Error('Page dynamic text requires a map series');
      return '<dyn type="page" property="' + (part.tag === 'page_name' ? 'name' : 'number') + '"/>';
    }).join('');
    if (type === 'chart_frame') {
      if (!layers.has(item.layer)) throw Error('Unknown chart layer ' + item.layer);
      if (['scatter', 'line'].includes(item.chart.type) && !item.chart.yField) throw Error('Chart requires a y field');
      manifest.chartType = 'CIMChart';
      manifest.cimType = 'CIMChartFrame';
      nativeSteps.push({ operation: 'ensure_chart', type: 'CIMChart', layer: item.layer, chart: item.chart });
      const uri = layers.get(item.layer).uri;
      cimPatches.push({ target: { kind: 'CIMChartFrame', layout: layout.name, name: item.name }, patch: [
        set('/chartName', item.chart.name), set('/isDynamic', item.dynamic),
        ...(uri ? [set('/mapMemberURI', uri)] : []),
      ] });
    }
    if (manifest.text !== undefined) Object.assign(manifest, { font, fontSizePt: item.fontSizePt ?? (type === 'title' ? 18 : 10) });
    nativeSteps.push({ operation: item.useTemplateElement ? 'update_layout_element' : 'create_layout_element', element: item.id });
    return manifest;
  });
  for (const grid of grids) {
    verifyStyle(grid.style);
    nativeSteps.push({ operation: 'apply_grid_style', ...grid, mapFrameName: frameName(grid.mapFrame) });
  }
  if (mapSeries) nativeSteps.push({ operation: 'create_map_series', ...mapSeries, mapFrameName: frameName(mapSeries.mapFrame) });
  return { type: 'CartographyPlan', version: 1, template, page, layout, map, font, scale, assets: assetList,
    layers: spec.layers, elementManifest, cimPatches, nativeSteps, ...(mapSeries && { mapSeries }),
    exports: spec.exports.map(item => compileExport(item, frameName, font, Boolean(mapSeries))) };
}

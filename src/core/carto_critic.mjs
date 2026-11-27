import * as z from 'zod/v4';
import { cartographyTemplates, essentialElements, hexColor, isPublicationScale, pageBox, pageUnits, scalePolicySchema } from './cartography_dsl.mjs';

const identity = z.string().min(1).max(256);
const positive = z.number().positive();
const integer = z.number().int().nonnegative();
const textTypes = new Set(['title', 'text', 'dynamic_text', 'crs_statement', 'annotation']);
const overlayTypes = new Set(['map_frame', 'basemap', 'neatline', 'backdrop', 'inset_map']);
const elementTypes = [...textTypes, ...overlayTypes, 'legend', 'north_arrow', 'scale_bar', 'chart_frame', 'picture', 'table'];
const purposeRequirements = {
  publication_atlas: null,
  map_insert: ['map_frame'],
  reference_map: ['map_frame', 'crs_statement'],
};

const observedElement = z.strictObject({
  id: identity, type: z.enum(elementTypes), bbox: pageBox,
  inkBox: pageBox.optional(), text: z.string().max(8192).optional(), visible: z.boolean().default(true),
  mapFrame: identity.optional(), allowOverlapWith: z.array(identity).max(40).default([]),
  borderWidth: z.number().nonnegative().optional(), zIndex: z.number().int().optional(),
  foreground: hexColor.optional(), background: hexColor.optional(), halo: hexColor.optional(),
  fontSizePt: positive.optional(), bold: z.boolean().default(false), decorative: z.boolean().default(false),
  entries: z.array(z.strictObject({ layer: identity, classes: z.array(identity).max(256).optional() })).max(100).optional(),
});
const observedLayer = z.strictObject({
  id: identity, visible: z.boolean().default(true), legendRequired: z.boolean().default(true),
  role: z.enum(['data', 'reference', 'basemap']).default('data'), mapFrame: identity.optional(),
  kind: z.enum(['vector', 'raster']).default('vector'), hasNoData: z.boolean().optional(),
  noData: z.strictObject({ declared: z.boolean(), rendering: z.enum(['mask', 'transparent', 'labeled']) }).optional(),
  classes: z.array(z.strictObject({ id: identity, color: hexColor.optional(),
    pattern: identity.optional(), shape: identity.optional() })).max(256).default([]),
});
const evidence = z.strictObject({
  fonts: z.array(z.strictObject({ page: integer.optional(), name: identity, embedded: z.boolean() })).max(20000).optional(),
  rasters: z.array(z.strictObject({ page: integer.optional(), id: identity, dpiX: positive, dpiY: positive })).max(20000).optional(),
  vectorMarks: integer.optional(), textRuns: integer.optional(), pageCount: integer.optional(),
});
export const cartoLayoutSchema = z.strictObject({
  template: z.enum(cartographyTemplates), purpose: z.enum(Object.keys(purposeRequirements)).default('publication_atlas'),
  page: z.strictObject({ width: positive, height: positive, units: z.enum(pageUnits).default('millimeters') }),
  elements: z.array(observedElement).max(256), layers: z.array(observedLayer).max(100).default([]),
  scale: scalePolicySchema.optional(), crs: identity.optional(),
  export: z.strictObject({ requireEmbeddedFonts: z.boolean().default(true), requiresVector: z.boolean().default(false),
    minimumRasterDpi: positive.optional() }).optional(),
  evidence: evidence.optional(),
});

const actionTarget = { issueId: identity, target: identity };
const patchAction = z.discriminatedUnion('op', [
  z.strictObject({ ...actionTarget, op: z.literal('translate'), dx: z.number(), dy: z.number() }),
  z.strictObject({ ...actionTarget, op: z.literal('scale'), factor: z.number().min(0.5).max(1.5) }),
  z.strictObject({ ...actionTarget, op: z.literal('font_size'), sizePt: z.number().min(6).max(72) }),
  z.strictObject({ ...actionTarget, op: z.literal('margin'), edge: z.enum(['left', 'right', 'top', 'bottom']), value: z.number().nonnegative() }),
  z.strictObject({ ...actionTarget, op: z.literal('palette'), palette: z.enum(['okabe_ito', 'cividis']) }),
]);
const image = z.strictObject({ artifactId: identity, mimeType: z.enum(['image/png', 'image/jpeg']) });
export const cartoVisualInputSchema = z.strictObject({
  pageImage: image,
  crops: z.array(z.strictObject({ issueId: identity, bounds: pageBox, image })).max(128).default([]),
});
export const cartoVisualResponseSchema = z.strictObject({
  version: z.literal(1), observations: z.array(z.string().max(1024)).max(50).default([]),
  candidatePatches: z.array(patchAction).max(50).default([]),
});
export const cartoCriticSchema = z.strictObject({
  layout: cartoLayoutSchema,
  pdfPath: z.string().min(1).max(4096).regex(/\.pdf$/i).optional(),
  visualInput: cartoVisualInputSchema.optional(),
  visualResponse: cartoVisualResponseSchema.optional(),
});

const patchOps = {
  PAGE_OVERFLOW: ['translate', 'scale', 'margin'],
  ELEMENT_OVERLAP: ['translate', 'scale', 'font_size', 'margin'],
  BORDER_OCCLUSION: ['translate', 'font_size', 'margin'],
  TEXT_CONTRAST: ['font_size'],
  CVD_CLASS_COLLISION: ['palette'],
};
const inchesPerUnit = { millimeters: 1 / 25.4, centimeters: 1 / 2.54, inches: 1, points: 1 / 72 };
const maximumX = box => box.x + box.width;
const maximumY = box => box.y + box.height;
const inside = (box, outer, tolerance = 0) => box.x >= outer.x - tolerance && box.y >= outer.y - tolerance &&
  maximumX(box) <= maximumX(outer) + tolerance && maximumY(box) <= maximumY(outer) + tolerance;
function intersection(a, b) {
  return [Math.min(maximumX(a), maximumX(b)) - Math.max(a.x, b.x),
    Math.min(maximumY(a), maximumY(b)) - Math.max(a.y, b.y)];
}
const footprint = item => item.inkBox ?? item.bbox;
const linearRgb = hex => hex.slice(1).match(/../g).map(part => {
  const channel = parseInt(part, 16) / 255;
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
});
const dot = (row, values) => row.reduce((sum, a, i) => sum + a * values[i], 0);
const luminance = color => dot([0.2126, 0.7152, 0.0722], linearRgb(color));
function contrast(a, b) {
  const sides = [luminance(a) + 0.05, luminance(b) + 0.05];
  return Math.max(...sides) / Math.min(...sides);
}

// Machado et al. (2009), severity 1, applied to linear RGB. Perceptual
// distances use OKLab after clipping to the display gamut.
const cvdMatrices = {
  protanopia: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  deuteranopia: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
  tritanopia: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
};
const toLms = [[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
  [0.0883024619, 0.2817188376, 0.6299787005]];
const toLab = [[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
  [0.0259040371, 0.7827717662, -0.8086757660]];
function simulatedSwatch(hex) {
  const rgb = linearRgb(hex);
  return Object.fromEntries(Object.entries(cvdMatrices).map(([deficiency, matrix]) => {
    const simulated = matrix.map(row => Math.max(0, Math.min(1, dot(row, rgb))));
    const lms = toLms.map(row => Math.cbrt(dot(row, simulated)));
    return [deficiency, toLab.map(row => dot(row, lms))];
  }));
}

function auditLegend(elements, layers, add) {
  const legends = elements.filter(e => e.type === 'legend' && e.entries !== undefined);
  if (!legends.length) return;
  const entries = new Map();
  for (const legend of legends) {
    for (const entry of legend.entries) {
      const layer = layers.get(entry.layer);
      if (!layer?.visible || (legend.mapFrame && layer.mapFrame && legend.mapFrame !== layer.mapFrame)) {
        add('LEGEND_UNKNOWN_LAYER', legend.id, 'Legend entry does not match a visible layer on this map frame', { layer: entry.layer });
        continue;
      }
      if (!entries.has(entry.layer)) entries.set(entry.layer, new Set());
      for (const label of entry.classes ?? []) entries.get(entry.layer).add(label);
    }
  }
  for (const layer of layers.values()) {
    if (!layer.visible || !layer.legendRequired || layer.role === 'basemap') continue;
    if (!entries.has(layer.id)) add('LEGEND_MISSING_LAYER', layer.id, 'Visible legend-required layer has no entry');
    else if (layer.classes.length) {
      const actual = entries.get(layer.id);
      const expected = new Set(layer.classes.map(item => item.id));
      const missing = [...expected].filter(id => !actual.has(id));
      const extra = [...actual].filter(id => !expected.has(id));
      if (missing.length || extra.length) add('LEGEND_CLASS_MISMATCH', layer.id, 'Legend classes differ from the visible renderer', { missing, extra });
    }
  }
}

function overlaps(a, b, tolerance) {
  const [width, height] = intersection(a, b);
  return width > tolerance && height > tolerance && width * height >= 0.15 * Math.min(a.width * a.height, b.width * b.height);
}

function auditGeometry(elements, page, tolerance, add) {
  for (const element of elements) {
    if (!inside(element.bbox, page, tolerance)) add('PAGE_OVERFLOW', element.id, 'Element exceeds the page bounds', { bounds: element.bbox });
  }
  for (let i = 0; i < elements.length; i++) {
    for (const b of elements.slice(i + 1)) {
      const a = elements[i];
      if (a.allowOverlapWith.includes(b.id) || b.allowOverlapWith.includes(a.id)) continue;
      const aBox = footprint(a), bBox = footprint(b);
      if (!overlaps(aBox, bBox, tolerance)) continue;
      if (overlayTypes.has(a.type) || overlayTypes.has(b.type)) {
        const [frame, other] = overlayTypes.has(a.type) ? [a, b] : [b, a];
        if (frame.borderWidth && ['map_frame', 'inset_map', 'neatline'].includes(frame.type) &&
            textTypes.has(other.type) && !inside(footprint(other), frame.bbox, tolerance) &&
            (frame.zIndex === undefined || other.zIndex === undefined || frame.zIndex >= other.zIndex)) {
          add('BORDER_OCCLUSION', other.id, 'Text straddles a drawn frame border', { other: frame.id, bounds: footprint(other) });
        }
      } else if ((textTypes.has(a.type) && textTypes.has(b.type)) ||
          (a.type === 'legend' && b.type === 'title') || (b.type === 'legend' && a.type === 'title')) {
        const [move, fixed] = a.type === 'title' ? [b, a] : [a, b];
        add('ELEMENT_OVERLAP', move.id, 'Layout content substantially overlaps other content', { other: fixed.id, bounds: footprint(move) });
      }
    }
  }
}

function moveCandidates(issue, element, elements, page, tolerance) {
  if (!element) return [];
  const b = element.bbox, { target, id: issueId } = issue;
  const move = (dx, dy) => ({ op: 'translate', issueId, target, dx, dy });
  if (issue.code === 'PAGE_OVERFLOW') {
    const factor = Math.min(page.width / b.width, page.height / b.height);
    if (factor < 1) return factor >= 0.5 ? [{ op: 'scale', issueId, target, factor }] : [];
    return [move(Math.max(0, Math.min(b.x, page.width - b.width)) - b.x,
                 Math.max(0, Math.min(b.y, page.height - b.height)) - b.y)];
  }
  if (!['ELEMENT_OVERLAP', 'BORDER_OCCLUSION'].includes(issue.code)) return [];
  const other = elements.find(item => item.id === issue.other);
  const c = footprint(other);
  const candidates = [
    move(c.x - maximumX(b) - tolerance, 0), move(maximumX(c) - b.x + tolerance, 0),
    move(0, c.y - maximumY(b) - tolerance), move(0, maximumY(c) - b.y + tolerance),
  ];
  return candidates.filter(({ dx, dy }) => {
    const moved = { ...b, x: b.x + dx, y: b.y + dy };
    return inside(moved, page) && elements.every(item => item.id === target ||
      element.allowOverlapWith.includes(item.id) || item.allowOverlapWith.includes(target) ||
      (overlayTypes.has(item.type) && item !== other) || !overlaps(moved, footprint(item), tolerance));
  }).sort((a, b) => Math.hypot(a.dx, a.dy) - Math.hypot(b.dx, b.dy)).slice(0, 1);
}

function auditRender(layout, renderEvidence, add) {
  const policy = layout.export;
  if (policy?.requireEmbeddedFonts ?? layout.purpose === 'publication_atlas') {
    for (const font of renderEvidence?.fonts ?? []) {
      if (!font.embedded) add('FONT_NOT_EMBEDDED', font.name, 'A font used in the output is not embedded', { page: font.page });
    }
  }
  for (const raster of renderEvidence?.rasters ?? []) {
    if (policy?.minimumRasterDpi && Math.min(raster.dpiX, raster.dpiY) < policy.minimumRasterDpi) {
      add('RASTER_RESOLUTION', raster.id, 'Placed raster is below the requested effective DPI',
        { page: raster.page, dpiX: raster.dpiX, dpiY: raster.dpiY, minimum: policy.minimumRasterDpi });
    }
  }
  if (policy?.requiresVector && renderEvidence?.vectorMarks === 0 && renderEvidence?.textRuns === 0) {
    add('VECTOR_CONTENT_REQUIRED', 'export', 'The output has no vector marks or selectable text');
  }
}

function validateVisual(layout, findings, allowedPatchOps, input, response, byId) {
  const page = { x: 0, y: 0, ...layout.page };
  if (response && !input) throw Error('VLM response requires the page and crop input contract');
  if (!input) return undefined;
  const visualInput = cartoVisualInputSchema.parse(input);
  const issues = new Set(findings.map(issue => issue.id));
  for (const crop of visualInput.crops) {
    if (!issues.has(crop.issueId) || !inside(crop.bounds, page)) throw Error('VLM crop must be on the page and refer to an existing finding');
  }
  const visual = { version: 1, ...visualInput, findings, allowedPatchOps };
  if (response) {
    const parsed = cartoVisualResponseSchema.parse(response);
    for (const patch of parsed.candidatePatches) {
      if (!allowedPatchOps.some(allowed => allowed.issueId === patch.issueId && allowed.target === patch.target &&
          allowed.ops.includes(patch.op))) throw Error('VLM patch is outside the allowed finding, target and operation');
      const element = byId.get(patch.target);
      if (patch.op === 'translate' && !inside({ ...element.bbox, x: element.bbox.x + patch.dx, y: element.bbox.y + patch.dy }, page)) {
        throw Error('VLM translation moves the element outside the page');
      }
      if (patch.op === 'scale' && (element.bbox.width * patch.factor > page.width || element.bbox.height * patch.factor > page.height)) {
        throw Error('VLM scale exceeds the page');
      }
      if (patch.op === 'margin' && patch.value > Math.min(page.width, page.height) / 10) throw Error('VLM margin exceeds the layout limit');
      if (patch.op === 'font_size' && !textTypes.has(element.type) && element.type !== 'legend') throw Error('VLM font target must contain text');
    }
    visual.response = parsed;
  }
  return visual;
}

export function reviewCartography(rawLayout, { pdfEvidence, visualInput, visualResponse } = {}) {
  const layout = cartoLayoutSchema.parse(rawLayout);
  const elements = layout.elements.filter(item => item.visible);
  const byId = new Map(elements.map(item => [item.id, item]));
  const layers = new Map(layout.layers.map(item => [item.id, item]));
  if (new Set(layout.elements.map(item => item.id)).size !== layout.elements.length || layers.size !== layout.layers.length) {
    throw Error('Duplicate layout element or layer ID');
  }
  const page = { x: 0, y: 0, ...layout.page };
  const tolerance = (0.2 / 25.4) / inchesPerUnit[page.units];
  const findings = [];
  const add = (code, target, message, details = {}) => {
    findings.push({ id: 'issue-' + (findings.length + 1), code, target, message, ...details });
  };
  for (const type of purposeRequirements[layout.purpose] ?? essentialElements[layout.template]) {
    if (type === 'crs_statement') {
      if (!elements.some(item => item.type === type && item.text?.trim()) ||
          /^(unknown|undefined|none|unspecified)$/i.test(layout.crs ?? '')) add('MISSING_CRS', type, 'Page is missing a usable coordinate reference declaration');
    } else if (!elements.some(item => item.type === type)) add('MISSING_MAP_ELEMENT', type, 'Required element for this map purpose is missing');
  }
  if (layout.scale?.mode === 'publication_fixed' && !isPublicationScale(layout.scale)) {
    add('NONSTANDARD_FIXED_SCALE', 'scale', 'Fixed publication scale is outside the stated scale series', { denominator: layout.scale.denominator });
  }
  auditGeometry(elements.filter(item => !item.decorative || overlayTypes.has(item.type)), page, tolerance, add);
  auditLegend(elements, layers, add);
  for (const element of elements) {
    if (!textTypes.has(element.type) || !element.foreground || !(element.halo ?? element.background) || element.decorative) continue;
    const ratio = contrast(element.foreground, element.halo ?? element.background);
    const minimum = element.fontSizePt >= (element.bold ? 14 : 18) ? 3 : 4.5;
    if (ratio < minimum) add('TEXT_CONTRAST', element.id, 'Text contrast is below WCAG AA', { ratio, minimum, bounds: footprint(element) });
  }
  for (const layer of layers.values()) {
    if (!layer.visible) continue;
    if (layer.kind === 'raster' && layer.hasNoData && !layer.noData?.declared) {
      add('NODATA_UNDECLARED', layer.id, 'Raster contains NoData with no declared treatment');
    }
    const swatches = layer.classes.filter(item => item.color).map(item => ({ ...item, lab: simulatedSwatch(item.color) }));
    for (let i = 0; i < swatches.length; i++) {
      const a = swatches[i];
      for (const b of swatches.slice(i + 1)) {
        if (a.pattern !== b.pattern || a.shape !== b.shape) continue;
        const deficiency = Object.keys(cvdMatrices).find(type =>
          Math.hypot(...a.lab[type].map((value, j) => value - b.lab[type][j])) < 0.045);
        if (deficiency) add('CVD_CLASS_COLLISION', layer.id, 'Color-only classes converge in a CVD simulation',
          { classes: [a.id, b.id], deficiency });
      }
    }
  }
  const renderEvidence = pdfEvidence === undefined ? layout.evidence : evidence.parse(pdfEvidence);
  auditRender(layout, renderEvidence, add);
  const allowedPatchOps = findings.flatMap(({ id, code, target }) => patchOps[code]
    ? [{ issueId: id, target, ops: patchOps[code] }] : []);
  const candidatePatches = findings.flatMap(issue => {
    if (issue.code === 'CVD_CLASS_COLLISION') {
      const layer = layers.get(issue.target);
      if (layer.classes.length <= 8) return [{ op: 'palette', issueId: issue.id, target: issue.target, palette: 'okabe_ito' }];
    }
    if (issue.code === 'TEXT_CONTRAST' && issue.minimum === 4.5 && issue.ratio >= 3) {
      return [{ op: 'font_size', issueId: issue.id, target: issue.target, sizePt: byId.get(issue.target).bold ? 14 : 18 }];
    }
    return moveCandidates(issue, byId.get(issue.target), elements, page, tolerance);
  });
  const visual = validateVisual(layout, findings, allowedPatchOps, visualInput, visualResponse, byId);
  return { passed: findings.length === 0, findings, allowedPatchOps, candidatePatches,
    ...(renderEvidence && { renderEvidence }), ...(visual && { visual }) };
}

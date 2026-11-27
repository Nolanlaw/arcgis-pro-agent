import * as z from 'zod/v4';
import { diagnoseMapDrawing, drawingLayersSchema } from './project_diff.mjs';

const name = z.string().trim().min(1).max(256);
const count = z.number().int().nonnegative();
const dimension = count.positive();
const cellSize = z.union([z.number().positive(), z.tuple([z.number().positive(), z.number().positive()])]);
const extent = z.tuple([z.number(), z.number(), z.number(), z.number()])
  .refine(([xmin, ymin, xmax, ymax]) => xmax > xmin && ymax > ymin, 'Extent must have positive width and height');
const crs = z.union([dimension, name, z.strictObject({
  wkid: count.optional(), type: z.enum(['geographic', 'projected', 'unknown']),
  datum: name.optional(), verticalDatum: name.optional(), wkt: z.string().min(1).max(16384).optional(),
})]);

export const spatialEnvelopeSchema = z.strictObject({
  operator: name, crs, linearUnit: name.optional(), measurementMethod: name.optional(), targetCrs: crs.optional(),
  datumTransformation: name.optional(), requiresDatumTransformation: z.boolean().optional(),
  requiresVerticalDatum: z.boolean().optional(), verticalDatum: name.optional(), verticalTransformation: name.optional(),
});

export const rasterTypeBits = Object.freeze({
  U1: 1, U2: 2, U4: 4, U8: 8, S8: 8, U16: 16, S16: 16, U32: 32, S32: 32, F32: 32, F64: 64, C64: 64, C128: 128,
});
const dataTypeAliases = {
  uint8: 'U8', int8: 'S8', uint16: 'U16', int16: 'S16', uint32: 'U32', int32: 'S32', float32: 'F32', float64: 'F64',
  '8_bit_unsigned': 'U8', '8_bit_signed': 'S8', '16_bit_unsigned': 'U16', '16_bit_signed': 'S16',
  '32_bit_unsigned': 'U32', '32_bit_signed': 'S32', '32_bit_float': 'F32', '64_bit': 'F64',
};
const pixelType = value => Object.hasOwn(dataTypeAliases, value.toLowerCase())
  ? dataTypeAliases[value.toLowerCase()] : value.toUpperCase();
const dataType = name.refine(value => Object.hasOwn(rasterTypeBits, pixelType(value)), 'Unsupported raster pixel type');
const dimensions = { rows: dimension.optional(), columns: dimension.optional(), extent: extent.optional(), cellSize: cellSize.optional() };
const vector = z.strictObject({
  featureCount: count, meanVertices: dimension.optional(), maxVertices: dimension.optional(), attributeBytes: count.optional(),
}).refine(v => !v.maxVertices || !v.meanVertices || v.maxVertices >= v.meanVertices, 'maxVertices is smaller than meanVertices');
const costFields = { operator: name.optional(), outputVolumeFreeBytes: count.optional(),
  envelope: spatialEnvelopeSchema.optional(), drawingLayers: drawingLayersSchema.optional() };
const storageSamples = z.array(z.strictObject({
  uncompressedBytes: dimension, storedBytes: dimension,
})).min(2).max(256);
const pairSample = z.strictObject({ tested: dimension, matched: count })
  .refine(sample => sample.matched <= sample.tested, 'Matched pairs cannot exceed tested pairs');

export const spatialPlanSchema = z.discriminatedUnion('kind', [
  z.strictObject({
    kind: z.literal('raster'), ...costFields,
    input: z.strictObject({ ...dimensions, bands: dimension, dataType }),
    output: z.strictObject({ ...dimensions, bands: dimension.optional(), dataType: dataType.optional() }).optional(),
    storageSamples: storageSamples.optional(),
  }),
  z.strictObject({
    kind: z.literal('vector'), ...costFields, input: vector, otherInputs: z.array(vector).max(20).optional(),
    output: z.strictObject({
      minFeatureCount: count.optional(), maxFeatureCount: count.optional(),
      meanVertices: dimension.optional(), maxVertices: dimension.optional(), attributeBytes: count.optional(),
    }).optional(),
    candidatePairSample: pairSample.optional(),
  }),
]);

const missing = value => !value || /^(unknown|undefined|none|unspecified|\?|0)$/i.test(value);
const datum = value => missing(value) ? undefined : value.toLowerCase().replace(/[^a-z0-9]/g, '');
function knownCrs(wkid) {
  if ([4326, 4979].includes(wkid)) return ['geographic', 'WGS84'];
  if (wkid === 4269) return ['geographic', 'NAD83'];
  if (wkid === 4267) return ['geographic', 'NAD27'];
  if (wkid === 4490) return ['geographic', 'CGCS2000'];
  if ([3857, 102100].includes(wkid) || (wkid >= 32601 && wkid <= 32660) || (wkid >= 32701 && wkid <= 32760)) {
    return ['projected', 'WGS84'];
  }
  if (wkid >= 26901 && wkid <= 26923) return ['projected', 'NAD83'];
  return [];
}

function resolveCrs(crs) {
  const description = typeof crs === 'object' ? crs : {};
  const wkid = typeof crs === 'number' ? crs : typeof crs === 'string'
    ? Number(/^(?:epsg:)?([1-9]\d*)$/i.exec(crs)?.[1]) : description.wkid;
  const [knownType, knownDatum] = knownCrs(wkid);
  const type = description.type ?? knownType;
  if (!type || type === 'unknown' || (knownType && type !== knownType) ||
      (!wkid && !/^(PROJCS|PROJCRS|GEOGCS|GEOGCRS|GEODCRS)\s*\[/i.test(description.wkt?.trim() ?? ''))) return null;
  return { type, datum: datum(description.datum) ?? datum(knownDatum),
    identity: wkid || description.wkt, verticalDatum: datum(description.verticalDatum) };
}

function operatorKey(value = '') {
  return value.toLowerCase().split('.').at(-1).replace(/_(analysis|management|sa|ia|ddd|3d)$/, '').replace(/[^a-z0-9]/g, '');
}

const linearUnits = new Set([
  'm', 'meter', 'meters', 'metre', 'metres', 'km', 'kilometer', 'kilometers', 'kilometre', 'kilometres',
  'cm', 'centimeter', 'centimeters', 'mm', 'millimeter', 'millimeters', 'ft', 'foot', 'feet', 'ussurveyfeet', 'ussurveyfoot',
  'footus', 'feetus', 'mi', 'mile', 'miles', 'nmi', 'nauticalmile', 'nauticalmiles', 'yard', 'yards', 'yd',
  'inch', 'inches',
]);
const measure2D = new Set([
  'buffer', 'pairwisebuffer', 'near', 'generatenear', 'spatialjoin', 'calculategeometryattributes', 'area', 'planararea',
  'euclideanarea', 'geodesicarea', 'distance', 'euclideandistance', 'geodesicdistance', 'length', 'perimeter', 'distancematrix',
]);
const measure3D = new Set(['near3d', 'buffer3d', 'distance3d', 'length3d', 'area3d', 'lineofsight', 'viewshed', 'viewshed2']);
const project = new Set(['project', 'projectraster', 'reproject']);
const rejection = (operator, code, reason) => ({ operator, allowed: false, blocked: true, code, reason });

export function validateSpatialEnvelope(request) {
  const { operator, crs, targetCrs, linearUnit, measurementMethod, datumTransformation, verticalTransformation,
    verticalDatum, requiresDatumTransformation, requiresVerticalDatum } = spatialEnvelopeSchema.parse(request);
  const key = operatorKey(operator);
  const source = resolveCrs(crs), target = targetCrs ? resolveCrs(targetCrs) : null;
  const reject = (code, reason) => rejection(operator, code, reason);
  if (!source || ((targetCrs || project.has(key)) && !target)) {
    return reject('UNKNOWN_CRS', 'Supply a known source and, when required, target coordinate reference system');
  }
  const vertical = requiresVerticalDatum || measure3D.has(key) || !missing(verticalTransformation);
  const sourceVertical = datum(verticalDatum) ?? source.verticalDatum;
  if (vertical && (!sourceVertical || (target && !target.verticalDatum))) {
    return reject('VERTICAL_DATUM_REQUIRED', 'Supply a vertical datum for each coordinate reference system used in this operation');
  }
  if (vertical && target && sourceVertical !== target.verticalDatum && missing(verticalTransformation)) {
    return reject('VERTICAL_TRANSFORMATION_REQUIRED', 'Specify a vertical transformation between the two vertical datums');
  }
  if ((requiresDatumTransformation || (target && target.identity !== source.identity &&
      (!target.datum || !source.datum || target.datum !== source.datum))) && missing(datumTransformation)) {
    return reject('DATUM_TRANSFORMATION_REQUIRED', 'Specify a geographic transformation for the source and target datums');
  }

  let method = measurementMethod?.toUpperCase() ?? (key.startsWith('geodesic') ? 'GEODESIC' : 'PLANAR');
  const measures = measure2D.has(key) || measure3D.has(key);
  const isLinear = linearUnits.has(linearUnit?.toLowerCase().replace(/[^a-z]/g, ''));
  if (measures) {
    if (!['PLANAR', 'GEODESIC', 'EUCLIDEAN'].includes(method)) {
      return reject('UNSUPPORTED_MEASUREMENT_METHOD', 'Choose an applicable planar or geodesic measurement method');
    }
    if (!isLinear) return reject('LINEAR_UNIT_REQUIRED', 'Supply an explicit linear unit such as meters or feet');
    // Buffer's PLANAR setting adapts to the coordinate system in which it runs.
    const measurementCrs = key === 'buffer' ? (target ?? source) : source;
    if (key === 'buffer' && method === 'PLANAR' && measurementCrs.type === 'geographic') method = 'GEODESIC';
    if ((measurementCrs.type === 'geographic' && method !== 'GEODESIC') ||
        (method === 'GEODESIC' && (measure3D.has(key) || /^(euclidean|planar)/.test(key)))) {
      return reject('INCOMPATIBLE_SPATIAL_MEASUREMENT', 'Choose a supported geodesic operation or project the data before measuring');
    }
  }
  return { operator, allowed: true, blocked: false, crsType: source.type,
    ...(measures && { effectiveMeasurementMethod: method === 'EUCLIDEAN' ? 'PLANAR' : method }) };
}

function pair(size) {
  return Array.isArray(size) ? size : [size, size];
}

function rasterDimensions(input, output) {
  const inputExtent = input.extent;
  const inputSize = pair(input.cellSize);
  const fileWidth = inputExtent ? inputExtent[2] - inputExtent[0] : input.columns * inputSize[0];
  const fileHeight = inputExtent ? inputExtent[3] - inputExtent[1] : input.rows * inputSize[1];
  const [dx, dy] = pair(output.cellSize ?? input.cellSize);
  const width = output.extent ? output.extent[2] - output.extent[0] : fileWidth;
  const height = output.extent ? output.extent[3] - output.extent[1] : fileHeight;
  const resized = output.extent !== undefined || output.cellSize !== undefined;
  function cells(declared, inherited, span, size) {
    const explicit = declared ?? (resized ? undefined : inherited);
    if (!resized && explicit !== undefined) return explicit;
    const estimated = Math.ceil(span / size);
    return Number.isNaN(estimated) ? explicit : Math.max(explicit ?? 1, estimated);
  }
  const rows = cells(output.rows, input.rows, height, dy);
  const columns = cells(output.columns, input.columns, width, dx);
  if (rows === undefined || columns === undefined) throw Error('Raster extent and cell size or explicit rows and columns are required');
  return { rows, columns };
}

const GiB = 1024 ** 3;
const sizeLimit = 10 * GiB;
const criticalSize = 50 * GiB;
const maxRasterCells = 1_000_000_000;
const cap = value => Math.min(Math.ceil(value), Number.MAX_SAFE_INTEGER);

function sampledPairRange({ tested, matched }, population, countMin, countMax, smallRow, largeRow) {
  // Wilson score interval for a uniform sample of candidate pairs. It
  // estimates matching pairs, which need not equal output feature count.
  const z = 1.959963984540054, p = matched / tested;
  const divisor = 1 + z ** 2 / tested;
  const center = (p + z ** 2 / (2 * tested)) / divisor;
  const radius = z * Math.sqrt(p * (1 - p) / tested + z ** 2 / (4 * tested ** 2)) / divisor;
  const lower = Math.max(countMin, Math.floor(population * Math.max(0, center - radius)));
  const upper = Math.min(countMax, Math.ceil(population * Math.min(1, center + radius)));
  return { kind: 'matching_pairs', method: 'wilson_95', tested, matched,
    minMatchingPairs: cap(population * Math.max(0, center - radius)),
    maxMatchingPairs: cap(population * Math.min(1, center + radius)),
    ...(lower <= upper && { oneFeaturePerPairMinBytes: cap(lower * smallRow), oneFeaturePerPairMaxBytes: cap(upper * largeRow) }) };
}

export function explainSpatialPlan(rawPlan) {
  const { kind, operator, input, otherInputs = [], output = {}, outputVolumeFreeBytes, envelope, drawingLayers,
    storageSamples: observedStorage, candidatePairSample } = spatialPlanSchema.parse(rawPlan);
  let min, max, basis, sampleEstimate, work = 0;
  const reasons = [];
  const sizeReason = reason => reasons.push({ code: 'DANGEROUS_OUTPUT_SIZE', reason });
  if (kind === 'raster') {
    const { rows, columns } = rasterDimensions(input, output);
    const bands = output.bands ?? input.bands;
    const bits = rasterTypeBits[pixelType(output.dataType ?? input.dataType)];
    work = rows * columns * bands;
    min = Math.ceil(work * bits / 8);
    // Upper bound uses byte-aligned samples plus an overview/storage allowance.
    max = work * Math.ceil(bits / 8) * 1.4;
    basis = { rows: cap(rows), columns: cap(columns), bands, bitsPerSample: bits, format: 'uncompressed_raster' };
    if (observedStorage) {
      const ratios = observedStorage.map(row => row.storedBytes / row.uncompressedBytes);
      sampleEstimate = { kind: 'stored_raster', method: 'observed_tile_ratio_range', tiles: ratios.length,
        minBytes: cap(min * Math.min(...ratios)), maxBytes: cap(min * Math.max(...ratios)) };
    }
    if (rows * columns > maxRasterCells) sizeReason('Output grid exceeds one billion cells');
  } else {
    const overlay = /^(intersect|pairwiseintersect|union|spatialjoin|identity|generatenear)$/.test(operatorKey(operator));
    if (overlay && !otherInputs.length && output.maxFeatureCount === undefined) {
      throw Error('Overlay estimate requires the other input counts or a measured output feature bound');
    }
    const inputs = [input, ...otherInputs];
    const candidates = overlay
      ? inputs.some(dataset => dataset.featureCount === 0) ? 0
        : inputs.reduce((product, dataset) => product * dataset.featureCount, 1)
      : inputs.reduce((sum, dataset) => sum + dataset.featureCount, 0);
    const vertices = output.meanVertices ?? input.meanVertices ?? 12;
    const defaultMaxVertices = /buffer/.test(operatorKey(operator)) ? 128 : vertices * 4;
    const maximumVertices = output.maxVertices ?? (overlay
      ? inputs.reduce((sum, item) => sum + (item.maxVertices ?? (item.meanVertices ?? vertices) * 4), 0)
      : input.maxVertices ?? defaultMaxVertices);
    const attributes = output.attributeBytes ?? (overlay
      ? inputs.reduce((sum, item) => sum + (item.attributeBytes ?? 64), 0) : input.attributeBytes ?? 64);
    const lowerCount = output.minFeatureCount ?? 0;
    const upperCount = output.maxFeatureCount ?? candidates;
    if (lowerCount > upperCount || maximumVertices < vertices) throw Error('Invalid vector cost bounds');
    min = lowerCount * (32 + attributes + 16 * vertices);
    max = upperCount * (128 + attributes + 32 * maximumVertices);
    if (candidatePairSample) {
      if (!overlay || inputs.length !== 2 || candidatePairSample.tested > candidates) {
        throw Error('Pair sampling requires two overlay inputs and a sample within their candidate population');
      }
      sampleEstimate = sampledPairRange(candidatePairSample, candidates, lowerCount, upperCount,
        32 + attributes + 16 * vertices, 128 + attributes + 32 * maximumVertices);
    }
    work = Math.max(candidates, upperCount);
    basis = { minFeatureCount: lowerCount, maxFeatureCount: cap(upperCount), candidateCount: cap(candidates), maximumVertices, attributeBytes: attributes };
    if (overlay && candidates > 10_000_000) sizeReason('Overlay exceeds ten million potential feature combinations');
  }
  const peak = max * 2.5;
  if (max > sizeLimit) sizeReason('Estimated output exceeds the 10 GiB limit');
  if (outputVolumeFreeBytes !== undefined && peak > outputVolumeFreeBytes * 0.8) {
    sizeReason('Output and temporary data exceed 80% of the destination volume free space');
  }
  const spatialEnvelope = envelope && validateSpatialEnvelope(envelope);
  if (spatialEnvelope?.blocked) reasons.push({ code: spatialEnvelope.code, reason: spatialEnvelope.reason });
  const riskLevel = max > criticalSize ? 'critical' : reasons.length ? 'high' : max > GiB ? 'moderate' : 'low';
  const estimatedDurationBand = work >= 1e9 || max > criticalSize ? 'hours_or_more'
    : work >= 1e8 || max > sizeLimit ? 'tens_of_minutes' : work >= 1e6 || max > GiB ? 'minutes' : 'seconds';
  return { minBytes: cap(min), maxBytes: cap(max), estimatedPeakBytes: cap(peak), estimatedDurationBand, riskLevel,
    blocked: reasons.length > 0, ...(reasons.length && { code: reasons[0].code }), reasons, basis,
    ...(sampleEstimate && { sampleEstimate }), ...(drawingLayers && { drawingDiagnostics: diagnoseMapDrawing(drawingLayers) }),
    ...(peak > Number.MAX_SAFE_INTEGER && { estimatesCapped: true }), ...(spatialEnvelope && { spatialEnvelope }) };
}

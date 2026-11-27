import * as z from 'zod/v4';

const name = z.string().trim().min(1).max(256);
const finite = z.number();
const id = z.union([name, z.number().int()]);
const attributes = z.record(z.string(), z.json()).optional();
const chartTypes = ['bar', 'line', 'scatter', 'histogram', 'box_plot', 'matrix_heatmap',
  'calendar_heatmap', 'data_clock', 'profile', 'qq'];
const fieldType = z.enum(['number', 'date', 'string']);
export const chartContractSchema = z.strictObject({
  layerId: name,
  fields: z.record(name, fieldType),
  chart: z.strictObject({ name, title: name.optional(), type: z.enum(chartTypes),
    xField: name, yField: name.optional(), valueField: name.optional(),
    aggregation: z.enum(['COUNT', 'SUM', 'MEAN', 'MEDIAN', 'MIN', 'MAX']).optional(),
    bins: z.number().int().min(2).max(1024).optional() }),
});

export function compileCimChartContract(request) {
  const { layerId, fields, chart } = chartContractSchema.parse(request);
  const typeOf = field => {
    if (!Object.hasOwn(fields, field)) throw Error('Chart field is not present: ' + field);
    return fields[field];
  };
  const requireField = (field, allowed, role) => {
    if (!field || !allowed.includes(typeOf(field))) throw Error('Chart requires a compatible ' + role + ' field');
  };
  const { type, xField, yField, valueField, bins, aggregation } = chart;
  const grouped = ['bar', 'line', 'matrix_heatmap', 'calendar_heatmap', 'data_clock'].includes(type);
  const count = grouped && (aggregation === 'COUNT' || !aggregation && !yField && !valueField);
  if (bins !== undefined && type !== 'histogram') throw Error('Only histograms accept bins');
  if (aggregation && !grouped) throw Error('Aggregation is only valid on grouped charts');
  if (valueField && type !== 'matrix_heatmap') throw Error('A value field is only valid on a matrix heatmap');
  if (['histogram', 'qq'].includes(type) && yField) throw Error('This chart requires one numeric field');
  const numericX = ['scatter', 'histogram', 'qq', 'profile'].includes(type);
  const dateX = ['calendar_heatmap', 'data_clock'].includes(type);
  requireField(xField, numericX ? ['number'] : dateX ? ['date'] : ['number', 'string', 'date'], 'x');
  if (type === 'matrix_heatmap') {
    requireField(yField, ['number', 'string', 'date'], 'matrix y');
    if (!valueField && !aggregation) throw Error('Choose COUNT or supply a matrix value field');
    if (valueField || !count) requireField(valueField, ['number'], 'matrix value');
  } else if (!['histogram', 'qq'].includes(type) && (!count || yField)) {
    requireField(yField, ['number'], 'y');
  }
  const spec = { ...chart, ...(grouped && { aggregation: aggregation ?? (count ? 'COUNT' : 'MEAN') }) };
  const existingAuthoring = ['bar', 'line', 'scatter', 'histogram'].includes(type);
  return { cimType: 'CIMChart', layerId, spec, fieldTypes: fields,
    ...(existingAuthoring && { nativeStep: { operation: 'ensure_chart', type: 'CIMChart', layer: layerId, chart: spec } }) };
}

export const numericProfileSchema = z.strictObject({
  values: z.array(finite.nullable()).max(1000000),
  quantiles: z.array(z.number().min(0).max(1)).max(50).default([0.05, 0.25, 0.5, 0.75, 0.95]),
  iqrMultiplier: z.number().nonnegative().default(1.5),
});
const average = values => values.reduce((sum, value) => sum + value, 0) / values.length;
const quantile = (sorted, p) => {
  const position = p * (sorted.length - 1), i = Math.floor(position), weight = position - i;
  return sorted[i] * (1 - weight) + sorted[Math.ceil(position)] * weight;
};

export function profileNumericField(request) {
  const { values, quantiles, iqrMultiplier } = numericProfileSchema.parse(request);
  const sorted = values.filter(value => value !== null).sort((a, b) => a - b);
  const n = sorted.length, missing = values.length - n;
  const quantileValues = quantiles.map(probability => ({ probability, value: n ? quantile(sorted, probability) : null }));
  const base = { count: values.length, validCount: n, missingCount: missing,
    missingRate: values.length ? missing / values.length : null, quantiles: quantileValues, quantileMethod: 'linear_r7' };
  if (!n) return { ...base, mean: null, sampleStandardDeviation: null, skewness: null, outliers: [] };
  const minimum = sorted[0], maximum = sorted[n - 1];
  const scale = Math.max(1, Math.abs(minimum), Math.abs(maximum));
  const center = average(sorted.map(value => value / scale));
  const deviations = sorted.map(value => value / scale - center);
  const normalizedStd = n > 1 ? Math.sqrt(deviations.reduce((sum, d) => sum + d * d, 0) / (n - 1)) : null;
  const sampleStandardDeviation = normalizedStd === null ? null : normalizedStd * scale;
  if (sampleStandardDeviation !== null && !Number.isFinite(sampleStandardDeviation)) {
    throw Error('Numeric spread is outside the supported range');
  }
  const skewness = n > 2 && normalizedStd > 0
    ? n / ((n - 1) * (n - 2)) * deviations.reduce((sum, d) => sum + (d / normalizedStd) ** 3, 0) : null;
  const q1 = quantile(sorted, 0.25) / scale, q3 = quantile(sorted, 0.75) / scale;
  const fence = iqrMultiplier * (q3 - q1);
  const lower = q1 - fence, upper = q3 + fence;
  const outliers = values.flatMap((value, index) => value !== null && (value / scale < lower || value / scale > upper)
    ? [{ index, value }] : []);
  return { ...base, minimum, maximum, mean: center * scale, sampleStandardDeviation, skewness,
    skewnessMethod: 'adjusted_fisher_pearson', outlierMethod: 'tukey_iqr', outliers };
}

const labels = z.array(name).min(1).max(100);
export const bimFilterSchema = z.strictObject({
  elements: z.array(z.strictObject({ id, discipline: name, floor: name, building: name.optional(), attributes })).max(100000),
  disciplines: labels.optional(), floors: labels.optional(), buildings: labels.optional(),
}).refine(query => query.disciplines || query.floors || query.buildings, 'Specify at least one BIM selector');
const normalize = value => value.normalize('NFKC').trim().toLowerCase();

export function filterBimElements(request) {
  const { elements, disciplines, floors, buildings } = bimFilterSchema.parse(request);
  const selectors = [['discipline', disciplines], ['floor', floors], ['building', buildings]]
    .filter(([, selected]) => selected).map(([key, selected]) => [key, new Set(selected.map(normalize))]);
  const matches = elements.filter(element => selectors.every(([key, selected]) =>
    element[key] && selected.has(normalize(element[key]))));
  return { countIn: elements.length, countOut: matches.length, elements: matches };
}

const classification = z.number().int().min(0).max(255);
export const lasFilterSchema = z.strictObject({
  points: z.array(z.strictObject({ id: id.optional(), x: finite, y: finite, z: finite, classification,
    withheld: z.boolean().optional(), overlap: z.boolean().optional(),
    synthetic: z.boolean().optional(), keyPoint: z.boolean().optional(), attributes })).max(1000000),
  classifications: z.array(classification).min(1).max(256).optional(),
  minElevation: finite.optional(), maxElevation: finite.optional(), includeWithheld: z.boolean().default(false),
}).refine(({ minElevation, maxElevation }) => minElevation === undefined || maxElevation === undefined ||
  minElevation <= maxElevation, 'Minimum elevation must not exceed maximum elevation');

export function filterLasPoints(request) {
  const { points, classifications, minElevation, maxElevation, includeWithheld } = lasFilterSchema.parse(request);
  const codes = classifications && new Set(classifications);
  const matches = points.filter(point => (!codes || codes.has(point.classification)) &&
    (includeWithheld || !point.withheld) && point.z >= (minElevation ?? -Infinity) && point.z <= (maxElevation ?? Infinity));
  return { countIn: points.length, countOut: matches.length, points: matches };
}

const coordinate = z.tuple([finite, finite]);
export const georeferencingAuditSchema = z.strictObject({
  points: z.array(z.strictObject({ id, source: coordinate, target: coordinate })).min(4).max(256),
  maxResidual: z.number().positive(), targetUnits: name,
});

function affineFit(points) {
  const x0 = average(points.map(point => point.source[0])), y0 = average(points.map(point => point.source[1]));
  const X0 = average(points.map(point => point.target[0])), Y0 = average(points.map(point => point.target[1]));
  const scale = Math.max(...points.flatMap(({ source: [x, y] }) => [Math.abs(x - x0), Math.abs(y - y0)]));
  if (!scale || !Number.isFinite(scale)) return null;
  let xx = 0, yy = 0, xy = 0, xX = 0, xY = 0, yX = 0, yY = 0;
  for (const { source: [x, y], target: [X, Y] } of points) {
    const u = (x - x0) / scale, v = (y - y0) / scale;
    const U = X - X0, V = Y - Y0;
    xx += u * u; yy += v * v; xy += u * v;
    xX += u * U; yX += v * U;
    xY += u * V; yY += v * V;
  }
  const determinant = xx * yy - xy * xy;
  if (determinant <= (xx + yy) ** 2 * 1e-12) return null;
  const coefficients = [(yy * xX - xy * yX) / determinant, (xx * yX - xy * xX) / determinant,
    (yy * xY - xy * yY) / determinant, (xx * yY - xy * xY) / determinant];
  if (!coefficients.every(Number.isFinite)) return null;
  return ([x, y]) => {
    const u = (x - x0) / scale, v = (y - y0) / scale;
    return [X0 + coefficients[0] * u + coefficients[1] * v, Y0 + coefficients[2] * u + coefficients[3] * v];
  };
}

function residual(model, { source, target }) {
  const predicted = model(source);
  const delta = [predicted[0] - target[0], predicted[1] - target[1]];
  return { delta, distance: Math.hypot(...delta) };
}
const rmse = distances => Math.hypot(...distances) / Math.sqrt(distances.length);

export function auditGeoreferencing(request) {
  const { points, maxResidual, targetUnits } = georeferencingAuditSchema.parse(request);
  if (new Set(points.map(point => point.id)).size !== points.length ||
      new Set(points.map(point => JSON.stringify(point.source))).size !== points.length) {
    throw Error('Control points require distinct IDs and source coordinates');
  }
  const full = affineFit(points);
  const report = { transform: 'affine_2d', targetUnits, maxResidual };
  if (!full) return { ...report, blocked: true, reason: 'degenerate_control_network', fitRmse: null, looRmse: null, points: [] };
  const evaluated = points.map((point, index) => {
    const remaining = points.filter((_, i) => i !== index);
    const model = affineFit(remaining);
    return { id: point.id, fit: residual(full, point), loo: model ? residual(model, point) : null,
      remainingFitRmse: model ? rmse(remaining.map(row => residual(model, row).distance)) : null };
  });
  const illConditioned = evaluated.filter(item => !item.loo || !Number.isFinite(item.loo.distance));
  const high = evaluated.filter(item => item.loo && item.loo.distance > maxResidual);
  const individuallySupported = high.filter(item => item.remainingFitRmse <= maxResidual);
  // A gross error distorts the remaining fit for other held-out points.
  // Only call it isolated when removing that one point explains the network.
  const outlierIds = individuallySupported.length === 1 ? [individuallySupported[0].id] : [];
  const fitRmse = rmse(evaluated.map(item => item.fit.distance));
  return { ...report, blocked: illConditioned.length > 0 || high.length > 0 || !Number.isFinite(fitRmse),
    fitRmse: Number.isFinite(fitRmse) ? fitRmse : null,
    looRmse: illConditioned.length ? null : rmse(evaluated.map(item => item.loo.distance)),
    unevaluableIds: illConditioned.map(item => item.id), highResidualIds: high.map(item => item.id),
    outlierIds, points: evaluated };
}

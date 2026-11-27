import crypto from 'node:crypto';
import * as z from 'zod/v4';
import { rasterTypeBits } from './spatial_explain.mjs';

const id = z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,63}$/);
const text = z.string().min(1).max(4096);
const count = z.number().int().positive();
const extent = z.tuple([z.number(), z.number(), z.number(), z.number()])
  .refine(([x0, y0, x1, y1]) => x1 > x0 && y1 > y0, 'Expected an increasing grid extent');
const reference = z.union([z.strictObject({ input: id }), z.strictObject({ step: id })]);
const grid = z.strictObject({
  crs: z.union([count, text]), extent, rows: count, columns: count, bands: count,
  cellSize: z.tuple([z.number().positive(), z.number().positive()]),
  dataType: z.enum(Object.keys(rasterTypeBits)), resampling: z.enum(['nearest', 'bilinear', 'cubic']),
  mask: z.union([text, z.null()]),
  noData: z.strictObject({ policy: z.literal('propagate'), value: z.union([z.number(), z.null()]) }),
});
const step = { id, output: text, environment: z.record(z.string(), z.json()).optional(), keepOutput: z.boolean().optional() };
const workflow = z.strictObject({
  inputs: z.record(id, text), steps: z.array(z.union([
    z.strictObject({ ...step, tool: id, parameters: z.array(z.json()).max(64) }),
    z.strictObject({ ...step, operator: text, inputs: z.array(reference).min(1).max(16), parameters: z.record(z.string(), z.json()) }),
  ])).min(1).max(100),
  environment: z.record(z.string(), z.json()).optional(), outputs: z.array(id).max(100).optional(),
});
export const rftFusionSchema = z.strictObject({ workflow, contracts: z.strictObject({
  inputs: z.record(id, grid), steps: z.record(id, grid),
}) });

const arithmetic = { Plus: 1, Minus: 2, Multiply: 3, Divide: 4, Power: 5, Mode: 6 };
const gpArithmetic = { Plus_sa: 'Plus', Minus_sa: 'Minus', Times_sa: 'Multiply', Divide_sa: 'Divide', Power_sa: 'Power', Mod_sa: 'Mode' };
const rasterOrScalar = z.union([reference, z.number()]);
const numberArray = z.array(z.number()).min(1).max(4096);
const statistics = z.tuple([z.number(), z.number(), z.number(), z.number().nonnegative()])
  .refine(([min, max, mean]) => min < max && min <= mean && mean <= max);
const operatorOptions = {
  Arithmetic: z.strictObject({ operation: z.enum(Object.keys(arithmetic)), operand: rasterOrScalar }),
  Remap: z.strictObject({ inputRanges: numberArray, outputValues: numberArray,
    noDataRanges: numberArray.optional(), allowUnmatched: z.boolean().default(false) }),
  Clip: z.strictObject({ extent }),
  Stretch: z.strictObject({ min: z.number(), max: z.number(), statistics: z.array(statistics).min(1).max(64) }),
  BandArithmetic: z.strictObject({ method: count.max(25), bandIds: z.array(count).min(2).max(8) }),
};
const fnTypes = Object.keys(operatorOptions);
const templateDigest = template => crypto.createHash('sha256').update(JSON.stringify(template)).digest('hex');
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const near = (a, b) => Math.abs(a - b) <= Math.max(1e-8, Math.abs(a) * 1e-10);

function references(value) {
  if (Array.isArray(value)) return value.flatMap(references);
  if (!value || typeof value !== 'object') return [];
  const ref = reference.safeParse(value);
  return ref.success ? [ref.data] : Object.values(value).flatMap(references);
}

function orderedNodes(workflow) {
  const nodes = new Map(workflow.steps.map(step => [step.id, {
    step, dependencies: new Set(references('tool' in step ? step.parameters : [step.inputs, step.parameters])
      .map(ref => {
        if (ref.input && !Object.hasOwn(workflow.inputs, ref.input)) throw Error('Unknown workflow input ' + ref.input);
        return ref.step;
      }).filter(Boolean)), consumers: new Set(),
  }]));
  if (nodes.size !== workflow.steps.length) throw Error('Duplicate workflow step ID');
  for (const [identity, node] of nodes) {
    for (const dep of node.dependencies) {
      if (!nodes.has(dep)) throw Error('Unknown workflow dependency ' + dep);
      nodes.get(dep).consumers.add(identity);
    }
  }
  for (const retained of workflow.outputs ?? []) if (!nodes.has(retained)) throw Error('Unknown exported workflow step ' + retained);
  const ordered = [], doing = new Set(), done = new Set();
  function visit(key) {
    if (done.has(key)) return;
    if (doing.has(key)) throw Error('Raster workflow dependency cycle at ' + key);
    doing.add(key);
    const node = nodes.get(key);
    for (const dep of node.dependencies) visit(dep);
    doing.delete(key);
    done.add(key);
    ordered.push(node);
  }
  for (const key of nodes.keys()) visit(key);
  return { ordered, nodes };
}

function sameSampling(a, b) {
  return a.crs === b.crs && same(a.cellSize, b.cellSize) && a.resampling === b.resampling &&
    a.mask === null && b.mask === null && same(a.noData, b.noData);
}
function validGrid(g) {
  return g && g.mask === null && near((g.extent[2] - g.extent[0]) / g.cellSize[0], g.columns) &&
    near((g.extent[3] - g.extent[1]) / g.cellSize[1], g.rows);
}
function exactExtent(a, b) {
  return same(a.extent, b.extent) && a.rows === b.rows && a.columns === b.columns;
}
function alignedClip(input, output, requested) {
  return same(output.extent, requested) && output.extent.every((edge, i) => {
    const axis = i % 2;
    const offset = (edge - input.extent[axis]) / input.cellSize[axis];
    return near(offset, Math.round(offset)) && (i < 2 ? edge >= input.extent[i] : edge <= input.extent[i]);
  });
}
function orderedRanges(values) {
  return values.length % 2 === 0 && values.every((v, i) =>
    i % 2 === 0 ? i === 0 || v >= values[i - 1] : v > values[i - 1]);
}

function recognize(step, output, resolve, sharedEnvironment) {
  if (Object.keys(sharedEnvironment ?? {}).length || Object.keys(step.environment ?? {}).length) {
    return { reason: 'Workflow environments require sequential GP evaluation' };
  }
  let { operator, parameters, inputs } = step;
  if ('tool' in step) {
    if (!Object.hasOwn(gpArithmetic, step.tool) || parameters?.length !== 3 ||
        !same(parameters[2], { output: step.output })) return { reason: 'GP tool has no exact raster-function mapping' };
    operator = 'Arithmetic';
    inputs = [parameters[0]];
    parameters = { operation: gpArithmetic[step.tool], operand: parameters[1] };
  }
  if (!Object.hasOwn(operatorOptions, operator)) return { reason: 'Raster operator has no exact native template mapping' };
  const options = operatorOptions[operator].safeParse(parameters);
  const first = inputs.length === 1 && reference.safeParse(inputs[0]);
  if (!options.success || !first?.success) return { reason: 'Raster function parameters require a single primary raster and supported options' };
  const settings = options.data, primary = first.data, input = resolve(primary);
  if (!validGrid(input) || !validGrid(output) || !sameSampling(input, output)) {
    return { reason: 'CRS, cell size, mask, resampling or NoData contract differs or is incomplete' };
  }
  if (operator === 'Clip' ? !alignedClip(input, output, settings.extent) : !exactExtent(input, output)) {
    return { reason: 'Output extent does not preserve the aligned processing grid' };
  }
  if (operator === 'Arithmetic') {
    if (!['F32', 'F64'].includes(output.dataType)) return { reason: 'Integer arithmetic needs explicit GP materialization semantics' };
    const operand = typeof settings.operand === 'object' && resolve(settings.operand);
    if (typeof settings.operand === 'object' && (!validGrid(operand) || !sameSampling(input, operand) ||
        !exactExtent(input, operand) || input.bands !== operand.bands)) return { reason: 'Arithmetic operands use different grids or bands' };
  } else if (operator === 'Remap') {
    if (!orderedRanges(settings.inputRanges) || settings.inputRanges.length !== 2 * settings.outputValues.length ||
        (settings.noDataRanges && !orderedRanges(settings.noDataRanges))) return { reason: 'Invalid remap interval table' };
  } else if (operator === 'Stretch') {
    if (settings.min >= settings.max || settings.statistics.length !== input.bands) return { reason: 'Stretch needs fixed statistics for every input band' };
  } else if (operator === 'BandArithmetic') {
    if (settings.bandIds.some(index => index > input.bands) || output.bands !== 1) return { reason: 'Band arithmetic needs valid band references and one output band' };
  } else if (operator === 'Clip' && input.dataType !== output.dataType) return { reason: 'Clip output changes the pixel type' };
  if (operator !== 'BandArithmetic' && input.bands !== output.bands) return { reason: 'Output band count changes' };
  return { operator, primary, settings, output };
}

function variable(name, value) {
  return { name, ...(value === undefined ? {} : { value }), isDataset: value === undefined, isPublic: false, type: 'RasterFunctionVariable' };
}
function argumentsFor(node, bind) {
  const { operator, primary, settings } = node, key = node.step.id;
  const setting = (name, value) => variable(key + '_' + name, value);
  const base = { Raster: bind(primary), MatchVariable: setting('MatchVariable', true), UnionDimension: setting('UnionDimension', false) };
  if (operator === 'Arithmetic') {
    return { ...base, Operation: setting('Operation', arithmetic[settings.operation]),
      ExtentType: setting('ExtentType', 0), CellsizeType: setting('CellsizeType', 0),
      Raster2: typeof settings.operand === 'number' ? setting('Raster2', { type: 'Scalar', value: settings.operand }) : bind(settings.operand) };
  }
  if (operator === 'Remap') return { ...base, InputRanges: setting('InputRanges', JSON.stringify(settings.inputRanges)),
    OutputValues: setting('OutputValues', JSON.stringify(settings.outputValues)), AllowUnmatched: setting('AllowUnmatched', +settings.allowUnmatched),
    ...(settings.noDataRanges && { NoDataRanges: setting('NoDataRanges', JSON.stringify(settings.noDataRanges)) }) };
  if (operator === 'Clip') {
    const [xmin, ymin, xmax, ymax] = settings.extent;
    const envelope = { xmin, ymin, xmax, ymax };
    return { ...base, ClippingGeometry: setting('ClippingGeometry', envelope), Extent: setting('Extent', envelope) };
  }
  if (operator === 'Stretch') return { ...base, StretchType: setting('StretchType', 5),
    Min: setting('Min', settings.min), Max: setting('Max', settings.max), DRA: setting('DRA', 0),
    ComputeGamma: setting('ComputeGamma', 0), UseGamma: setting('UseGamma', 0),
    Statistics: setting('Statistics', JSON.stringify(settings.statistics)) };
  return { ...base, Method: setting('Method', settings.method), BandIndexes: setting('BandIndexes', settings.bandIds.join(' ')) };
}

export function validateRftTemplate(template, sha256) {
  const variableSchema = z.strictObject({ name: text, value: z.json().optional(),
    type: z.literal('RasterFunctionVariable'), isDataset: z.boolean(), isPublic: z.literal(false) });
  function valid(node, nested = false, depth = 0) {
    if (depth > 100 || !node || typeof node !== 'object') return false;
    const fn = node.function?.type?.replace?.(/Function$/, '');
    return fnTypes.includes(fn) && Object.hasOwn(rasterTypeBits, node.function.pixelType) &&
      node.functionType === 0 && node.type === (nested ? 'RasterFunctionTemplate' : undefined) &&
      node.arguments?.type === fn + 'FunctionArguments' && Boolean(node.arguments.Raster) &&
      Object.entries(node.arguments).filter(([key]) => key !== 'type').every(([, arg]) =>
        arg?.type === 'RasterFunctionTemplate' ? valid(arg, true, depth + 1) : variableSchema.safeParse(arg).success);
  }
  return valid(template) && (sha256 === undefined || templateDigest(template) === sha256);
}

export function compileRftFusion(request) {
  const { workflow, contracts } = rftFusionSchema.parse(request);
  const { ordered, nodes } = orderedNodes(workflow);
  const resolve = ref => ref.step ? contracts.steps[ref.step] : contracts.inputs[ref.input];
  const retained = new Set(workflow.outputs ?? []);
  for (const node of ordered) {
    const settings = recognize(node.step, contracts.steps[node.step.id], resolve, workflow.environment);
    Object.assign(node, settings);
    if (node.step.keepOutput) retained.add(node.step.id);
  }
  const groups = [], assigned = new Set();
  for (const root of [...ordered].reverse()) {
    if (!root.operator || assigned.has(root.step.id)) continue;
    const members = new Set();
    function collect(node) {
      members.add(node.step.id);
      for (const dep of node.dependencies) {
        const dependency = nodes.get(dep);
        if (dependency.operator && dependency.consumers.size === 1 && !retained.has(dep) && !assigned.has(dep)) collect(dependency);
      }
    }
    collect(root);
    if (members.size < 2) continue;
    const bindings = new Map();
    function bind(ref) {
      if (members.has(ref.step)) return emit(nodes.get(ref.step), true);
      const identity = ref.step ? 'step:' + ref.step : 'input:' + ref.input;
      if (!bindings.has(identity)) {
        const name = bindings.size === 0 ? 'Raster' : 'Raster' + (bindings.size + 1);
        bindings.set(identity, { name, source: ref });
      }
      return variable(bindings.get(identity).name);
    }
    function emit(node, nested = false) {
      return {
        name: node.step.id, description: 'Compiled from the raster workflow',
        function: { type: node.operator + 'Function', name: node.operator, pixelType: node.output.dataType },
        arguments: { ...argumentsFor(node, bind), type: node.operator + 'FunctionArguments' },
        functionType: 0, ...(nested && { type: 'RasterFunctionTemplate' }),
      };
    }
    const template = emit(root), sha256 = templateDigest(template);
    if (!validateRftTemplate(template, sha256)) continue;
    const steps = ordered.filter(node => members.has(node.step.id));
    const saved = steps.filter(node => node !== root).reduce((bytes, { output }) =>
      bytes + Math.ceil(output.rows * output.columns * output.bands * rasterTypeBits[output.dataType] / 8), 0);
    groups.unshift({ output: root.step.output, outputStep: root.step.id, steps: steps.map(node => node.step.id),
      filename: root.step.id + '.rft.json', template, sha256, bindings: [...bindings.values()],
      eliminatedIntermediateRasters: steps.length - 1, estimatedSavedBytes: Math.min(saved, Number.MAX_SAFE_INTEGER) });
    for (const key of members) assigned.add(key);
  }
  return { mode: groups.length ? 'fusion_available' : 'sequential_gp', groups,
    eliminatedIntermediateRasters: groups.reduce((sum, group) => sum + group.eliminatedIntermediateRasters, 0),
    estimatedSavedBytes: Math.min(groups.reduce((sum, group) => sum + group.estimatedSavedBytes, 0), Number.MAX_SAFE_INTEGER),
    sequentialStepIds: ordered.filter(node => !assigned.has(node.step.id)).map(node => node.step.id),
    fallback: { mode: 'sequential_gp', workflow, reasons: ordered.filter(node => node.reason)
      .map(node => ({ step: node.step.id, reason: node.reason })) } };
}

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { ROOT, rpc } from '../src/client.mjs';
import { compileRftFusion, validateRftTemplate } from '../src/core/rft_fusion.mjs';
import { explainSpatialPlan, validateSpatialEnvelope } from '../src/core/spatial_explain.mjs';
import { Engine } from '../src/engine.mjs';

const GiB = 1024 ** 3;
const authorizationScope = 'Isolated Wave 4 analysis fixtures';
const grid = (overrides = {}) => ({
  crs: 32650, extent: [0, 0, 4, 4], rows: 4, columns: 4, bands: 1, cellSize: [1, 1],
  dataType: 'F32', resampling: 'nearest', mask: null, noData: { policy: 'propagate', value: null }, ...overrides,
});
const rasterStep = (id, input, operator, parameters) => ({ id, operator, inputs: [input], parameters, output: `${id}.tif` });
const arithmetic = (id, input, operand = 2) => rasterStep(id, input, 'Arithmetic', { operation: 'Multiply', operand });
const rasterPlan = overrides => ({ kind: 'raster', input: { rows: 10, columns: 10, bands: 1, dataType: 'uint8' }, ...overrides });

async function inScratch(run) {
  const parent = path.join(ROOT, 'work', 'bench-p2-5');
  await fs.mkdir(parent, { recursive: true });
  const realParent = await fs.realpath(parent);
  const relative = path.relative(await fs.realpath(ROOT), realParent);
  assert.ok(relative && !relative.startsWith('..') && !path.isAbsolute(relative));
  const root = await fs.mkdtemp(path.join(realParent, 'rft-explain-'));
  try { return await run(root); }
  finally { await fs.rm(root, { recursive: true, force: true, maxRetries: 3 }); }
}

test('RFT fuses positional GP and local arithmetic without materializing an intermediate raster', () => inScratch(async root => {
  const sum = path.join(root, 'sum.tif');
  const output = path.join(root, 'scale.tif');
  const workflow = {
    inputs: { source: path.join(root, 'source.tif'), factor: path.join(root, 'factor.tif') },
    steps: [
      { ...arithmetic('scale', { step: 'sum' }, { input: 'factor' }), output },
      { id: 'sum', tool: 'Plus_sa', parameters: [{ input: 'source' }, 3, { output: sum }], output: sum },
    ],
    outputs: ['scale'],
  };
  const request = { workflow, contracts: { inputs: { source: grid(), factor: grid() }, steps: { sum: grid(), scale: grid() } } };
  const result = compileRftFusion(request);
  assert.equal(result.mode, 'fusion_available');
  assert.equal(result.groups.length, 1);
  assert.equal(result.eliminatedIntermediateRasters, 1);
  assert.equal(result.estimatedSavedBytes, 64);
  assert.deepEqual(result.sequentialStepIds, []);
  assert.deepEqual(result.fallback, { mode: 'sequential_gp', workflow, reasons: [] });
  assert.deepEqual(await fs.readdir(root), []);

  const [group] = result.groups;
  assert.deepEqual(group.steps, ['sum', 'scale']);
  assert.equal(group.output, output);
  assert.equal(group.filename, 'scale.rft.json');
  assert.deepEqual(group.bindings, [
    { name: 'Raster', source: { input: 'source' } }, { name: 'Raster2', source: { input: 'factor' } },
  ]);
  await fs.writeFile(path.join(root, group.filename), JSON.stringify(group.template));
  const stored = JSON.parse(await fs.readFile(path.join(root, group.filename), 'utf8'));
  assert.deepEqual(stored.function, { type: 'ArithmeticFunction', name: 'Arithmetic', pixelType: 'F32' });
  assert.equal(stored.arguments.type, 'ArithmeticFunctionArguments');
  assert.equal(stored.arguments.Operation.value, 3);
  assert.equal(stored.arguments.Raster2.name, 'Raster2');
  const inner = stored.arguments.Raster;
  assert.equal(inner.type, 'RasterFunctionTemplate');
  assert.equal(inner.arguments.Operation.value, 1);
  assert.deepEqual(inner.arguments.Raster2.value, { type: 'Scalar', value: 3 });
  assert.equal(inner.arguments.Raster.name, 'Raster');
  assert.ok(validateRftTemplate(stored, group.sha256));
  stored.arguments.Operation.value = 1;
  assert.equal(validateRftTemplate(stored, group.sha256), false);
  assert.deepEqual(compileRftFusion(request), result);
  assert.deepEqual(await fs.readdir(root), [group.filename]);
}));

test('RFT preserves ordered remap, aligned clip, fixed stretch and band arithmetic arguments', () => {
  const source = grid({ bands: 2 });
  const extent = [1, 1, 4, 3];
  const clipped = grid({ extent, bands: 2, columns: 3, rows: 2 });
  const statistics = [[0, 10, 5, 2], [0, 10, 4, 2]];
  const workflow = { inputs: { source: 'base.tif' }, steps: [
    rasterStep('remap', { input: 'source' }, 'Remap', { inputRanges: [-10, 0, 0, 10], outputValues: [0, 10] }),
    rasterStep('clip', { step: 'remap' }, 'Clip', { extent }),
    rasterStep('stretch', { step: 'clip' }, 'Stretch', { min: 0, max: 1, statistics }),
    rasterStep('bands', { step: 'stretch' }, 'BandArithmetic', { method: 1, bandIds: [2, 1] }),
  ] };
  const result = compileRftFusion({ workflow, contracts: { inputs: { source },
    steps: { remap: source, clip: clipped, stretch: clipped, bands: { ...clipped, bands: 1 } } } });
  assert.equal(result.groups.length, 1);
  assert.equal(result.eliminatedIntermediateRasters, 3);
  assert.equal(result.estimatedSavedBytes, 224);
  const { template, sha256 } = result.groups[0];
  const stretch = template.arguments.Raster;
  const clip = stretch.arguments.Raster;
  const remap = clip.arguments.Raster;
  assert.deepEqual([template, stretch, clip, remap].map(node => node.function.type),
    ['BandArithmeticFunction', 'StretchFunction', 'ClipFunction', 'RemapFunction']);
  assert.equal(template.arguments.BandIndexes.value, '2 1');
  assert.deepEqual(JSON.parse(stretch.arguments.Statistics.value), statistics);
  assert.deepEqual(clip.arguments.ClippingGeometry.value, { xmin: 1, ymin: 1, xmax: 4, ymax: 3 });
  assert.deepEqual(JSON.parse(remap.arguments.InputRanges.value), [-10, 0, 0, 10]);
  assert.deepEqual(JSON.parse(remap.arguments.OutputValues.value), [0, 10]);
  assert.ok(validateRftTemplate(template, sha256));
});

test('RFT keeps unsupported GP, intermediate exports and incompatible grids on the sequential path', () => {
  const upstream = arithmetic('upstream', { input: 'source' });
  const downstream = arithmetic('downstream', { step: 'upstream' });
  const focal = { id: 'focal', tool: 'FocalStatistics_sa', parameters: [{ step: 'upstream' }], output: 'focal.tif' };
  const contracts = { inputs: { source: grid() }, steps: {
    upstream: grid(), downstream: grid(), focal: grid(), after: grid(), last: grid(),
  } };
  const workflow = { inputs: { source: 'base.tif' }, steps: [
    upstream, focal, arithmetic('after', { step: 'focal' }), arithmetic('last', { step: 'after' }),
  ] };
  const mixed = compileRftFusion({ workflow, contracts });
  assert.deepEqual(mixed.sequentialStepIds, ['upstream', 'focal']);
  assert.deepEqual(mixed.groups.map(group => group.steps), [['after', 'last']]);
  assert.deepEqual(mixed.groups[0].bindings, [{ name: 'Raster', source: { step: 'focal' } }]);
  assert.deepEqual(mixed.fallback.workflow, workflow);
  assert.match(mixed.fallback.reasons.find(item => item.step === 'focal').reason, /no exact raster-function mapping/);

  const pair = { inputs: workflow.inputs, steps: [upstream, downstream] };
  for (const candidate of [{ ...pair, outputs: ['upstream'] }, { ...pair, steps: [...pair.steps, focal] }]) {
    const result = compileRftFusion({ workflow: candidate, contracts });
    assert.equal(result.mode, 'sequential_gp');
    assert.deepEqual(result.sequentialStepIds, candidate.steps.map(step => step.id));
  }
  const masked = compileRftFusion({ workflow: pair, contracts: { ...contracts,
    steps: { ...contracts.steps, downstream: grid({ mask: 'mask.tif' }) } } });
  assert.deepEqual(masked.groups, []);
  assert.match(masked.fallback.reasons[0].reason, /mask/);
  assert.deepEqual(masked.fallback.workflow, pair);
});

test('raster bounds use output resolution, sample bits, bands and destination free space', () => {
  const plan = rasterPlan({
    input: { extent: [0, 0, 100, 50], cellSize: 1, bands: 3, dataType: 'U4' }, output: { cellSize: [2, 5] },
  });
  const allowed = explainSpatialPlan({ ...plan, outputVolumeFreeBytes: 6563 });
  assert.deepEqual(allowed.basis, { rows: 10, columns: 50, bands: 3, bitsPerSample: 4, format: 'uncompressed_raster' });
  assert.deepEqual([allowed.minBytes, allowed.maxBytes, allowed.estimatedPeakBytes], [750, 2100, 5250]);
  assert.equal(allowed.blocked, false);
  const blocked = explainSpatialPlan({ ...plan, outputVolumeFreeBytes: 6562 });
  assert.equal(blocked.blocked, true);
  assert.equal(blocked.code, 'DANGEROUS_OUTPUT_SIZE');
  assert.match(blocked.reasons[0].reason, /80%/);

  const explicit = explainSpatialPlan(rasterPlan({ output: { extent: [0, 0, 5, 7], rows: 7, columns: 5 } }));
  assert.deepEqual([explicit.basis.rows, explicit.basis.columns, explicit.minBytes], [7, 5, 35]);
});

test('both output types block above 10 GiB, classify above 50 GiB and bound large spatial products', () => {
  const vector = count => ({ kind: 'vector', input: { featureCount: count, maxVertices: 400, attributeBytes: 64 } });
  for (const [plan, risk] of [
    [rasterPlan({ input: { rows: 18000, columns: 18000, bands: 2, dataType: 'C128' } }), 'high'],
    [rasterPlan({ input: { rows: 22000, columns: 22000, bands: 6, dataType: 'C128' } }), 'critical'],
    [vector(1_000_000), 'high'], [vector(5_000_000), 'critical'],
  ]) {
    const result = explainSpatialPlan(plan);
    assert.ok(result.maxBytes > (risk === 'high' ? 10 : 50) * GiB);
    if (risk === 'high') assert.ok(result.maxBytes <= 50 * GiB);
    assert.ok(result.minBytes <= result.maxBytes && result.estimatedPeakBytes >= result.maxBytes);
    assert.equal(result.blocked, true);
    assert.equal(result.riskLevel, risk);
    assert.equal(result.code, 'DANGEROUS_OUTPUT_SIZE');
  }
  const cells = explainSpatialPlan(rasterPlan({ input: { rows: 50000, columns: 20001, bands: 1, dataType: 'U1' } }));
  assert.ok(cells.maxBytes < 10 * GiB);
  assert.equal(cells.code, 'DANGEROUS_OUTPUT_SIZE');
  assert.match(cells.reasons[0].reason, /one billion cells/);

  const overlay = { kind: 'vector', operator: 'analysis.Intersect', input: { featureCount: 20, maxVertices: 12, attributeBytes: 32 },
    otherInputs: [{ featureCount: 30, maxVertices: 8, attributeBytes: 24 }], output: { minFeatureCount: 2, meanVertices: 5 } };
  const result = explainSpatialPlan({ ...overlay, outputVolumeFreeBytes: 1_545_000 });
  assert.deepEqual(result.basis, { minFeatureCount: 2, maxFeatureCount: 600, candidateCount: 600, maximumVertices: 20, attributeBytes: 56 });
  assert.deepEqual([result.minBytes, result.maxBytes, result.estimatedPeakBytes, result.blocked], [336, 494400, 1236000, false]);
  assert.equal(explainSpatialPlan({ ...overlay, outputVolumeFreeBytes: 1_544_999 }).code, 'DANGEROUS_OUTPUT_SIZE');
  const fanout = explainSpatialPlan({ ...overlay, input: { ...overlay.input, featureCount: 10001 },
    otherInputs: [{ ...overlay.otherInputs[0], featureCount: 1000 }] });
  assert.ok(fanout.maxBytes < 10 * GiB);
  assert.equal(fanout.code, 'DANGEROUS_OUTPUT_SIZE');
  assert.match(fanout.reasons[0].reason, /potential feature combinations/);
});

test('spatial envelope distinguishes geodesic measurements and horizontal and vertical datum requirements', () => {
  const buffer = { operator: 'Buffer_analysis', crs: 'EPSG:4326', linearUnit: 'Meters' };
  for (const measurementMethod of ['GEODESIC', 'PLANAR']) {
    const result = validateSpatialEnvelope({ ...buffer, measurementMethod });
    assert.equal(result.allowed, true);
    assert.equal(result.effectiveMeasurementMethod, 'GEODESIC');
  }
  const projected = validateSpatialEnvelope({ ...buffer, measurementMethod: 'PLANAR', targetCrs: 32650 });
  assert.equal(projected.allowed, true);
  assert.equal(projected.effectiveMeasurementMethod, 'PLANAR');

  const nad27 = { operator: 'management.Project', crs: 4267, targetCrs: 4326 };
  const near3d = { operator: 'Near3D_3d', crs: 26918, linearUnit: 'meters' };
  const vertical = { ...near3d, verticalDatum: 'NAVD88' };
  const otherVertical = { ...vertical, targetCrs: { wkid: 26918, type: 'projected', verticalDatum: 'NGVD29' } };
  for (const [envelope, code] of [
    [{ ...buffer, operator: 'PlanarArea', measurementMethod: 'PLANAR' }, 'INCOMPATIBLE_SPATIAL_MEASUREMENT'],
    [{ ...buffer, crs: 'EPSG:999999' }, 'UNKNOWN_CRS'],
    [{ ...buffer, linearUnit: 'degrees' }, 'LINEAR_UNIT_REQUIRED'],
    [nad27, 'DATUM_TRANSFORMATION_REQUIRED'],
    [near3d, 'VERTICAL_DATUM_REQUIRED'],
    [otherVertical, 'VERTICAL_TRANSFORMATION_REQUIRED'],
  ]) {
    const result = explainSpatialPlan(rasterPlan({ envelope }));
    assert.equal(result.blocked, true);
    assert.equal(result.code, code);
    assert.equal(result.spatialEnvelope.code, code);
  }
  assert.equal(validateSpatialEnvelope({ ...nad27, datumTransformation: 'NAD_1927_To_WGS_1984_4' }).allowed, true);
  assert.equal(validateSpatialEnvelope(vertical).allowed, true);
  assert.equal(validateSpatialEnvelope({ ...otherVertical, verticalTransformation: 'NAVD88_To_NGVD29' }).allowed, true);
});

async function waitFor(read) {
  const deadline = performance.now() + 5000;
  do {
    const result = await read();
    if (result) return result;
    await delay(25);
  } while (performance.now() < deadline);
  assert.fail('Timed out waiting for an observed test condition');
}

test('Engine rejects a dangerous workflow at preparation and after a drop in free space before dispatch', { timeout: 15000 }, t => inScratch(async root => {
  const engine = new Engine(root, { installRoot: ROOT, config: {}, mounts: [] });
  try {
    const specPath = path.join(root, 'workflow.json');
    const outputPath = path.join(root, 'result.json');
    const source = path.join(root, 'source.tif');
    await fs.writeFile(source, 'Staged fixture');
    await fs.writeFile(specPath, JSON.stringify({ inputs: { source }, steps: [
      { id: 'copy', tool: 'CopyRaster_management', parameters: [{ input: 'source' }, { output: path.join(root, 'copy.tif') }] },
    ] }));
    const prepare = spatialPlan => engine.prepare({ capabilityId: 'worker.workflow', authorizationScope,
      arguments: { specPath, outputPath, spatialPlan } });
    await assert.rejects(prepare(rasterPlan({ outputVolumeFreeBytes: 1 })), { message: /^DANGEROUS_OUTPUT_SIZE:/ });
    const prepared = await prepare(rasterPlan());
    assert.equal(prepared.spatial_explain.blocked, false);
    const worker = t.mock.method(engine, 'worker', async () => assert.fail('Blocked workflow dispatched'));
    t.mock.method(fs, 'statfs', async () => ({ bavail: 1n, bsize: 1n }));
    const job = engine.start({ preparedId: prepared.preparedId, operationKey: 'volume-space-dropped' });
    const finished = await waitFor(() => !engine.active.size && !engine.queuedCount() && engine.get(job.id));
    assert.equal(worker.mock.callCount(), 0);
    assert.equal(finished.state, 'failed');
    assert.equal(finished.result.execution_status, 'rejected_before_execution');
    assert.match(finished.result.error, /^DANGEROUS_OUTPUT_SIZE:/);
    await assert.rejects(fs.access(outputPath), { code: 'ENOENT' });
  } finally { await engine.close(); }
}));

test('real MCP stdio discovers and calls both analysis capabilities through the daemon and Engine', { timeout: 20000 }, () => inScratch(async root => {
  const pipe = process.platform === 'win32' ? '\\\\.\\pipe\\ArcGISProAgent-wave4-' + randomUUID() : path.join(root, 'ipc');
  const paths = { installRoot: ROOT, workspaceRoot: root, stateDir: path.join(root, 'state'),
    configPath: path.join(root, 'config.json'), pipe };
  await fs.writeFile(paths.configPath, JSON.stringify({ node: process.execPath }));
  const env = { ...process.env, ARCGIS_PRO_AGENT_CONFIG: paths.configPath, ARCGIS_PRO_AGENT_PIPE: pipe,
    ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir, ARCGIS_PRO_AGENT_WORKSPACE_ROOT: root };
  delete env.ARCGIS_PRO_AGENT_MOUNTS;
  const daemon = spawn(process.execPath, [path.join(ROOT, 'src/daemon.mjs')], { env, windowsHide: true, stdio: 'ignore' });
  const exited = once(daemon, 'close');
  const transport = new StdioClientTransport({ command: process.execPath, args: [path.join(ROOT, 'src/mcp.mjs')], env, stderr: 'pipe' });
  const client = new Client({ name: 'wave4-analysis', version: '1' });
  const callDaemon = (action, args) => rpc(action, args, { paths, start: false });
  const callMcp = async (name, args) => {
    const result = await client.callTool({ name, arguments: args });
    assert.equal(Boolean(result.isError), false, JSON.stringify(result.content));
    return result.structuredContent;
  };
  try {
    const status = await waitFor(() => callDaemon('status').catch(error => {
      if (!['ENOENT', 'ECONNREFUSED', 'EBUSY'].includes(error.code)) throw error;
    }));
    assert.equal(status.pid, daemon.pid);
    await client.connect(transport);

    const plan = rasterPlan({ outputVolumeFreeBytes: 1 });
    const layout = { template: 'geological_atlas', purpose: 'map_insert', page: { width: 100, height: 100 },
      elements: [{ id: 'map', type: 'map_frame', bbox: { x: 95, y: 10, width: 10, height: 10 } }] };
    const explain = await callDaemon('explain_plan', { plan });
    const review = await callDaemon('carto_critic_review', { layout });
    assert.equal(explain.blocked, true);
    assert.equal(explain.code, 'DANGEROUS_OUTPUT_SIZE');
    assert.deepEqual(review.findings.map(({ code, target }) => [code, target]), [['PAGE_OVERFLOW', 'map']]);

    const catalog = await client.readResource({ uri: 'arcgis://capabilities/catalog' });
    const { capabilities } = JSON.parse(catalog.contents[0].text);
    for (const [capabilityId, args, expected] of [
      ['explain_plan', { plan }, explain], ['carto_critic_review', { layout }, review],
    ]) {
      assert.ok(capabilities.some(item => item.id === capabilityId));
      const description = await callMcp('describe_capability', { capabilityId });
      assert.equal(description.id, capabilityId);
      assert.equal(description.readOnly, true);
      assert.ok(Object.hasOwn(description.schema.properties, Object.keys(args)[0]));
      const receipt = await callMcp('read_capability', { capabilityId, arguments: args, authorizationScope });
      assert.equal(receipt.capabilityId, capabilityId);
      assert.equal(receipt.state, 'completed');
      assert.deepEqual(receipt.result.outputs, expected);
    }

    assert.deepEqual(await callDaemon('shutdown'), { stopped: true });
    assert.deepEqual(await exited, [0, null]);
  } finally {
    await client.close();
    if (daemon.exitCode === null && daemon.signalCode === null) daemon.kill();
    await exited;
  }
}));

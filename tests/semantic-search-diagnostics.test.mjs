import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Engine } from '../src/engine.mjs';
import { bindNamedGpParameters, compileGpArguments } from '../src/core/named_gp_params.mjs';
import { diagnoseError, RootCauseCircuitBreaker } from '../src/core/error_diagnostics.mjs';
import { searchVocabulary } from '../src/core/semantic_search.mjs';

const workspace = fileURLToPath(new URL('../src/core/', import.meta.url));
const authorizationScope = 'Wave 3 isolated GIS test';

async function fixture(t, options) {
  const parent = await fs.realpath(workspace);
  const root = await fs.mkdtemp(path.join(parent, '.wave3-search-'));
  const engine = new Engine(root, options);
  t.after(async () => {
    await engine.close();
    const actual = await fs.realpath(root);
    assert.equal(path.dirname(actual), parent);
    assert.match(path.basename(actual), /^\.wave3-search-/);
    await fs.rm(actual, { recursive: true, force: true });
  });
  return { engine, root };
}

test('offline FTS5 bilingual retrieval meets the Top-5 acceptance threshold across 100 queries', async t => {
  const { engine } = await fixture(t);
  const cases = JSON.parse(await fs.readFile(new URL('./fixtures/bilingual-search-eval-100.json', import.meta.url), 'utf8'));
  assert.equal(cases.length, 100);
  assert.equal(new Set(cases.map(item => item.query)).size, 100);
  assert.ok(searchVocabulary.offlineToolCount >= 200 && searchVocabulary.intentCount >= 80);
  const languages = {};
  const misses = [];
  for (const item of cases) {
    const result = engine.search(item.query, 5);
    assert.equal(result.searchEngine, 'fts5_bilingual_hybrid');
    assert.equal(result.installedToolCount, null);
    const found = result.ranked.map(hit => hit.id.toLowerCase());
    const hit = item.expected.some(tool => found.includes(tool.toLowerCase()));
    languages[item.language] ??= { hits: 0, total: 0 };
    languages[item.language].total++;
    if (hit) languages[item.language].hits++;
    else misses.push({ id: item.id, expected: item.expected, found });
  }
  assert.deepEqual(Object.fromEntries(Object.entries(languages).map(([language, { total }]) => [language, total])),
    { zh: 34, en: 33, mixed: 33 });
  t.diagnostic('Top-5 recall ' + (100 - misses.length) + '/100 ' + JSON.stringify(languages));
  if (misses.length) t.diagnostic('Misses ' + JSON.stringify(misses));
  assert.ok(misses.length <= 8, JSON.stringify(misses));
});

test('installed inventory merges with the offline catalog and live registry updates', async t => {
  const { engine } = await fixture(t);
  assert.ok(engine.search('河流缓冲区', 5).ranked.some(item => item.id === 'Buffer_analysis' && item.installed === null));
  engine.catalog = { tools: ['Buffer_analysis', 'RareOreInterpolation_Custom'] };
  const catalog = engine.search('rare ore interpolation custom', 5);
  assert.equal(catalog.installedToolCount, 2);
  assert.deepEqual(catalog.geoprocessing, ['RareOreInterpolation_Custom']);
  assert.equal(catalog.ranked[0].id, 'RareOreInterpolation_Custom');
  assert.equal(catalog.ranked[0].installed, true);
  assert.deepEqual(engine.search('Buffer').geoprocessing, ['Buffer_analysis']);
  engine.capabilities.register({ id: 'spectral_core_analyzer', description: 'Analyze reflectance from hyperspectral drill core' });
  assert.equal(engine.search('spectral_core_analyzer', 1).ranked[0].id, 'spectral_core_analyzer');
  assert.doesNotThrow(() => engine.search('" \\" OR title: * <@?'));
});

const metadata = [
  { name: 'radius', callIndex: 2, required: 'Optional', direction: 'Input', default: '20 Meters' },
  { name: 'in_features', callIndex: 0, required: 'Required', direction: 'Input' },
  { name: 'out_rows', callIndex: null, required: 'Derived', direction: 'Output' },
  { name: 'out_feature_class', callIndex: 1, required: 'Required', direction: 'Output' },
];

test('named binding uses callIndex, preserves positional requests and rejects ambiguous arguments', () => {
  const named = { in_features: 'survey.gdb/site', out_feature_class: 'workspace/buffer.shp' };
  const ordered = ['survey.gdb/site', 'workspace/buffer.shp', '20 Meters'];
  assert.deepEqual(bindNamedGpParameters(named, metadata), ordered);
  assert.deepEqual(compileGpArguments({ tool: 'Buffer_analysis', parameters: ordered }).parameters, ordered);
  assert.deepEqual(compileGpArguments({ tool: 'Buffer_analysis', parameters: ordered, namedParameters: named,
    parameterMetadata: { tool: 'analysis.Buffer', parameters: metadata } }).parameters, ordered);
  assert.throws(() => bindNamedGpParameters({ ...named, nonexistent: 1 }, metadata), /UNKNOWN_GP_PARAMETER/);
  assert.throws(() => bindNamedGpParameters({ ...named, out_rows: 4 }, metadata), /DERIVED_GP_PARAMETER/);
  assert.throws(() => bindNamedGpParameters({ in_features: named.in_features }, metadata), /MISSING_GP_PARAMETER/);
  assert.throws(() => bindNamedGpParameters({ ...named, out_feature_class: null }, metadata), /MISSING_GP_PARAMETER/);
  assert.throws(() => bindNamedGpParameters(named), /GP_PARAMETER_METADATA_REQUIRED/);
  assert.throws(() => bindNamedGpParameters(named, { tool: 'Merge_management', parameters: metadata }, 'Buffer_analysis'), /different tool/);
  assert.throws(() => compileGpArguments({ namedParameters: named, parameterMetadata: metadata, parameters: ['wrong'] }),
    /CONFLICTING_GP_PARAMETERS/);
});

test('Engine binds named worker and native GP before ACL, layer references and dispatch', async t => {
  const calls = [];
  const { engine, root } = await fixture(t, {
    invoke: async (_processId, request) => {
      if (request.action === 'ping') return { software: 'ArcGISPro', protocol: 'arcgis-pro-agent/v1', version: '0.4.2', features: ['typed_gp_args'] };
      if (request.action === 'inspect_context') return { fingerprint: 'frozen', state: { instanceHandle: '1:started', projectPath: path.join(root, 'mock.aprx') } };
      calls.push(request);
      return { executionStatus: 'succeeded', _bridge: { instanceHandle: '1:started' } };
    },
  });
  engine.catalog = { tools: ['Buffer_analysis'] };
  const input = path.join(root, 'source.csv'), output = path.join(root, 'buffer.shp');
  await fs.writeFile(input, 'id\n1\n');
  const workerCalls = [];
  engine.worker = async request => {
    workerCalls.push(request);
    return request.mode === 'describe' ? { execution_status: 'succeeded', tool: request.tool, parameters: metadata }
      : { execution_status: 'succeeded' };
  };
  const describe = await engine.readCapability({ capabilityId: 'worker.describe', arguments: { tool: 'Buffer_analysis' }, authorizationScope });
  assert.equal(describe.state, 'completed');
  const argumentsFor = (in_features, out_feature_class) => ({
    namedParameters: { in_features, out_feature_class }, outputPath: out_feature_class,
  });
  const worker = await engine.executeOperation({ capabilityId: 'worker.gp', operationKey: 'worker-named', authorizationScope,
    arguments: { tool: 'Buffer_analysis', ...argumentsFor(input, output) } });
  assert.equal(worker.state, 'completed');
  assert.deepEqual(workerCalls[1].parameters, [input, output, '20 Meters']);
  assert.equal(Object.hasOwn(workerCalls[1], 'parameterMetadata'), false);
  const native = await engine.executeOperation({ capabilityId: 'run_gp_generic', operationKey: 'native-named', authorizationScope,
    arguments: { processId: 1, toolName: 'analysis.Buffer', confirm: true, ...argumentsFor({ layerUri: 'sample' }, output) } });
  assert.equal(native.state, 'completed');
  assert.deepEqual(calls[0].parameters, [{ layerUri: 'sample' }, output, '20 Meters']);
  assert.deepEqual(calls[0].targetLayerUris, ['sample']);
  assert.equal(Object.hasOwn(calls[0], 'namedParameters'), false);
});

const lockError = 'ERROR 000464: Cannot get exclusive schema lock. Either being edited or in use by another application.';
const lockVariants = [{ sameProcessCursorOpen: true }, { externalLockOwner: true }, { readOnlyMount: true }];

test('diagnostic signals distinguish schema lock causes and preserve Esri semantics', () => {
  const causes = lockVariants.map(signals => diagnoseError(lockError, signals));
  assert.equal(new Set(causes.map(diagnosis => diagnosis.rootCauseId)).size, 3);
  assert.equal(diagnoseError(lockError).rootCauseId, 'schema_lock_unresolved');
  assert.ok(causes.every(diagnosis => diagnosis.signalMatched.startsWith('probe:')));
  assert.equal(diagnoseError('ERROR 000622: parameters invalid\nERROR 000628: parameter order mismatch').rootCauseId, 'gp_parameter_order_mismatch');
  assert.equal(diagnoseError('ERROR 000622: datum transformation required').rootCauseId, 'datum_transformation_required');
  assert.equal(diagnoseError('002041').rootCauseId, 'network_topology_dirty');
  assert.equal(diagnoseError('000816').rootCauseId, 'tool_invalid');
  const supported = ['000464', '000732', '000210', '000824', '000816', '000539', '001156', '000622', '000628',
    '002041', '000725', '000358', '999999', '000229', '000354', '000728', '000840', '000865', '000800',
    '000117', 'STALE_CONTEXT', 'RESOURCE_QUARANTINED', 'UNKNOWN_CRS', 'EMPTY_SELECTION', 'CAMEL_TAINT_VIOLATION'];
  for (const errorCode of supported) {
    const diagnosis = diagnoseError(errorCode);
    assert.equal(diagnosis.errorCode, errorCode);
    assert.ok(diagnosis.recommendedProbes.length && diagnosis.remediationSteps.length);
    assert.equal(typeof diagnosis.retryable, 'boolean');
    assert.equal(typeof diagnosis.requiresHumanDecision, 'boolean');
  }
});

test('root-cause circuit opens on the third repeated cause without tripping other causes or scopes', () => {
  const breaker = new RootCauseCircuitBreaker();
  const [cursor, external, readOnly] = lockVariants.map(signals => diagnoseError(lockError, signals));
  for (const item of [cursor, external, readOnly, cursor, external]) {
    assert.equal(breaker.recordFailure('mine', item).circuitOpen, false);
  }
  const blocked = breaker.recordFailure('mine', cursor);
  assert.equal(blocked.circuitOpen, true);
  assert.equal(blocked.consecutiveFailures, 3);
  assert.equal(blocked.inputRequired.kind, 'human_decision');
  assert.equal(blocked.inputRequired.rootCauseId, cursor.rootCauseId);
  assert.deepEqual(blocked.inputRequired.recommendedProbes, cursor.recommendedProbes);
  assert.equal(breaker.status('mine', external).circuitOpen, false);
  assert.equal(breaker.status('other', cursor).circuitOpen, false);
  breaker.recordSuccess('mine', cursor.rootCauseId);
  assert.equal(breaker.status('mine', cursor).consecutiveFailures, 0);
  assert.equal(breaker.status('mine', external).consecutiveFailures, 2);
});

test('Engine attaches diagnosis without erasing the backend error and gates repeat dispatch', async t => {
  const { engine, root } = await fixture(t);
  const input = path.join(root, 'owned.csv');
  await fs.writeFile(input, 'x\n1\n');
  let dispatches = 0;
  engine.worker = async () => {
    dispatches++;
    return { execution_status: 'failed', error: lockError, diagnosticSignals: lockVariants[0] };
  };
  const request = { capabilityId: 'worker.gp', authorizationScope,
    arguments: { tool: 'GetCount_management', executionMode: 'query', parameters: [input] } };
  for (let attempt = 1; attempt <= 3; attempt++) {
    const response = await engine.executeOperation({ ...request, operationKey: 'locking-' + attempt });
    assert.equal(response.result.outputs.error, lockError);
    assert.equal(response.result.diagnosis.rootCauseId, 'schema_lock_same_process_cursor');
    assert.equal(response.result.circuitOpen, attempt === 3);
  }
  const blocked = await engine.executeOperation({ ...request, operationKey: 'locking-fourth' });
  assert.equal(blocked.result.circuitOpen, true);
  assert.match(blocked.result.error, /ROOT_CAUSE_CIRCUIT_OPEN/);
  assert.equal(dispatches, 3);
  const classification = await engine.readCapability({ capabilityId: 'diagnose_error', authorizationScope,
    arguments: { error: lockError, signals: lockVariants[0], scopeKey: authorizationScope } });
  assert.equal(classification.result.outputs.inputRequired.reason, 'repeated_root_cause');
});

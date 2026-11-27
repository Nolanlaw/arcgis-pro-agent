import test from 'node:test';
import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { ArtifactStore } from '../src/core/artifact_store.mjs';
import { Engine } from '../src/engine.mjs';
import { resolveRuntimePaths, rpc } from '../src/client.mjs';

const execute = promisify(execFile);
const repo = fileURLToPath(new URL('../', import.meta.url));
const configPath = path.join(repo, 'config.local.json');
const scope = 'Wave 3 isolated CodeAct fixture';
const windows = { skip: process.platform !== 'win32', timeout: 360000 };
const quoted = JSON.stringify;

async function workspace(t) {
  const parent = await fs.realpath(path.join(repo, 'src', 'core'));
  const root = await fs.mkdtemp(path.join(parent, '.wave3-camel-'));
  const cleanups = [];
  t.after(async () => {
    for (const stop of cleanups.reverse()) await stop();
    const actual = await fs.realpath(root);
    assert.equal(path.dirname(actual), parent);
    assert.match(path.basename(actual), /^\.wave3-camel-/);
    await fs.rm(actual, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 });
  });
  return { root, cleanups };
}

function engineFor({ root, cleanups }, codeAct = {}) {
  const engine = new Engine(root, { installRoot: repo, configPath, stateDir: path.join(root, 'engine-state'), codeAct });
  cleanups.push(() => engine.close());
  let index = 0;
  return {
    engine,
    run: async (code, options) => {
      let res = await engine.executeGisCode({
        code, ...options, authorizationScope: scope, operationKey: 'wave3-case-' + ++index, waitMs: 60000,
      });
      const deadline = Date.now() + 180000;
      while (['queued', 'running', 'cancel_requested'].includes(res.state) && Date.now() < deadline) {
        await delay(100);
        res = engine.get(res.jobId ?? res.id);
      }
      return res;
    },
  };
}

async function exited(pid) {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { process.kill(pid, 0); }
    catch (error) {
      if (error.code === 'ESRCH') return;
      throw error;
    }
    await delay(25);
  }
  assert.fail('Process still present after shutdown: ' + pid);
}

function checkIsolation(isolation) {
  assert.equal(isolation.isolationMechanism, 'windows_job_object');
  assert.equal(isolation.activeProcessLimit, 1);
  assert.notEqual(isolation.launcherPid, isolation.pid);
  assert.deepEqual(isolation.environmentKeys.map(key => key.toUpperCase()), ['SYSTEMROOT']);
  assert.equal(isolation.arcpyLoaded, false);
  assert.equal(isolation.arcpyAvailable, false);
  assert.equal(isolation.socketExtensionAvailable, false);
  assert.ok(['windows_appcontainer', 'windows_restricted_job_object'].includes(isolation.identity));
  if (isolation.identity === 'windows_appcontainer') {
    assert.equal(isolation.networkCapabilityCount, 0);
    assert.equal(isolation.appContainerFallbackReason, undefined);
  } else {
    assert.match(isolation.appContainerFallbackReason, /^AppContainer launch failed:/);
    assert.equal(isolation.networkCapabilityCount, undefined);
  }
}

test('CodeAct rejects forbidden Python shapes inside the real compute process', windows, async t => {
  const fixture = await workspace(t);
  const { run } = engineFor(fixture);
  const sentinel = path.join(fixture.root, 'sentinel.txt');
  await fs.writeFile(sentinel, 'owned fixture');
  const attacks = [
    ['OS import', 'import os'],
    ['process import', 'import subprocess'],
    ['ArcPy import', 'import arcpy'],
    ['socket import', 'import socket'],
    ['explicit importer', "__import__('os')"],
    ['class reflection', '().__class__.__base__.__subclasses__()'],
    ['getattr reflection', "getattr(1, '__class__')"],
    ['eval', "eval('2 + 2')"],
    ['exec', "exec('x = 4')"],
    ['file read', 'open(' + quoted(sentinel) + ', "r")'],
    ['file write', 'open(' + quoted(sentinel) + ', "w")'],
    ['three-argument type', 'type("Example", (), {})'],
    ['global inspection', 'globals()'],
    ['unapproved from import', 'from pathlib import Path'],
  ];
  for (const [label, code] of attacks) {
    await t.test(label, async () => {
      const job = await run(code);
      assert.equal(job.state, 'failed');
      assert.equal(job.result.outputs.errorCode, 'CAMEL_AST_REJECTED');
      checkIsolation(job.result.outputs.isolation);
      assert.deepEqual(job.result.outputs.stepTrace, []);
    });
  }
  assert.equal(await fs.readFile(sentinel, 'utf8'), 'owned fixture');
  t.diagnostic(attacks.length + '/' + attacks.length + ' forbidden Python shapes rejected by the live compute process');
});

test('dummy credential and proxy variables are filtered, with an enforceable strict policy', windows, async t => {
  const { engine, run } = engineFor(await workspace(t));
  const dummyName = 'ARCGIS_CODEACT_FIXTURE_API_TOKEN';
  process.env[dummyName] = 'codeact-owned-test-value';
  const proxyKey = 'HTTPS_PROXY';
  const hadProxy = Object.hasOwn(process.env, proxyKey);
  // Use a fixture-specific proxy variable rather than reading the real proxy.
  const fixtureProxy = 'ARCGIS_CODEACT_FIXTURE_HTTPS_PROXY';
  process.env[fixtureProxy] = 'http://test.invalid';
  try {
    const job = await run('from statistics import mean\ngis.emit_result({"mean": mean([3, 7])})');
    assert.equal(job.state, 'completed', JSON.stringify(job.result));
    const isolation = job.result.outputs.isolation;
    checkIsolation(isolation);
    if (hadProxy) assert.ok(!isolation.environmentKeys.includes(proxyKey));
    t.diagnostic('Observed isolation ' + isolation.identity + (isolation.appContainerFallbackReason ? ' (' + isolation.appContainerFallbackReason + ')' : ''));
    const [handle] = job.result.outputs.artifactHandles;
    const stored = JSON.parse(await new ArtifactStore(engine.stateDir).read(handle.sha256));
    assert.deepEqual(stored.value, { mean: 5 });
    assert.ok(!JSON.stringify(job.result).includes(process.env[dummyName]));
    const strict = await run('gis.emit_result(1)', { strictAppContainer: true });
    if (isolation.identity === 'windows_appcontainer') {
      assert.equal(strict.state, 'completed');
      assert.equal(strict.result.outputs.isolation.identity, 'windows_appcontainer');
    } else {
      assert.equal(strict.state, 'failed');
      assert.equal(strict.result.outputs.errorCode, 'CAMEL_ISOLATION_UNAVAILABLE');
      assert.match(strict.result.outputs.error, /^AppContainer launch failed:/);
      assert.equal(strict.result.outputs.isolation, null);
      assert.equal(strict.result.outputs.artifactHandles.length, 0);
    }
  } finally {
    delete process.env[dummyName];
    delete process.env[fixtureProxy];
  }
});

test('CodeAct terminates both processes on timeout and enforces budgets and deployment disablement', windows, async t => {
  const { engine, run } = engineFor(await workspace(t));
  const timedOut = await run('while True:\n    pass', { timeoutMs: 2500 });
  assert.equal(timedOut.state, 'failed');
  assert.equal(timedOut.result.outputs.errorCode, 'CAMEL_TIMEOUT');
  const { launcherPid, pid } = timedOut.result.outputs.isolation;
  await Promise.all([exited(launcherPid), exited(pid)]);
  assert.deepEqual((await fs.readdir(engine.stateDir)).filter(name => name.startsWith('codeact-')), []);
  const steps = await run('gis.record_step("one")\ngis.record_step("two")', { maxSteps: 1 });
  assert.equal(steps.result.outputs.errorCode, 'CAMEL_STEP_LIMIT');
  assert.equal(steps.result.outputs.summary.steps, 1);
  const bytes = await run('gis.emit_result("x" * 6000)', { maxOutputBytes: 1024 });
  assert.equal(bytes.result.outputs.errorCode, 'CAMEL_OUTPUT_LIMIT');
  assert.deepEqual(bytes.result.outputs.artifactHandles, []);

  const disabled = engineFor(await workspace(t), { enabled: false });
  const byOption = await disabled.run('gis.emit_result("no dispatch")');
  assert.equal(byOption.result.outputs.errorCode, 'CAMEL_DISABLED');
  assert.equal(byOption.result.outputs.isolation, null);
  const key = 'ARCGIS_PRO_AGENT_ENABLE_CODEACT', previous = process.env[key];
  process.env[key] = 'false';
  try {
    const byEnvironment = await run('gis.emit_result("also disabled")');
    assert.equal(byEnvironment.result.outputs.errorCode, 'CAMEL_DISABLED');
    assert.equal(byEnvironment.result.outputs.isolation, null);
  } finally {
    if (previous === undefined) delete process.env[key];
    else process.env[key] = previous;
  }
});

const seed = [
  'import arcpy, json, sys',
  'from pathlib import Path',
  'root = Path(sys.argv[1])',
  'gdb = str(arcpy.management.CreateFileGDB(str(root), "fixture.gdb")[0])',
  'sr = arcpy.SpatialReference(3857)',
  'stations = str(arcpy.management.CreateFeatureclass(gdb, "stations", "POINT", spatial_reference=sr)[0])',
  'boundary = str(arcpy.management.CreateFeatureclass(gdb, "boundary", "POLYGON", spatial_reference=sr)[0])',
  'arcpy.management.AddField(stations, "label", "TEXT", field_length=32)',
  'arcpy.management.AddField(stations, "reading", "LONG")',
  'with arcpy.da.InsertCursor(stations, ["SHAPE@XY", "label", "reading"]) as cursor:',
  '    cursor.insertRow(((0, 0), "buffered", 7))',
  '    cursor.insertRow(((30, 0), "north", 13))',
  'points = [(-8, -12), (44, -12), (44, 12), (-8, 12), (-8, -12)]',
  'with arcpy.da.InsertCursor(boundary, ["SHAPE@"]) as cursor:',
  '    cursor.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(x, y) for x, y in points]), sr)])',
  'print(json.dumps({"gdb": gdb, "stations": stations, "boundary": boundary, "product": arcpy.ProductInfo()}))',
].join('\n');

async function nativeFixture(root) {
  const { proPython } = JSON.parse(await fs.readFile(configPath, 'utf8'));
  const { stdout } = await execute(proPython, ['-B', '-X', 'utf8', '-c', seed, root], {
    windowsHide: true, timeout: 90000, env: { ...process.env, TEMP: root, TMP: root },
  });
  return { ...JSON.parse(stdout.trim().split(/\r?\n/).at(-1)), proPython };
}

test('live ArcPy attribute text is tainted through formatting, conversion and sensitive GIS slots', windows, async t => {
  const fixture = await workspace(t);
  const data = await nativeFixture(fixture.root);
  const { engine, run } = engineFor(fixture);
  const target = path.join(data.gdb, 'buffered');
  const header = 'sample = gis.read_table_sample(' + quoted(data.stations) + ', ["label", "reading"], 2)\n'
    + 'data = sample["rows"][0]["label"]\n'
    + 'output_dir = ' + quoted(data.gdb + path.sep) + '\n';
  const tests = [
    ['outputPath', 'gis.gp("CopyFeatures_management", [' + quoted(data.stations) + ', ' + quoted(target) + '], outputPath=f"{output_dir}{data}")'],
    ['tool', 'gis.gp(tool=str(data) + "_management", parameters=[' + quoted(data.stations) + '])'],
    ['authorizationScope', 'gis.gp("GetCount_management", [' + quoted(data.stations) + '], authorizationScope="approved-" + data)'],
    ['implicit control', 'if data:\n    gis.gp("GetCount_management", [' + quoted(data.stations) + '])'],
  ];
  for (const [name, code] of tests) {
    await t.test(name, async () => {
      const job = await run(header + code, {
        inputPaths: [data.stations], outputPaths: [target], allowedTools: ['CopyFeatures_management', 'GetCount_management'],
      });
      assert.equal(job.state, 'failed', JSON.stringify(job.result));
      assert.equal(job.result.outputs.errorCode, 'CAMEL_TAINT_VIOLATION');
      assert.equal(job.result.diagnosis.rootCauseId, 'untrusted_data_in_gis_control');
      assert.deepEqual(job.result.outputs.stepTrace.map(step => [step.method, step.status]),
        [['read_table_sample', 'succeeded'], ['gp', 'failed']]);
      assert.equal((await engine.progress(job.id)).events.some(event => event.state === 'codeact_gp_dispatch'), false);
      assert.deepEqual(job.result.outputs.datasets, []);
    });
  }
  const report = await run(header + 'total = sum(row["reading"] for row in sample["rows"])\n'
    + 'gis.emit_result({"total": total, "labels": sorted(row["label"] for row in sample["rows"])})',
    { inputPaths: [data.stations] });
  assert.equal(report.state, 'completed', JSON.stringify(report.result));
  const [handle] = report.result.outputs.artifactHandles;
  const artifact = JSON.parse(await new ArtifactStore(engine.stateDir).read(handle.sha256));
  assert.equal(artifact.dataTrust, 'untrusted_data');
  assert.deepEqual(artifact.value, { total: 20, labels: ['buffered', 'north'] });
});

async function withMcp(root, action) {
  const stateDir = path.join(root, 'mcp-state');
  const paths = resolveRuntimePaths(repo, { configPath, workspaceRoot: root, stateDir });
  const env = { ...process.env, ARCGIS_PRO_AGENT_CONFIG: configPath, ARCGIS_PRO_AGENT_STATE_DIR: stateDir,
    ARCGIS_PRO_AGENT_WORKSPACE_ROOT: root, ARCGIS_PRO_AGENT_PIPE: paths.pipe, TEMP: root, TMP: root };
  const daemon = spawn(process.execPath, [path.join(repo, 'src', 'daemon.mjs')], { windowsHide: true, env, stdio: 'ignore' });
  daemon.on('error', () => {}); // Readiness and clean exit are asserted below.
  const closed = new Promise(resolve => daemon.once('close', resolve));
  const request = (name, args) => rpc(name, args, { paths, start: false });
  const client = new Client({ name: 'codeact-e2e-test', version: '1.0.0' });
  try {
    let status;
    for (let attempt = 0; attempt < 60 && !status; attempt++) {
      status = await request('status', {}).catch(() => null);
      if (!status) await delay(30);
    }
    assert.equal(status?.pid, daemon.pid);
    await client.connect(new StdioClientTransport({ command: process.execPath, args: [path.join(repo, 'src', 'mcp.mjs')], env, stderr: 'pipe' }));
    return await action(client, request, stateDir);
  } finally {
    await client.close();
    try {
      assert.deepEqual(await request('shutdown', {}), { stopped: true });
    } catch (error) {
      daemon.kill();
      await closed;
      throw error;
    }
    assert.equal(await closed, 0);
    await exited(daemon.pid);
  }
}

test('one MCP operation runs ten installed ArcPy workflow steps and returns auditable artifacts', windows, async t => {
  const { root } = await workspace(t);
  const { proPython, product } = await nativeFixture(root);
  const stations = 'fixture.gdb/stations', boundary = 'fixture.gdb/boundary';
  const names = ['buffered', 'clipped', 'expanded', 'zones', 'parts', 'snapshot', 'edge', 'merged', 'final'];
  const outputs = names.map(name => 'fixture.gdb/' + name);
  const [buffered, clipped, expanded, zones, parts, snapshot, edge, merged, final] = outputs;
  const steps = [
    ['Buffer_analysis', [stations, buffered, '10 Meters'], buffered],
    ['Clip_analysis', [buffered, boundary, clipped], clipped],
    ['PairwiseBuffer_analysis', [clipped, expanded, '3 Meters'], expanded],
    ['Dissolve_management', [expanded, zones], zones],
    ['MultipartToSinglepart_management', [zones, parts], parts],
    ['CopyFeatures_management', [parts, snapshot], snapshot],
    ['PairwiseClip_analysis', [parts, boundary, edge], edge],
    ['Merge_management', [[snapshot, edge], merged], merged],
    ['Dissolve_management', [merged, final, null, null, 'SINGLE_PART'], final],
    ['GetCount_management', [final]],
  ];
  const operationKey = 'wave3-mcp-ten-spatial-steps';
  const references = [stations, boundary, ...outputs];
  const vars = new Map(references.map((value, index) => [value, ['stations', 'boundary', ...names][index]]));
  const python = value => Array.isArray(value) ? '[' + value.map(python).join(', ') + ']'
    : value === null ? 'None' : vars.get(value) ?? quoted(value);
  const code = [
    ...references.map(value => vars.get(value) + ' = ' + quoted(value)),
    ...steps.map(([tool, parameters, out], index) =>
      (index === steps.length - 1 ? 'count = ' : '') + 'gis.gp(' + quoted(tool) + ', ' + python(parameters) + (out ? ', ' + python(out) : '') + ')'),
    'check = gis.verify(final)',
    'gis.emit_result({"reportedCount": int(count["derivedValues"][0]["value"]), "observedCount": check["count"], "wkid": check["wkid"]})',
  ].join('\n');
  const arguments_ = {
    code, inputPaths: [stations, boundary], outputPaths: outputs, allowedTools: [...new Set(steps.map(([tool]) => tool))],
    timeoutMs: 120000,
  };
  const absoluteOutputs = outputs.map(output => path.resolve(root, output));
  await withMcp(root, async (client, request, stateDir) => {
    const mcpCall = { name: 'execute_operation', arguments: {
      capabilityId: 'execute_gis_code', arguments: arguments_, operationKey, authorizationScope: scope, waitMs: 60000,
    } };
    const description = await client.callTool({ name: 'describe_capability', arguments: { capabilityId: 'execute_gis_code' } });
    assert.equal(description.structuredContent.id, 'execute_gis_code');
    const reply = await client.callTool(mcpCall, { timeout: 120000 });
    assert.ok(!reply.isError, JSON.stringify(reply.content));
    let job = reply.structuredContent;
    if (!job.completedWithinWait && ['queued', 'running'].includes(job.state)) {
      const deadline = Date.now() + 180000;
      while (['queued', 'running'].includes(job.state) && Date.now() < deadline) {
        await delay(500);
        job = await request('get_job', { jobId: job.id ?? job.jobId });
      }
    }
    assert.equal(job.state, 'completed', JSON.stringify(job.result));
    const observed = job.result.outputs;
    checkIsolation(observed.isolation);
    assert.deepEqual(observed.summary, { steps: 12, succeededSteps: 12, datasetCount: 9, artifactCount: 1 });
    assert.deepEqual(observed.stepTrace.filter(step => step.method === 'gp').map(step => step.tool), steps.map(([tool]) => tool));
    assert.deepEqual(observed.datasets, absoluteOutputs);
    const [handle] = observed.artifactHandles;
    const artifact = await client.readResource({ uri: handle.uri });
    assert.deepEqual(JSON.parse(artifact.contents[0].text).value, { reportedCount: 2, observedCount: 2, wkid: 3857 });

    const events = await request('get_job_progress', { jobId: job.id });
    assert.equal(events.events.filter(event => event.state === 'codeact_gp_dispatch').length, 10);
    assert.equal(events.events.filter(event => event.state === 'codeact_step').length, 12);
    const receipt = JSON.parse(await fs.readFile(path.join(stateDir, 'receipts', job.id + '.json'), 'utf8'));
    assert.equal(receipt.operationKey, operationKey);
    assert.deepEqual(receipt.outputs.stepTrace, observed.stepTrace);
    const db = new DatabaseSync(path.join(stateDir, 'jobs.sqlite'), { readOnly: true });
    try {
      const recorded = JSON.parse(db.prepare('SELECT payload FROM operations WHERE id = ?').get(job.operation_id).payload);
      assert.equal(recorded.authorizationScope, scope);
      assert.deepEqual(recorded.args.outputPaths, outputs);
    } finally { db.close(); }
    const replay = await request('lookup_operation', { operationKey });
    assert.equal(replay.id, job.id);
    await Promise.all([exited(observed.isolation.pid), exited(observed.isolation.launcherPid)]);

    const perStep = steps.map(([tool, parameters, outputPath], index) => ({
      name: 'execute_operation', arguments: { capabilityId: 'worker.gp', authorizationScope: scope,
        operationKey: operationKey + '-' + (index + 1), waitMs: 60000,
        arguments: { tool, parameters, ...(outputPath ? { outputPath } : { executionMode: 'query' }) } },
    }));
    const sequentialBytes = perStep.reduce((bytes, call) => bytes + Buffer.byteLength(JSON.stringify(call)), 0);
    const combinedBytes = Buffer.byteLength(JSON.stringify(mcpCall));
    t.diagnostic('ArcPy product ' + product + ', 10 native GP actions in 1 execution round trip, request JSON '
      + combinedBytes + ' bytes vs ' + sequentialBytes + ' bytes for 10 sequential calls');
    assert.ok(combinedBytes < 0.85 * sequentialBytes);
  });
  const check = 'import arcpy, json, sys; print(json.dumps([arcpy.Exists(x) for x in sys.argv[1:]])); print(arcpy.management.GetCount(sys.argv[-1])[0])';
  const readback = await execute(proPython, ['-B', '-c', check, ...absoluteOutputs], { windowsHide: true, timeout: 90000,
    env: { ...process.env, TEMP: root, TMP: root } });
  const [exists, count] = readback.stdout.trim().split(/\r?\n/).slice(-2);
  assert.deepEqual(JSON.parse(exists), Array(9).fill(true));
  assert.equal(Number(count), 2);
});

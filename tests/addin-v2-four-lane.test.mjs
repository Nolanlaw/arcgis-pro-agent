import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import net from 'node:net';
import path from 'node:path';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { Engine } from '../src/engine.mjs';
import { negotiateConnectorHandshake, V1_PROTOCOL, V2_PROTOCOL } from '../src/core/protocol.mjs';
import { bridge } from '../vendor/arcgis-pro-mcp/bridge.mjs';

const run = promisify(execFile);
const root = fileURLToPath(new URL('../', import.meta.url));
const testRoot = path.join(root, 'work', 'addin-build', 'tests');
const dotnet = process.env.ARCGIS_TEST_DOTNET ?? path.join(process.env.LOCALAPPDATA ?? 'C:/Users/zhipe/AppData/Local', 'dotnet-sdk-local', 'dotnet.exe');
const proRoot = process.env.ARCGIS_TEST_PRO_ROOT ?? 'E:/ArcGIS/Pro37';
const windows = { skip: process.platform !== 'win32' };
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

async function fixture(t) {
  await fs.mkdir(testRoot, { recursive: true });
  const parent = await fs.realpath(testRoot);
  const directory = await fs.mkdtemp(path.join(parent, 'wave7-'));
  t.after(async () => {
    const absolute = await fs.realpath(directory);
    assert.equal(path.dirname(absolute), parent);
    assert(path.basename(absolute).startsWith('wave7-'));
    await fs.rm(absolute, { recursive: true, force: true, maxRetries: 4 });
  });
  return directory;
}

test('pack the real Pro 3.7 add-in and independently read both ZIP entries', windows, async t => {
  const directory = await fixture(t);
  const output = path.join(directory, 'LocalProConnector.esriAddinX');
  const buildArgs = ['scripts/build-addin.mjs', '--dotnet', dotnet, '--pro-root', proRoot, '--output', output];
  const { stdout } = await run(process.execPath, buildArgs, { cwd: root, timeout: 90000 });
  const build = JSON.parse(stdout);
  assert.deepEqual(build.compile, { exitCode: 0, warnings: 0, errors: 0 });
  assert.equal(build.targetFramework, 'net10.0-windows');
  assert.equal(build.desktopVersion, '3.7.0');
  assert.equal(build.sha256, sha256(await fs.readFile(output)));
  const { stdout: names } = await run('tar.exe', ['-tf', output], { windowsHide: true });
  const entries = names.trim().split(/\r?\n/);
  assert.deepEqual(entries, ['Config.daml', 'Install/ProConnector.dll']);
  for (const name of entries) {
    const { stdout: bytes } = await run('tar.exe', ['-xOf', output, name], { encoding: 'buffer', maxBuffer: 4 * 1024 * 1024, windowsHide: true });
    assert.equal(sha256(bytes), build.entries.find(entry => entry.name === name).sha256);
    for (const hostPath of [root, proRoot, path.dirname(dotnet), process.env.USERPROFILE].filter(Boolean)) {
      for (const spelling of [hostPath.replaceAll('\\', '/'), hostPath.replaceAll('/', '\\')]) {
        assert(!bytes.includes(Buffer.from(spelling, 'utf8')) && !bytes.includes(Buffer.from(spelling, 'utf16le')), `Private path in ${name}`);
      }
    }
    if (name.endsWith('.dll')) assert.equal(bytes.subarray(0, 2).toString('ascii'), 'MZ');
    else {
      const daml = bytes.toString('utf8');
      assert.match(daml, /\bversion="2\.0\.0" desktopVersion="3\.7\.0"/);
      assert.match(daml, /<dockPane id="LocalProConnector_AgentCompanionDockPane"/);
      assert.match(daml, /<content className="AgentCompanionDockPane"/);
      assert.match(daml, /<button refID="LocalProConnector_ShowAgentCompanionButton"/);
    }
  }
  const mismatch = path.join(directory, 'WrongTarget.esriAddinX');
  await assert.rejects(run(process.execPath, [...buildArgs, '--target', 'net8', '--output', mismatch], { cwd: root, timeout: 90000 }),
    error => error.code === 1 && /ProTarget=net8 requires ArcGIS Pro 3\.3–3\.6 reference assemblies/.test(error.stderr));
  await assert.rejects(fs.stat(mismatch), { code: 'ENOENT' });
  t.diagnostic(`Pro 3.7 / net10 ZIP ${build.bytes} bytes · SHA-256 ${build.sha256} · 0 warnings, 0 errors`);
});

test('build and probe UIA with both installed SDKs and desktop runtimes', windows, async t => {
  const directory = await fixture(t);
  const { stdout: installed } = await run(dotnet, ['--list-sdks'], { windowsHide: true });
  for (const major of [10, 8]) {
    const version = installed.split(/\r?\n/).filter(line => line.startsWith(`${major}.`)).at(-1)?.split(' ')[0];
    assert(version, `Missing .NET ${major} SDK`);
    const cwd = path.join(directory, `net${major}`);
    await fs.mkdir(cwd);
    await fs.writeFile(path.join(cwd, 'global.json'), JSON.stringify({ sdk: { version, rollForward: 'disable' } }));
    const { stdout: actual } = await run(dotnet, ['--version'], { cwd, windowsHide: true });
    assert.equal(actual.trim(), version);
    const output = path.join(cwd, 'out');
    const flags = major === 10 ? ['-r', 'win-x64', '--self-contained', 'false', '-p:RestoreLockedMode=true'] :
      ['--source', 'https://api.nuget.org/v3/index.json', '-p:RestorePackagesPath=' + path.join(testRoot, 'net8-packages')];
    const { stdout } = await run(dotnet, ['build', path.join(root, 'src', 'uia-helper', 'UiaHelper.csproj'), '-c', 'Release',
      '-p:UiaTarget=net' + major, '--artifacts-path', path.join(cwd, 'artifacts'), '-o', output, '--disable-build-servers', '--nologo', ...flags],
    { cwd, timeout: 90000, windowsHide: true, env: { ...process.env, DOTNET_CLI_UI_LANGUAGE: 'en-US', DOTNET_NOLOGO: '1' } });
    assert.match(stdout, /\b0 Warning\(s\)/);
    assert.match(stdout, /\b0 Error\(s\)/);
    const { stdout: probe } = await run(dotnet, [path.join(output, 'ArcGISAgentUIA.dll'), '--probe'], { cwd, timeout: 10000, windowsHide: true });
    const ready = JSON.parse(probe);
    assert.equal(ready.status, 'ready');
    assert.equal(ready.architecture, 'X64');
    assert.match(ready.framework, new RegExp(`^\\.NET ${major}\\.`));
    assert(ready.features.includes('ui_capture') && ready.features.includes('ui_window_action'));
    t.diagnostic(`UIA SDK ${version} · ${ready.framework} · 0 warnings, 0 errors · ${probe.trim()}`);
  }
});

test('the real named pipe keeps control and reads below 100 ms during 1.5 s GP and a queued edit', windows, async t => {
  const pid = `wave7-${randomUUID()}`;
  const calls = [];
  const gpStarted = Promise.withResolvers();
  const editStarted = Promise.withResolvers();
  const releaseEdit = Promise.withResolvers();
  const server = net.createServer(socket => {
    socket.setEncoding('utf8');
    let buffer = '';
    const read = async chunk => {
      buffer += chunk;
      const end = buffer.indexOf('\n');
      if (end === -1) return;
      socket.off('data', read);
      const { action, requestId } = JSON.parse(buffer.slice(0, end));
      calls.push(action);
      if (action === 'run_gp_generic') { gpStarted.resolve(); await delay(1500); }
      if (action === 'set_visibility') { editStarted.resolve(); await releaseEdit.promise; }
      socket.end(JSON.stringify({ action, _bridge: { requestId } }) + '\n');
    };
    socket.on('data', read);
  });
  server.listen('\\\\.\\pipe\\CodexArcGISPro-' + pid);
  await once(server, 'listening');
  const pending = [];
  function request(action) {
    const started = performance.now();
    const result = bridge(pid, { action, requestId: randomUUID() }).then(reply => {
      assert.equal(reply.action, action);
      return [action, performance.now() - started];
    });
    pending.push(result);
    return result;
  }
  try {
    const gp = request('run_gp_generic');
    await gpStarted.promise;
    const edit = request('set_visibility');
    await editStarted.promise;
    const queuedEdit = request('rename_layer');
    const observed = await Promise.all(['ping', 'get_world_snapshot', 'inspect_context', 'query_features', 'dockpane_status'].map(request));
    assert(!calls.includes('rename_layer'), 'An edit overtook the serialized write queue');
    for (const [action, latency] of observed) assert(latency < 100, `${action} took ${latency.toFixed(2)} ms`);
    releaseEdit.resolve();
    assert((await edit)[1] < 1000 && (await queuedEdit)[1] < 1000, 'GP held the edit lane');
    const [, elapsed] = await gp;
    assert(elapsed >= 1400);
    t.diagnostic(`GP ${elapsed.toFixed(1)} ms · ${observed.map(([action, ms]) => `${action} ${ms.toFixed(1)} ms`).join(' · ')}`);
  } finally {
    releaseEdit.resolve();
    await Promise.allSettled(pending);
    await new Promise(resolve => server.close(resolve));
  }
});

const bitmap = ['four_lane_concurrency', 'resource_etag_events', 'world_snapshot_cache', 'predicate_spatial_query',
  'keyset_pagination', 'batch_cursor_edit', 'chained_edit_operation', 'patch_cim_rfc6902', 'diagnose_locks',
  'layout_extended_authoring', 'export_extended_formats', 'companion_dockpane'];

test('Engine sends v2 reads, compared patches, companion controls and layout writes and gates v1 parameters', windows, async t => {
  const directory = await fixture(t);
  const projectPath = path.join(directory, 'synthetic.aprx');
  const datasetPath = path.join(directory, 'staged.gdb');
  const picture = path.join(directory, 'symbol.png');
  await fs.mkdir(datasetPath);
  await fs.writeFile(picture, Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==', 'base64'));
  const addLayout = ['layout_add_scale_bar', 'layout_add_north_arrow', 'layout_add_picture', 'layout_add_table_frame'];
  const nativeActions = ['patch_cim', 'diagnose_locks', 'dockpane_control', 'dockpane_status', 'get_world_snapshot',
    'layout_add_text', 'layout_update_element', ...addLayout];
  const v2 = { software: 'ArcGISPro', protocol: V2_PROTOCOL, version: '2.0.0', connectorBuild: '2.0.0', instanceHandle: 'synthetic:1',
    legacyProtocol: V1_PROTOCOL, legacyVersion: '0.4.2', targetFramework: 'net10.0-windows', actions: nativeActions, features: bitmap };
  assert.equal(negotiateConnectorHandshake(v2, bitmap).compatible, true);
  const v1 = { software: 'ArcGISPro', protocol: V1_PROTOCOL, version: '0.4.2', actions: ['query_features'] };
  const requests = [];
  let handshake = v2;
  const engine = new Engine(directory, { config: {}, invoke: async (_pid, request) => {
    requests.push(request);
    if (request.action === 'ping') return handshake;
    if (request.action === 'inspect_context') return { fingerprint: 'snapshot', state: { instanceHandle: v2.instanceHandle, projectPath } };
    if (request.action === 'patch_cim' && request.expectedValues?.['/name'] === 'previous') throw Error('CIM_CONFLICT: /name');
    return { action: request.action, _bridge: { instanceHandle: v2.instanceHandle, requestId: request.requestId } };
  } });
  const intent = (capabilityId, args = {}) => ({ capabilityId, arguments: { processId: 42, ...args }, authorizationScope: 'synthetic Wave 7 verification' });
  const execute = (capabilityId, args) => engine.executeOperation({ ...intent(capabilityId, args), operationKey: randomUUID() });
  const envelope = { xmin: 1, ymin: 1, xmax: 6, ymax: 3 };
  const typography = { fontName: 'Arial', fontStyle: 'Bold Italic', color: '#1100FF', horizontalAlignment: 'Center' };
  const patch = { layerUri: 'layer:test', operations: [{ op: 'replace', path: '/name', value: 'new' }], expectedValues: { '/name': 'old' }, confirm: true };
  const query = { layerUri: 'layer:test', predicate: { op: 'and', children: [{ op: 'not', child: { op: 'is_null', field: 'name' } },
    { op: 'in', field: 'name', values: ["O'Reilly", 'other'] }] },
  spatialFilter: { envelope: { ...envelope, wkid: 4326 }, spatialRelationship: 'intersects' }, afterObjectId: '9007199254740993' };
  try {
    const reads = [['get_world_snapshot', {}], ['diagnose_locks', { datasetPath }], ['dockpane_status', {}], ['query_features', query]];
    requests.length = 0;
    for (const [action, args] of reads) assert.equal((await engine.readCapability(intent(action, args))).result.outputs.action, action);
    assert(!requests.some(request => request.action === 'inspect_context'), 'Fast reads invoked a full native context scan');
    assert.equal((await execute('dockpane_control', { command: 'pause', reason: 'Review' })).state, 'completed');
    assert.equal((await execute('dockpane_control', { command: 'resume' })).state, 'completed');
    assert.equal(engine.writeResourceKeys({ capabilityId: 'dockpane_control', args: { processId: 42 }, context: { state: { projectPath } } }).length, 0);

    assert.equal((await execute('patch_cim', patch)).state, 'completed');
    const compared = requests.findLast(request => request.action === 'patch_cim');
    assert.equal(compared.expectedFingerprint, undefined);
    assert.equal(compared.expectedProject, projectPath);
    assert.deepEqual(compared.expectedValues, patch.expectedValues);
    const conflict = await execute('patch_cim', { ...patch, expectedValues: { '/name': 'previous' } });
    assert.equal(conflict.state, 'failed');
    assert.equal(conflict.result.execution_status, 'rejected_before_execution');
    const layout = { layoutUri: 'layout:test', name: 'Example', envelope, confirm: true };
    for (const action of addLayout) {
      const args = action.endsWith('picture') ? { path: picture } : { mapFrameName: 'Map' };
      if (action.endsWith('table_frame')) args.tableUri = 'table:test';
      assert.equal((await execute(action, { ...layout, ...args })).state, 'completed');
    }
    const dynamic = '<dyn type="project" property="name"/>';
    assert.deepEqual((await engine.prepare(intent('layout_add_text', { ...layout, ...typography, text: dynamic }))).args.text, dynamic);
    assert.equal((await engine.prepare(intent('layout_update_element', { layoutUri: layout.layoutUri, elementName: 'Example', ...typography, confirm: true }))).args.fontStyle, 'Bold Italic');
    assert.equal((await engine.prepare(intent('export_layout', { layoutUri: layout.layoutUri, outputPath: path.join(directory, 'quick.jpg'), format: 'jpeg', preview: true }))).args.format, 'jpeg');
    assert.deepEqual((await engine.context({ processId: 42, mode: 'cached', includeCimDigests: false })).connector.features, bitmap);

    handshake = v1;
    assert.equal(negotiateConnectorHandshake(v1).compatible, true);
    for (const [action, args] of [['get_world_snapshot', {}], ['patch_cim', patch], ['dockpane_control', { command: 'pause' }], ['query_features', query]]) {
      const before = requests.length;
      await assert.rejects(engine.prepare(intent(action, args)), /CONNECTOR_UPGRADE_REQUIRED:.*install the current Pro Add-in/);
      assert.deepEqual(requests.slice(before).map(request => request.action), ['ping']);
    }
    const legacy = await engine.readCapability(intent('query_features', { layerUri: 'layer:test', filters: [{ field: 'a', operator: 'eq', value: 1 }] }));
    assert.equal(legacy.result.outputs.action, 'query_features');
  } finally { await engine.close(); }
});

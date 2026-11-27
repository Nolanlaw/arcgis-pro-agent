import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { DatabaseSync } from 'node:sqlite';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { ROOT, resolveRuntimePaths, rpc } from '../src/client.mjs';

const scratch = path.join(ROOT, 'work');
const modernProtocol = '2026-07-28';

async function fixture(t) {
  await fs.mkdir(scratch, { recursive: true });
  const root = await fs.mkdtemp(path.join(scratch, 'wave2-mcp-'));
  const paths = resolveRuntimePaths(ROOT, {
    workspaceRoot: path.join(root, 'data'), stateDir: path.join(root, 'state'), configPath: path.join(root, 'config.json'),
    pipe: process.platform === 'win32' ? '\\\\.\\pipe\\ArcGISProAgent-wave2-' + crypto.randomUUID() : path.join(root, 'ipc'),
  });
  let { proPython } = JSON.parse(await fs.readFile(path.join(ROOT, 'config.local.json'), 'utf8'));
  if (process.platform === 'win32') {
    try { proPython = execFileSync('py', ['-3', '-B', '-c', 'import sys; print(sys.executable)'],
      { encoding: 'utf8', windowsHide: true, timeout: 5000 }).trim(); }
    catch { /* Use the configured interpreter when the Windows launcher is absent. */ }
  }
  await fs.mkdir(paths.workspaceRoot);
  await fs.writeFile(paths.configPath, JSON.stringify({ node: process.execPath, proPython, workerPool: { mode: 'warm' } }));
  // Keep the wire/cancellation test independent of the ArcGIS license and startup time.
  // The separate mounted FileGDB case exercises the installed ArcPy in both pools.
  const shim = path.join(root, 'python-shim');
  await fs.mkdir(shim);
  await fs.writeFile(path.join(shim, 'arcpy.py'), [
    'from contextlib import nullcontext',
    'from pathlib import Path',
    'from types import SimpleNamespace',
    'env = SimpleNamespace()',
    'EnvManager = lambda **kwargs: nullcontext()',
    'ResetEnvironments = lambda: None',
    'management = SimpleNamespace(ClearWorkspaceCache=lambda: None)',
    'GetMessages = lambda *_: ""',
    'ListTools = lambda: ["GetCount_management"]',
    'GetParameterInfo = lambda _: [',
    '    SimpleNamespace(name="source", direction="Input", parameterType="Required", datatype="Table"),',
    '    SimpleNamespace(name="count", direction="Output", parameterType="Derived", datatype="Long"),',
    ']',
    'def GetCount_management(source):',
    '    rows = len(Path(source).read_text(encoding="utf-8").splitlines()) - 1',
    '    return SimpleNamespace(outputCount=1, getOutput=lambda _: rows, getMessages=lambda: "isolated ArcPy fixture")',
  ].join('\n'));
  const gate = path.join(paths.workspaceRoot, 'release-slow-job');
  const env = { ...process.env, ARCGIS_PRO_AGENT_CONFIG: paths.configPath, ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir,
    ARCGIS_PRO_AGENT_WORKSPACE_ROOT: paths.workspaceRoot, ARCGIS_PRO_AGENT_PIPE: paths.pipe,
    ARCGIS_PRO_AGENT_INLINE_BUDGET_BYTES: '4096', ARCGIS_PRO_AGENT_WORKER_POOL: 'warm',
    PYTHONPATH: shim };
  delete env.ARCGIS_PRO_AGENT_MOUNTS;
  const transport = new StdioClientTransport({ command: process.execPath, args: [path.join(ROOT, 'src/mcp.mjs')], stderr: 'pipe', env });
  const client = new Client({ name: 'wave2-contract', version: '1' }, { versionNegotiation: { mode: { pin: modernProtocol } } });
  const daemon = (action, args) => rpc(action, args, { paths, start: false });
  t.after(async () => {
    await fs.writeFile(gate, '').catch(() => {});
    await client.close();
    const status = await daemon('status').catch(error => {
      if (['ENOENT', 'ECONNREFUSED', 'EPIPE'].includes(error.code)) return null;
      throw error;
    });
    if (status) {
      await until(async () => {
        const value = await daemon('status');
        return value.activeJobs.length || value.queued ? null : value;
      });
      assert.deepEqual(await daemon('shutdown'), { stopped: true });
      await until(() => {
        try { process.kill(status.pid, 0); return null; }
        catch (error) { if (error.code === 'ESRCH') return true; throw error; }
      });
    }
    assert.equal(path.dirname(root), scratch);
    await fs.rm(root, { recursive: true, force: true });
  });
  await client.connect(transport);
  assert.equal(client.getNegotiatedProtocolVersion(), modernProtocol);
  return { client, transport, paths, gate, daemon };
}

async function until(read, timeout = 45000) {
  const expires = performance.now() + timeout;
  while (performance.now() < expires) {
    const value = await read();
    if (value) return value;
    await delay(35);
  }
  assert.fail('Timed out waiting for an observed test condition');
}

function body(response) {
  assert.ok(!response.isError, JSON.stringify(response.content));
  return response.structuredContent;
}

async function read(client, uri) {
  const result = await client.readResource({ uri });
  assert.equal(result.contents[0].uri, uri);
  assert.equal(result.contents[0].mimeType, 'application/json');
  return result.contents[0].text;
}

test('real 2026 stdio serves Tier 0, Tier 1, resources, prompts and artifact readback', { timeout: 155000 }, async t => {
  const { client, transport, paths, gate, daemon } = await fixture(t);
  const authorizationScope = 'isolated MCP wave 2 fixtures';
  const call = (name, args, options) => client.callTool({ name, arguments: { ...args, authorizationScope } }, options);
  const tools = (await client.listTools()).tools.map(tool => tool.name);
  assert.deepEqual(tools.sort(), ['discover_instances', 'inspect_context', 'search_capabilities', 'describe_capability',
    'prepare_operation', 'start_job', 'get_job', 'get_job_progress', 'lookup_operation', 'cancel_job',
    'reconcile_outcome', 'inspect_artifacts', 'restore_operation', 'read_capability', 'execute_operation'].sort());
  const listed = await client.listResources();
  assert.deepEqual(listed.resources.map(item => item.uri).sort(), ['arcgis://capabilities/catalog', 'arcgis://daemon/status']);
  const templates = await client.listResourceTemplates();
  assert.deepEqual(templates.resourceTemplates.map(item => item.uriTemplate).sort(),
    ['arcgis://artifacts/{artifactId}', 'arcgis://jobs/{jobId}']);
  const catalog = JSON.parse(await read(client, 'arcgis://capabilities/catalog'));
  assert.ok(catalog.capabilities.some(item => item.id === 'worker.gp'));
  assert.equal(catalog.installedToolCount, null);
  assert.equal(catalog.catalogStatus.state, 'missing');
  const status = JSON.parse(await read(client, 'arcgis://daemon/status'));
  assert.equal(status.mcpProtocol, modernProtocol);
  assert.equal(status.stateDir, paths.stateDir);
  assert.equal(status.workspaceRoot, paths.workspaceRoot);
  assert.equal(status.pid, (await daemon('status')).pid);
  const prompts = [['safe_reproject_and_verify', 'source', /transformation/],
    ['reconcile_quarantined_job', 'jobId', /reconcile_outcome/], ['geological_workflow_checklist', 'project', /vertical datum/]];
  assert.deepEqual((await client.listPrompts()).prompts.map(prompt => prompt.name).sort(), prompts.map(p => p[0]).sort());
  for (const [name, key, instruction] of prompts) {
    const result = await client.getPrompt({ name, arguments: { [key]: 'user supplied fixture' } });
    assert.match(result.messages[0].content.text, instruction);
    assert.match(result.messages[0].content.text, /user supplied fixture/);
  }
  const input = path.join(paths.workspaceRoot, 'rows.csv');
  await fs.writeFile(input, 'fid,name\n1,a\n2,b\n');
  const query = { tool: 'GetCount_management', parameters: ['rows.csv'], executionMode: 'query' };
  const quick = body(await call('read_capability', { capabilityId: 'worker.gp', arguments: query }));
  assert.equal(quick.state, 'completed');
  assert.equal(quick.result.outputs.worker.pool, 'warm');
  assert.equal(quick.result.outputs.toolMessages, 'isolated ArcPy fixture');
  assert.equal(Number(quick.result.outputs.derivedValues[0].value), 2);
  assert.equal(quick.result.input_evidence.tier, 'strict_sha256');
  const db = new DatabaseSync(path.join(paths.stateDir, 'jobs.sqlite'), { readOnly: true });
  try {
    assert.equal(db.prepare('SELECT count(*) AS count FROM jobs').get().count, 0);
    assert.equal(db.prepare('SELECT capability_id FROM read_audit WHERE id=?').get(quick.readId).capability_id, 'worker.gp');
  } finally { db.close(); }
  for (const args of [
    { capabilityId: 'worker.script', arguments: {} },
    { capabilityId: 'worker.gp', arguments: { ...query, executionMode: 'create' } },
    { capabilityId: 'worker.gp', arguments: { ...query, tool: 'Delete_management' } },
  ]) {
    const refused = await call('read_capability', args);
    assert.equal(refused.isError, true);
    assert.match(refused.content[0].text, /READ_ONLY_REQUIRED/);
  }

  const fast = { capabilityId: 'worker.gp', arguments: query, operationKey: 'short-query', waitMs: 15000 };
  const completed = body(await call('execute_operation', fast));
  assert.equal(completed.completedWithinWait, true);
  assert.equal(completed.state, 'completed');
  assert.equal(Number(completed.result.outputs.derivedValues[0].value), 2);
  const retrieved = JSON.parse(await read(client, 'arcgis://jobs/' + completed.jobId));
  assert.equal(retrieved.result.execution_status, 'succeeded');
  assert.equal(retrieved.id, completed.jobId);
  const retry = body(await call('execute_operation', { ...fast, waitMs: 0, arguments: {
    executionMode: 'query', parameters: ['rows.csv'], tool: query.tool,
  } }));
  assert.equal(retry.jobId, completed.jobId);
  const mismatch = await call('execute_operation', { ...fast, strictHash: true });
  assert.equal(mismatch.isError, true);
  assert.match(mismatch.content[0].text, /different content/);

  const script = path.join(paths.workspaceRoot, 'slow-fixture.py');
  const output = path.join(paths.workspaceRoot, 'one-write.txt');
  const payload = '矿层Aé'.repeat(5000);
  await fs.writeFile(script, [
    'from pathlib import Path',
    'from time import monotonic, sleep',
    'gate = Path(TASK["gate"])',
    'limit = monotonic() + 30',
    'while not gate.exists():',
    '    if monotonic() >= limit:',
    '        raise RuntimeError("test gate did not open")',
    '    sleep(0.025)',
    'with Path(TASK["outputPath"]).open("x", encoding="utf-8") as stream:',
    '    stream.write("one successful dispatch")',
    'RESULT = {"payload": "矿层Aé" * 5000}',
  ].join('\n'), 'utf8');
  const wireProgress = [];
  const onmessage = transport.onmessage;
  transport.onmessage = message => {
    if (message.method === 'notifications/progress') wireProgress.push(message.params);
    onmessage?.(message);
  };
  const callbacks = [];
  const slow = { capabilityId: 'worker.script', arguments: { scriptPath: script, gate, outputPath: output }, operationKey: 'slow-artifact', waitMs: 600 };
  const handle = body(await call('execute_operation', slow, { onprogress: event => callbacks.push(event) }));
  assert.equal(handle.completedWithinWait, false);
  assert.equal(handle.operationKey, 'slow-artifact');
  assert.match(handle.next, /Poll get_job/);
  assert.ok(wireProgress.length > 0 && callbacks.length > 0);
  assert.ok(wireProgress.every((notification, i) => !i || notification.progress > wireProgress[i - 1].progress));
  const countAtReturn = wireProgress.length;
  await fs.writeFile(gate, '');
  await until(async () => (await daemon('operation_wait_state', { operationKey: 'slow-artifact' }))?.state === 'completed');
  assert.equal(await fs.readFile(output, 'utf8'), 'one successful dispatch');
  await delay(120);
  assert.equal(wireProgress.length - countAtReturn, 0, 'MCP wire emitted a late progress notification');
  const artifactResult = await client.callTool({ name: 'get_job', arguments: { jobId: handle.jobId } });
  const summary = body(artifactResult);
  assert.equal(summary.state, 'completed');
  assert.ok(artifactResult.content[0].text.length < 600);
  assert.ok(!artifactResult.content[0].text.includes('矿层Aé'));
  assert.ok(!JSON.stringify(summary).includes('矿层Aé'));
  const artifact = summary.artifactHandle;
  const raw = await read(client, artifact.uri);
  assert.equal(Buffer.byteLength(raw), artifact.bytes);
  assert.equal(crypto.createHash('sha256').update(raw).digest('hex'), artifact.sha256);
  assert.equal(JSON.parse(raw).result.outputs.script_result.payload, payload);
  assert.equal(await fs.readFile(path.join(paths.stateDir, 'artifacts', artifact.sha256 + '.json'), 'utf8'), raw);
  const jobResource = JSON.parse(await read(client, 'arcgis://jobs/' + handle.jobId));
  assert.deepEqual(jobResource.artifactHandle, artifact);
  const resumed = body(await call('execute_operation', { ...slow, waitMs: 0 }));
  assert.equal(resumed.jobId, handle.jobId);
  assert.equal(resumed.completedWithinWait, true);
});

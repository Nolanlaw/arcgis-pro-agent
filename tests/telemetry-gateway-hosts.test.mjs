import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { promisify } from 'node:util';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { ROOT, resolveRuntimePaths, rpc } from '../src/client.mjs';
import { assertDiagnosticsSafe, exportDiagnosticsBundle, parseTraceparent, sanitizeDiagnostics } from '../src/core/telemetry.mjs';
import { startHttpGateway } from '../src/http_gateway.mjs';
import { hosts } from '../scripts/setup-hosts.mjs';

const run = promisify(execFile);
const benchDir = path.join(ROOT, 'work', 'bench-p4-1');
const traceId = '0123456789abcdef0123456789abcdef';
const externalSpan = 'abcdef0123456789';
const traceparent = `00-${traceId}-${externalSpan}-01`;
const dummyToken = 'fixture-gateway-credential-0123456789';
const nestedSecrets = {
  token: 'demo-token-value', password: 'demo-password-value', secret: 'demo-secret-value', apiKey: 'demo-api-value',
  authorization: 'demo-authorization-value', Cookie: 'demo-cookie-value', client_secret: 'demo-client-secret',
  'api%255Fkey': 'demo-encoded-key-value',
  messages: ['gho_unit-test-secret', 'sk-unit-test-secret', 'Bearer fixture-bearer-value', 'PWD=fixture-sde-pass',
    'postgresql://demo:fixture-db-pass@localhost/fixture', 'database;uid=fixture-db-user;pwd=demo',
    'C:\\Users\\PrivateFixtureName\\connection.sde', '/home/PrivateFixtureName/sample',
    'https://example.invalid/?api_key=fixture-encoded-key', 'Bearer%2520fixture-urlencoded-value',
    'eyJunitTest.aGVsbG8.ZHVtbXk', '-----BEGIN PRIVATE KEY-----'],
};
const secrets = [...Object.values(nestedSecrets).filter(value => typeof value === 'string'), ...nestedSecrets.messages];
const opaque = 'P3qNx1rU8ciRA5MhgB7awZsWjLvFoQ92';

async function scratch(t, close = async () => {}) {
  await fs.mkdir(benchDir, { recursive: true });
  const parent = await fs.realpath(benchDir);
  const dir = await fs.mkdtemp(path.join(parent, '.test-wave6-'));
  t.after(async () => {
    await close();
    const resolved = await fs.realpath(dir);
    assert.equal(path.dirname(resolved), parent);
    assert.match(path.basename(resolved), /^\.test-wave6-/);
    await fs.rm(resolved, { recursive: true, force: true, maxRetries: 5, retryDelay: 30 });
  });
  return dir;
}

test('W3C context validation rejects malformed IDs and recursive screening blocks retained secrets', () => {
  assert.deepEqual(parseTraceparent(traceparent), { traceId, spanId: externalSpan, flags: 1 });
  for (const bad of [`00-${'0'.repeat(32)}-${externalSpan}-01`, `ff-${traceId}-${externalSpan}-01`,
    `00-${traceId}-${'0'.repeat(16)}-01`, traceparent + '-extra', traceparent + '\n', traceparent.toUpperCase()]) assert.equal(parseTraceparent(bad), null);
  const input = { a: [{ ...nestedSecrets, details: 'safe diagnostic' }] };
  const screened = assertDiagnosticsSafe(sanitizeDiagnostics(input));
  const json = JSON.stringify(screened);
  for (const value of secrets) assert.equal(json.includes(value), false);
  assert.equal(screened.a[0].details, 'safe diagnostic');
  assert.equal(screened.a[0].redactedFieldCount, 8);
  assert.ok(screened.a[0].messages.every(value => value === '[REDACTED]'));
  for (const raw of [{ innocuous: opaque }, { [opaque]: 1 }, { value: 'Bearer fixture-bearer-value' }, { apiKey: 'fixture' }]) {
    assert.throws(() => assertDiagnosticsSafe(raw), /DIAGNOSTICS_REDACTION_BLOCKED/);
  }
});

test('seven host snippets dry-run against Unicode and space paths and preserve existing output', async t => {
  const dir = await scratch(t);
  const target = path.join(dir, '宿主 片段.json');
  const stateDir = path.join(dir, '状态 目录');
  const workspaceRoot = path.join(dir, '项目 空间');
  const generate = (...args) => run(process.execPath, [path.join(ROOT, 'scripts', 'setup-hosts.mjs'), ...args], { windowsHide: true });
  const cli = ['--state-dir', stateDir, '--workspace-root', workspaceRoot];
  for (const host of hosts) {
    const { stdout } = await generate('--host', host, '--dry-run', '--output', target, ...cli);
    if (host === 'codex') {
      assert.match(stdout, /^\[mcp_servers\.arcgis-pro-agent\]/);
      const env = Object.fromEntries(stdout.split('\n').filter(line => line.includes(' = ')).map(line => {
        const [key, value] = line.split(' = ');
        return [key, JSON.parse(value)];
      }));
      assert.equal(env.command, process.execPath);
      assert.deepEqual(env.args, [path.join(ROOT, 'src', 'mcp.mjs')]);
      assert.equal(env.ARCGIS_PRO_AGENT_STATE_DIR, stateDir);
      assert.equal(env.ARCGIS_PRO_AGENT_WORKSPACE_ROOT, workspaceRoot);
    } else {
      const group = host === 'vscode-copilot' ? 'servers' : 'mcpServers';
      const { command, args, env, type } = JSON.parse(stdout)[group]['arcgis-pro-agent'];
      assert.equal(command, process.execPath);
      assert.deepEqual(args, [path.join(ROOT, 'src', 'mcp.mjs')]);
      assert.deepEqual(env, { ARCGIS_PRO_AGENT_STATE_DIR: stateDir, ARCGIS_PRO_AGENT_WORKSPACE_ROOT: workspaceRoot, ARCGIS_PRO_AGENT_TELEMETRY_MCP: '1' });
      if (['vscode-copilot', 'claude-code'].includes(host)) assert.equal(type, 'stdio');
    }
  }
  await assert.rejects(fs.stat(target), { code: 'ENOENT' });
  await generate('--host', 'cursor', '--output', target, ...cli);
  const original = await fs.readFile(target, 'utf8');
  await assert.rejects(generate('--host', 'windsurf', '--output', target, ...cli), /EEXIST/);
  assert.equal(await fs.readFile(target, 'utf8'), original);
  await assert.rejects(generate('--host', 'unsupported'), /Unknown host/);
});

async function companion(t) {
  let stop;
  const root = await scratch(t, () => stop?.());
  const paths = resolveRuntimePaths(ROOT, { workspaceRoot: root, stateDir: path.join(root, 'state'), configPath: path.join(root, 'config.json'),
    pipe: process.platform === 'win32' ? '\\\\.\\pipe\\ArcGISProAgent-wave6-' + randomUUID() : path.join(root, 'ipc') });
  const py = process.env.ARCGIS_AGENT_BENCH_PYTHON;
  const launcher = !py && process.platform === 'win32';
  const { stdout } = await run(py ?? (launcher ? 'py' : 'python3'), [...(launcher ? ['-3'] : []), '-B', '-c', 'import sys; print(sys.executable)'], { windowsHide: true });
  await fs.writeFile(paths.configPath, JSON.stringify({ node: process.execPath, proPython: stdout.trim(), workerPool: { mode: 'isolated' },
    codeAct: { enabled: false }, ...nestedSecrets }));
  const shim = path.join(root, 'shim');
  await fs.mkdir(shim);
  await fs.writeFile(path.join(shim, 'arcpy.py'), [
    'from types import SimpleNamespace', 'env = SimpleNamespace()',
    'def GetInstallInfo(): raise RuntimeError("ERROR 000464: No exclusive schema lock")',
  ].join('\n'));
  const env = { ...process.env, ARCGIS_PRO_AGENT_CONFIG: paths.configPath, ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir,
    ARCGIS_PRO_AGENT_WORKSPACE_ROOT: root, ARCGIS_PRO_AGENT_PIPE: paths.pipe, ARCGIS_PRO_AGENT_WORKER_POOL: 'isolated',
    ARCGIS_PRO_AGENT_INLINE_BUDGET_BYTES: '32768', ARCGIS_PRO_AGENT_TELEMETRY_MCP: '1', PYTHONPATH: shim };
  delete env.ARCGIS_PRO_AGENT_MOUNTS;
  const child = spawn(process.execPath, [path.join(ROOT, 'src', 'daemon.mjs')], { env, windowsHide: true, stdio: 'ignore' });
  const closed = once(child, 'close');
  const call = (action, args) => rpc(action, args, { paths, start: false });
  stop = async () => {
    try {
      assert.deepEqual(await call('shutdown'), { stopped: true });
      assert.deepEqual(await closed, [0, null]);
      assert.throws(() => process.kill(child.pid, 0), { code: 'ESRCH' });
    } catch (error) {
      if (child.exitCode === null && child.signalCode === null) child.kill();
      await closed;
      throw error;
    }
  };
  for (let n = 0; n < 150; n++) {
    const status = await call('status').catch(() => null);
    if (status?.pid === child.pid) return { root, paths, env, call };
    await delay(20);
  }
  assert.fail('Isolated companion did not bind its pipe');
}

function payload(response) {
  assert.equal(response.isError, undefined, 'MCP reported a tool error');
  return response.structuredContent;
}

const spansOf = report => report.resourceSpans.flatMap(resource => resource.scopeSpans.flatMap(scope => scope.spans));
const attribute = (span, name) => span.attributes.find(value => value.key === name)?.value;

test('real stdio traces through the companion, journal and isolated worker, with a job-scoped screened bundle', { timeout: 45000 }, async t => {
  const { root, paths, env } = await companion(t);
  const client = new Client({ name: 'wave6-stdio', version: '1' });
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [path.join(ROOT, 'src', 'mcp.mjs')], env, stderr: 'pipe' }));
  try {
    const first = payload(await client.callTool({ name: 'execute_operation', _meta: { traceparent }, arguments: {
      capabilityId: 'worker.catalog', arguments: {}, authorizationScope: 'synthetic regression', operationKey: 'failed-worker', waitMs: 20000,
    } }));
    assert.equal(first.state, 'failed');
    assert.equal(first.result.diagnosis.rootCauseId, 'schema_lock_unresolved');
    const second = payload(await client.callTool({ name: 'execute_operation', _meta: { traceparent }, arguments: {
      capabilityId: 'execute_gis_code', arguments: { code: 'gis.emit_result(1)' }, authorizationScope: 'synthetic regression',
      operationKey: 'separate-camel-job', waitMs: 1000,
    } }));
    assert.equal(second.result.diagnosis.rootCauseId, 'codeact_disabled');

    const recent = await client.readResource({ uri: 'arcgis://telemetry/recent' });
    const spans = spansOf(JSON.parse(recent.contents[0].text));
    const mcp = spans.find(span => span.name === 'mcp.tool' && attribute(span, 'arcgis.job.id')?.stringValue === first.id);
    assert.equal(mcp.traceId, traceId);
    assert.equal(mcp.parentSpanId, externalSpan);
    const daemon = spans.find(span => span.name === 'daemon.dispatch' && span.parentSpanId === mcp.spanId);
    const started = spans.find(span => span.name === 'journal.start' && span.parentSpanId === daemon.spanId);
    const engine = spans.find(span => span.name === 'engine.job' && span.parentSpanId === started.spanId);
    const supervisor = spans.find(span => span.name === 'worker_supervisor.run' && span.parentSpanId === engine.spanId);
    const arcpy = spans.find(span => span.name === 'arcpy.isolated' && span.parentSpanId === supervisor.spanId);
    assert.ok(spans.some(span => span.name === 'journal.finish' && span.parentSpanId === engine.spanId));
    assert.ok(spans.some(span => span.name === 'camel.run' && span.status.code === 2));
    for (const span of [mcp, daemon, started, engine, supervisor, arcpy]) {
      assert.match(span.spanId, /^[a-f0-9]{16}$/);
      assert.equal(span.traceId, traceId);
      assert.ok(BigInt(span.endTimeUnixNano) > BigInt(span.startTimeUnixNano));
    }
    assert.equal(arcpy.status.code, 2);
    assert.equal(engine.status.code, 2);
    assert.equal(attribute(engine, 'arcgis.root_cause_id').stringValue, 'schema_lock_unresolved');

    const db = new DatabaseSync(path.join(paths.stateDir, 'jobs.sqlite'));
    try {
      const row = db.prepare('SELECT result FROM jobs WHERE id=?').get(first.id);
      const result = JSON.parse(row.result);
      result.outputs = { nestedSecrets };
      result.diagnosis.remediationSteps.push(...nestedSecrets.messages);
      db.prepare('UPDATE jobs SET result=? WHERE id=?').run(JSON.stringify(result), first.id);
      db.prepare('INSERT INTO events(job_id,state,at,detail) VALUES (?,?,?,?)')
        .run(first.id, 'progress', new Date().toISOString(), JSON.stringify({ nestedSecrets }));
      const output = payload(await client.callTool({ name: 'export_diagnostics_bundle', arguments: { jobId: first.id } }));
      const encoded = await fs.readFile(path.join(paths.stateDir, 'diagnostics', output.fileName), 'utf8');
      const bundle = assertDiagnosticsSafe(JSON.parse(encoded));
      for (const value of [...secrets, 'PrivateFixtureName', second.id]) assert.equal(encoded.includes(value), false);
      assert.equal(bundle.journal.job.id, first.id);
      assert.equal(bundle.journal.job.result.diagnosis.rootCauseId, 'schema_lock_unresolved');
      assert.ok(bundle.journal.job.result.diagnosis.remediationSteps.includes('[REDACTED]'));
      assert.equal(bundle.configuration.workerPoolMode, 'isolated');
      assert.equal(bundle.configuration.codeActEnabled, false);
      assert.deepEqual(bundle.journal.events.map(event => event.state), ['queued', 'running', 'failed', 'progress']);
      assert.ok(spansOf(bundle.traces).some(span => span.spanId === arcpy.spanId));
      assert.equal(bundle.journal.controls.receipt_status, 'written');

      db.prepare('UPDATE job_controls SET cancel_dispatch_status=? WHERE job_id=?').run(opaque, first.id);
      const forbidden = path.join(root, 'must-not-write.json');
      await assert.rejects(exportDiagnosticsBundle({ stateDir: paths.stateDir, jobId: first.id, outputPath: forbidden }), /DIAGNOSTICS_REDACTION_BLOCKED/);
      await assert.rejects(fs.stat(forbidden), { code: 'ENOENT' });
    } finally { db.close(); }
  } finally { await client.close(); }
});

test('HTTP gateway enforces credential, Host, Origin and size limits, forwards SDK traffic and closes its socket', { timeout: 45000 }, async t => {
  const { paths } = await companion(t);
  await assert.rejects(startHttpGateway({ host: '0.0.0.0', token: dummyToken, paths }), /allow-non-loopback/);
  await assert.rejects(startHttpGateway({ paths }), /Bearer/);
  const allowed = 'https://host.test';
  const gateway = await startHttpGateway({ token: dummyToken, port: 0, allowedOrigins: [allowed], maxBodyBytes: 4096, paths });
  const auth = { Authorization: 'Bearer ' + dummyToken, Origin: allowed };
  assert.equal(gateway.address.address, '127.0.0.1');
  try {
    const method = 'POST';
    const wrong = await fetch(gateway.url, { method, headers: { ...auth, Authorization: 'Bearer invalid' } });
    assert.equal(wrong.status, 401);
    assert.match(wrong.headers.get('www-authenticate'), /^Bearer /);
    await wrong.arrayBuffer();
    const missing = await fetch(gateway.url, { method });
    assert.equal(missing.status, 401);
    await missing.arrayBuffer();
    const otherOrigin = await fetch(gateway.url, { method, headers: { ...auth, Origin: 'https://other.test' } });
    assert.equal(otherOrigin.status, 403);
    await otherOrigin.arrayBuffer();
    const fakeHost = await new Promise((resolve, reject) => {
      const request = http.request(gateway.url, { method, headers: { ...auth, Host: 'other.test' } }, response => {
        response.resume();
        resolve(response.statusCode);
      });
      request.once('error', reject);
      request.end();
    });
    assert.equal(fakeHost, 403);
    const preflight = await fetch(gateway.url, { method: 'OPTIONS', headers: { Origin: allowed } });
    assert.equal(preflight.status, 204);
    assert.equal(preflight.headers.get('access-control-allow-origin'), allowed);
    for (const body of ['x'.repeat(4097), ReadableStream.from([Buffer.alloc(2048, 'x'), Buffer.alloc(2049, 'x')])]) {
      const large = await fetch(gateway.url, { method, headers: { ...auth, 'content-type': 'application/json' }, body, duplex: 'half' });
      assert.equal(large.status, 413);
      await large.arrayBuffer();
    }

    let saw200 = false;
    for (const revision of ['2026-07-28', '2025-11-25']) {
      const mode = revision === '2025-11-25' ? 'legacy' : { pin: revision };
      const client = new Client({ name: 'wave6-http', version: '1' }, { versionNegotiation: { mode } });
      const transport = new StreamableHTTPClientTransport(new URL(gateway.url), { requestInit: { headers: { ...auth, traceparent } },
        fetch: async (url, init) => {
          const response = await fetch(url, init);
          saw200 ||= response.status === 200;
          return response;
        } });
      try {
        await client.connect(transport);
        assert.equal(client.getNegotiatedProtocolVersion(), revision);
        assert.ok((await client.listTools()).tools.some(tool => tool.name === 'export_diagnostics_bundle'));
        const result = payload(await client.callTool({ name: 'read_capability', arguments: { capabilityId: 'diagnose_error',
          arguments: { error: 'ERROR 000464' }, authorizationScope: 'HTTP fixture' } }));
        assert.equal(result.result.outputs.rootCauseId, 'schema_lock_unresolved');
        const recent = await client.readResource({ uri: 'arcgis://telemetry/recent' });
        const spans = spansOf(JSON.parse(recent.contents[0].text));
        assert.ok(spans.some(span => span.name === 'http.mcp' && span.traceId === traceId && span.parentSpanId === externalSpan));
        assert.ok(spans.some(span => span.name === 'mcp.tool' && span.traceId === traceId && attribute(span, 'arcgis.job.id')?.stringValue === result.readId));
      } finally { await client.close(); }
    }
    assert.ok(saw200);
  } finally { await gateway.close(); }
  await assert.rejects(fetch(gateway.url, { headers: auth }), /fetch failed/);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { DatabaseSync } from 'node:sqlite';
import * as z from 'zod/v4';
import { CapabilityRegistry } from '../src/core/capability_registry.mjs';
import { JournalStore, unknownOutcome } from '../src/core/journal_store.mjs';
import { negotiateConnectorHandshake, supportedProtocols, V1_PROTOCOL, V2_PROTOCOL } from '../src/core/protocol.mjs';
import { Engine, canonical } from '../src/engine.mjs';
import { rpc } from '../src/client.mjs';

const repo = fileURLToPath(new URL('../', import.meta.url));
const fixtures = path.join(repo, 'work', 'bench-p1-3');

async function fixture(t) {
  await fs.mkdir(fixtures, { recursive: true });
  const dir = await fs.mkdtemp(path.join(fixtures, 'protocol-test-'));
  t.after(async () => {
    const resolved = await fs.realpath(dir);
    assert.equal(path.dirname(resolved), await fs.realpath(fixtures));
    await fs.rm(resolved, { recursive: true });
  });
  return dir;
}

const v1 = { software: 'ArcGISPro', protocol: V1_PROTOCOL, version: '0.4.2' };
const v2 = { software: 'ArcGISPro', protocol: V2_PROTOCOL, version: '2.7.4+build-19', connectorBuild: 'next',
  actions: ['inspect_context', 'probe_echo'], features: ['map_cim', 'future.feature:3'] };

test('v1 and stable v2 negotiate actual advertised features', () => {
  assert.deepEqual(supportedProtocols, [V1_PROTOCOL, V2_PROTOCOL]);
  assert.deepEqual(negotiateConnectorHandshake(v1), {
    compatible: true, protocol: V1_PROTOCOL, version: '0.4.2', connector: { build: undefined, actions: undefined, features: undefined },
  });
  assert.equal(negotiateConnectorHandshake({ ...v1, features: ['typed_gp_args'] }, ['typed_gp_args']).compatible, true);
  assert.equal(negotiateConnectorHandshake(v2, ['map_cim']).compatible, true);
  assert.deepEqual(negotiateConnectorHandshake(v2, ['map_cim', 'typed_gp_args']), {
    compatible: false, reason: 'required_features', missingFeatures: ['typed_gp_args'],
  });
  assert.equal(negotiateConnectorHandshake({ ...v2, version: '2.0.0', features: [] }).compatible, true);
  for (const changes of [
    { software: 'Other' }, { protocol: 'arcgis-pro-agent/v3' }, { version: '0.4.2' }, { version: '2.07.0' },
    { version: '2.7.0-rc.1' }, { version: '2.7.0\n' }, { version: '2.7.0+' }, { features: null },
    { features: ['map cim'] }, { features: ['map_cim\n'] }, { features: [8] }, { actions: 'inspect_context' },
  ]) assert.equal(negotiateConnectorHandshake({ ...v2, ...changes }).compatible, false, JSON.stringify(changes));
  assert.equal(negotiateConnectorHandshake({ ...v1, version: '0.4.3' }).compatible, false);
});

test('one registry entry supplies discovery, schema, action gate and read-only execution', async t => {
  const root = await fixture(t);
  const registry = new CapabilityRegistry();
  const entry = {
    id: 'probe_echo', description: 'Read the probe value', readOnly: true, requiresConnectorAction: true,
    schema: z.strictObject({ processId: z.number().int().positive(), text: z.string().min(1) }),
    recovery: 'No compensation needed for this probe',
  };
  registry.register(entry);
  assert.throws(() => registry.register(entry), /Duplicate capability/);
  assert.equal(registry.isReadOnly('worker.gp', { executionMode: 'query' }), true);
  assert.equal(registry.isReadOnly('worker.gp', { executionMode: 'create' }), false);
  let ping = v2;
  const engine = new Engine(root, {
    capabilityRegistry: registry,
    sessions: async () => ({ sessions: [{ processId: 42 }] }),
    invoke: async (_pid, request) => {
      if (request.action === 'ping') return ping;
      if (request.action === 'inspect_context') return { state: { instanceHandle: '42:start', projectPath: null } };
      assert.equal(request.action, entry.id);
      assert.equal(request.expectedFingerprint, undefined);
      return { text: request.text, _bridge: { instanceHandle: '42:start' } };
    },
  });
  try {
    assert.equal((await engine.discover()).instances[0].compatible, true);
    assert.equal(engine.search('probe_echo').capabilities[0].id, entry.id);
    assert.equal((await engine.describe(entry.id)).schema.properties.text.minLength, 1);
    const prepare = text => engine.prepare({ capabilityId: entry.id, arguments: { processId: 42, text }, authorizationScope: 'test fixture' });
    await assert.rejects(prepare(''), /Too small/);
    ping = { ...v2, actions: [] };
    await assert.rejects(prepare('value'), /does not implement/);
    ping = v2;
    const operation = await prepare('value');
    assert.equal(operation.recovery, entry.recovery);
    assert.deepEqual(engine.writeResourceKeys(operation), []);
    const job = engine.start({ preparedId: operation.preparedId, operationKey: 'registered-read' });
    for (let n = 0; n < 200 && (!engine.get(job.id).result || engine.active.size); n++) await delay(10);
    const observed = engine.get(job.id);
    assert.equal(observed.state, 'completed');
    assert.equal(observed.result.outputs.text, 'value');
    ping = v1;
    assert.equal((await engine.discover()).instances[0].compatible, true);
    assert.deepEqual((await engine.context({ processId: 42 })).connector, negotiateConnectorHandshake(v1).connector);
    assert.equal(canonical({ b: 2, a: 1 }), '{"a":1,"b":2}');
  } finally { await engine.close(); }
});

test('independent journal migrates eight-column jobs, rolls back and hands off quarantines', async t => {
  const root = await fixture(t);
  const database = path.join(root, 'jobs.sqlite');
  const legacy = new DatabaseSync(database);
  try {
    legacy.exec('CREATE TABLE jobs(id TEXT PRIMARY KEY, operation_key TEXT UNIQUE NOT NULL, hash TEXT NOT NULL, operation_id TEXT NOT NULL, state TEXT NOT NULL, result TEXT, created TEXT NOT NULL, updated TEXT NOT NULL)');
  } finally { legacy.close(); }
  const outputPath = path.join(root, 'one.gdb', 'features');
  const operation = { capabilityId: 'worker.gp', args: { outputPath }, context: null };
  let interrupted;
  const first = new JournalStore(root);
  try {
    assert.equal(first.db.prepare('PRAGMA table_info(jobs)').all().length, 8);
    assert.throws(() => first.withTx(() => {
      first.addOperation('rolled-back', 'h', operation);
      throw new Error('fault during transaction');
    }), /fault during transaction/);
    assert.throws(() => first.start({ preparedId: 'rolled-back', operationKey: 'no-leak' }), /Unknown prepared operation/);
    first.addOperation('op', 'h', operation);
    interrupted = first.start({ preparedId: 'op', operationKey: 'crash' });
    assert.equal(first.start({ preparedId: 'op', operationKey: 'crash' }).id, interrupted.id);
    assert.equal(first.claim(interrupted.id).job.state, 'running');
    assert.equal(first.requestCancellation(interrupted.id).state, 'cancel_requested');
    assert.equal(first.db.prepare('SELECT lock_state FROM resource_locks').get().lock_state, 'active');
  } finally { first.close(); }

  const journal = new JournalStore(root);
  try {
    assert.equal(journal.lookupOperation('crash').state, 'outcome_unknown');
    assert.equal(journal.db.prepare('SELECT lock_state FROM resource_locks').get().lock_state, 'quarantined');
    assert.ok(journal.isCancelRequested(interrupted.id));
    const blocked = journal.start({ preparedId: 'op', operationKey: 'blocked' });
    assert.equal(journal.claim(blocked.id), null);
    assert.match(journal.get(blocked.id).result.error, /RESOURCE_QUARANTINED/);
    journal.reconcileOutcome({ jobId: interrupted.id, resolution: 'confirmed_not_applied',
      evidenceSummary: 'Checked the staged output', authorizationScope: 'test fixture' });
    const next = journal.start({ preparedId: 'op', operationKey: 'next' });
    const { job, keys } = journal.claim(next.id);
    const outcome = unknownOutcome('Interrupted write');
    await journal.finish(job, keys, { state: 'outcome_unknown', result: outcome });
    const receipt = JSON.parse(await fs.readFile(path.join(root, 'receipts', job.id + '.json'), 'utf8'));
    assert.deepEqual(receipt, { jobId: job.id, operationKey: 'next', ...outcome });
    assert.deepEqual((await fs.readdir(path.join(root, 'receipts'))), [job.id + '.json']);
    assert.equal(journal.db.prepare('SELECT job_id FROM resource_locks').get().job_id, job.id);
  } finally { journal.close(); }
});

test('the real daemon advertises both protocols while retaining v1 status', { timeout: 15000 }, async t => {
  const root = await fixture(t);
  const configPath = path.join(root, 'config.local.json');
  await fs.writeFile(configPath, JSON.stringify({ node: process.execPath }));
  const pipe = process.platform === 'win32' ? '\\\\.\\pipe\\ArcGISProAgent-protocol-' + randomUUID() : path.join(root, 'daemon.sock');
  const paths = { installRoot: repo, workspaceRoot: root, stateDir: path.join(root, 'state'), configPath, pipe };
  const child = spawn(process.execPath, [path.join(repo, 'src', 'daemon.mjs')], {
    windowsHide: true, stdio: 'ignore',
    env: { ...process.env, ARCGIS_PRO_AGENT_CONFIG: configPath, ARCGIS_PRO_AGENT_PIPE: pipe,
      ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir, ARCGIS_PRO_AGENT_WORKSPACE_ROOT: root },
  });
  const exited = new Promise((resolve, reject) => {
    child.once('error', reject);
    child.once('close', resolve);
  });
  try {
    let status;
    for (let attempt = 0; attempt < 100; attempt++) {
      try { status = await rpc('status', {}, { paths, start: false }); break; }
      catch (error) {
        if (!['ENOENT', 'ECONNREFUSED', 'EBUSY'].includes(error.code)) throw error;
        await delay(20);
      }
    }
    assert.equal(status?.pid, child.pid);
    assert.equal(status.protocol, V1_PROTOCOL);
    assert.deepEqual(status.supportedProtocols, [V1_PROTOCOL, V2_PROTOCOL]);
    assert.deepEqual(await rpc('shutdown', {}, { paths, start: false }), { stopped: true });
    assert.equal(await exited, 0);
  } finally {
    if (child.exitCode === null && child.signalCode === null) child.kill();
    await exited;
  }
});

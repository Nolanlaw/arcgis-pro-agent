import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { setTimeout as delay } from 'node:timers/promises';
import { Engine } from '../src/engine.mjs';
import { resolveRuntimePaths } from '../src/client.mjs';

const scope = 'isolated deterministic test fixtures';
const layerUri = 'map/layer';
const digest = text => createHash('sha256').update(text).digest('hex');
const states = new Set(['queued', 'running', 'cancel_requested', 'completed', 'failed', 'cancelled', 'outcome_unknown']);
const activeStates = new Set(['queued', 'running', 'cancel_requested']);

class MockProKernel {
  constructor(root, disjoint = false) {
    this.instances = new Map([10, 20].map(pid => [pid, {
      project: path.join(root, pid + '.aprx'),
      source: path.join(root, disjoint ? pid + '.gdb' : 'shared.gdb', 'feature_' + pid),
      revision: 0, visible: true, renderer: '{"color":"old"}', cim: '{"name":"old"}',
    }]));
    this.requests = [];
    this.writes = [];
    this.cancelCalls = 0;
    this.onWrite = new Map();
    this.afterRead = new Map();
  }

  fingerprint(pid, purpose) {
    return [pid, purpose, this.instances.get(pid).revision].join(':');
  }

  edit(pid, changes) {
    const instance = this.instances.get(pid);
    Object.assign(instance, changes);
    instance.revision++;
  }

  invoke = async (pid, request) => {
    const { action, contextPurpose, expectedFingerprint, operationKey } = request;
    const world = this.instances.get(pid);
    assert.ok(world, 'Mock instance must exist');
    const instanceHandle = pid + ':started';
    const envelope = { _bridge: { instanceHandle } };
    this.requests.push({ pid, action, operationKey });
    switch (action) {
      case 'ping': return { software: 'ArcGISPro', protocol: 'arcgis-pro-agent/v1', version: '0.4.2', features: ['map_cim'] };
      case 'inspect_context': {
        const target = { uri: layerUri, source: { sourcePath: world.source } };
        return { ...envelope, fingerprint: this.fingerprint(pid, contextPurpose), state: { instanceHandle, projectPath: world.project,
          map: { uri: 'map' }, layers: [{ ...target, identity: { uri: layerUri, visible: world.visible } }], targets: [target] } };
      }
      case 'get_project_state': return { ...envelope, visible: world.visible };
      case 'get_fields': return { ...envelope, fields: ['OBJECTID'] };
      case 'get_renderer': {
        const rendererJson = world.renderer;
        this.afterRead.get(action)?.();
        return { ...envelope, rendererJson };
      }
      case 'get_cim': {
        const observed = digest(world.cim);
        this.afterRead.get(action)?.();
        return { ...envelope, digest: observed };
      }
      case 'cancel_operation':
        this.cancelCalls++;
        return { ...envelope, cancelRequested: this.onCancel?.() ?? false };
    }
    if (expectedFingerprint !== this.fingerprint(pid, contextPurpose)) throw Error('STALE_CONTEXT: mock atomic mutation guard');
    const apply = () => {
      let output;
      switch (action) {
        case 'set_visibility':
          output = { before: world.visible, after: request.visible };
          this.edit(pid, { visible: request.visible });
          break;
        case 'set_simple_renderer':
          output = { restoreToken: world.renderer, rendererJson: JSON.stringify({ color: request.color }) };
          this.edit(pid, { renderer: output.rendererJson });
          break;
        case 'restore_renderer':
          output = { rendererJson: request.token };
          this.edit(pid, { renderer: request.token });
          break;
        case 'set_cim':
          output = { beforeCimJson: world.cim, afterDigest: digest(request.cimJson) };
          this.edit(pid, { cim: request.cimJson });
          break;
        case 'run_gp_generic':
          output = { executionStatus: 'succeeded' };
          this.edit(pid, {});
          break;
        default: assert.fail('Unexpected mock action ' + action);
      }
      this.writes.push({ pid, action, operationKey });
      return { ...envelope, ...output };
    };
    const fault = this.onWrite.get(operationKey);
    return fault ? fault(apply, envelope) : apply();
  };
}

async function fixture(t, disjoint = false) {
  const workspace = await fs.mkdtemp(path.join(os.tmpdir(), 'p1-0-dst-'));
  const stateDir = path.join(workspace, 'state');
  const kernel = new MockProKernel(workspace, disjoint);
  let engine;
  const open = (installRoot = workspace) => (engine = new Engine(workspace, { installRoot, stateDir, invoke: kernel.invoke }));
  const restart = installRoot => { engine.close(); return open(installRoot); };
  t.after(async () => {
    if (engine && !engine.closed) engine.close();
    assert.equal(path.dirname(workspace), path.resolve(os.tmpdir()));
    await fs.rm(workspace, { recursive: true, maxRetries: 5, retryDelay: 50 });
  });
  return { workspace, stateDir, kernel, open, restart };
}

async function until(read, message) {
  for (let i = 0; i < 1500; i++) {
    const value = read();
    if (value) return value;
    await delay(2);
  }
  assert.fail(message);
}

function settled(engine, job) {
  return until(() => {
    const current = engine.get(job.id);
    return !activeStates.has(current.state) && !engine.active.has(job.id) ? current : null;
  }, 'Expected a terminal job: ' + job.operation_key);
}
const prepare = (engine, capabilityId = 'set_visibility', args = { processId: 10, layerUri, visible: false }) =>
  engine.prepare({ capabilityId, arguments: args, authorizationScope: scope });
const start = (engine, operation, operationKey) => engine.start({ preparedId: operation.preparedId, operationKey });
const run = async (engine, capabilityId, args, key) => settled(engine, start(engine, await prepare(engine, capabilityId, args), key));
const locks = engine => engine.db.prepare('SELECT * FROM resource_locks ORDER BY resource_key').all();
const controls = (engine, id) => engine.db.prepare('SELECT * FROM job_controls WHERE job_id=?').get(id);
const events = (engine, id) => engine.db.prepare('SELECT * FROM events WHERE job_id=? ORDER BY sequence').all(id);
const reconcile = (engine, job, resolution = 'confirmed_not_applied') => engine.reconcileOutcome({
  jobId: job.id, resolution, evidenceSummary: 'Inspected the mock feature source and revision', authorizationScope: scope,
});
const assertBlocked = (job, id) => {
  assert.equal(job.state, 'failed');
  assert.match(job.result.error, /^RESOURCE_QUARANTINED:/);
  assert.equal(job.result.execution_status, 'rejected_before_execution');
  assert.equal(job.result.verification_status, 'not_applicable');
  assert.equal(job.result.persistence_status, 'no_side_effects');
  assert.ok(job.result.quarantine.blockingJobs.includes(id));
};

test('transport loss survives restart, fences a different key and permits readback then explicit reconciliation', async t => {
  const f = await fixture(t);
  let e = f.open();
  const op = await prepare(e);
  f.kernel.onWrite.set('lost-reply', apply => { apply(); throw Error('transport closed after a physical write'); });
  const uncertain = await settled(e, start(e, op, 'lost-reply'));
  assert.equal(uncertain.state, 'outcome_unknown');
  assert.equal(f.kernel.writes.length, 1);
  e = f.restart();
  assert.equal(start(e, op, 'lost-reply').id, uncertain.id);
  const before = f.kernel.writes.length;
  const dispatchedBefore = f.kernel.requests.filter(r => r.action === 'set_visibility').length;
  // The second Pro process targets a different feature in the same FileGDB.
  assertBlocked(await run(e, 'set_visibility', { processId: 20, layerUri, visible: false }, 'elsewhere-new-key'), uncertain.id);
  assert.equal(f.kernel.writes.length - before, 0);
  assert.equal(f.kernel.requests.filter(r => r.action === 'set_visibility').length, dispatchedBefore);
  assert.equal((await run(e, 'get_project_state', { processId: 10 }, 'read-state')).result.outputs.visible, false);
  assert.deepEqual((await run(e, 'get_fields', { processId: 20, layerUri }, 'read-fields')).result.outputs.fields, ['OBJECTID']);
  const queryResource = path.join(f.workspace, 'shared.gdb');
  e.worker = async (_request, _id, _activity, beforeDispatch) => {
    beforeDispatch?.();
    return { execution_status: 'succeeded', tools: ['GetCount_management'], value: 3 };
  };
  assert.equal((await run(e, 'worker.gp', { tool: 'GetCount_management', parameters: [], resources: [queryResource], executionMode: 'query' }, 'query-gp')).state, 'completed');
  assert.equal((await run(e, 'worker.catalog', { resources: [queryResource] }, 'read-catalog')).state, 'completed');
  const outputPath = path.join(f.workspace, 'shared.gdb', 'worker_output');
  assertBlocked(await run(e, 'worker.gp', { tool: 'CopyFeatures_management', parameters: [outputPath], outputPath }, 'worker-create'), uncertain.id);
  assert.throws(() => e.reconcileOutcome({ jobId: uncertain.id, resolution: 'confirmed_applied', evidenceSummary: ' ', authorizationScope: scope }), /evidence/);
  assert.equal(reconcile(e, uncertain, 'confirmed_applied').result.reconciliation.resolution, 'confirmed_applied');
  assert.deepEqual(locks(e), []);
  assert.equal((await run(e, 'set_visibility', { processId: 20, layerUri, visible: false }, 'after-reconcile')).state, 'completed');
  e = f.restart();
  assert.deepEqual(locks(e), []);
  assert.equal(start(e, op, 'lost-reply').state, 'outcome_unknown');
  assert.equal(controls(e, uncertain.id).reconciliation_status, 'confirmed_applied');
  assert.equal(events(e, uncertain.id).filter(row => row.state === 'reconciled').length, 1);
});

test('legacy eight-column SQLite migration keeps every unresolved owner represented across overlapping keys', async t => {
  const f = await fixture(t);
  await fs.mkdir(f.stateDir);
  const old = new DatabaseSync(path.join(f.stateDir, 'jobs.sqlite'));
  try {
    old.exec(`CREATE TABLE operations(id TEXT PRIMARY KEY, hash TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL);
      CREATE TABLE jobs(id TEXT PRIMARY KEY, operation_key TEXT UNIQUE NOT NULL, hash TEXT NOT NULL, operation_id TEXT NOT NULL,
        state TEXT NOT NULL, result TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
      CREATE TABLE events(sequence INTEGER PRIMARY KEY, job_id TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL, detail TEXT);`);
    for (const [pid, state] of [[10, 'running'], [20, 'outcome_unknown']]) {
      const id = 'legacy-' + pid, time = new Date(pid).toISOString();
      const args = { processId: pid, layerUri, visible: false };
      const context = await f.kernel.invoke(pid, { action: 'inspect_context', contextPurpose: 'set_visibility' });
      old.prepare('INSERT INTO operations VALUES(?,?,?,?)').run(id, id, JSON.stringify({ capabilityId: 'set_visibility', args, context, checks: [] }), time);
      old.prepare('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)').run(id, id, id, id, state, null, time, time);
      old.prepare('INSERT INTO events(job_id,state,at) VALUES(?,?,?)').run(id, state, time);
    }
  } finally { old.close(); }
  let e = f.open();
  assert.equal(e.db.prepare('PRAGMA table_info(jobs)').all().length, 8);
  e.db.prepare('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)').run('sentinel', 'sentinel', 'x', 'x', 'failed', null, 'x', 'x');
  e.db.prepare("INSERT INTO resource_locks VALUES('orphan','sentinel','sentinel','active','x','x',NULL)").run();
  for (const id of ['legacy-10', 'legacy-20']) {
    assert.equal(e.get(id).state, 'outcome_unknown');
    assert.ok(locks(e).some(l => l.job_id === id && l.lock_state === 'quarantined'));
  }
  assert.deepEqual(events(e, 'legacy-10').map(row => row.state), ['running', 'outcome_unknown']);
  e = f.restart();
  assert.ok(locks(e).every(lock => lock.lock_state === 'quarantined'));
  assert.equal(events(e, 'legacy-10').length, 2);
  reconcile(e, e.get('legacy-10'));
  assertBlocked(await run(e, 'set_visibility', { processId: 10, layerUri, visible: false }, 'legacy-overlap'), 'legacy-20');
  assert.equal(f.kernel.writes.length, 0);
  reconcile(e, e.get('legacy-20'));
  assert.deepEqual(locks(e), []);
  assert.equal((await run(e, 'set_visibility', { processId: 10, layerUri, visible: false }, 'legacy-released')).state, 'completed');
});

test('receipt I/O failure preserves the actual result and the terminal lock transition', async t => {
  const f = await fixture(t, true);
  const e = f.open();
  await fs.writeFile(path.join(f.stateDir, 'receipts'), 'not a directory');
  const known = await run(e, 'set_visibility', { processId: 10, layerUri, visible: false }, 'receipt-known');
  assert.equal(known.state, 'completed');
  assert.equal(known.result.outputs.after, false);
  f.kernel.onWrite.set('receipt-unknown', () => { throw Error('lost transport'); });
  const uncertain = await run(e, 'set_visibility', { processId: 20, layerUri, visible: false }, 'receipt-unknown');
  assert.equal(uncertain.state, 'outcome_unknown');
  assert.match(uncertain.result.error, /lost transport/);
  for (const job of [known, uncertain]) {
    assert.equal(controls(e, job.id).receipt_status, 'write_failed');
    assert.equal(job.result.warnings[0].type, 'ReceiptWriteFailed');
    const journal = events(e, job.id);
    assert.equal(JSON.parse(journal.at(-2).detail).type, 'ReceiptWriteFailed');
    assert.equal(journal.at(-1).state, job.state);
    assert.deepEqual(JSON.parse(journal.at(-1).detail), job.result);
  }
  assert.ok(locks(e).length);
  assert.ok(locks(e).every(lock => lock.job_id === uncertain.id && lock.lock_state === 'quarantined'));
});

test('interrupted terminal transaction rolls back job state, event and lock after receipt rename', async t => {
  const f = await fixture(t);
  let e = f.open();
  const diagnostic = t.mock.method(console, 'error', () => {});
  e.db.exec("CREATE TRIGGER interrupt_commit BEFORE INSERT ON events WHEN NEW.state='completed' BEGIN SELECT RAISE(ABORT,'injected journal failure'); END;");
  const job = start(e, await prepare(e), 'receipt-then-crash');
  await until(() => diagnostic.mock.callCount() === 1 && !e.active.has(job.id), 'Expected simulated interruption at commit');
  assert.match(diagnostic.mock.calls[0].arguments[1].message, /injected journal failure/);
  assert.equal(e.get(job.id).state, 'running');
  assert.deepEqual(events(e, job.id).map(row => row.state), ['queued', 'running']);
  assert.equal(controls(e, job.id), undefined);
  assert.ok(locks(e).length && locks(e).every(lock => lock.lock_state === 'active'));
  const entries = await fs.readdir(path.join(f.stateDir, 'receipts'));
  assert.deepEqual(entries, [job.id + '.json']);
  assert.equal(JSON.parse(await fs.readFile(path.join(f.stateDir, 'receipts', entries[0]), 'utf8')).outputs.after, false);
  e = f.restart();
  const dispatches = f.kernel.requests.length;
  assert.equal(e.get(job.id).state, 'outcome_unknown');
  assert.deepEqual(events(e, job.id).map(row => row.state), ['queued', 'running', 'outcome_unknown']);
  assertBlocked(await settled(e, start(e, await prepare(e), 'blocked-after-crash')), job.id);
  assert.ok(f.kernel.requests.slice(dispatches).every(r => ['ping', 'inspect_context'].includes(r.action)));
});

async function prepareGP(e, root) {
  e.catalog = { tools: ['Buffer_analysis'] };
  const outputPath = path.join(root, 'out.gdb', 'buffered');
  return prepare(e, 'run_gp_generic', { processId: 10, toolName: 'analysis.Buffer', parameters: [outputPath], outputPath, confirm: true });
}

test('running cancellation before dispatch persists intent and calls no native operation', async t => {
  const f = await fixture(t);
  const e = f.open(), op = await prepareGP(e, f.workspace);
  const entered = Promise.withResolvers(), release = Promise.withResolvers();
  const execute = e.execute.bind(e);
  e.execute = async (...args) => { entered.resolve(); await release.promise; return execute(...args); };
  const before = f.kernel.requests.length, job = start(e, op, 'cancel-before-send');
  try {
    await entered.promise;
    assert.equal(e.get(job.id).state, 'running');
    assert.equal((await e.cancel(job.id)).state, 'cancel_requested');
    assert.ok(controls(e, job.id).cancel_requested_at);
  } finally { release.resolve(); }
  const done = await settled(e, job);
  assert.equal(done.state, 'cancelled');
  assert.equal(done.result.execution_status, 'not_started');
  assert.equal(done.result.persistence_status, 'no_side_effects');
  assert.equal(controls(e, job.id).cancel_dispatched_at, null);
  assert.equal(f.kernel.requests.length, before);
  assert.deepEqual(locks(e), []);
});

test('native cancellation retries unregistered GP and persists the accepted response without a duplicate dispatch loop', async t => {
  const f = await fixture(t);
  const e = f.open(), op = await prepareGP(e, f.workspace);
  const entered = Promise.withResolvers(), stopped = Promise.withResolvers();
  f.kernel.onWrite.set('native-cancel', async (_apply, envelope) => {
    entered.resolve();
    await stopped.promise;
    return { ...envelope, executionStatus: 'cancelled' };
  });
  f.kernel.onCancel = () => {
    if (f.kernel.cancelCalls === 1) return false;
    stopped.resolve();
    return true;
  };
  e.worker = async () => ({ execution_status: 'succeeded', checks: [] });
  const job = start(e, op, 'native-cancel');
  try {
    await entered.promise;
    await Promise.all([e.cancel(job.id), e.cancel(job.id)]);
  } finally { stopped.resolve(); }
  assert.equal((await settled(e, job)).state, 'cancelled');
  assert.equal(f.kernel.cancelCalls, 2);
  assert.equal(controls(e, job.id).cancel_dispatch_status, 'accepted');
  assert.ok(controls(e, job.id).cancel_dispatched_at);
  const journal = events(e, job.id);
  assert.equal(journal.filter(row => row.state === 'cancel_requested').length, 1);
  assert.deepEqual(journal.filter(row => row.state === 'cancel_dispatch').map(row => JSON.parse(row.detail).status),
    ['dispatching', 'not_registered', 'dispatching', 'accepted']);
  assert.deepEqual(locks(e), []);
});

test('comparison-only restore binds the precise context whose affected value was verified', async t => {
  const f = await fixture(t);
  const e = f.open();
  const original = await settled(e, start(e, await prepare(e), 'original'));
  const prepareImpl = e.prepare.bind(e);
  e.prepare = async (input, options) => {
    f.kernel.edit(10, { visible: true });
    return prepareImpl(input, options);
  };
  const before = f.kernel.requests.length;
  const restored = await e.restore({ jobId: original.id, authorizationScope: scope });
  assert.equal(f.kernel.requests.slice(before).filter(r => r.action === 'inspect_context').length, 1);
  const result = await settled(e, start(e, restored, 'restore-after-human-edit'));
  assert.equal(result.state, 'failed');
  assert.match(result.result.error, /^STALE_CONTEXT:/);
  assert.equal(f.kernel.instances.get(10).visible, true);
  assert.equal(f.kernel.writes.length, 1);
});

for (const [action, capability, changes] of [
  ['get_renderer', 'set_simple_renderer', { renderer: '{"color":"human"}' }],
  ['get_cim', 'set_cim', { cim: '{"name":"human"}' }],
]) {
  test('restore rejects drift during ' + action + ' and uses its original fingerprint after preparation', async t => {
    const f = await fixture(t);
    const e = f.open();
    const args = { processId: 10, layerUri, ...(capability === 'set_cim' ? { cimJson: '{"name":"agent"}', confirm: true } : { color: '#224466' }) };
    const original = await run(e, capability, args, 'original');
    const beforeRead = structuredClone(f.kernel.instances.get(10));
    f.kernel.afterRead.set(action, () => f.kernel.edit(10, changes));
    await assert.rejects(e.restore({ jobId: original.id, authorizationScope: scope }), /^Error: STALE_CONTEXT:/);
    assert.equal(f.kernel.writes.length, 1);
    f.kernel.afterRead.delete(action);
    f.kernel.edit(10, beforeRead);
    const restored = await e.restore({ jobId: original.id, authorizationScope: scope });
    f.kernel.edit(10, changes);
    const result = await settled(e, start(e, restored, 'drift-after-restore-plan'));
    assert.equal(result.state, 'failed');
    assert.match(result.result.error, /^STALE_CONTEXT:/);
    for (const [key, value] of Object.entries(changes)) assert.equal(f.kernel.instances.get(10)[key], value);
    assert.equal(f.kernel.writes.length, 1);
  });
}

test('changing install root preserves the state pipe, completed jobs, receipts and quarantine', async t => {
  const f = await fixture(t, true);
  const dirA = path.join(f.workspace, 'install-A'), dirB = path.join(f.workspace, 'install-B');
  const configPath = path.join(dirA, 'config.local.json');
  await Promise.all([fs.mkdir(dirA), fs.mkdir(dirB)]);
  await fs.writeFile(configPath, JSON.stringify({ stateDir: '../state', workspaceRoot: '..' }));
  const env = { ...process.env };
  const selectors = ['ARCGIS_PRO_AGENT_STATE_DIR', 'ARCGIS_PRO_AGENT_WORKSPACE_ROOT', 'ARCGIS_PRO_AGENT_PIPE'];
  let a, b;
  try {
    for (const name of selectors) delete process.env[name];
    a = resolveRuntimePaths(dirA, { configPath });
    b = resolveRuntimePaths(dirB, { configPath: path.join(dirB, 'missing.json'), stateDir: f.stateDir, workspaceRoot: f.workspace });
  } finally { for (const name of selectors) if (env[name] !== undefined) process.env[name] = env[name]; }
  assert.equal(a.pipe, b.pipe);
  assert.equal(a.stateDir, f.stateDir);
  assert.equal(a.workspaceRoot, f.workspace);
  assert.equal(b.installRoot, dirB);
  let e = f.open(a.installRoot);
  const done = await settled(e, start(e, await prepare(e), 'completed-in-a'));
  f.kernel.onWrite.set('unknown-in-a', () => { throw Error('transport fault'); });
  const unknown = await run(e, 'set_visibility', { processId: 20, layerUri, visible: false }, 'unknown-in-a');
  const before = locks(e);
  const files = await fs.readdir(path.join(f.stateDir, 'receipts'));
  assert.equal(files.length, 2);
  const receipts = await Promise.all(files.map(file => fs.readFile(path.join(f.stateDir, 'receipts', file), 'utf8')));
  e = f.restart(b.installRoot);
  assert.equal(e.root, f.workspace);
  assert.deepEqual(e.get(done.id), done);
  assert.deepEqual(e.get(unknown.id), unknown);
  assert.deepEqual(locks(e), before);
  assert.deepEqual(await Promise.all(files.map(file => fs.readFile(path.join(f.stateDir, 'receipts', file), 'utf8'))), receipts);
});

function seeded(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let bits = Math.imul(seed ^ seed >>> 15, seed | 1);
    bits ^= bits + Math.imul(bits ^ bits >>> 7, bits | 61);
    return ((bits ^ bits >>> 14) >>> 0) / 0x100000000;
  };
}

test('30 fixed seeds preserve isolation, journaling, and exactly-once dispatch under interleavings', { timeout: 45000 }, async t => {
  for (let seed = 1; seed <= 30; seed++) await t.test('seed ' + seed, async st => {
    const f = await fixture(st, true), draw = seeded(seed);
    let e = f.open();
    const entered = Promise.withResolvers(), release = Promise.withResolvers();
    const lostAfterWrite = draw() < 0.5, cancelQueued = draw() < 0.5, retryEarly = draw() < 0.5;
    f.kernel.onWrite.set('uncertain', async apply => {
      entered.resolve();
      await release.promise;
      if (lostAfterWrite) apply();
      throw Error('inject deterministic transport loss');
    });
    const plan = await prepare(e);
    const uncertain = start(e, plan, 'uncertain');
    let waiting, other;
    try {
      if (retryEarly) assert.equal(start(e, plan, 'uncertain').id, uncertain.id);
      await entered.promise;
      waiting = start(e, plan, 'waiting');
      if (!retryEarly) assert.equal(start(e, plan, 'uncertain').id, uncertain.id);
      if (cancelQueued) assert.equal((await e.cancel(waiting.id)).state, 'cancelled');
      other = await run(e, 'set_visibility', { processId: 20, layerUri, visible: false }, 'disjoint');
      assert.equal(other.state, 'completed');
    } finally { release.resolve(); }
    assert.equal((await settled(e, uncertain)).state, 'outcome_unknown');
    const blocked = await settled(e, waiting);
    if (cancelQueued) assert.equal(blocked.state, 'cancelled');
    else assertBlocked(blocked, uncertain.id);
    if (draw() < 0.7) e = f.restart();
    const during = await settled(e, start(e, await prepare(e), 'while-isolated'));
    assertBlocked(during, uncertain.id);
    assert.equal(f.kernel.requests.filter(r => ['while-isolated', 'waiting'].includes(r.operationKey)).length, 0);
    const restore = await e.restore({ jobId: other.id, authorizationScope: scope });
    const drift = draw() < 0.5;
    if (drift) f.kernel.edit(20, { visible: true });
    const restored = await settled(e, start(e, restore, 'restore'));
    assert.equal(restored.state, drift ? 'failed' : 'completed');
    if (drift) assert.match(restored.result.error, /^STALE_CONTEXT:/);
    reconcile(e, uncertain, lostAfterWrite ? 'confirmed_applied' : 'confirmed_not_applied');
    assert.equal((await settled(e, start(e, await prepare(e), 'after-reconciliation'))).state, 'completed');
    assert.equal(start(e, plan, 'uncertain').state, 'outcome_unknown');
    assert.equal(f.kernel.writes.filter(r => r.operationKey === 'uncertain').length, Number(lostAfterWrite));
    assert.deepEqual(locks(e), []);
    assert.equal(e.db.prepare('PRAGMA integrity_check').get().integrity_check, 'ok');
    const journal = e.db.prepare('SELECT * FROM events ORDER BY sequence').all();
    assert.deepEqual(journal.map(row => row.sequence), journal.map((_, index) => index + 1));
    for (const job of e.db.prepare('SELECT id,state FROM jobs').all()) {
      const transitions = journal.filter(event => event.job_id === job.id && states.has(event.state)).map(event => event.state);
      const expected = { cancelled: ['queued', 'cancelled'], outcome_unknown: ['queued', 'running', 'outcome_unknown'],
        completed: ['queued', 'running', 'completed'] };
      assert.deepEqual(transitions, expected[job.state] ?? (transitions.includes('running') ? ['queued', 'running', 'failed'] : ['queued', 'failed']));
    }
  });
});

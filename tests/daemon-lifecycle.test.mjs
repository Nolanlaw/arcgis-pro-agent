import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {DatabaseSync} from 'node:sqlite';
import {setTimeout as delay} from 'node:timers/promises';
import {Client} from '@modelcontextprotocol/client';
import {StdioClientTransport} from '@modelcontextprotocol/client/stdio';

const source = fileURLToPath(new URL('../src/', import.meta.url));
const scratch = fileURLToPath(new URL('../work/', import.meta.url));

async function fixture(t) {
  await fs.mkdir(scratch, {recursive: true});
  const sandbox = await fs.mkdtemp(path.join(scratch, 'daemon-lifecycle-'));
  const root = path.join(sandbox, 'installation');
  await fs.mkdir(path.join(root, 'src'), {recursive: true});
  await fs.mkdir(path.join(root, 'state'));
  await fs.mkdir(path.join(root, 'workspace'));
  // Exercise the real daemon, client and Engine, with a private pipe/database.
  const daemon = (await fs.readFile(path.join(source, 'daemon.mjs'), 'utf8'))
    .replace("'./engine.mjs'", JSON.stringify(pathToFileURL(path.join(source, 'engine.mjs')).href));
  await fs.writeFile(path.join(root, 'src/daemon.mjs'), daemon);
  await fs.copyFile(path.join(source, 'client.mjs'), path.join(root, 'src/client.mjs'));
  const client = await import(pathToFileURL(path.join(root, 'src/client.mjs')));
  const paths = client.resolveRuntimePaths(root, {
    stateDir: path.join(root, 'state'), workspaceRoot: path.join(root, 'workspace'), configPath: path.join(root, 'config.local.json'),
    pipe: '\\\\.\\pipe\\ArcGISProAgent-test-' + randomUUID(),
  });
  await fs.writeFile(paths.configPath, JSON.stringify({node: process.execPath}));
  const env = {...process.env, ARCGIS_PRO_AGENT_CONFIG: paths.configPath, ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir,
    ARCGIS_PRO_AGENT_WORKSPACE_ROOT: paths.workspaceRoot, ARCGIS_PRO_AGENT_PIPE: paths.pipe};
  const rpc = (action, args, options) => client.rpc(action, args, {paths, ...options});
  const children = [];
  t.after(async () => {
    for (const run of children) if (run.child.exitCode === null) run.child.kill();
    await Promise.allSettled(children.map(run => run.exit));
    assert.equal(path.dirname(sandbox), path.resolve(scratch));
    await fs.rm(sandbox, {recursive: true});
  });
  function start() {
    const child = spawn(process.execPath, [path.join(root, 'src/daemon.mjs')],
      {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'], env});
    let stderr = '';
    const exit = new Promise((resolve, reject) => {
      child.once('error', reject);
      child.once('exit', (code, signal) => resolve({code, signal}));
    });
    const ready = new Promise((resolve, reject) => {
      child.stderr.on('data', bytes => {
        stderr += bytes;
        for (const line of stderr.split('\n')) {
          try { const event = JSON.parse(line); if (event.event === 'ready') resolve(event); }
          catch { /* Node warnings are retained as diagnostics. */ }
        }
      });
      exit.then(result => reject(Error('Companion exited before ready: ' + JSON.stringify(result) + '\n' + stderr)), reject);
    });
    // Losers in a concurrent startup legitimately exit without becoming ready.
    ready.catch(() => {});
    const run = {child, exit, ready, stderr: () => stderr};
    children.push(run);
    return run;
  }
  async function stop(run) {
    assert.deepEqual(await rpc('shutdown', {}, {start: false}), {stopped: true});
    assert.equal((await run.exit).code, 0, run.stderr());
  }
  return {root, paths, env, rpc, start, stop};
}

const options = {skip: process.platform !== 'win32', timeout: 20000};

test('a corrupt legacy lock cannot prevent startup or restart', options, async t => {
  const f = await fixture(t), legacy = Buffer.alloc(50);
  await fs.writeFile(path.join(f.root, 'state/daemon.lock'), legacy);
  for (let attempt = 0; attempt < 2; attempt++) {
    const run = f.start(); await run.ready;
    const status = await f.rpc('status', {}, {start: false});
    assert.equal(status.pid, run.child.pid);
    assert.deepEqual(status.activeJobs, []);
    assert.equal(status.queued, 0);
    await f.stop(run);
  }
  assert.deepEqual(await fs.readFile(path.join(f.root, 'state/daemon.lock')), legacy);
});

test('concurrent startup has one owner and losers never recover the active database', options, async t => {
  const f = await fixture(t);
  await fs.writeFile(path.join(f.root, 'state/daemon.lock'), JSON.stringify({pid: process.pid}));
  const owner = f.start(); await owner.ready;
  const db = new DatabaseSync(path.join(f.root, 'state/jobs.sqlite'));
  try {
    db.prepare('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)')
      .run('sentinel', 'sentinel', 'fixture', 'fixture', 'running', null, 'fixture', 'fixture');
    const rivals = Array.from({length: 6}, () => f.start());
    for (const run of rivals) assert.equal((await run.exit).code, 0, run.stderr());
    assert.equal((await f.rpc('status', {}, {start: false})).pid, owner.child.pid);
    assert.equal(db.prepare("SELECT state FROM jobs WHERE id='sentinel'").get().state, 'running');
  } finally { db.close(); }
  await f.stop(owner);
});

test('Engine initialization failure releases the pipe and preserves the corrupt database', options, async t => {
  const f = await fixture(t), database = path.join(f.root, 'state/jobs.sqlite');
  const corrupt = Buffer.from('not a SQLite database');
  await fs.writeFile(database, corrupt);
  const failed = f.start();
  assert.equal((await failed.exit).code, 1, failed.stderr());
  assert.deepEqual(await fs.readFile(database), corrupt);
  await fs.rename(database, path.join(f.root, 'state/invalid-jobs.sqlite'));
  const repaired = f.start(); await repaired.ready;
  assert.equal((await f.rpc('status', {}, {start: false})).pid, repaired.child.pid);
  await f.stop(repaired);
});

test('auto-start propagates separated paths and exposes outcome reconciliation through MCP', options, async t => {
  const f = await fixture(t);
  const paths = f.paths;
  const stateDir = path.join(path.dirname(f.root), 'separate-state');
  const rpc = (action, args, options) => f.rpc(action, args, {...options, paths: {...paths, stateDir}});
  let status;
  try {
    status = await rpc('status');
    assert.equal(status.stateDir, stateDir);
    assert.equal(status.installRoot, f.root);
    assert.equal(status.workspaceRoot, paths.workspaceRoot);
    assert.match(await fs.readFile(path.join(stateDir, 'daemon.log'), 'utf8'), /"event":"ready"/);
    assert.ok((await fs.stat(path.join(stateDir, 'receipts'))).isDirectory());
    const db = new DatabaseSync(path.join(stateDir, 'jobs.sqlite'));
    try {
      const time = new Date().toISOString();
      db.prepare('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)')
        .run('fixture', 'unknown-key', 'fixture', 'fixture', 'outcome_unknown', null, time, time);
      db.prepare("INSERT INTO resource_locks VALUES('fixture','fixture','unknown-key','quarantined',?,?,NULL)").run(time, time);
      const client = new Client({name: 'reconciliation-contract-test', version: '1'});
      try {
        await client.connect(new StdioClientTransport({command: process.execPath, args: [path.join(source, 'mcp.mjs')], stderr: 'pipe',
          env: {...f.env, ARCGIS_PRO_AGENT_STATE_DIR: stateDir}}));
        const response = await client.callTool({name: 'reconcile_outcome', arguments: {
          jobId: 'fixture', resolution: 'confirmed_not_applied', evidenceSummary: 'Readback checked the isolated fixture', authorizationScope: 'test fixture',
        }});
        assert.ok(!response.isError, JSON.stringify(response.content));
        const observed = await rpc('lookup_operation', {operationKey: 'unknown-key'}, {start: false});
        assert.equal(observed.state, 'outcome_unknown');
        assert.equal(observed.result.reconciliation.resolution, 'confirmed_not_applied');
        assert.equal(db.prepare('SELECT count(*) AS n FROM resource_locks').get().n, 0);
      } finally { await client.close(); }
    } finally { db.close(); }
  } finally {
    if (status) {
      assert.deepEqual(await rpc('shutdown', {}, {start: false}), {stopped: true});
      for (let n = 0; n < 100; n++) {
        try { process.kill(status.pid, 0); } catch (error) { if (error.code === 'ESRCH') break; throw error; }
        if (n === 99) assert.fail('The test companion did not exit after shutdown');
        await delay(10);
      }
    }
  }
});

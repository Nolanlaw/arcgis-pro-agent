import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {DatabaseSync} from 'node:sqlite';

const source = fileURLToPath(new URL('../src/', import.meta.url));
const scratch = fileURLToPath(new URL('../work/', import.meta.url));

async function fixture(t) {
  await fs.mkdir(scratch, {recursive: true});
  const root = await fs.mkdtemp(path.join(scratch, 'daemon-lifecycle-'));
  await fs.mkdir(path.join(root, 'src'));
  await fs.mkdir(path.join(root, 'state'));
  // Exercise the real daemon, client and Engine, with a private pipe/database.
  const daemon = (await fs.readFile(path.join(source, 'daemon.mjs'), 'utf8'))
    .replace("'./engine.mjs'", JSON.stringify(pathToFileURL(path.join(source, 'engine.mjs')).href));
  await fs.writeFile(path.join(root, 'src/daemon.mjs'), daemon);
  await fs.copyFile(path.join(source, 'client.mjs'), path.join(root, 'src/client.mjs'));
  const client = await import(pathToFileURL(path.join(root, 'src/client.mjs')));
  const children = [];
  t.after(async () => {
    for (const run of children) if (run.child.exitCode === null) run.child.kill();
    await Promise.allSettled(children.map(run => run.exit));
    assert.equal(path.dirname(root), path.resolve(scratch));
    await fs.rm(root, {recursive: true});
  });
  function start() {
    const child = spawn(process.execPath, [path.join(root, 'src/daemon.mjs')],
      {windowsHide: true, stdio: ['ignore', 'ignore', 'pipe']});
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
    assert.deepEqual(await client.rpc('shutdown', {}, {start: false}), {stopped: true});
    assert.equal((await run.exit).code, 0, run.stderr());
  }
  return {root, client, start, stop};
}

const options = {skip: process.platform !== 'win32', timeout: 20000};

test('a corrupt legacy lock cannot prevent startup or restart', options, async t => {
  const f = await fixture(t), legacy = Buffer.alloc(50);
  await fs.writeFile(path.join(f.root, 'state/daemon.lock'), legacy);
  for (let attempt = 0; attempt < 2; attempt++) {
    const run = f.start(); await run.ready;
    const status = await f.client.rpc('status', {}, {start: false});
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
    assert.equal((await f.client.rpc('status', {}, {start: false})).pid, owner.child.pid);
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
  assert.equal((await f.client.rpc('status', {}, {start: false})).pid, repaired.child.pid);
  await f.stop(repaired);
});

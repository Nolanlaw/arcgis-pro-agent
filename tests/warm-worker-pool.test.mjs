import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { Engine } from '../src/engine.mjs';
import { warmEligible } from '../src/core/worker_supervisor.mjs';

const repo = fileURLToPath(new URL('../', import.meta.url));
const fixtures = path.join(repo, 'work', 'bench-p1-3');
const processTest = { timeout: 20000 };
const mockArcPy = String.raw`import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

DEFAULTS = dict(workspace=None, scratchWorkspace=None, overwriteOutput=True, cellSize=None, mask=None, extra=None)
env = SimpleNamespace(**DEFAULTS)

class EnvManager:
    def __init__(self, **values):
        self.values = values
    def __enter__(self):
        self.old = {key: getattr(env, key) for key in self.values}
        vars(env).update(self.values)
    def __exit__(self, *exc):
        vars(env).update(self.old)

def ResetEnvironments():
    vars(env).update(DEFAULTS)

def ClearWorkspaceCache():
    root = Path(os.environ['ARCGIS_PRO_AGENT_WORKSPACE_ROOT'])
    with (root / ('clears-' + str(os.getpid()))).open('a') as log:
        log.write('cleared\n')

def GetInstallInfo():
    return {'Version':'mock'}

def ListTools():
    return ['GetCount_management']

def ListEnvironments():
    return ['workspace', 'scratchWorkspace']

def Exists(path):
    if 'child' in Path(path).name:
        p = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(90)'],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        Path(path + '.pid').write_text(str(p.pid), encoding='utf-8')
        if 'crash' in path:
            os._exit(81)
        time.sleep(90)
    return Path(path).is_file()

def Describe(path):
    return SimpleNamespace()

def GetParameterInfo(tool):
    return [
        SimpleNamespace(direction='Input', name='in_rows', parameterType='Required', datatype='Table View'),
        SimpleNamespace(direction='Output', name='row_count', parameterType='Derived', datatype='Long'),
    ]

class Result:
    outputCount = 1
    def getOutput(self, index):
        return '1'
    def getMessages(self):
        return 'mock query complete'

def GetCount_management(path):
    log = Path(path + '.env.json')
    log.write_text(json.dumps({
        **vars(env), 'pid': os.getpid(), 'temp': tempfile.gettempdir(),
        'variables': {key:os.environ.get(key) for key in ('TEMP', 'TMP', 'ARCTMPDIR')},
        'pathPreserved': os.environ.get('PATH') == os.environ.get('ARCGIS_TEST_EXPECTED_PATH'),
        'encoding': os.environ.get('PYTHONIOENCODING'),
    }), encoding='utf-8')
    if Path(path).name.startswith('A'):
        env.extra = 'mutation outside the inner GP EnvManager'
        (Path(tempfile.gettempdir()) / 'A-only.txt').write_text('job A', encoding='utf-8')
    print('python stdout ' + Path(path).name)
    print('python stderr ' + Path(path).name, file=sys.stderr)
    os.write(1, b'fd stdout\n')
    os.write(2, b'fd stderr\n')
    return Result()

def GetMessages(level=0):
    return '' if level else 'mock messages'

management = SimpleNamespace(ClearWorkspaceCache=ClearWorkspaceCache)
`;

function pythonExecutable() {
  const candidates = process.platform === 'win32' ? [['py', '-3'], ['python']] : [['python3'], ['python']];
  for (const [command, ...args] of candidates) {
    try {
      return execFileSync(command, [...args, '-B', '-c', 'import sys; print(sys.executable)'],
        { encoding: 'utf8', windowsHide: true, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    } catch { /* Try the next local interpreter entry point. */ }
  }
  throw new Error('A local Python 3 interpreter is required for the subprocess pool tests');
}

async function waitFor(label, check, timeoutMs = 5000) {
  const end = performance.now() + timeoutMs;
  while (performance.now() < end) {
    const value = await check();
    if (value) return value;
    await delay(10);
  }
  assert.fail('Timed out waiting for ' + label);
}

function alive(pid) {
  try { process.kill(pid, 0); return true; }
  catch (error) { if (error.code === 'ESRCH') return false; throw error; }
}

async function assertGone(...pids) {
  await waitFor('worker tree to exit: ' + pids.join(', '), () => pids.every(pid => !alive(pid)));
}

async function fixture(t, workerPool = {}) {
  await fs.mkdir(fixtures, { recursive: true });
  const root = await fs.mkdtemp(path.join(fixtures, 'warm-test-'));
  const configPath = path.join(root, 'config.local.json');
  await fs.writeFile(configPath, JSON.stringify({ proPython: pythonExecutable() }));
  await fs.writeFile(path.join(root, 'arcpy.py'), mockArcPy, 'utf8');
  const keys = ['PYTHONPATH', 'ARCGIS_TEST_EXPECTED_PATH', 'ARCGIS_PRO_AGENT_WORKER_POOL'];
  const previous = Object.fromEntries(keys.map(key => [key, process.env[key]]));
  process.env.PYTHONPATH = root;
  process.env.ARCGIS_TEST_EXPECTED_PATH = process.env.PATH;
  delete process.env.ARCGIS_PRO_AGENT_WORKER_POOL;
  const e = new Engine(root, { installRoot: repo, configPath, workerPool });
  const pids = new Set();
  const track = worker => {
    if (worker?.pid) pids.add(worker.pid);
    if (worker?.launcherPid) pids.add(worker.launcherPid);
  };
  const snapshot = () => {
    const state = e.workerSupervisor.snapshot();
    track(state.active);
    track(state.standby);
    return state;
  };
  t.after(async () => {
    try {
      for (const jobId of e.active.keys()) await e.cancel(jobId);
      await waitFor('Engine jobs to settle', () => e.active.size === 0);
      snapshot();
      await e.close();
      await assertGone(...pids);
    } finally {
      for (const pid of pids) if (alive(pid)) process.kill(pid, 'SIGKILL');
      for (const key of keys) {
        if (previous[key] === undefined) delete process.env[key];
        else process.env[key] = previous[key];
      }
      const resolved = await fs.realpath(root);
      assert.equal(path.dirname(resolved), await fs.realpath(fixtures));
      await fs.rm(resolved, { recursive: true });
    }
  });
  async function input(name) {
    const filename = path.join(root, name + '.txt');
    await fs.writeFile(filename, 'fixture');
    return filename;
  }
  async function run(id, request = { mode: 'catalog' }) {
    const result = await e.worker(request, id, {});
    track(result.worker);
    snapshot();
    assert.equal(result.execution_status, 'succeeded', result.error);
    return result;
  }
  async function childOf(file) {
    const pid = await waitFor('mock worker child', async () => {
      const value = await fs.readFile(file + '.pid', 'utf8').catch(error => {
        if (error.code === 'ENOENT') return null;
        throw error;
      });
      return Number(value) || null;
    });
    pids.add(pid);
    return pid;
  }
  return { e, root, input, run, snapshot, childOf };
}

const count = (file, environment) => ({
  mode: 'gp', tool: 'GetCount_management', executionMode: 'query', parameters: [file], environment,
});

test('warm admission keeps custom tools, scripts, models and in-place GP isolated', () => {
  const warm = [
    'catalog', 'extensions', 'describe', 'verify', 'dataset_schema', 'raster_statistics', 'command_catalog', 'reproject',
    'geometry_audit', 'drillhole_intake', 'drillhole_trace', 'section', 'contacts', 'model_section', 'schema_clone', 'topology_audit',
  ];
  const cold = ['script', 'toolbox_catalog', 'toolbox_run', 'geology_model', 'real_mine', 'batch_layout', 'section_book',
    'workflow', 'model_create', 'model_inspect', 'unknown'];
  for (const mode of warm) assert.equal(warmEligible({ mode }), true, mode);
  for (const mode of cold) assert.equal(warmEligible({ mode }), false, mode);
  for (const request of [
    { tool: 'GetCount_management', executionMode: 'query' }, { tool: 'Buffer_analysis', executionMode: 'create' },
    { tool: 'CopyFeatures_management' }, { tool: 'FeatureToRaster_conversion', executionMode: 'create' },
  ]) assert.equal(warmEligible({ mode: 'gp', ...request }), true, request.tool);
  for (const request of [
    { tool: 'GetCount_management', executionMode: 'in_place' },
    { tool: 'GetCount_management', inPlacePaths: ['data'] },
    { tool: 'DoSomething_myCompany' }, { tool: 'custom.pyt' },
    { tool: 'Buffer_analysis', toolboxPath: 'vendor.atbx' }, { tool: 'Buffer_analysis', parameters: ['local/tool.PYT'] },
    { tool: 'ClassifyPixelsUsingDeepLearning_ia' }, { tool: 'CopyFeatures_management', parameters: { model: 'model.dlpk' } },
  ]) assert.equal(warmEligible({ mode: 'gp', ...request }), false, JSON.stringify(request));
});

test('warm requests share ArcPy while GP environments, native output and temporary directories remain local', processTest, async t => {
  const f = await fixture(t);
  const a = await f.input('A'), b = await f.input('B'), mask = await f.input('mask');
  const first = await f.run('task-A', count(a, { cellSize: 20, mask }));
  const second = await f.run('task-B', count(b));
  assert.equal(second.worker.pid, first.worker.pid);
  assert.equal(first.worker.pool, 'warm');
  assert.equal(first.worker.task_count, 1);
  assert.equal(second.worker.task_count, 2);
  assert.ok(second.worker.rssMb > 0);
  if (process.platform === 'win32') assert.match(first.worker.isolationMechanism, /^(windows_job_object|taskkill)$/);
  const [envA, envB] = await Promise.all([a, b].map(async file => JSON.parse(await fs.readFile(file + '.env.json', 'utf8'))));
  assert.equal(envA.cellSize, 20);
  assert.equal(envA.mask, mask);
  assert.equal(envB.cellSize, null);
  assert.equal(envB.mask, null);
  assert.equal(envB.extra, null);
  for (const [env, result] of [[envA, first], [envB, second]]) {
    assert.equal(env.temp, result.temporary_workspace);
    assert.deepEqual(Object.values(env.variables), [env.temp, env.temp, env.temp]);
    assert.equal(env.workspace, env.temp);
    assert.equal(env.scratchWorkspace, path.join(env.temp, 'scratch'));
    assert.equal(env.overwriteOutput, false);
    assert.equal(env.pathPreserved, true);
    assert.equal(env.encoding, 'utf-8');
  }
  assert.notEqual(envA.temp, envB.temp);
  await fs.access(path.join(envA.temp, 'A-only.txt'));
  await assert.rejects(fs.access(path.join(envB.temp, 'A-only.txt')), { code: 'ENOENT' });
  const workers = path.join(f.e.stateDir, 'workers');
  for (const [own, other] of [['A', 'B'], ['B', 'A']]) {
    const log = await fs.readFile(path.join(workers, `task-${own}.log`), 'utf8');
    assert.match(log, new RegExp('python stdout ' + own));
    assert.match(log, new RegExp('python stderr ' + own));
    assert.match(log, /fd stdout/);
    assert.match(log, /fd stderr/);
    assert.doesNotMatch(log, new RegExp('python stdout ' + other));
  }
  assert.equal((await fs.readFile(path.join(f.root, 'clears-' + first.worker.pid), 'utf8')).trim().split(/\r?\n/).length, 2);
});

test('maxTasksPerWorker retires the old tree and Engine.close reaps active and standby', processTest, async t => {
  const f = await fixture(t, { maxTasksPerWorker: 2 });
  const first = await f.run('task-1');
  const second = await f.run('task-2');
  assert.equal(second.worker.pid, first.worker.pid);
  assert.equal(second.worker.task_count, 2);
  await assertGone(first.worker.pid);
  const third = await f.run('task-3');
  assert.notEqual(third.worker.pid, first.worker.pid);
  assert.equal(third.worker.task_count, 1);
  const standby = await waitFor('standby launch', () => f.snapshot().standby?.launcherPid);
  await f.e.close();
  await assertGone(third.worker.pid, standby);
  assert.deepEqual(f.snapshot(), { active: null, standby: null });
});

test('an observed RSS above the configured limit rotates the warm worker', processTest, async t => {
  const f = await fixture(t, { maxRssMb: 1 });
  const first = await f.run('rss-1');
  assert.ok(first.worker.rssMb > 1);
  await assertGone(first.worker.pid);
  const second = await f.run('rss-2');
  assert.notEqual(second.worker.pid, first.worker.pid);
  assert.equal(second.worker.task_count, 1);
});

test('crash kills the Windows process tree and the next request succeeds within two seconds', {
  ...processTest, skip: process.platform !== 'win32',
}, async t => {
  const f = await fixture(t);
  const initial = await f.run('first');
  await waitFor('initialized standby', () => f.snapshot().standby?.ready);
  const source = await f.input('child-crash');
  const started = performance.now();
  await assert.rejects(f.e.worker({ mode: 'verify', checks: [{ path: source }] }, 'crash', {}), /Warm worker exited/);
  const descendant = await f.childOf(source);
  const result = await f.run('after-crash');
  assert.notEqual(result.worker.pid, initial.worker.pid);
  assert.ok(performance.now() - started < 2000, 'The next job exceeded the recovery budget');
  await assertGone(initial.worker.pid, descendant);
});

test('warm timeout destroys a running task and its child and recovers', {
  ...processTest, skip: process.platform !== 'win32',
}, async t => {
  const f = await fixture(t, { taskTimeoutMs: 1200 });
  const initial = await f.run('first');
  const source = await f.input('child-slow');
  await assert.rejects(f.e.worker({ mode: 'verify', checks: [{ path: source }] }, 'timeout', {}), /timed out/);
  await assertGone(initial.worker.pid, await f.childOf(source));
  assert.notEqual((await f.run('after-timeout')).worker.pid, initial.worker.pid);
});

test('cancelling an actual running worker records the stopped tree and does not replay the job', {
  ...processTest, skip: process.platform !== 'win32',
}, async t => {
  const f = await fixture(t);
  const initial = await f.run('warm-up');
  const source = await f.input('child-cancel');
  const prepared = await f.e.prepare({ capabilityId: 'worker.verify', arguments: { checks: [{ path: source }] },
    authorizationScope: 'test fixture' });
  const job = f.e.start({ preparedId: prepared.preparedId, operationKey: 'cancel-mock-worker' });
  const descendant = await f.childOf(source);
  assert.equal(f.e.get(job.id).state, 'running');
  await f.e.cancel(job.id);
  const terminal = await waitFor('cancellation receipt', () => !f.e.active.has(job.id) && f.e.get(job.id));
  assert.equal(terminal.state, 'cancelled');
  assert.equal(f.e.db.prepare('SELECT cancel_dispatch_status FROM job_controls WHERE job_id=?').get(job.id).cancel_dispatch_status, 'tree_stopped');
  assert.equal(f.e.start({ preparedId: prepared.preparedId, operationKey: job.operation_key }).id, job.id);
  await assertGone(initial.worker.pid, descendant);
});

test('scripts use a separate process and isolated mode drains both warm slots', processTest, async t => {
  const f = await fixture(t);
  const warm = await f.run('warm-start');
  const standby = await waitFor('spare launch', () => f.snapshot().standby?.launcherPid);
  const scriptPath = path.join(f.root, 'reviewed.py');
  await fs.writeFile(scriptPath, 'RESULT = {"scope":"isolated script"}\n');
  const script = await f.run('script', { mode: 'script', scriptPath });
  assert.equal(script.worker.pool, 'isolated');
  assert.notEqual(script.worker.pid, warm.worker.pid);
  assert.deepEqual(script.script_result, { scope: 'isolated script' });
  assert.equal(f.snapshot().active.pid, warm.worker.pid);
  process.env.ARCGIS_PRO_AGENT_WORKER_POOL = 'isolated';
  const first = await f.run('cold-1'), second = await f.run('cold-2');
  assert.equal(first.worker.pool, 'isolated');
  assert.equal(second.worker.pool, 'isolated');
  assert.notEqual(first.worker.pid, second.worker.pid);
  assert.deepEqual(f.snapshot(), { active: null, standby: null });
  await assertGone(warm.worker.pid, standby, script.worker.pid, first.worker.pid, second.worker.pid);
});

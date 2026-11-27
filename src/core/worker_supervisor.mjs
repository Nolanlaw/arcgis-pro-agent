import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs/promises';
import { closeSync, existsSync, mkdirSync, openSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import policy from './warm_worker_policy.json' with { type: 'json' };

const windows = process.platform === 'win32';
const execute = promisify(execFile);
const warmModes = new Set(policy.modes);
const standardGpAliases = new Set(policy.standardGpAliases);
const externalToolOrModel = new RegExp(policy.externalToolOrModel, 'i');
const launcherCandidates = [
  fileURLToPath(new URL('./worker_process.py', import.meta.url)),
  fileURLToPath(new URL('./core/worker_process.py', import.meta.url)),
];
const launcher = launcherCandidates.find(p => existsSync(p)) ?? launcherCandidates[0];
const shutdownTimeoutMs = 1500;

export function warmEligible(request) {
  if (!warmModes.has(request.mode)) return false;
  if (request.mode !== 'gp') return true;
  const alias = /^[a-z][a-z0-9_]*_([a-z0-9]+)$/i.exec(request.tool)?.[1].toLowerCase();
  return standardGpAliases.has(alias) && ['query', 'create'].includes(request.executionMode ?? 'create')
    && !request.toolbox && !request.toolboxPath && !request.scriptPath && !request.confirmInPlace
    && !request.inPlacePaths?.length && !externalToolOrModel.test(JSON.stringify(request));
}

class ProcessTree {
  constructor(python, args, options, isolationPath, logPath) {
    this.isolationPath = isolationPath;
    this.logPath = logPath;
    this.child = spawn(python, args, { ...options, windowsHide: true, detached: !windows });
    this.done = new Promise(resolve => {
      this.child.once('error', error => { this.spawnError = error; });
      this.child.once('close', (code, signal) => {
        this.exited = true;
        resolve({ code, signal });
      });
    });
  }

  async isolation() {
    if (!this.isolationInfo) {
      const info = JSON.parse(await fs.readFile(this.isolationPath, 'utf8'));
      if (info.pid !== this.child.pid) throw new Error('Worker isolation PID mismatch');
      this.isolationInfo = info;
    }
    return this.isolationInfo;
  }

  stop(reason) {
    this.abortReason ??= reason;
    return this.stopping ??= this.terminate();
  }

  async terminate() {
    const pid = this.child.pid;
    if (pid && this.child.exitCode === null && this.child.signalCode === null) {
      try {
        if (!windows) process.kill(-pid, 'SIGKILL');
        else {
          const info = await this.isolation().catch(() => null);
          if (this.child.exitCode === null && this.child.signalCode === null) {
            if (info?.isolationMechanism === 'windows_job_object') this.child.kill('SIGKILL');
            else await execute('taskkill.exe', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, timeout: 5000 });
          }
        }
      } catch (error) {
        if (error.code !== 'ESRCH' && this.child.exitCode === null && this.child.signalCode === null) throw error;
      }
    }
    await this.done;
  }
}

class WarmProcess {
  constructor(tree, settings) {
    this.tree = tree;
    this.settings = settings;
    this.started = performance.now();
    const lines = createInterface({ input: tree.child.stdout, crlfDelay: Infinity });
    lines.on('line', line => {
      try {
        const frame = JSON.parse(line);
        if (!this.pending || frame.jsonrpc !== '2.0' || frame.id !== this.pending.id) {
          throw new Error('Uncorrelated warm worker response');
        }
        if (frame.error) this.settle(new Error('Warm worker: ' + frame.error.message));
        else this.settle(null, frame.result);
      } catch (error) {
        this.protocolError = error;
        this.settle(error);
      }
    });
    tree.child.stdin.on('error', error => this.settle(error));
    tree.done.then(({ code, signal }) => {
      lines.close();
      this.settle(tree.abortReason ?? tree.spawnError ?? new Error(
        `Warm worker exited (${signal ?? code}); inspect ${tree.logPath}`));
    });
  }

  settle(error, result) {
    const pending = this.pending;
    if (!pending) return;
    this.pending = null;
    clearTimeout(pending.timer);
    if (error) pending.reject(error);
    else pending.resolve(result);
  }

  async call(method, params, timeoutMs) {
    if (this.protocolError) throw this.protocolError;
    if (this.tree.abortReason) throw this.tree.abortReason;
    if (this.tree.exited || this.tree.child.stdin.destroyed) throw new Error('Warm worker is closed');
    if (this.pending) throw new Error('Warm worker must finish its current request first');
    const id = randomUUID();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => this.settle(new Error(`Warm worker ${method} timed out after ${timeoutMs} ms`)), timeoutMs);
      this.pending = { id, resolve, reject, timer };
      this.tree.child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
    });
  }

  async shutdown() {
    if (this.tree.stopping) return this.tree.stopping;
    if (this.details && !this.pending && !this.tree.exited) {
      try {
        await this.call('shutdown', {}, shutdownTimeoutMs);
        if (await Promise.race([this.tree.done.then(() => true), delay(shutdownTimeoutMs, false, { ref: false })])) return;
      } catch { /* The process tree is terminated below if graceful shutdown failed. */ }
    }
    await this.tree.stop(new Error('Warm worker retired'));
  }
}

function limit(value, fallback, name, integer = true) {
  value ??= fallback;
  if (value !== undefined && (typeof value !== 'number' || !Number.isFinite(value) || value <= 0 || (integer && !Number.isSafeInteger(value)))) {
    throw new Error('Invalid workerPool.' + name);
  }
  return value;
}

export class WorkerSupervisor {
  constructor({ installRoot, workspaceRoot, stateDir, configPath, mounts, telemetry }, options = {}) {
    Object.assign(this, { installRoot, workspaceRoot, configPath, options, mounts, telemetry });
    this.workerDir = path.join(stateDir, 'workers');
    this.trees = new Set();
    this.executing = new Map();
    this.serial = Promise.resolve();
    this.warmRequests = 0;
  }

  async configuration() {
    const config = JSON.parse(await fs.readFile(this.configPath, 'utf8'));
    const python = config?.proPython;
    if (typeof python !== 'string' || !python.trim()) throw new Error('Configured Pro Python path required');
    const propy = config.propy;
    if (propy !== undefined && (!windows || typeof propy !== 'string' || !path.isAbsolute(propy) || !/\.bat$/i.test(propy))) {
      throw new Error('Configured propy must be an absolute Windows batch path');
    }
    const pool = { ...config.workerPool, ...this.options };
    const mode = this.options.mode ?? process.env.ARCGIS_PRO_AGENT_WORKER_POOL ?? config.workerPool?.mode ?? 'warm';
    if (!['isolated', 'warm'].includes(mode)) throw new Error('Worker pool mode must be isolated or warm');
    const settings = {
      python, propy, mode,
      maxTasksPerWorker: limit(pool.maxTasksPerWorker, 50, 'maxTasksPerWorker'),
      maxRssMb: limit(pool.maxRssMb, 4096, 'maxRssMb', false),
      startupTimeoutMs: limit(pool.startupTimeoutMs, 60000, 'startupTimeoutMs'),
      taskTimeoutMs: limit(pool.taskTimeoutMs, undefined, 'taskTimeoutMs'),
    };
    return { ...settings, key: JSON.stringify(settings) };
  }

  launch(settings, scriptName, args, isolationPath, logPath, warm = false) {
    if (this.closing) throw new Error('Worker supervisor is closed');
    const installed = path.join(this.installRoot, 'src', scriptName);
    const script = existsSync(installed) ? installed : fileURLToPath(new URL('../' + scriptName, import.meta.url));
    const userHome = process.env.USERPROFILE || os.homedir();
    const env = { ...process.env, ...this.mounts?.workerEnvironment(), ARCGIS_PRO_AGENT_WORKSPACE_ROOT: this.workspaceRoot,
      USERPROFILE: userHome, APPDATA: process.env.APPDATA || path.join(userHome, 'AppData', 'Roaming'),
      LOCALAPPDATA: process.env.LOCALAPPDATA || path.join(userHome, 'AppData', 'Local'),
      PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' };
    if (warm) {
      const temp = path.join(path.dirname(isolationPath), 'temp');
      mkdirSync(temp);
      Object.assign(env, { TEMP: temp, TMP: temp, ARCTMPDIR: temp });
    }
    const log = openSync(logPath, 'w');
    let tree;
    try {
      tree = new ProcessTree(settings.python, ['-u', '-B', launcher, String(process.pid), isolationPath, settings.propy ?? '-', script, ...args],
        { env, stdio: warm ? ['pipe', 'pipe', log] : ['ignore', log, log] }, isolationPath, logPath);
    } finally {
      closeSync(log);
    }
    this.trees.add(tree);
    tree.done.then(() => this.trees.delete(tree));
    return tree;
  }

  queue(action) {
    this.warmRequests++;
    const result = this.serial.then(action);
    this.serial = result.catch(() => {}).finally(() => { this.warmRequests--; });
    return result;
  }

  startWarm(settings) {
    const directory = path.join(this.workerDir, 'warm-' + randomUUID());
    mkdirSync(directory);
    const log = path.join(directory, 'startup.log');
    const tree = this.launch(settings, 'warm_arcpy_worker.py', [this.workerDir, log], path.join(directory, 'isolation.json'), log, true);
    const worker = new WarmProcess(tree, settings);
    worker.ready = (async () => {
      try {
        const reply = await worker.call('ping', {}, settings.startupTimeoutMs);
        const isolation = await tree.isolation();
        if (!Number.isSafeInteger(reply?.pid) || reply.task_count !== 0 || !(reply.rssMb > 0) || reply.cleanupErrors) {
          throw new Error('Warm worker did not report a healthy ArcPy runtime');
        }
        worker.details = { ...isolation, launcherPid: isolation.pid, ...reply, startupMs: performance.now() - worker.started };
        return worker;
      } catch (error) {
        await tree.stop(error);
        throw error;
      }
    })();
    worker.ready.catch(() => {});
    tree.done.then(() => this.warmExited(worker));
    return worker;
  }

  warmExited(worker) {
    if (this.standby === worker) {
      this.standby = null;
      if (worker.details) this.warmSpare();
    }
    if (this.active === worker) {
      this.active = null;
      if (!this.closing && worker.details) this.activate(worker.settings).catch(() => {});
    }
  }

  warmSpare() {
    if (this.closing || !this.active?.details || this.standby) return;
    try { this.standby = this.startWarm(this.active.settings); }
    catch (error) { console.error('Unable to start spare ArcPy worker:', error.message); }
  }

  async activate(settings) {
    if (this.closing) throw new Error('Worker supervisor is closed');
    if (!this.active) {
      this.active = this.standby ?? this.startWarm(settings);
      this.standby = null;
    }
    const worker = await this.active.ready;
    if (this.active === worker) this.warmSpare();
    return worker;
  }

  async clearWarm() {
    const retired = [this.active, this.standby].filter(Boolean);
    this.active = this.standby = null;
    await Promise.all(retired.map(worker => worker.shutdown()));
  }

  startHeartbeat() {
    if (this.heartbeat) return;
    this.heartbeat = setInterval(() => {
      if (this.warmRequests || !this.active?.details) return;
      this.queue(async () => {
        const worker = this.active;
        if (!worker?.details) return;
        try {
          const status = await worker.call('ping', {}, 5000);
          if (status.cleanupErrors || status.rssMb >= worker.settings.maxRssMb) await worker.shutdown();
        } catch (error) { await worker.tree.stop(error); }
      }).catch(error => console.error('ArcPy heartbeat cleanup failed:', error.message));
    }, 15000).unref();
  }

  async run(request, jobId, activity, beforeDispatch) {
    const work = () => this.runRequest(request, jobId, activity, beforeDispatch);
    return this.telemetry ? this.telemetry.run('worker_supervisor.run', { jobId, attributes: { 'arcgis.worker.mode': request.mode } }, work) : work();
  }

  async runRequest(request, jobId, activity, beforeDispatch) {
    if (this.closing) throw new Error('Worker supervisor is closed');
    if (typeof jobId !== 'string' || !/^[a-z0-9_-]{1,128}$/i.test(jobId)) throw new Error('Invalid worker job ID');
    const settings = await this.configuration();
    await fs.mkdir(this.workerDir, { recursive: true });
    const requestPath = path.join(this.workerDir, jobId + '.json');
    await fs.writeFile(requestPath, JSON.stringify(request), { flag: 'wx' });
    if (settings.mode === 'warm' && warmEligible(request)) {
      return this.queue(async () => {
        if (this.active && this.active.settings.key !== settings.key) await this.clearWarm();
        const worker = await (this.telemetry ? this.telemetry.run('arcpy.warm.activate', {}, () => this.activate(settings)) : this.activate(settings));
        this.startHeartbeat();
        const run = () => this.runWarm(worker, settings, requestPath, jobId, activity, beforeDispatch);
        return this.telemetry ? this.telemetry.run('arcpy.warm', { kind: 3 }, run) : run();
      });
    }
    if (settings.mode === 'isolated' && this.active) await this.queue(() => this.clearWarm());
    const script = request.mode === 'camel_table_sample' ? 'core/camel_table_sample.py' : 'arcpy_worker.py';
    const run = () => this.runIsolated(settings, requestPath, jobId, activity, beforeDispatch, script);
    return this.telemetry ? this.telemetry.run('arcpy.isolated', { kind: 3 }, run) : run();
  }

  track(jobId, tree, activity) {
    if (activity) activity.worker = tree.child;
    this.executing.set(jobId, tree);
  }

  untrack(jobId, activity) {
    this.executing.delete(jobId);
    if (activity) activity.worker = null;
  }

  async runWarm(worker, settings, requestPath, jobId, activity, beforeDispatch) {
    beforeDispatch?.();
    if (this.closing) throw new Error('Worker supervisor is closed');
    const { tree } = worker;
    this.track(jobId, tree, activity);
    try {
      const reply = await worker.call('run', { requestPath, jobId, workspaceRoot: this.workspaceRoot }, settings.taskTimeoutMs ?? 600000);
      if (reply?.pid !== worker.details.pid || reply.task_count !== worker.details.task_count + 1) throw new Error('Warm worker task identity mismatch');
      const result = JSON.parse(await fs.readFile(requestPath.replace(/\.json$/, '.result.json'), 'utf8'));
      if (tree.abortReason) throw tree.abortReason;
      Object.assign(worker.details, reply);
      const metadata = { ...worker.details, pool: 'warm' };
      this.untrack(jobId, activity);
      if (reply.task_count >= settings.maxTasksPerWorker || reply.rssMb >= settings.maxRssMb || reply.cleanupErrors) await worker.shutdown();
      return { ...result, worker: metadata };
    } catch (error) {
      await tree.stop(error);
      throw tree.abortReason;
    } finally {
      this.untrack(jobId, activity);
    }
  }

  async runIsolated(settings, requestPath, jobId, activity, beforeDispatch, script) {
    beforeDispatch?.();
    const base = requestPath.slice(0, -5);
    const tree = this.launch(settings, script, [requestPath], base + '.isolation.json', base + '.log');
    this.track(jobId, tree, activity);
    const timer = settings.taskTimeoutMs === undefined ? null : setTimeout(() => {
      tree.stop(new Error(`Isolated worker timed out after ${settings.taskTimeoutMs} ms`))
        .catch(error => console.error('ArcPy process-tree termination failed:', error.message));
    }, settings.taskTimeoutMs);
    try {
      const exit = await tree.done;
      if (tree.abortReason) throw tree.abortReason;
      if (tree.spawnError) throw tree.spawnError;
      let result;
      try { result = JSON.parse(await fs.readFile(base + '.result.json', 'utf8')); }
      catch (error) { throw new Error(`Worker exited ${exit.signal ?? exit.code}; inspect ${tree.logPath}`, { cause: error }); }
      return { ...result, worker: { ...await tree.isolation(), pool: 'isolated' } };
    } finally {
      clearTimeout(timer);
      this.untrack(jobId, activity);
    }
  }

  cancellation(jobId) {
    const tree = this.executing.get(jobId);
    return tree ? () => tree.stop(new Error('WORKER_CANCELLED: process tree stopped; inspect any staged outputs')) : null;
  }

  snapshot() {
    const describe = slot => slot && { launcherPid: slot.tree.child.pid, ready: !!slot.details, ...slot.details };
    return { active: describe(this.active) ?? null, standby: describe(this.standby) ?? null };
  }

  close() {
    if (!this.closePromise) {
      this.closing = true;
      clearInterval(this.heartbeat);
      const warm = new Set([this.active?.tree, this.standby?.tree]);
      this.closePromise = Promise.all([
        this.clearWarm(),
        ...[...this.trees].filter(tree => !warm.has(tree)).map(tree => tree.stop(new Error('Worker supervisor closed'))),
      ]).then(() => {});
    }
    return this.closePromise;
  }
}

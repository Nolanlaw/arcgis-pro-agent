import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { Engine } from '../../src/engine.mjs';

const repo = fileURLToPath(new URL('../../', import.meta.url));
const bench = path.join(repo, 'work', 'bench-p1-3');
const reportFile = path.join(bench, 'warm-pool-report.json');
await fs.mkdir(bench, { recursive: true });
const root = await fs.mkdtemp(path.join(bench, 'native-'));
const pids = new Set();
const engines = [];
const report = {
  startedAt: new Date().toISOString(), runDirectory: root, samplesPerMode: 10,
  timing: 'Engine prepare/start through durable terminal readback, including the first ArcPy startup. P50/P95 are linearly interpolated.',
};

async function waitFor(label, observe, timeout = 180000, interval = 25) {
  const end = performance.now() + timeout;
  while (performance.now() < end) {
    const result = observe();
    if (result) return result;
    await delay(interval);
  }
  throw new Error('Timed out waiting for ' + label);
}

function engine(mode) {
  const value = new Engine(root, {
    installRoot: repo, stateDir: path.join(root, 'state-' + mode),
    workerPool: { mode, startupTimeoutMs: 120000, taskTimeoutMs: 120000 },
  });
  engines.push(value);
  return value;
}

function remember(engine, worker) {
  const slots = engine.workerSupervisor.snapshot();
  for (const process of [slots.active, slots.standby, worker]) {
    if (process?.pid) pids.add(process.pid);
    if (process?.launcherPid) pids.add(process.launcherPid);
  }
  return slots;
}

async function run(engine, capabilityId, args, operationKey) {
  const prepared = await engine.prepare({ capabilityId, arguments: args, authorizationScope: 'Synthetic P1-3 benchmark' });
  const job = engine.start({ preparedId: prepared.preparedId, operationKey });
  const settled = await waitFor(operationKey, () => {
    const state = engine.get(job.id);
    return !engine.active.has(job.id) && !['queued', 'running', 'cancel_requested'].includes(state.state) ? state : null;
  });
  const output = settled.result?.outputs;
  const worker = output?.worker;
  remember(engine, worker);
  assert.equal(settled.state, 'completed', JSON.stringify({ operationKey, id: job.id, error: settled.result?.error ?? output?.error }));
  assert.equal(output.execution_status, 'succeeded');
  assert.ok(!worker.cleanupErrors?.length, JSON.stringify(worker.cleanupErrors));
  return { output, worker, jobId: job.id };
}

function gp(engine, args, key) {
  return run(engine, 'worker.gp', args, key);
}

function timings(samples, totalMs) {
  const sorted = samples.map(sample => sample.ms).sort((a, b) => a - b);
  const quantile = fraction => {
    const position = fraction * (sorted.length - 1), lower = Math.floor(position);
    return sorted[lower] + (sorted[Math.ceil(position)] - sorted[lower]) * (position - lower);
  };
  return { totalMs, p50Ms: quantile(0.5), p95Ms: quantile(0.95), samples };
}

function alive(pid) {
  try { process.kill(pid, 0); return true; }
  catch (error) { if (error.code !== 'ESRCH') throw error; return false; }
}

const fixture = path.join(root, 'fixture.py');
const feature = label => path.join(root, label, 'data.gdb', 'footprint');
const raster = (label, name) => path.join(root, label, name + '.tif');
const query = { tool: 'GetCount_management', executionMode: 'query', parameters: [feature('A')] };
const rasterize = (label, outputPath, environment) => ({
  tool: 'FeatureToRaster_conversion', executionMode: 'create',
  parameters: [feature(label), 'zone', outputPath], outputPath, ...(environment ? { environment } : {}),
});

try {
  assert.equal(process.platform, 'win32', 'This benchmark requires installed Windows ArcGIS Pro 3.7');
  await fs.writeFile(fixture, `from pathlib import Path

root = Path(TASK["fixtureRoot"])
if TASK["phase"] == "setup":
    version = arcpy.GetInstallInfo()["Version"]
    for label, zone in (("A", 11), ("B", 17)):
        directory = root / label
        directory.mkdir()
        gdb = directory / "data.gdb"
        arcpy.management.CreateFileGDB(str(directory), gdb.name)
        sr = arcpy.SpatialReference(3857)
        arcpy.management.CreateFeatureclass(str(gdb), "footprint", "POLYGON", spatial_reference=sr)
        feature = str(gdb / "footprint")
        arcpy.management.AddField(feature, "zone", "LONG")
        points = [(1000, 1000), (1000, 1400), (1400, 1400), (1400, 1000), (1000, 1000)]
        geometry = arcpy.Polygon(arcpy.Array([arcpy.Point(x, y) for x, y in points]), sr)
        with arcpy.da.InsertCursor(feature, ["SHAPE@", "zone"]) as cursor:
            cursor.insertRow([geometry, zone])
    RESULT = {"version": version, "fixtureRows": {"A": 1, "B": 1}}
else:
    features = {label: str(root / label / "data.gdb" / "footprint") for label in ("A", "B")}
    locks = {label: arcpy.TestSchemaLock(feature) for label, feature in features.items()}
    arcpy.management.AddField(features["A"], "lock_probe", "SHORT")
    rasters = {}
    for label, relative in TASK["rasters"].items():
        desc = arcpy.Describe(str(root / relative))
        rasters[label] = {"cellSize": [desc.meanCellWidth, desc.meanCellHeight],
                          "columns": desc.width, "rows": desc.height}
    RESULT = {"exclusiveSchemaLockAvailable": locks, "schemaWriteReadback":
              "lock_probe" in [field.name for field in arcpy.ListFields(features["A"])], "rasters": rasters}
`, 'utf8');
  const cold = engine('isolated');
  const setup = await run(cold, 'worker.script', { scriptPath: fixture, fixtureRoot: root, phase: 'setup' }, 'setup');
  report.arcgisProVersion = setup.output.script_result.version;
  assert.match(report.arcgisProVersion, /^3\.7(?:\.|$)/);
  console.log('ArcGIS Pro ' + report.arcgisProVersion + ' synthetic FileGDB fixtures created');
  const warm = engine('warm');
  report.measurements = {};
  for (const [mode, value] of [['isolated', cold], ['warm', warm]]) {
    const samples = [], start = performance.now();
    for (let i = 1; i <= report.samplesPerMode; i++) {
      const sampleStart = performance.now();
      const { output, worker, jobId } = await gp(value, query, mode + '-count-' + i);
      assert.equal(worker.pool, mode);
      assert.equal(Number(output.derivedValues[0].value), 1);
      const ms = performance.now() - sampleStart;
      samples.push({ jobId, ms, worker, count: 1 });
      console.log(JSON.stringify({ mode, sample: i, ms: Math.round(ms), pid: worker.pid }));
    }
    report.measurements[mode] = timings(samples, performance.now() - start);
  }
  const baseline = report.measurements.isolated;
  const optimized = report.measurements.warm;
  report.reductionPercent = 100 * (1 - optimized.totalMs / baseline.totalMs);
  assert.equal(new Set(baseline.samples.map(x => x.worker.pid)).size, report.samplesPerMode);
  assert.equal(new Set(optimized.samples.map(x => x.worker.pid)).size, 1);

  const outputA = raster('A', 'size_override');
  const outputB = raster('B', 'warm_default');
  const expectedB = raster('B', 'isolated_default');
  const a = await gp(warm, rasterize('A', outputA, { cellSize: 20 }), 'isolation-A');
  const b = await gp(warm, rasterize('B', outputB), 'isolation-B');
  assert.equal(a.worker.pid, b.worker.pid);
  assert.notEqual(a.output.temporary_workspace, b.output.temporary_workspace);
  const scratch = [a, b].map(job => path.join(job.output.temporary_workspace, 'scratch'));
  for (const directory of scratch) assert.ok((await fs.stat(directory)).isDirectory());
  await gp(cold, rasterize('B', expectedB), 'isolation-B-cold-control');
  const audit = await run(cold, 'worker.script', { scriptPath: fixture, fixtureRoot: root, phase: 'audit',
    rasters: { A: path.relative(root, outputA), B: path.relative(root, outputB), isolatedB: path.relative(root, expectedB) },
  }, 'isolation-readback');
  const observed = audit.output.script_result;
  report.isolation = { sameWarmPid: a.worker.pid, jobs: [a.jobId, b.jobId], scratch, ...observed };
  assert.deepEqual(observed.rasters.A.cellSize, [20, 20]);
  assert.notDeepEqual(observed.rasters.B.cellSize, observed.rasters.A.cellSize);
  assert.deepEqual(observed.rasters.B, observed.rasters.isolatedB);
  assert.deepEqual(observed.exclusiveSchemaLockAvailable, { A: true, B: true });
  assert.equal(observed.schemaWriteReadback, true);
  console.log(JSON.stringify({ phase: 'A-to-B', ...observed }));

  const before = await waitFor('initialized standby', () => {
    const snapshot = remember(warm);
    return snapshot.active?.ready && snapshot.standby?.ready ? snapshot : null;
  });
  const crash = performance.now();
  process.kill(before.active.pid, 'SIGKILL');
  const after = await waitFor('standby promotion', () => {
    const snapshot = remember(warm);
    return snapshot.active?.ready && snapshot.active.pid !== before.active.pid ? snapshot : null;
  }, 10000, 5);
  const serviceRecoveryMs = performance.now() - crash;
  const recoveryJob = await gp(warm, query, 'after-strong-kill');
  const nextJobCompletedMs = performance.now() - crash;
  const replacement = await waitFor('replacement standby', () => {
    const snapshot = remember(warm);
    return snapshot.standby?.ready ? snapshot.standby : null;
  });
  report.recovery = {
    killed: before.active, promoted: after.active, replacement, serviceRecoveryMs, nextJobCompletedMs,
    nextJobId: recoveryJob.jobId, nextJobCount: Number(recoveryJob.output.derivedValues[0].value),
  };
  assert.equal(after.active.pid, before.standby.pid);
  assert.equal(recoveryJob.worker.pid, after.active.pid);
  assert.equal(report.recovery.nextJobCount, 1);
  assert.equal(alive(before.active.pid), false);
  assert.ok(serviceRecoveryMs < 2000, 'Service recovery surpassed two seconds');
  assert.ok(report.reductionPercent >= 70, 'Cold-to-warm total reduction is below 70%');
} catch (error) {
  report.error = error.message;
  process.exitCode = 1;
} finally {
  for (const value of engines) remember(value);
  const closes = await Promise.allSettled(engines.map(async value => value.close()));
  const closeErrors = closes.filter(result => result.status === 'rejected').map(result => result.reason.message);
  const remainingPids = [...pids].filter(alive);
  report.cleanup = { trackedWorkerPids: [...pids], remainingPids, closeErrors };
  report.passed = !report.error && !remainingPids.length && !closeErrors.length;
  report.finishedAt = new Date().toISOString();
  if (!report.passed) process.exitCode = 1;
  await fs.writeFile(reportFile, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({
    reportFile, passed: report.passed, reductionPercent: report.reductionPercent,
    serviceRecoveryMs: report.recovery?.serviceRecoveryMs, nextJobCompletedMs: report.recovery?.nextJobCompletedMs,
    remainingPids, error: report.error,
  }));
}

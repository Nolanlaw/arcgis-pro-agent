import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { setImmediate as yieldTurn } from 'node:timers/promises';
import { promisify } from 'node:util';
import { ROOT, resolveRuntimePaths } from '../../src/client.mjs';
import { Engine } from '../../src/engine.mjs';

const exec = promisify(execFile);
const work = path.join(ROOT, 'work', 'bench-p1-0');
const marker = 'P1_0_JSON:';

// One workload for cold and warm executions. Scratch, fixtures and bytecode
// stay within the run directory. Package probing only tries local extensions.
const pythonProbe = String.raw`
import importlib
import json
from pathlib import Path
import sys
import time

mode, directory, repeats, count, tables = sys.argv[1:]
directory = Path(directory)
gdb = directory / "synthetic.gdb"
points = str(gdb / "points")
repeats, count, tables = int(repeats), int(count), int(tables)

def package_probe():
    result = {}
    for name in ("arcgis", "duckdb", "pyarrow"):
        entry = result[name] = {}
        tick = time.perf_counter()
        try:
            module = importlib.import_module(name)
            entry.update(imported=True, version=getattr(module, "__version__", None))
        except Exception as error:
            entry.update(imported=False, error=f"{type(error).__name__}: {error}")
        entry["import_ms"] = (time.perf_counter() - tick) * 1000
        if name == "duckdb" and entry["imported"]:
            try:
                with module.connect(":memory:") as connection:
                    connection.execute("SET autoinstall_known_extensions=false")
                    connection.execute("SET autoload_known_extensions=false")
                    connection.execute("LOAD spatial")
                    entry["spatial_offline"] = connection.execute(
                        "SELECT ST_AsText(ST_Point(1, 2))"
                    ).fetchone()[0] == "POINT (1 2)"
            except Exception as error:
                entry.update(spatial_offline=False, spatial_error=f"{type(error).__name__}: {error}")
    return result

def run_arcpy():
    tick = time.perf_counter()
    import arcpy
    import_ms = (time.perf_counter() - tick) * 1000
    arcpy.SetLogHistory(False)
    arcpy.SetLogMetadata(False)
    if mode == "setup":
        arcpy.management.CreateFileGDB(str(directory), gdb.name)
        arcpy.management.CreateFeatureclass(str(gdb), "points", "POINT", spatial_reference=arcpy.SpatialReference(32618))
        with arcpy.da.InsertCursor(points, ["SHAPE@XY"]) as cursor:
            for i in range(count):
                cursor.insertRow(((500000 + 15 * (i % 100), 4400000 + 15 * (i // 100)),))
        for i in range(tables):
            table = str(gdb / f"sample_{i:02}")
            arcpy.management.CreateTable(str(gdb), f"sample_{i:02}")
            arcpy.management.AddField(table, "value", "LONG")
            with arcpy.da.InsertCursor(table, ["value"]) as cursor:
                for n in range(count):
                    cursor.insertRow((i * count + n,))
        return {"version": arcpy.GetInstallInfo().get("Version"), "tables": tables, "point_rows": count, "rows_per_table": count}
    arcpy.env.workspace = str(gdb)
    arcpy.env.scratchWorkspace = str(gdb)
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        shape = arcpy.Describe(points).shapeType
        described = time.perf_counter()
        rows = int(arcpy.management.GetCount(points)[0])
        counted = time.perf_counter()
        output = r"memory\probe_buffer"
        arcpy.analysis.Buffer(points, output, "5 Meters")
        buffered = time.perf_counter()
        output_rows = int(arcpy.management.GetCount(output)[0])
        arcpy.management.Delete(output)
        assert (shape, rows, output_rows) == ("Point", count, count), (shape, rows, output_rows)
        samples.append({"describe_ms": (described - start) * 1000,
                        "get_count_ms": (counted - described) * 1000,
                        "buffer_ms": (buffered - counted) * 1000,
                        "workload_ms": (time.perf_counter() - start) * 1000,
                        "source_rows": rows, "buffer_rows": output_rows})
    return {"import_ms": import_ms, "samples": samples}

result = package_probe() if mode == "packages" else run_arcpy()
print("P1_0_JSON:" + json.dumps(result, ensure_ascii=True))
`;

function options(argv) {
  const result = { quick: false, gdb: null };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--quick') result.quick = true;
    else if (argv[i] === '--gdb' && argv[i + 1] && !argv[i + 1].startsWith('--')) result.gdb = path.resolve(argv[++i]);
    else throw Error('Usage: node scripts/bench/p1_0_baseline_probes.mjs [--quick] [--gdb <directory>]');
  }
  return result;
}

function stats(samples) {
  const sorted = [...samples].sort((a, b) => a - b);
  const percentile = p => sorted[Math.ceil(sorted.length * p) - 1];
  return { p50_ms: percentile(0.50), p95_ms: percentile(0.95), total_ms: samples.reduce((a, b) => a + b, 0), samples_ms: samples };
}

async function python(proPython, script, dir, mode, repeats, rows, tables) {
  const start = performance.now();
  const { stdout } = await exec(proPython, ['-B', script, mode, dir, String(repeats), String(rows), String(tables)], {
    cwd: dir, windowsHide: true, encoding: 'utf8', timeout: 120000, maxBuffer: 2 * 1024 * 1024,
    env: { ...process.env, TMP: dir, TEMP: dir, TMPDIR: dir, PYTHONDONTWRITEBYTECODE: '1', PYTHONIOENCODING: 'utf-8' },
  });
  const line = stdout.split(/\r?\n/).findLast(text => text.startsWith(marker));
  if (!line) throw Error('Pro Python did not return the expected result for ' + mode);
  return { ...JSON.parse(line.slice(marker.length)), wall_ms: performance.now() - start };
}

async function arcPyProbe(proPython, script, dir, repeats, rows, tables) {
  const cold = [];
  const coldStart = performance.now();
  for (let i = 0; i < repeats; i++) cold.push(await python(proPython, script, dir, 'cold', 1, rows, tables));
  const coldElapsed = performance.now() - coldStart;
  const warm = await python(proPython, script, dir, 'warm', repeats, rows, tables);
  return {
    cold_process_wall: stats(cold.map(run => run.wall_ms)),
    cold_batch_wall_ms: coldElapsed,
    cold_arcpy_import: stats(cold.map(run => run.import_ms)),
    cold_workload: stats(cold.map(run => run.samples[0].workload_ms)),
    warm_workload: stats(warm.samples.map(sample => sample.workload_ms)),
    warm_arcpy_import_ms: warm.import_ms,
    warm_process_wall_ms: warm.wall_ms,
    cold_samples: cold.map(run => run.samples[0]),
    warm_samples: warm.samples,
  };
}

async function gdbFiles(directory) {
  const files = [];
  async function visit(dir) {
    const entries = (await fs.readdir(dir, { withFileTypes: true })).sort((a, b) => a.name.localeCompare(b.name, 'en'));
    for (const entry of entries) {
      if (entry.name.toLowerCase().endsWith('.lock')) continue;
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) await visit(file);
      else if (entry.isFile()) {
        const { size, mtimeMs } = await fs.stat(file);
        files.push({ file, relative: path.relative(directory, file), size, mtimeMs });
      }
    }
  }
  await visit(directory);
  if (!files.length) throw Error('FileGDB contains no files to measure');
  return files;
}

async function gdbProbe(gdb, external, repeats) {
  if (path.extname(gdb).toLowerCase() !== '.gdb' || !(await fs.stat(gdb)).isDirectory()) throw Error('--gdb requires a FileGDB directory');
  const fast = [], full = [], hashes = new Set(), metadata = new Set();
  let fileCount, bytes;
  for (let i = 0; i < repeats; i++) {
    let start = performance.now();
    const files = await gdbFiles(gdb);
    fileCount = files.length;
    bytes = files.reduce((total, file) => total + file.size, 0);
    metadata.add(createHash('sha256').update(JSON.stringify(files.map(f => [f.relative, f.size, f.mtimeMs]))).digest('hex'));
    fast.push(performance.now() - start);
    start = performance.now();
    const content = createHash('sha256');
    for (const { file, relative } of await gdbFiles(gdb)) {
      const hash = createHash('sha256');
      for await (const chunk of createReadStream(file)) hash.update(chunk);
      content.update(JSON.stringify([relative, hash.digest('hex')]) + '\n');
    }
    hashes.add(content.digest('hex'));
    full.push(performance.now() - start);
  }
  return { external, file_count: fileCount, bytes, fast_metadata: stats(fast), streamed_sha256: stats(full),
    content_sha256: [...hashes], metadata_signatures: [...metadata], stable_across_samples: hashes.size === 1 && metadata.size === 1 };
}

async function controlProbe(dir, configPath, repeats) {
  const engine = new Engine(dir, { installRoot: ROOT, stateDir: path.join(dir, 'control-state'), configPath,
    invoke: async (_pid, req) => req.action === 'ping' ? { software: 'ArcGISPro', protocol: 'arcgis-pro-agent/v1', version: '0.4.2' } :
      req.action === 'inspect_context' ? { state: { projectPath: path.join(dir, 'synthetic.aprx'), instanceHandle: 'bench' }, fingerprint: 'bench' } :
        { _bridge: { instanceHandle: 'bench' } },
  });
  const prepares = [], starts = [], gets = [], totals = [];
  try {
    for (let i = 0; i < repeats; i++) {
      const begin = performance.now();
      const prepared = await engine.prepare({ capabilityId: 'get_project_state', arguments: { processId: 1 }, authorizationScope: 'synthetic baseline probe' });
      const ready = performance.now();
      const job = engine.start({ preparedId: prepared.preparedId, operationKey: 'control-' + i });
      const queued = performance.now();
      while (engine.active.has(job.id) || ['queued', 'running'].includes(engine.get(job.id).state)) {
        if (performance.now() - queued > 10000) throw Error('Synthetic control job did not reach terminal state');
        await yieldTurn();
      }
      const terminal = performance.now();
      if (engine.get(job.id).state !== 'completed') throw Error('Synthetic control job failed');
      const end = performance.now();
      prepares.push(ready - begin);
      starts.push(queued - ready);
      gets.push(end - terminal);
      totals.push(end - begin);
    }
  } finally { engine.close(); }
  return { native_transport: 'in_process_read_stub', sqlite_and_receipts: 'real', prepare: stats(prepares), start: stats(starts),
    terminal_get: stats(gets), prepare_to_terminal_get: stats(totals) };
}

async function liveProbe(dir, configPath, repeats) {
  const engine = new Engine(dir, { installRoot: ROOT, stateDir: path.join(dir, 'live-state'), configPath });
  try {
    const begin = performance.now();
    const { instances } = await engine.discover();
    const discover_ms = performance.now() - begin;
    const instance = instances.find(entry => entry.compatible);
    if (!instance) return { pro_live_skipped: true, discover_ms, instance_count: instances.length,
      reason: instances.length ? 'No compatible Pro connector in the discovered instances' : 'No active Pro instance discovered' };
    const samples = [], layerCounts = [];
    for (let i = 0; i < repeats; i++) {
      const start = performance.now();
      const context = await engine.context({ processId: instance.processId });
      samples.push(performance.now() - start);
      layerCounts.push(context.state.layers?.length ?? 0);
    }
    return { pro_live_skipped: false, discover_ms, instance_count: instances.length, inspect_context: stats(samples), observed_layer_counts: layerCounts };
  } catch (error) {
    return { pro_live_skipped: true, reason: 'Pro discovery/context probe failed', error: error.message };
  } finally { engine.close(); }
}

async function main() {
  const { quick, gdb } = options(process.argv.slice(2));
  const { configPath } = resolveRuntimePaths();
  const { proPython } = JSON.parse(await fs.readFile(configPath, 'utf8'));
  if (typeof proPython !== 'string' || !path.isAbsolute(proPython)) throw Error('Configure the absolute proPython executable path');
  const repeats = quick ? 5 : 10;
  const rows = quick ? 128 : 5000;
  const tables = quick ? 4 : 16;
  await fs.mkdir(work, { recursive: true });
  const dir = await fs.mkdtemp(path.join(work, 'run-'));
  try {
    const script = path.join(dir, 'probe.py');
    await fs.writeFile(script, pythonProbe);
    const fixture = await python(proPython, script, dir, 'setup', 1, rows, tables);
    const arcPy = await arcPyProbe(proPython, script, dir, repeats, rows, tables);
    const storage = await gdbProbe(gdb ?? path.join(dir, 'synthetic.gdb'), Boolean(gdb), repeats);
    const { wall_ms: package_probe_wall_ms, ...packages } = await python(proPython, script, dir, 'packages', 1, rows, tables);
    const local_control = await controlProbe(dir, configPath, repeats);
    const live_pro = await liveProbe(dir, configPath, repeats);
    const report = { schema_version: 1, measured_at: new Date().toISOString(), quick, repeats, node: process.version,
      fixture, arc_py: arcPy, file_gdb: storage, package_probe_wall_ms, packages, local_control, live_pro, pro_live_skipped: live_pro.pro_live_skipped };
    const temporary = path.join(dir, 'baseline-report.json');
    await fs.writeFile(temporary, JSON.stringify(report, null, 2) + '\n');
    await fs.rename(temporary, path.join(work, 'baseline-report.json'));
    console.log(JSON.stringify({ report: path.join(work, 'baseline-report.json'), repeats,
      cold_wall_p50_ms: arcPy.cold_process_wall.p50_ms, cold_wall_p95_ms: arcPy.cold_process_wall.p95_ms, cold_total_ms: arcPy.cold_batch_wall_ms,
      warm_workload_p50_ms: arcPy.warm_workload.p50_ms, warm_workload_p95_ms: arcPy.warm_workload.p95_ms, warm_total_ms: arcPy.warm_process_wall_ms,
      gdb_bytes: storage.bytes, gdb_hash_p50_ms: storage.streamed_sha256.p50_ms, gdb_metadata_p50_ms: storage.fast_metadata.p50_ms,
      control_end_to_end_p50_ms: local_control.prepare_to_terminal_get.p50_ms, packages: Object.fromEntries(Object.entries(packages).map(([name, p]) => [name, p.version ?? null])),
      duckdb_spatial_offline: packages.duckdb.spatial_offline ?? false, pro_live_skipped: live_pro.pro_live_skipped }, null, 2));
  } finally {
    await fs.rm(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

main().catch(error => {
  console.error(error.stderr?.trim() || error.message);
  process.exitCode = 1;
});

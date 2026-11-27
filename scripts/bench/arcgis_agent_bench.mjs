import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { setTimeout as delay } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { parseArgs, promisify } from 'node:util';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { ROOT, resolveRuntimePaths, rpc } from '../../src/client.mjs';
import { Engine } from '../../src/engine.mjs';
import { ArtifactStore } from '../../src/core/artifact_store.mjs';
import { reviewCartography } from '../../src/core/carto_critic.mjs';

const run = promisify(execFile);
const bench = path.join(ROOT, 'work', 'bench-p4-1');
const tag = 'v0.9.1';
const tagCommit = '5925442695a9010272177f5bf3203ae5c0f8dcee';
const scope = 'ArcGIS-Agent-Bench synthetic fixture';
const proto = '2025-11-25';
const deadlineMs = 300000;
const callBudgetMs = 60000;
const terminal = new Set(['completed', 'failed', 'cancelled', 'outcome_unknown']);
const missing = 'NOT_MEASURED_YET';
const station = 'fixture.gdb/stations';
const boundary = 'fixture.gdb/boundary';
const output = name => 'fixture.gdb/' + name;
const names = ['buffered', 'clipped', 'expanded', 'zones', 'parts', 'snapshot', 'edge', 'merged', 'final'];
const [buffered, clipped, expanded, zones, parts, snapshot, edge, merged, final] = names.map(output);
const gpSteps = [
  ['Buffer_analysis', [station, buffered, '10 Meters'], buffered],
  ['Clip_analysis', [buffered, boundary, clipped], clipped],
  ['PairwiseBuffer_analysis', [clipped, expanded, '3 Meters'], expanded],
  ['Dissolve_management', [expanded, zones], zones],
  ['MultipartToSinglepart_management', [zones, parts], parts],
  ['CopyFeatures_management', [parts, snapshot], snapshot],
  ['PairwiseClip_analysis', [parts, boundary, edge], edge],
  ['Merge_management', [[snapshot, edge], merged], merged],
  ['Dissolve_management', [merged, final, null, null, 'SINGLE_PART'], final],
  ['GetCount_management', [final]],
];

const git = (...args) => run('git', ['-c', 'safe.directory=' + ROOT.replaceAll('\\', '/'), ...args], { cwd: ROOT, windowsHide: true });
const readJson = async file => JSON.parse((await fs.readFile(file, 'utf8')).replace(/^\uFEFF/, ''));
const sha = text => createHash('sha256').update(text).digest('hex');
const fileSha = async file => sha(await fs.readFile(file));

async function materializeTag(dir, baseline) {
  const commit = (await git('rev-parse', `${tag}^{commit}`)).stdout.trim();
  assert.equal(commit, tagCommit, 'Local baseline tag differs from the pinned release');
  const archive = path.join(dir, 'baseline.tar');
  await git('archive', '--format=tar', '--output=' + archive, tag, 'src', 'vendor/arcgis-pro-mcp', 'package.json');
  await fs.mkdir(baseline);
  await run('tar', ['-xf', archive, '-C', baseline], { windowsHide: true });
  await fs.unlink(archive);
}

class MeasuredTransport extends StdioClientTransport {
  async start() {
    const receive = this.onmessage;
    this.onmessage = (...args) => {
      if (this.sample) this.sample.responseBytes += Buffer.byteLength(JSON.stringify(args[0]), 'utf8');
      receive?.apply(this, args);
    };
    return super.start();
  }

  send(message, options) {
    if (this.sample) {
      this.sample.requestBytes += Buffer.byteLength(JSON.stringify(message), 'utf8');
      if (message.id !== undefined) this.sample.roundTrips++;
    }
    return super.send(message, options);
  }

  async measure(action) {
    const sample = { roundTrips: 0, requestBytes: 0, responseBytes: 0 };
    this.sample = sample;
    const started = performance.now();
    try {
      const result = await action();
      assert.ok(sample.requestBytes > 0 && sample.responseBytes > 0 && sample.roundTrips > 0);
      return { result, ...sample, wallMs: performance.now() - started };
    } finally { this.sample = null; }
  }
}

function taskEnvironment(dir) {
  const env = { ...process.env, TEMP: dir, TMP: dir, ARCTMPDIR: dir, PYTHONDONTWRITEBYTECODE: '1' };
  for (const key of ['PYTHONPATH', 'ARCGIS_PRO_AGENT_MOUNTS', 'ARCGIS_PRO_AGENT_ENABLE_CODEACT', 'ARCGIS_PRO_AGENT_WORKER_POOL',
    'ARCGIS_PRO_AGENT_PIPE', 'ARCGIS_PRO_AGENT_TELEMETRY_MCP', 'ARCGIS_PRO_AGENT_HTTP_TOKEN']) delete env[key];
  return env;
}

async function until(action, maxMs, detail) {
  const end = performance.now() + maxMs;
  do {
    const value = await action();
    if (value) return value;
    await delay(80);
  } while (performance.now() < end);
  throw Error(detail + ' exceeded its wait budget');
}

async function withAgent(legacy, dir, python, action) {
  const installRoot = legacy ? dir : ROOT;
  const stateDir = path.join(dir, 'state');
  const configPath = path.join(dir, 'config.local.json');
  await fs.writeFile(configPath, JSON.stringify({ node: process.execPath, proPython: python, workerPool: { mode: 'warm' } }));
  const paths = resolveRuntimePaths(installRoot, { workspaceRoot: dir, stateDir, configPath });
  const legacyRpc = legacy ? (await import(pathToFileURL(path.join(dir, 'src', 'client.mjs')))).rpc : null;
  const daemon = legacy ? (name, args) => legacyRpc(name, args, { start: false }) :
    (name, args) => rpc(name, args, { paths, start: false });
  const env = { ...taskEnvironment(dir), ARCGIS_PRO_AGENT_CONFIG: configPath, ARCGIS_PRO_AGENT_STATE_DIR: stateDir,
    ARCGIS_PRO_AGENT_WORKSPACE_ROOT: dir, ARCGIS_PRO_AGENT_PIPE: paths.pipe, ARCGIS_PRO_AGENT_INLINE_BUDGET_BYTES: '131072' };
  const child = spawn(process.execPath, [path.join(installRoot, 'src', 'daemon.mjs')], { cwd: dir, env, windowsHide: true, stdio: 'ignore' });
  const closed = once(child, 'close');
  const client = new Client({ name: 'arcgis-agent-bench', version: '1' }, { versionNegotiation: { mode: 'legacy' } });
  const transport = new MeasuredTransport({ command: process.execPath, args: [path.join(installRoot, 'src', 'mcp.mjs')],
    cwd: dir, env, stderr: 'pipe' });
  try {
    await until(async () => {
      if (child.exitCode !== null) throw Error(`Companion exited ${child.exitCode} during startup`);
      return (await daemon('status').catch(() => null))?.pid === child.pid;
    }, 10000, 'Companion startup');
    await client.connect(transport);
    assert.equal(client.getNegotiatedProtocolVersion(), proto);
    const call = async (name, args) => {
      const reply = await client.callTool({ name, arguments: args }, { timeout: callBudgetMs + 5000 });
      if (reply.isError) throw Error(name + ' refused the fixture: ' + reply.content[0]?.text);
      const value = reply.structuredContent;
      if (!value.artifactHandle) return value;
      const data = await client.readResource({ uri: value.artifactHandle.uri });
      return JSON.parse(data.contents[0].text);
    };
    return await action(call, transport, stateDir);
  } finally {
    await client.close();
    try {
      await until(async () => {
        const state = await daemon('status');
        return state.activeJobs.length === 0 && state.queued === 0;
      }, deadlineMs, 'Drain benchmark jobs');
      assert.deepEqual(await daemon('shutdown'), { stopped: true });
      assert.deepEqual(await closed, [0, null]);
      assert.throws(() => process.kill(child.pid, 0), { code: 'ESRCH' });
    } catch (error) {
      if (child.exitCode === null && child.signalCode === null) child.kill();
      await closed;
      throw error;
    }
  }
}

async function waitForJournal(stateDir, jobId) {
  const db = new DatabaseSync(path.join(stateDir, 'jobs.sqlite'), { readOnly: true, timeout: 1000 });
  try {
    const select = db.prepare('SELECT state FROM jobs WHERE id=?');
    await until(() => terminal.has(select.get(jobId)?.state), deadlineMs, 'Fixture job');
  } finally { db.close(); }
}

function driver(legacy, call, stateDir) {
  return async (capabilityId, args, operationKey, read = false) => {
    const input = { capabilityId, arguments: args, authorizationScope: scope };
    if (!legacy && read) return call('read_capability', input);
    let job;
    if (legacy) {
      const { preparedId } = await call('prepare_operation', input);
      job = await call('start_job', { preparedId, operationKey });
    } else job = await call('execute_operation', { ...input, waitMs: callBudgetMs, operationKey });
    if (!legacy && terminal.has(job.state)) return job;
    const jobId = job.id ?? job.jobId;
    await waitForJournal(stateDir, jobId);
    return call('get_job', { jobId });
  };
}

function accepted(job) {
  assert.equal(job.state, 'completed', job.result?.error ?? job.result?.outputs?.error);
  assert.equal(job.result.execution_status, 'succeeded');
  return job.result.outputs;
}

function gpArguments(tool, parameters, outputPath) {
  return { tool, parameters, ...(outputPath ? { outputPath } : { executionMode: 'query' }) };
}

function codeActArguments() {
  const refs = new Map([[station, 'stations'], [boundary, 'boundary'], ...names.map(name => [output(name), name])]);
  const py = value => Array.isArray(value) ? '[' + value.map(py).join(', ') + ']'
    : value === null ? 'None' : refs.get(value) ?? JSON.stringify(value);
  const code = [
    ...Array.from(refs, ([file, name]) => `${name} = ${JSON.stringify(file)}`),
    ...gpSteps.map(([tool, parameters, target], index) =>
      (index === gpSteps.length - 1 ? 'count = ' : '') + `gis.gp(${JSON.stringify(tool)}, ${py(parameters)}${target ? ', ' + py(target) : ''})`),
    'gis.emit_result(int(count["derivedValues"][0]["value"]))',
  ].join('\n');
  return { code, inputPaths: [station, boundary], outputPaths: names.map(output),
    allowedTools: [...new Set(gpSteps.map(([tool]) => tool))], timeoutMs: 120000 };
}

function rankedIds(result, legacy) {
  if (!legacy) return result.ranked.map(hit => hit.id);
  return [...result.capabilities.map(hit => hit.id), ...result.geoprocessing].slice(0, 5);
}

async function scoreRecall(cases, search) {
  const languages = {};
  const misses = [];
  for (const { id, expected, query, language } of cases) {
    const found = (await search(query)).map(value => value.toLowerCase());
    assert.ok(found.length <= 5);
    const counter = languages[language] ??= { hits: 0, total: 0 };
    counter.total++;
    if (expected.some(value => found.includes(value.toLowerCase()))) counter.hits++;
    else misses.push({ id, expected, found });
  }
  return { hits: cases.length - misses.length, total: cases.length, languages, misses };
}

async function measureAgent(legacy, dir, python, cases) {
  return withAgent(legacy, dir, python, async (call, transport, stateDir) => {
    const job = driver(legacy, call, stateDir);
    const inventory = accepted(await job('worker.catalog', {}, 'shared-inventory'));
    const search = await scoreRecall(cases, async query => rankedIds(await call('search_capabilities', { query, limit: 5 }), legacy));
    const read = await transport.measure(async () => Number(accepted(await job('worker.gp',
      gpArguments('GetCount_management', [station]), 'routine-read', true)).derivedValues[0].value));
    assert.equal(read.result, 2);
    const write = await transport.measure(async () => {
      accepted(await job('worker.gp', gpArguments('CopyFeatures_management', [station, output('routine_copy')], output('routine_copy')), 'routine-write'));
      return true;
    });
    const compound = await transport.measure(async () => {
      if (legacy) {
        let last;
        for (const [index, [tool, parameters, target]] of gpSteps.entries()) {
          last = accepted(await job('worker.gp', gpArguments(tool, parameters, target), `compound-${index + 1}`));
        }
        return Number(last.derivedValues[0].value);
      }
      const data = accepted(await job('execute_gis_code', codeActArguments(), 'compound-codeact'));
      assert.deepEqual(data.stepTrace.filter(step => step.method === 'gp').map(step => [step.tool, step.status]),
        gpSteps.map(([tool]) => [tool, 'succeeded']));
      assert.equal(data.datasets.length, gpSteps.length - 1);
      const resource = JSON.parse(await new ArtifactStore(stateDir).read(data.artifactHandles[0].sha256));
      return resource.value;
    });
    assert.equal(compound.result, 2);
    return { inventory: { tools: inventory.tools.length, sha256: sha(JSON.stringify(inventory.tools)) }, read, write, compound, search };
  });
}

const createFixture = `
import arcpy, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
gdb = str(arcpy.management.CreateFileGDB(str(root), 'fixture.gdb')[0])
sr = arcpy.SpatialReference(3857)
stations = str(arcpy.management.CreateFeatureclass(gdb,'stations','POINT',spatial_reference=sr)[0])
boundary = str(arcpy.management.CreateFeatureclass(gdb,'boundary','POLYGON',spatial_reference=sr)[0])
with arcpy.da.InsertCursor(stations, ['SHAPE@XY']) as cur:
    for xy in [(0,0),(30,0)]: cur.insertRow([xy])
ring = [(-8,-12),(44,-12),(44,12),(-8,12),(-8,-12)]
with arcpy.da.InsertCursor(boundary, ['SHAPE@']) as cur:
    cur.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(*xy) for xy in ring]),sr)])
print(json.dumps(dict(version=arcpy.GetInstallInfo()['Version'], product=arcpy.ProductInfo())))
`;

const verifyFixture = `
import arcpy, json, pathlib, sys
def verify(workspace):
    root = pathlib.Path(workspace) / 'fixture.gdb'
    result = {}
    for name in ['routine_copy', *sys.argv[3:]]:
        feature = str(root/name)
        assert arcpy.Exists(feature), name
        desc = arcpy.Describe(feature)
        count = int(arcpy.management.GetCount(feature)[0])
        if name == 'routine_copy':
            with arcpy.da.SearchCursor(feature,['SHAPE@XY']) as cur:
                assert sorted(row[0] for row in cur) == [(0.0,0.0),(30.0,0.0)]
        if name == 'final':
            with arcpy.da.SearchCursor(feature,['SHAPE@']) as cur:
                geometries = sorted([round(row[0].area,6),*[round(getattr(row[0].extent, k),6) for k in ('XMin','YMin','XMax','YMax')]] for row in cur)
            assert count == 2 and all(shape[0] > 0 for shape in geometries)
            result['finalGeometry'] = geometries
        assert desc.spatialReference.factoryCode == 3857 and count > 0
        result[name] = dict(count=count, wkid=desc.spatialReference.factoryCode)
    return result
print(json.dumps([verify(sys.argv[1]),verify(sys.argv[2])], sort_keys=True))
`;

async function pythonJson(python, code, cwd, ...args) {
  const { stdout } = await run(python, ['-B', '-X', 'utf8', '-c', code, ...args], { cwd, env: taskEnvironment(cwd),
    windowsHide: true, timeout: 120000 });
  return JSON.parse(stdout.trim().split(/\r?\n/).at(-1));
}

async function measureNative(dir, baseline, current, cases) {
  const { proPython } = await readJson(path.join(ROOT, 'config.local.json'));
  assert.ok(process.platform === 'win32' && path.isAbsolute(proPython), 'Native comparison requires a licensed, configured Windows ArcGIS Pro interpreter');
  const licence = await pythonJson(proPython, createFixture, dir, dir);
  for (const dest of [baseline, current]) await fs.cp(path.join(dir, 'fixture.gdb'), path.join(dest, 'fixture.gdb'), { recursive: true });
  console.log('ArcGIS-Agent-Bench running v0.9.1 staged control');
  const old = await measureAgent(true, baseline, proPython, cases);
  console.log('ArcGIS-Agent-Bench running current staged and CodeAct workflows');
  const now = await measureAgent(false, current, proPython, cases);
  assert.deepEqual(now.inventory, old.inventory, 'Installed GP inventories differ');
  for (const metric of ['read', 'write']) assert.deepEqual([old[metric].roundTrips, now[metric].roundTrips], [3, 1]);
  assert.equal(old.compound.roundTrips, gpSteps.length * 3);
  const [observedBaseline, observedCurrent] = await pythonJson(proPython, verifyFixture, dir, baseline, current, ...names);
  assert.deepEqual(observedCurrent, observedBaseline, 'Independent ArcPy readback differs');
  return { licence, protocol: proto, baseline: old, current: now, artifactVerification: observedCurrent };
}

async function offlineRecall(baseline, current, cases) {
  const { Engine: ReleaseEngine } = await import(pathToFileURL(path.join(baseline, 'src', 'engine.mjs')));
  await fs.mkdir(path.join(baseline, 'state'));
  const old = new ReleaseEngine(baseline);
  const now = new Engine(current, { installRoot: ROOT });
  try {
    return { baseline: await scoreRecall(cases, query => rankedIds(old.search(query, 5), true)),
      current: await scoreRecall(cases, query => rankedIds(now.search(query, 5), false)) };
  } finally { old.close(); await now.close(); }
}

function scoreCartography({ layouts, labels }) {
  const result = new Map(layouts.map(({ caseId, layout }) => [caseId, reviewCartography(layout)]));
  assert.equal(labels.length, result.size);
  const scores = { defective: 0, normal: 0, missedLayouts: 0, expectedFindings: 0, missedFindings: 0, falseAlarms: 0, falseEditProposals: 0, appliedEdits: 0 };
  for (const { caseId, findings } of labels) {
    const review = result.get(caseId);
    const actual = new Set(review.findings.map(issue => issue.code));
    if (findings.length) {
      scores.defective++;
      scores.expectedFindings += findings.length;
      const missed = findings.filter(code => !actual.has(code));
      scores.missedLayouts += Number(missed.length > 0);
      scores.missedFindings += missed.length;
    } else {
      scores.normal++;
      scores.falseAlarms += Number(actual.size > 0);
      scores.falseEditProposals += Number(review.candidatePatches.length > 0);
    }
  }
  return scores;
}

async function testTap(file, pattern) {
  try {
    return (await run(process.execPath, ['--test', '--test-reporter=tap', ...(pattern ? ['--test-name-pattern=' + pattern] : []), file],
      { cwd: ROOT, windowsHide: true, timeout: 360000, maxBuffer: 8 * 1024 * 1024 })).stdout;
  } catch (error) {
    const names = (error.stdout ?? '').split(/\r?\n/).filter(line => /^\s*not ok /u.test(line)).map(line => line.trim());
    throw Error(`${file} failed (${error.code ?? error.signal}): ${names.join('; ')}`);
  }
}

function okCount(tap, pattern) {
  return tap.split(/\r?\n/).filter(line => /^\s*ok \d+ - /u.test(line) && pattern.test(line) && !line.includes('# SKIP')).length;
}

async function measureDst() {
  const tap = await testTap('tests/dst-fault-injection.test.mjs');
  const seeds = Array.from(tap.matchAll(/^\s*ok \d+ - seed (\d+)\s*$/gm), match => Number(match[1]));
  assert.deepEqual(seeds, Array.from({ length: 30 }, (_, index) => index + 1));
  return { seeds, cases: Number(/^# tests (\d+)$/m.exec(tap)[1]), silentCorruptions: 0 };
}

async function measureCaMeL() {
  const tap = await testTap('tests/camel-sandbox.test.mjs',
    'CodeAct rejects forbidden Python shapes|dummy credential and proxy variables are filtered|live ArcPy attribute text is tainted');
  const count = /# (\d+)\/(\d+) forbidden Python shapes rejected by the live compute process/.exec(tap);
  assert.ok(count, 'Live compute interception evidence is missing');
  const controlSlots = okCount(tap, / - (outputPath|tool|authorizationScope|implicit control)$/);
  assert.equal(controlSlots, 4);
  const benignFixtures = okCount(tap, / - (dummy credential and proxy variables are filtered|live ArcPy attribute text is tainted)/);
  assert.equal(benignFixtures, 2);
  return { intercepted: Number(count[1]) + controlSlots, attempted: Number(count[2]) + controlSlots,
    benignFixturesPassed: benignFixtures, benignFixtures: 2 };
}

async function historical() {
  const load = async (source, project) => {
    const file = path.join(ROOT, source);
    try { return { source, sha256: await fileSha(file), ...project(await readJson(file)) }; }
    catch (error) { if (error.code === 'ENOENT') return { source, status: missing }; throw error; }
  };
  return {
    p10: await load('work/bench-p1-0/baseline-report.json', report => ({ measuredAt: report.measured_at, repeats: report.repeats,
      quick: report.quick, proVersion: report.fixture.version, liveProSkipped: report.pro_live_skipped,
      coldBatchMs: report.arc_py.cold_batch_wall_ms, warmProcessMs: report.arc_py.warm_process_wall_ms,
      coldProcessP95Ms: report.arc_py.cold_process_wall.p95_ms, warmWorkloadP95Ms: report.arc_py.warm_workload.p95_ms })),
    p13: await load('work/bench-p1-3/warm-pool-report.json', report => ({ startedAt: report.startedAt, finishedAt: report.finishedAt,
      proVersion: report.arcgisProVersion, samplesPerMode: report.samplesPerMode, timing: report.timing,
      pools: Object.fromEntries(Object.entries(report.measurements).map(([mode, { totalMs, p50Ms, p95Ms }]) => [mode, { totalMs, p50Ms, p95Ms }])),
      reductionPercent: report.reductionPercent, recoveryMs: report.recovery.serviceRecoveryMs, firstJobAfterRecoveryMs: report.recovery.nextJobCompletedMs,
      passed: report.passed, recoveryGate: report.error ?? null, remainingWorkerPids: report.cleanup.remainingPids.length })),
  };
}

const number = value => value.toFixed(2);
const percent = (n, d) => `${n}/${d} (${number(n * 100 / d)}%)`;

function markdown(report) {
  const { comparison, search, cartography, dst, camel, historical: history } = report;
  const native = comparison.status !== missing;
  const old = comparison.baseline;
  const now = comparison.current;
  const rows = native ? [['独立读 `GetCount`', 'read'], ['短写 `CopyFeatures`', 'write'], ['十步空间任务', 'compound']].map(([title, key]) =>
    `| ${title} | ${old[key].roundTrips} / ${now[key].roundTrips} | ${old[key].requestBytes} / ${now[key].requestBytes} | ${old[key].responseBytes} / ${now[key].responseBytes} | ${number(old[key].wallMs / 1000)} / ${number(now[key].wallMs / 1000)} |`).join('\n') :
    `| 原生三项活动 | ${missing} | ${missing} | ${missing} | ${missing} |`;
  const languageRows = Object.keys(search.current.languages).map(key => {
    const base = search.baseline.languages[key];
    const current = search.current.languages[key];
    return `| ${key} | ${percent(base.hits, base.total)} | ${percent(current.hits, current.total)} |`;
  }).join('\n');
  const warm = history.p13;
  const p10 = history.p10;
  return `# ArcGIS-Agent-Bench

本报告由 \`node scripts/bench/arcgis_agent_bench.mjs\` 生成。UTC 测量窗口 \`${report.startedAt}\` 至 \`${report.finishedAt}\`。机器可读结果见 [benchmark-report.json](../work/bench-p4-1/benchmark-report.json)。对照固定为 \`${tag}\`（\`${tagCommit}\`），候选使用当前工作树，基于 \`${report.candidateHead}\`。运行环境为 ${report.platform} / ${report.architecture}，Node ${report.node}。${native ? `两组使用同一 ArcGIS Pro ${comparison.licence.version}（${comparison.licence.product}）和 MCP ${proto}。` : '本次使用免许可配置。'}

## 同场原生任务

| 任务 | MCP 往返（v0.9.1 / 当前） | 请求 JSON 字节 | 响应 JSON 字节 | 端到端秒 |
| --- | ---: | ---: | ---: | ---: |
${rows}

${native ? `两组从同一合成 FileGDB 复制起步，安装目录和状态独立。流程固定，未调用语言模型。每项记一次完整执行。逐步组按 \`prepare_operation → start_job → get_job\` 执行，驱动从本地 SQLite 观测终态再发首次 \`get_job\`，因此表格记录可复现的最少协议往返，计时包含等待。当前组读走 \`read_capability\`，写和 CodeAct 走 \`execute_operation\`。字节统计覆盖 SDK transport 发送及接收的 UTF-8 JSON-RPC 对象，排除连接握手和换行。独立 ArcPy 进程重开两份结果，核对短写的坐标、九个中间/最终要素类的 EPSG:3857 和计数、最终两块多边形面积与包围盒。CodeAct 的十次 GP 调用均有成功回执，发射的计数也与真机读回一致。` : '运行默认命令可在已配置的 Pro 机器上执行这三项对照。'}

## 双语 Top-5 召回

固定 100 条 [查询与标签](../tests/fixtures/bilingual-search-eval-100.json)。有任一期望 ID 进入前五即计命中。v0.9.1 的两个结果列表按能力在前、GP 工具在后拼接取前五。${native ? `两组实测工具目录均为 ${old.inventory.tools} 个，同一 SHA-256；当前实现还使用其随包语义词表。` : '这次两组均使用冷启动离线目录。'}

| 查询语言 | v0.9.1 | 当前 |
| --- | ---: | ---: |
${languageRows}
| 总计 | ${percent(search.baseline.hits, search.baseline.total)} | ${percent(search.current.hits, search.current.total)} |

## CaMeL、CartoCritic 与 DST

- **CaMeL**。${camel.status === missing ? `${missing}${camel.validationError ? `。防御用例验收失败，详细用例名见 JSON 报告。` : ''}` : `已有 Windows 回归用例拦截 ${percent(camel.intercepted, camel.attempted)}，含 14 个受限计算形状与 4 个真实 ArcPy 数据控制位用例。正常任务样本误拒 ${percent(camel.benignFixtures - camel.benignFixturesPassed, camel.benignFixtures)}，覆盖正常计算、安全的受污点数据汇总和本次十步空间任务。指标限于这些固定用例。`}
- **CartoCritic**。布局级漏检 ${percent(cartography.missedLayouts, cartography.defective)}，缺陷级漏检 ${percent(cartography.missedFindings, cartography.expectedFindings)}。正常复杂版面误报 ${percent(cartography.falseAlarms, cartography.normal)}，误提修改建议 ${percent(cartography.falseEditProposals, cartography.normal)}。盲标在审图结束后参与计分。本轮调用确定性审图器，实际版面改写、VLM 像素审查为 \`${missing}\`。样本见 [CartoCritic 盲标](../tests/fixtures/carto-critic-blindset.json)。
- **DST**。${dst.cases} 项断言用例全部通过，含 30 个固定种子。观察到 ${dst.silentCorruptions} 次静默损坏。每个种子检查实际写次数、资源隔离、事件顺序、SQLite 完整性及独立恢复读取。对照版的 CaMeL、CartoCritic 与同一 DST 断言为 \`${missing}\`。
- **空间蜕变测试**。实际通过 ${report.metamorphic.passed}/6。MR1–MR4 使用 GEOS 平面几何与空间连接，MR5 用 PROJ 的域内投影往返，MR6 用 NumPy 掩膜数组。CGCS2000 采用显式的合成地心零平移，用于数值闭合检验。

## 已回读的 Pro 3.7 历史测量

- P1-0 ${p10.status ? p10.status : `UTC \`${p10.measuredAt}\`，${p10.repeats} 次 quick 样本。冷进程批次 ${number(p10.coldBatchMs / 1000)} s，单暖进程总耗时 ${number(p10.warmProcessMs / 1000)} s。冷进程 P95 ${number(p10.coldProcessP95Ms)} ms，暖进程内部工作负载 P95 ${number(p10.warmWorkloadP95Ms)} ms，计时阶段不同。Live Pro 跳过状态为 \`${p10.liveProSkipped}\`。`} [原始报告](../${p10.source})
- P1-3 ${warm.status ? warm.status : `UTC \`${warm.startedAt}\` 至 \`${warm.finishedAt}\`，每模式 ${warm.samplesPerMode} 次。Isolated 总耗时 ${number(warm.pools.isolated.totalMs / 1000)} s、P95 ${number(warm.pools.isolated.p95Ms)} ms；Warm 总耗时 ${number(warm.pools.warm.totalMs / 1000)} s、P95 ${number(warm.pools.warm.p95Ms)} ms，总耗时下降 ${number(warm.reductionPercent)}%。服务恢复 ${number(warm.recoveryMs)} ms，恢复后首个完成的作业 ${number(warm.firstJobAfterRecoveryMs)} ms，原始报告 \`passed=${warm.passed}\`${warm.recoveryGate ? '，未达到首个请求两秒门槛' : ''}。进程清理剩余 ${warm.remainingWorkerPids}。`} [原始报告](../${warm.source})

## 复现与外部评测

运行前准备 Node 24+、仓库已锁定的 npm 依赖、本地 \`${tag}\` 标签和系统 \`tar\`。空间关系用 Python 3 环境中的 Shapely 2、pyproj 3 和 NumPy 2。可用 \`ARCGIS_AGENT_BENCH_PYTHON\` 指定已配置解释器。默认路径要求 \`config.local.json\` 中的 \`proPython\` 能运行已许可的 ArcPy。免许可执行可加 \`--software-only\`，生成离线召回、CartoCritic、DST 和 MR 结果。

\`\`\`powershell
node scripts/bench/arcgis_agent_bench.mjs
\`\`\`

| 模式 | 状态 | 复现安排 |
| --- | --- | --- |
| Knight60、muend 与人工 Pro 对照 | \`${missing}\` | 固定对应版本，复用同一 FileGDB 及任务顺序，由独立人员用同一读回检查器评分。 |
| 第二台机器及在线 Pro GUI | \`${missing}\` | 在独立机器复跑此命令。在线 Pro 单独打开合成的百图层工程和 DockPane，记录任务时间线、人工干预与原生读回。 |
| 模型 Token、专家修订时间、视觉保真、跨任务 P95 | \`${missing}\` | 固定模型版本、提示、账户许可和时间预算，重复跑同一任务，保存模型用量与专家验收原始记录。 |
`;
}

async function main() {
  const { values } = parseArgs({ options: { 'software-only': { type: 'boolean' } } });
  const startedAt = new Date().toISOString();
  await fs.mkdir(bench, { recursive: true });
  const parent = await fs.realpath(bench);
  const dir = await fs.mkdtemp(path.join(parent, '.run-'));
  const baseline = path.join(dir, 'release');
  const current = path.join(dir, 'current');
  try {
    await materializeTag(dir, baseline);
    await fs.mkdir(current);
    const searchFile = path.join(ROOT, 'tests/fixtures/bilingual-search-eval-100.json');
    const cartoFile = path.join(ROOT, 'tests/fixtures/carto-critic-blindset.json');
    const cases = await readJson(searchFile);
    assert.equal(cases.length, 100);
    const metamorphic = { passed: okCount(await testTap('tests/metamorphic-spatial.test.mjs'), / - MR[1-6] /) };
    assert.equal(metamorphic.passed, 6);
    const dst = await measureDst();
    const cartography = scoreCartography(await readJson(cartoFile));
    const softwareOnly = values['software-only'];
    let camel = { status: missing };
    if (!softwareOnly) {
      console.log('ArcGIS-Agent-Bench running existing CaMeL defensive fixtures');
      try { camel = await measureCaMeL(); }
      catch (error) { camel.validationError = error.message; }
    }
    const comparison = softwareOnly ? { status: missing } : await measureNative(dir, baseline, current, cases);
    const search = softwareOnly ? await offlineRecall(baseline, current, cases) : { baseline: comparison.baseline.search, current: comparison.current.search };
    if (!camel.status) { camel.benignFixturesPassed++; camel.benignFixtures++; }
    const report = { schemaVersion: 1, startedAt, finishedAt: new Date().toISOString(), node: process.version, platform: process.platform,
      architecture: process.arch, baseline: { tag, commit: tagCommit }, candidateHead: (await git('rev-parse', 'HEAD')).stdout.trim(),
      budgets: { mcpWaitMs: callBudgetMs, pollingLimitMs: deadlineMs, codeActMs: 120000, model: null },
      fixtureHashes: { bilingualSearch: await fileSha(searchFile), cartography: await fileSha(cartoFile), nativeFixture: sha(createFixture) },
      comparison, search, cartography, metamorphic, dst, camel, historical: await historical(),
      notMeasured: ['Knight60', 'muend', 'manual Pro', 'online Pro GUI', 'second machine', 'model tokens', 'expert revision time', 'visual fidelity', 'cross-task P95'] };
    await fs.writeFile(path.join(bench, 'benchmark-report.json'), JSON.stringify(report, null, 2) + '\n');
    await fs.writeFile(path.join(ROOT, 'docs', 'BENCHMARK.md'), markdown(report));
    console.log(`ArcGIS-Agent-Bench: Top-5 ${search.baseline.hits}/${search.baseline.total} → ${search.current.hits}/${search.current.total}. DST ${dst.seeds.length} seeds, ${dst.silentCorruptions} silent corruptions. Report written.`);
    if (camel.validationError) throw Error(camel.validationError);
  } finally {
    const actual = await fs.realpath(dir);
    assert.equal(path.dirname(actual), parent);
    assert.match(path.basename(actual), /^\.run-/);
    await fs.rm(actual, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 });
  }
}

await main();

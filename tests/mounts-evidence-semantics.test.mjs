import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { Engine } from '../src/engine.mjs';
import { STRICT_LIMIT_BYTES } from '../src/core/evidence_tiers.mjs';
import { assessSemanticsTransfer } from '../src/core/semantics_contract.mjs';

const scratch = fileURLToPath(new URL('../work/', import.meta.url));
const repo = fileURLToPath(new URL('../', import.meta.url));

async function fixture(t, options = {}) {
  await fs.mkdir(scratch, { recursive: true });
  const root = await fs.mkdtemp(path.join(scratch, 'wave2-mounts-'));
  const [workspace, readOnly, writable, outside, stateDir] = ['task', 'originals', 'work-copy', 'unlisted', 'state']
    .map(name => path.join(root, name));
  await Promise.all([workspace, readOnly, writable, outside, stateDir].map(dir => fs.mkdir(dir)));
  const mounts = [{ id: 'originals', path: readOnly, mode: 'ro' }, { id: 'work', path: writable, mode: 'rw' }];
  const engine = new Engine(workspace, { stateDir, mounts, ...options });
  const otherEngines = [];
  t.after(async () => {
    for (const other of otherEngines) await other.close();
    await engine.close();
    assert.equal(path.dirname(root), path.resolve(scratch));
    await fs.rm(root, { recursive: true, force: true });
  });
  const prepare = (args, options) => engine.prepare({ capabilityId: 'worker.gp', arguments: args,
    authorizationScope: 'isolated mount fixtures', ...options });
  return { root, workspace, readOnly, writable, outside, stateDir, engine, prepare, mounts, otherEngines };
}

const query = input => ({ tool: 'GetCount_management', parameters: [input], executionMode: 'query' });

test('mounted originals can be read in place and cannot be declared as outputs or mutation targets', async t => {
  const { readOnly, writable, prepare } = await fixture(t);
  const original = path.join(readOnly, 'source.csv');
  const forbidden = path.join(readOnly, 'new.csv');
  const permitted = path.join(writable, 'new.csv');
  await fs.writeFile(original, 'fid\n1\n');
  const plan = await prepare(query(original));
  assert.deepEqual(plan.args.parameters, [original]);
  assert.equal(plan.args.inputDigests[0].path, original);
  assert.deepEqual(await fs.readdir(readOnly), ['source.csv']);
  await assert.rejects(prepare({ tool: 'CopyRows_management', parameters: [original, forbidden], outputPath: forbidden }), /MOUNT_WRITE_DENIED/);
  await assert.rejects(prepare({ tool: 'CopyRows_management', parameters: [original, forbidden], outputPaths: [forbidden] }), /MOUNT_WRITE_DENIED/);
  await assert.rejects(prepare({ tool: 'CalculateField_management', parameters: [original, 'fid', '1'],
    executionMode: 'in_place', confirmInPlace: true, inPlacePaths: [original] }), /MOUNT_WRITE_DENIED/);
  assert.equal((await prepare({ tool: 'CopyRows_management', parameters: [original, permitted], outputPath: permitted })).args.outputPath, permitted);
});

test('the default mount file pins allowed extensions and the ACL rejects Windows aliases and unlisted junction targets', async t => {
  const { workspace, readOnly, writable, outside, stateDir, otherEngines } = await fixture(t);
  await fs.writeFile(path.join(stateDir, 'mounts.json'), JSON.stringify({ mounts: [
    { id: 'restricted', path: readOnly, mode: 'ro', allowedExtensions: ['.sde', '.gdb'] },
    { id: 'writable', path: writable, mode: 'rw', allowSdeWrite: true },
  ] }));
  const envMounts = process.env.ARCGIS_PRO_AGENT_MOUNTS;
  delete process.env.ARCGIS_PRO_AGENT_MOUNTS;
  let engine;
  try { engine = new Engine(workspace, { stateDir }); }
  finally { if (envMounts !== undefined) process.env.ARCGIS_PRO_AGENT_MOUNTS = envMounts; }
  otherEngines.push(engine);
  const acl = engine.mounts;
  const junction = path.join(workspace, 'junction');
  await fs.symlink(outside, junction, process.platform === 'win32' ? 'junction' : 'dir');
  assert.throws(() => acl.check(path.join(junction, 'nested', 'target.shp'), { write: true }), /resolves outside/);
  assert.throws(() => acl.check(path.join(junction, 'input.csv')), /resolves outside/);
  const roAlias = path.join(workspace, 'originals-alias');
  await fs.symlink(readOnly, roAlias, process.platform === 'win32' ? 'junction' : 'dir');
  assert.throws(() => acl.check(path.join(roAlias, 'future.gdb'), { write: true }), /read-only mount/);
  for (const escaped of ['..' + path.sep + 'outside.csv', '\\\\server\\share\\dataset.gdb',
    '\\\\?\\E:\\data\\file.gdb', 'E:drive-relative.gdb', 'E:\\data\\file.gdb:stream']) {
    assert.throws(() => acl.check(escaped), /MOUNT_INVALID_PATH/);
  }
  assert.throws(() => acl.check(path.join(readOnly, 'outside.csv')), /extension is not allowed/);
  const sde = path.join(readOnly, 'warehouse.sde');
  await fs.writeFile(sde, 'synthetic connection file');
  const plan = await engine.prepare({ capabilityId: 'worker.gp', arguments: query(sde + path.sep + 'owned.rows'),
    authorizationScope: 'readonly fixture only' });
  assert.deepEqual(plan.mountWarnings, ['sde_file_ro_is_not_db_role_ro']);
  assert.throws(() => acl.check(sde + path.sep + 'new_table', { write: true }), /MOUNT_WRITE_DENIED/);
  assert.doesNotThrow(() => acl.check(path.join(writable, 'warehouse.sde', 'new_table'), { write: true }));
  const original = path.join(outside, 'hardlink-source.csv');
  await fs.writeFile(original, 'source');
  const hardLink = path.join(workspace, 'hardlink.csv');
  await fs.link(original, hardLink);
  assert.throws(() => acl.check(hardLink), /hard-linked/);
});

async function finish(engine, plan, key) {
  let job = engine.start({ preparedId: plan.preparedId, operationKey: key });
  for (let i = 0; i < 200 && ['queued', 'running'].includes(job.state); i++) {
    await delay(10);
    job = engine.get(job.id);
  }
  return job;
}

const fixtureMtime = new Date('2024-01-01T12:00:00.000Z');

test('fast probe discloses its byte-coverage gap and records FileGDB catalog metadata', async t => {
  const { readOnly, engine, prepare } = await fixture(t);
  engine.worker = async () => ({ execution_status: 'succeeded' });
  const gdb = path.join(readOnly, 'source.gdb');
  const table = path.join(gdb, 'a00000001.gdbtable');
  await fs.mkdir(gdb);
  await fs.writeFile(table, 'abcXefg');
  await fs.utimes(table, fixtureMtime, fixtureMtime);
  const plan = await prepare(query(path.join(gdb, 'table')), { evidenceTier: 'fast_probe' });
  assert.equal(plan.input_evidence.tier, 'fast_probe');
  assert.equal(plan.input_evidence.honestCoverage, 'metadata_probe_only_middle_byte_same_size_unverified');
  assert.equal(plan.input_evidence.totalBytes, 7);
  assert.match(plan.input_evidence.catalogTableMetadataSha256, /^[0-9a-f]{64}$/);
  assert.deepEqual(plan.args.inputDigests, []);
  await fs.writeFile(table, 'abcYefg');
  await fs.utimes(table, fixtureMtime, fixtureMtime);
  const job = await finish(engine, plan, 'fast-probe');
  assert.equal(job.state, 'completed');
  assert.equal(job.result.input_evidence.honestCoverage, 'metadata_probe_only_middle_byte_same_size_unverified');
});

test('immutable generation binds both the declared ID and every byte of its manifest', async t => {
  const { readOnly, engine, prepare } = await fixture(t);
  let called = false;
  engine.worker = async () => { called = true; return { execution_status: 'succeeded' }; };
  const source = path.join(readOnly, 'rows.csv');
  const marker = path.join(readOnly, '.generation.json');
  await fs.writeFile(source, 'id\n3\n');
  await assert.rejects(prepare(query(source), { evidenceTier: 'immutable_generation' }), /INVALID_GENERATION/);
  await fs.writeFile(marker, '{"generationId":"mine-42","immutable":true}');
  const plan = await prepare(query(source), { evidenceTier: 'immutable_generation' });
  assert.equal(plan.input_evidence.generations[0].generationId, 'mine-42');
  assert.match(plan.input_evidence.generations[0].sha256, /^[0-9a-f]{64}$/);
  assert.equal(plan.input_evidence.honestCoverage, 'declared_immutable_generation_and_manifest_sha256_only');
  await fs.appendFile(marker, '\n');
  const changed = await finish(engine, plan, 'changed-manifest');
  assert.match(changed.result.error, /STALE_INPUT/);
  const current = await prepare(query(source), { evidenceTier: 'immutable_generation' });
  await fs.writeFile(marker, '{"generationId":"mine-43","immutable":true}');
  const advanced = await finish(engine, current, 'changed-generation');
  assert.match(advanced.result.error, /STALE_INPUT/);
  assert.equal(called, false);
});

test('small default strict input catches an equal-size middle-byte edit with the same timestamp', async t => {
  const { readOnly, engine, prepare } = await fixture(t);
  engine.worker = async () => assert.fail('stale input reached the worker');
  const source = path.join(readOnly, 'table.csv');
  await fs.writeFile(source, 'ABCDEFGHI');
  await fs.utimes(source, fixtureMtime, fixtureMtime);
  const plan = await prepare(query(source));
  assert.equal(plan.input_evidence.tier, 'strict_sha256');
  assert.equal(plan.input_evidence.totalBytes, 9);
  assert.match(plan.args.inputDigests[0].sha256, /^[0-9a-f]{64}$/);
  await fs.writeFile(source, 'ABCDZFGHI');
  await fs.utimes(source, fixtureMtime, fixtureMtime);
  const job = await finish(engine, plan, 'same-size-middle-byte');
  assert.equal(job.result.execution_status, 'rejected_before_execution');
  assert.match(job.result.error, /STALE_INPUT/);
});

test('auto switches above 32 MiB, and strictHash overrides an explicit fast probe', async t => {
  const { readOnly, prepare } = await fixture(t);
  const source = path.join(readOnly, 'large.csv');
  await fs.writeFile(source, '');
  await fs.truncate(source, STRICT_LIMIT_BYTES);
  assert.equal((await prepare(query(source))).input_evidence.tier, 'strict_sha256');
  await fs.truncate(source, STRICT_LIMIT_BYTES + 1);
  const fast = await prepare(query(source));
  const strict = await prepare(query(source), { evidenceTier: 'fast_probe', strictHash: true });
  assert.equal(fast.input_evidence.tier, 'fast_probe');
  assert.equal(strict.input_evidence.tier, 'strict_sha256');
  assert.equal(strict.input_evidence.totalBytes, 33554433);
  assert.equal(strict.args.inputDigests.length, 1);
});

test('all seven GIS semantics are accounted for across backends and when freezing a file', async t => {
  const features = ['definitionQuery', 'selection', 'joins', 'spatialResolution', 'domains', 'attachments', 'relationshipClasses'];
  for (const targetBackend of ['arcpy_worker', 'open_geo', 'portal', 'file']) {
    const contract = assessSemanticsTransfer({ sourceBackend: 'native_pro', targetBackend, featuresDeclared: features });
    assert.deepEqual(contract.preserved, []);
    assert.deepEqual(contract.droppedOrUnverified, features);
    assert.equal(contract.warnings.length, 7);
    assert.deepEqual(contract.mitigations.map(item => item.feature), features);
  }
  assert.deepEqual(assessSemanticsTransfer({ sourceBackend: 'native_pro', targetBackend: 'native_pro', featuresDeclared: features }).preserved, features);
  const { engine, readOnly, writable, prepare } = await fixture(t);
  const source = path.join(readOnly, 'table.csv');
  const output = path.join(writable, 'frozen.csv');
  await fs.writeFile(source, 'id\n1');
  engine.worker = async () => ({ execution_status: 'succeeded', outputs: [output] });
  const plan = await prepare({ tool: 'CopyRows_management', parameters: [source, output], outputPath: output });
  assert.equal(plan.semantics_transfer.targetBackend, 'file');
  assert.deepEqual(plan.semantics_transfer.droppedOrUnverified, features);
  const job = await finish(engine, plan, 'semantic-freeze');
  assert.deepEqual(job.result.semantics_transfer, plan.semantics_transfer);
});

test('configured Pro Python GetCount reads real mounted FileGDB data in cold and warm workers', { timeout: 240000 }, async t => {
  const configPath = path.join(repo, 'config.local.json');
  const { proPython } = JSON.parse(await fs.readFile(configPath, 'utf8'));
  const { engine, root, readOnly, workspace, mounts } = await fixture(t, { installRoot: repo, configPath, workerPool: { mode: 'isolated' } });
  const setup = [
    'import arcpy, os, sys',
    'arcpy.management.CreateFileGDB(sys.argv[1], "input.gdb")',
    'gdb = os.path.join(sys.argv[1], "input.gdb")',
    'table = str(arcpy.management.CreateTable(gdb, "source")[0])',
    'arcpy.management.AddField(table, "VALUE", "LONG")',
    'with arcpy.da.InsertCursor(table, ["VALUE"]) as cursor:',
    '    cursor.insertRow([5])',
    '    cursor.insertRow([7])',
  ].join('\n');
  await promisify(execFile)(proPython, ['-B', '-c', setup, readOnly], {
    windowsHide: true, timeout: 100000, env: { ...process.env, TEMP: root, TMP: root, ARCTMPDIR: root },
  });
  const input = path.join(readOnly, 'input.gdb', 'source');
  const request = { capabilityId: 'worker.gp', arguments: query(input), authorizationScope: 'real FileGDB fixture', evidenceTier: 'fast_probe' };
  const warm = new Engine(workspace, { installRoot: repo, stateDir: path.join(root, 'warm-state'), configPath,
    mounts, workerPool: { mode: 'warm', startupTimeoutMs: 60000 } });
  try {
    for (const [runtime, mode] of [[engine, 'isolated'], [warm, 'warm']]) {
      const receipt = await runtime.readCapability(request);
      assert.equal(receipt.state, 'completed', JSON.stringify(receipt.result));
      assert.equal(receipt.result.outputs.worker.pool, mode);
      assert.equal(Number(receipt.result.outputs.derivedValues[0].value), 2);
      assert.equal(receipt.result.input_evidence.tier, 'fast_probe');
    }
    const forbidden = path.join(readOnly, 'input.gdb', 'copy');
    const direct = await engine.worker({ mode: 'gp', tool: 'CopyRows_management', parameters: [input, forbidden], outputPath: forbidden }, 'python-denies-output');
    assert.equal(direct.execution_status, 'failed');
    assert.match(direct.error, /MOUNT_WRITE_DENIED: read-only mount/);
    assert.equal(await fs.stat(path.join(workspace, 'input.gdb')).then(() => true, () => false), false);
  } finally { await warm.close(); }
});

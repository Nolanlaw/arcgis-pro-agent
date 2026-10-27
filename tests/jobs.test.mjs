import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { randomUUID } from 'node:crypto';
import { Engine } from '../src/engine.mjs';

const delay = ms => new Promise(r => setTimeout(r, ms));
async function terminal(e, id) {
  for (let n = 0; n < 200; n++) { const j = e.get(id); if (!['queued', 'running', 'cancel_requested'].includes(j.state)) { while (e.active.size) await delay(2); return j; } await delay(5); }
  throw new Error('Job did not terminate');
}
async function setup(t, invokeOverride) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'arcgis-agent-test-'));
  await fs.mkdir(path.join(root, 'state', 'receipts'), { recursive: true });
  const world = { revision: 'r1', writes: 0, value: 0 };
  const invoke = async (pid, r) => {
    if (r.action === 'ping') return { software: 'ArcGISPro', protocol: 'arcgis-pro-agent/v1', version: '0.4.2' };
    if (r.action === 'inspect_context') return { fingerprint: world.revision, state: { instanceHandle: '10:started', projectPath: 'E:/test.aprx', targets: [] }, _bridge: { requestId: randomUUID() } };
    if (r.expectedFingerprint && r.expectedFingerprint !== world.revision) throw new Error('STALE_CONTEXT');
    if (invokeOverride) return invokeOverride(world, r);
    if (r.action === 'set_visibility') { world.writes++; world.value = r.visible; }
    return { _bridge: { instanceHandle: '10:started', requestId: r.requestId }, value: world.value };
  };
  const e = new Engine(root, { invoke });
  t.after(async () => { if (!e.closed) e.close(); await fs.rm(root, { recursive: true, force: true }); });
  const prepare = (args = {}) => e.prepare({ capabilityId: 'set_visibility', arguments: { processId: 10, layerUri: 'unique/layer', visible: true, ...args }, authorizationScope: 'isolated test' });
  return { e, root, world, invoke, prepare };
}

test('lost start response can be reconciled by key; repeated key executes once', async t => {
  const { e, world, prepare } = await setup(t); const op = await prepare();
  const first = e.start({ preparedId: op.preparedId, operationKey: 'once' });
  const second = e.start({ preparedId: op.preparedId, operationKey: 'once' });
  assert.equal(first.id, second.id);
  assert.equal((await terminal(e, first.id)).result.verification_status, 'unverified');
  assert.equal(world.writes, 1);
  assert.equal(e.start({ preparedId: op.preparedId, operationKey: 'once' }).id, first.id);
});
test('same operation key with different content is rejected', async t => {
  const { e, prepare } = await setup(t); const a = await prepare(), b = await prepare({ visible: false });
  e.start({ preparedId: a.preparedId, operationKey: 'same' });
  assert.throws(() => e.start({ preparedId: b.preparedId, operationKey: 'same' }), /different content/);
  await terminal(e, e.db.prepare('SELECT id FROM jobs').get().id);
});
test('state changed after prepare is rejected without writing', async t => {
  const { e, world, prepare } = await setup(t); const op = await prepare(); world.revision = 'human-edit';
  const job = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'stale' }).id);
  assert.equal(job.state, 'failed'); assert.equal(world.writes, 0); assert.equal(job.result.execution_status, 'rejected_before_execution');
});
test('queued cancel never executes; get_job stays responsive during another operation', async t => {
  let release; const gate = new Promise(r => { release = r; });
  const { e, world, prepare } = await setup(t, async (w, r) => { await gate; w.writes++; return { _bridge: { instanceHandle: '10:started' } }; });
  const op = await prepare(); const a = e.start({ preparedId: op.preparedId, operationKey: 'blocking' });
  while (e.get(a.id).state !== 'running') await delay(2);
  const b = e.start({ preparedId: op.preparedId, operationKey: 'cancel-me' });
  assert.equal((await e.cancel(b.id)).state, 'cancelled'); assert.equal(e.get(a.id).state, 'running');
  release(); await terminal(e, a.id); await delay(10); assert.equal(world.writes, 1); assert.equal(e.get(b.id).result.execution_status, 'not_started');
});
test('transport ambiguity is persisted and never automatically replayed', async t => {
  const { e, root, invoke, prepare } = await setup(t, async () => { throw new Error('socket closed after write'); });
  const op = await prepare(); const j = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'ambiguous' }).id);
  assert.equal(j.state, 'outcome_unknown'); e.close(); e.closed = true;
  const reopened = new Engine(root, { invoke });
  assert.equal(reopened.start({ preparedId: op.preparedId, operationKey: 'ambiguous' }).state, 'outcome_unknown');
  reopened.close();
});
test('restart converts an interrupted running record into outcome_unknown', async t => {
  const { e, root, invoke, prepare } = await setup(t); const op = await prepare();
  const j = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'crash' }).id);
  e.db.prepare("UPDATE jobs SET state='running' WHERE id=?").run(j.id); e.close(); e.closed = true;
  const reopened = new Engine(root, { invoke }); assert.equal(reopened.get(j.id).state, 'outcome_unknown'); reopened.close();
});
test('independent failed readback does not become a verified success', async t => {
  const { e } = await setup(t);
  const op = await e.prepare({ capabilityId: 'set_visibility', arguments: { processId: 10, layerUri: 'x', visible: true }, authorizationScope: 'test',
    checks: [{ action: 'get_project_state', pointer: '/value', equals: 'wrong' }] });
  const j = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'readback' }).id);
  assert.equal(j.result.execution_status, 'succeeded'); assert.equal(j.result.verification_status, 'failed');
});
test('an old output is refused during preparation', async t => {
  const { e, root } = await setup(t); const old = path.join(root, 'old.png'); await fs.writeFile(old, 'old output');
  await assert.rejects(e.prepare({ capabilityId: 'export_map', arguments: { processId: 10, outputPath: old.replaceAll('\\', '/'), format: 'png' }, authorizationScope: 'test' }), /already exists/);
});
test('prepared open-code bytes are rechecked before execution', async t => {
  const { e, root } = await setup(t); const scriptPath = path.join(root, 'reviewed.py'); await fs.writeFile(scriptPath, 'RESULT=1');
  const op = await e.prepare({ capabilityId: 'worker.script', arguments: { scriptPath }, authorizationScope: 'test' });
  await fs.writeFile(scriptPath, 'RESULT=2');
  const j = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'script-cas' }).id);
  assert.equal(j.state, 'failed'); assert.match(j.result.error, /STALE_SCRIPT/);
});
test('verification specs cannot smuggle a mutation', async t => {
  const { e, world } = await setup(t);
  const op = await e.prepare({ capabilityId: 'get_project_state', arguments: { processId: 10 }, authorizationScope: 'test', checks: [{ action: 'set_visibility', arguments: { layerUri: 'x', visible: false }, equals: false }] });
  const j = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'read-only-check' }).id);
  assert.equal(j.result.verification_status, 'failed'); assert.equal(world.writes, 0);
});
test('a pure reader returns current state after unrelated context changes', async t => {
  const { e, world } = await setup(t);
  const op = await e.prepare({ capabilityId: 'get_project_state', arguments: { processId: 10 }, authorizationScope: 'read current state' });
  world.revision = 'camera-adjusted-after-prepare'; world.value = 37;
  const job = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'fresh-read' }).id);
  assert.equal(job.state, 'completed'); assert.equal(job.result.outputs.value, 37); assert.equal(world.writes, 0);
});

test('a native save failure preserves the edit and reports a failed save without inviting replay', async t => {
  const { e } = await setup(t, async () => { throw new Error('SAVE_PROJECT_FAILED: in-memory project changes retained'); });
  const op = await e.prepare({ capabilityId: 'save_project', arguments: { processId: 10, confirmEntireProject: true }, authorizationScope: 'save owned test project' });
  const job = await terminal(e, e.start({ preparedId: op.preparedId, operationKey: 'locked-save' }).id);
  assert.equal(job.state, 'failed');
  assert.equal(job.result.execution_status, 'save_failed');
  assert.match(job.result.persistence_status, /not_saved/);
  assert.match(job.result.next, /save/);
});

test('generic Project cannot bypass explicit datum and frozen-selection checks', async t => {
  const { e, root } = await setup(t);
  e.catalog={tools:['Project_management']};
  await assert.rejects(e.prepare({capabilityId:'run_gp_generic',arguments:{processId:10,toolName:'management.Project',parameters:['E:/input.gdb/source',path.join(root,'projected.shp'),'32618'],outputPath:path.join(root,'projected.shp'),environment:{},confirm:true},authorizationScope:'test explicit projection contract'}),/CHECKED_REPROJECT/);
  await assert.rejects(e.prepare({capabilityId:'run_geoprocessing',arguments:{processId:10,tool:'project',inputLayerUris:['unique/layer'],outputPath:path.join(root,'legacy_projected.shp'),targetWkid:32618,confirm:true},authorizationScope:'test legacy projection contract'}),/CHECKED_REPROJECT/);
});

test('repreparing unchanged semantic content deduplicates despite new transport request IDs', async t => {
  const {e,prepare,world}=await setup(t);
  const a=await prepare();const b=await prepare();
  const first=e.start({preparedId:a.preparedId,operationKey:'stable-reprepare'});
  const second=e.start({preparedId:b.preparedId,operationKey:'stable-reprepare'});
  assert.equal(first.id,second.id);
  await terminal(e,first.id);assert.equal(world.writes,1);
});

test('a stopped GP exposes and inventories its staged residual even when native returnValue is null', async t => {
  const {e,root}=await setup(t,async (world,r)=>({executionStatus:'cancelled',returnValue:null,messages:[],warningCount:0,_bridge:{instanceHandle:'10:started'}}));
  e.catalog={tools:['Buffer_analysis']};
  const outputPath=path.join(root,'cancelled.shp');
  e.worker=async req=>({execution_status:'succeeded',verification_status:'unverified',checks:[{path:req.checks[0].path,exists:true,count:0}]});
  const op=await e.prepare({capabilityId:'run_gp_generic',arguments:{processId:10,toolName:'analysis.Buffer',parameters:['E:/source.shp',outputPath,'5 Meters'],outputPath,environment:{},confirm:true},authorizationScope:'cancelled own staged output'});
  const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'cancel-with-empty-residual'}).id);
  assert.equal(job.state,'cancelled');
  assert.deepEqual(job.result.declared_outputs,[outputPath]);
  assert.equal(job.result.residuals.checks[0].exists,true);
  assert.equal(job.result.residuals.checks[0].count,0);
  assert.ok(job.result.warnings.some(w=>w.type==='ResidualOutput'));
});

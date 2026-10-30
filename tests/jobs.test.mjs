import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { randomUUID } from 'node:crypto';
import { Engine } from '../src/engine.mjs';

const delay = ms => new Promise(r => setTimeout(r, ms));

test('a slow external UIA read does not hold the native SDK resource',async t=>{
 const {e,world,prepare}=await setup(t,async(w,r)=>{if(r.action==='set_visibility'){w.writes++;return {_bridge:{instanceHandle:'10:started'}};}throw Error('UIA must not enter the native pipe');});
 let release;const gate=new Promise(r=>{release=r;});
 e.uia={ready:async()=>{},request:async()=>{await gate;return {_ui:{instanceHandle:'10:started'},nodes:[]};}};
 const snapshot=await e.prepare({capabilityId:'ui_snapshot',arguments:{processId:10},authorizationScope:'bound UI read'});
 const slow=e.start({preparedId:snapshot.preparedId,operationKey:'external-ui-read'});while(e.get(slow.id).state!=='running')await delay(2);
 const native=e.start({preparedId:(await prepare()).preparedId,operationKey:'native-while-ui-read'});
 for(let i=0;i<60&&world.writes===0;i++)await delay(2);
 const writes=world.writes;release();await terminal(e,slow.id);await terminal(e,native.id);
 assert.equal(writes,1,'SDK operation must finish before UIA read is released');
});

test('external UI actions recheck SDK context and never execute a stale plan',async t=>{
 const {e,world}=await setup(t);let calls=0;e.uia={ready:async()=>{},request:async()=>{calls++;throw Error('Should not invoke');}};
 const op=await e.prepare({capabilityId:'ui_action',arguments:{processId:10,snapshotId:'snapshot',elementId:'7',verb:'invoke',confirm:true},authorizationScope:'explicit own control'});
 world.revision='new project state';const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'stale-external-ui'}).id);
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.equal(calls,0);
});

test('geometry edits bind explicit target rows and refuse a changed context before writing',async t=>{
 const {e,world}=await setup(t);
 const original=e.invoke;
 e.invoke=async(pid,r)=>r.action==='ping'?{software:'ArcGISPro',protocol:'arcgis-pro-agent/v1',version:'0.4.2',actions:['edit_geometry']}:original(pid,r);
 const args={processId:10,layerUri:'unique/layer',mode:'split',objectIds:['1'],geometryJson:'{"paths":[[[0,0],[1,1]]],"spatialReference":{"wkid":26909}}',confirm:true};
 const op=await e.prepare({capabilityId:'edit_geometry',arguments:args,authorizationScope:'only a task-owned feature'});
 assert.deepEqual(op.args.objectIds,['1']);
 world.revision='later geometry';
 const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'geometry-stale'}).id);
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.equal(world.writes,0);
 await assert.rejects(e.prepare({capabilityId:'edit_geometry',arguments:{...args,objectIds:['1','1']},authorizationScope:'duplicate targets'}),/unique|Duplicate/);
 await assert.rejects(e.prepare({capabilityId:'edit_geometry',arguments:{...args,mode:'merge',objectIds:['1']},authorizationScope:'invalid merge'}),/merge|Merge/);
});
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

test('terrain bytes are frozen with the model before background geology execution',async t=>{
 const {e,root}=await setup(t);
 const terrain=path.join(root,'terrain.tif'),model=path.join(root,'model.json');
 await fs.writeFile(terrain,'reviewed raster bytes');await fs.writeFile(model,JSON.stringify({terrain:{path:terrain}}));
 const p=await e.prepare({capabilityId:'worker.geology_model',arguments:{modelPath:model,outputPath:path.join(root,'new-model')},authorizationScope:'isolated staged input drift test'});
 await fs.writeFile(terrain,'changed since review');
 const job=await terminal(e,e.start({preparedId:p.preparedId,operationKey:'terrain-drift'}).id);
 assert.equal(job.state,'failed');assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/STALE_INPUT/);
 assert.equal(await fs.access(path.join(root,'new-model')).then(()=>true).catch(()=>false),false);
});

test('background GP rejects source-coordinate defaulting and absolute paths outside the task',async t=>{
 const {e,root}=await setup(t);
 const outputPath=path.join(root,'new.shp');
 const prepare=(tool,parameters)=>e.prepare({capabilityId:'worker.gp',arguments:{tool,parameters,outputPath},authorizationScope:'owned staged GP only'});
 await assert.rejects(prepare('Project_management',[path.join(root,'in.shp'),outputPath]),/USE_CHECKED_REPROJECT/);
 await assert.rejects(prepare('Buffer_analysis',['C:\\original-data\\source.shp',outputPath,'10 Meters']),/Stage absolute file/);
 await assert.rejects(prepare('CopyFeatures_management',[path.join(root,'in.shp')]),/outputPath must occur/);
});

test('graph workflow binds its specification and dataset components before execution',async t=>{
 const {e,root}=await setup(t);
 const input=path.join(root,'points.shp'),dbf=path.join(root,'points.dbf'),specPath=path.join(root,'workflow.json');
 await fs.writeFile(input,'geometry');await fs.writeFile(dbf,'reviewed rows');
 await fs.writeFile(specPath,JSON.stringify({inputs:{points:input},steps:[]}));
 const op=await e.prepare({capabilityId:'worker.workflow',arguments:{specPath,outputPath:path.join(root,'new-workflow')},authorizationScope:'owned graph workflow input binding'});
 assert.deepEqual(new Set(op.args.inputDigests.map(x=>x.path)),new Set([specPath,input,dbf]));
 await fs.writeFile(dbf,'changed rows');
 const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'workflow-source-drift'}).id);
 assert.equal(job.result.execution_status,'rejected_before_execution');
 assert.match(job.result.error,/STALE_INPUT/);
 assert.equal(await fs.access(path.join(root,'new-workflow')).then(()=>true,()=>false),false);
});

for (const scope of ['common', 'step']) for (const key of ['mask', 'snapRaster']) {
 test('workflow rejects changed ' + scope + ' ' + key + ' dataset before execution', async t => {
  const {e,root}=await setup(t);
  const specPath=path.join(root,'workflow.json');
  let dataset,changed;
  if(key==='mask') {
   dataset=path.join(root,'mask.shp');changed=path.join(root,'mask.dbf');
   await fs.writeFile(dataset,'mask geometry');
  } else {
   const geodatabase=path.join(root,'alignment.gdb');await fs.mkdir(geodatabase);
   dataset=path.join(geodatabase,'grid');changed=path.join(geodatabase,'a00000001.gdbtable');
  }
  await fs.writeFile(changed,'reviewed environment dataset');
  const step={id:'copy',tool:'CopyRaster_management',parameters:[{input:'raster'},{output:'copy.tif'}],output:'copy.tif'};
  const raster=path.join(root,'source.tif');await fs.writeFile(raster,'source pixels');
  const spec={inputs:{raster},steps:[step]};
  (scope==='common'?spec:step).environment={[key]:dataset};
  await fs.writeFile(specPath,JSON.stringify(spec));
  const outputPath=path.join(root,'new-workflow');
  const op=await e.prepare({capabilityId:'worker.workflow',arguments:{specPath,outputPath},authorizationScope:'owned environment dataset drift test'});
  await fs.writeFile(changed,'changed while queued');
  const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'environment-drift'}).id);
  assert.equal(job.result.execution_status,'rejected_before_execution');
  assert.match(job.result.error,/STALE_INPUT/);
  assert.equal(await fs.access(outputPath).then(()=>true,()=>false),false);
  (scope==='common'?spec:step).environment={[key]:path.join(path.dirname(root),'outside-original.tif')};
  await fs.writeFile(specPath,JSON.stringify(spec));
  await assert.rejects(e.prepare({capabilityId:'worker.workflow',arguments:{specPath,outputPath},authorizationScope:'reject unstaged environment dataset'}),/Stage workflow inputs/);
 });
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
test('a failed native read is failed rather than an uncertain write outcome',async t=>{
  const {e,world}=await setup(t,async()=>{throw new Error('Invalid read expression');});
  const op=await e.prepare({capabilityId:'get_fields',arguments:{processId:10,layerUri:'unique/layer'},authorizationScope:'read-only failure test'});
  const job=await terminal(e,e.start({preparedId:op.preparedId,operationKey:'bad-read'}).id);
  assert.equal(job.state,'failed');assert.equal(job.result.execution_status,'failed');assert.equal(world.writes,0);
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

test('extension discovery exposes actual license status without claiming tool execution', async t => {
  const { e } = await setup(t);
  assert.equal(e.search('extensions').capabilities.some(x => x.id === 'worker.extensions'), true);
  const info = await e.describe('worker.extensions');
  assert.ok(info.schema);
  const op = await e.prepare({capabilityId:'worker.extensions',arguments:{},authorizationScope:'read available extensions'});
  e.worker = async req => ({execution_status:'succeeded',verification_status:'unverified',extensions:[{code:'3D',status:'Available'}]});
  const j = await terminal(e, e.start({preparedId:op.preparedId,operationKey:'extensions'}).id);
  assert.equal(j.result.outputs.extensions[0].status,'Available');
  assert.equal(j.result.verification_status,'unverified');
});

test('section operation binds a staged geometry manifest and rejects invalid corridor dimensions', async t => {
  const { e, root } = await setup(t);
  const geometryPath = path.join(root, 'geometry.json');
  await fs.writeFile(geometryPath, JSON.stringify({datasets:{},coordinateMetadata:{wkid:26909}}));
  const args = {geometryPath,outputPath:path.join(root,'section'),start:[0,0],end:[100,0],halfWidth:10};
  const op = await e.prepare({capabilityId:'worker.section',arguments:args,authorizationScope:'project staged drillholes'});
  assert.equal(op.args.inputDigests[0].path, await fs.realpath(geometryPath));
  assert.equal(op.args.inputDigests[0].sha256.length,64);
  await assert.rejects(e.prepare({capabilityId:'worker.section',arguments:{...args,halfWidth:-1},authorizationScope:'test'}));
});

test('geological modeling binds an explicit staged input and new output directory', async t => {
  const {e,root}=await setup(t); const modelPath=path.join(root,'model.json');
  await fs.writeFile(modelPath,'{}');
  const contactsPath=path.join(root,'contacts.json');await fs.writeFile(contactsPath,'{}');
  const op=await e.prepare({capabilityId:'worker.geology_model',arguments:{modelPath,contactsPath,outputPath:path.join(root,'voxels')},authorizationScope:'model staged contacts'});
  assert.equal(op.args.inputDigests[0].path,await fs.realpath(modelPath));
  assert.equal(op.args.inputDigests[1].path,await fs.realpath(contactsPath));
  await assert.rejects(e.prepare({capabilityId:'worker.geology_model',arguments:{modelPath,outputPath:modelPath},authorizationScope:'test'}),/already exists/);
});

test('model capability describes the required project-local model file format', async t => {
  const {e}=await setup(t);const info=await e.describe('worker.geology_model');
  assert.equal(info.modelFile.example.units,'m');
  assert.equal(info.modelFile.example.scalarUnit,'m');
  assert.ok(info.modelFile.example.contacts.length>=4);
  assert.ok(info.modelFile.example.classes.length>=1);
  assert.match(info.modelFile.note,/synthetic/i);
});

test('drillhole intake accepts collar and survey without optional assay or lithology files', async t => {
  const {e,root}=await setup(t);
  const collar=path.join(root,'collar.csv'), survey=path.join(root,'survey.csv');
  await fs.writeFile(collar,'fixture');await fs.writeFile(survey,'fixture');
  const op=await e.prepare({capabilityId:'worker.drillhole_intake',arguments:{paths:{collar,survey},outputPath:path.join(root,'intake'),wkid:26909,units:'m',dipConvention:'SURPAC_STANDARD',northReference:'GRID_NORTH'},authorizationScope:'optional source tables test'});
  assert.equal(op.args.inputDigests.length,2);
});

test('model section binds its staged model and enforces finite section parameters', async t => {
  const {e,root}=await setup(t);const modelPath=path.join(root,'model.json');await fs.writeFile(modelPath,'{}');
  const args={modelPath,outputPath:path.join(root,'slice'),start:[0,0],end:[10,0],samples:10};
  const op=await e.prepare({capabilityId:'worker.model_section',arguments:args,authorizationScope:'slice staged synthetic model'});
  assert.equal(op.args.inputDigests[0].path,await fs.realpath(modelPath));
  await assert.rejects(e.prepare({capabilityId:'worker.model_section',arguments:{...args,samples:0},authorizationScope:'test'}));
});

test('custom toolbox discovery and execution bind reviewed toolbox bytes and a new staged output', async t => {
  const {e,root}=await setup(t);const toolboxPath=path.join(root,'reviewed.pyt');await fs.writeFile(toolboxPath,'fixture');
  const catalog=await e.prepare({capabilityId:'worker.toolbox_catalog',arguments:{toolboxPath},authorizationScope:'reviewed toolbox discovery'});
  assert.equal(catalog.args.inputDigests[0].path,await fs.realpath(toolboxPath));
  const outputPath=path.join(root,'point.shp');
  const op=await e.prepare({capabilityId:'worker.toolbox_run',arguments:{toolboxPath,tool:'MakePoint',parameters:[outputPath],outputPath},authorizationScope:'reviewed toolbox execution'});
  assert.equal(op.args.inputDigests[0].sha256.length,64);
  await assert.rejects(e.prepare({capabilityId:'worker.toolbox_run',arguments:{toolboxPath,tool:'MakePoint',parameters:['unrelated'],outputPath},authorizationScope:'test'}),/outputPath/);
});

test('lithology contact extraction binds staged geometry and explicit transition rules', async t => {
  const {e,root}=await setup(t);const geometryPath=path.join(root,'geometry.json');await fs.writeFile(geometryPath,'{}');
  const args={geometryPath,outputPath:path.join(root,'contacts'),rules:[{above:'upper',below:'lower',value:50}]};
  const op=await e.prepare({capabilityId:'worker.contacts',arguments:args,authorizationScope:'extract known boundaries'});
  assert.equal(op.args.inputDigests[0].path,await fs.realpath(geometryPath));
  await assert.rejects(e.prepare({capabilityId:'worker.contacts',arguments:{...args,rules:[]},authorizationScope:'test'}));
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

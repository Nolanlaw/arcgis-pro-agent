import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {rpc} from '../src/client.mjs';
import {bridge} from '../vendor/arcgis-pro-mcp/bridge.mjs';

const processId=Number(process.argv[2]), manifestFile=path.resolve(process.argv[3]);
const manifest=JSON.parse(await fs.readFile(manifestFile,'utf8'));
const context=await rpc('inspect_context',{processId});
assert.equal(path.resolve(context.state.projectPath).toLowerCase(),path.resolve(manifest.project).toLowerCase(),'Explicit owned project required');
const instance=context.state.instanceHandle;
const prefix='business-native-'+crypto.createHash('sha256').update(manifest.project+instance+manifest.scene.name).digest('hex').slice(0,20);
const scope='Complete the authorized generated drillhole scene in this exact task-owned project; display/camera/export/save only, no original data changes.';
const record={processId,instance,project:manifest.project,jobs:[],observedBefore:context.state.camera?await bridge(processId,{action:'get_camera'}):null};
async function perform(id,args,label){
 let key=prefix+'-'+label;
 let j=await rpc('lookup_operation',{operationKey:key});
 if(j?.state==='failed'&&j.result?.execution_status==='rejected_before_execution'&&j.result?.error?.startsWith('STALE_CONTEXT:')){
  record.jobs.push({capability:id,jobId:j.id,state:j.state,result:j.result});
  // Pro can finish recalculating scene scale after a zero-duration camera move.
  // Reconcile only this explicit pre-execution rejection; never replay an
  // unknown outcome or a command that could already have changed the project.
  const context=await rpc('inspect_context',{processId,contextPurpose:id});
  assert.equal(context.state.instanceHandle,instance);
  key+='-reprepared-'+context.fingerprint.slice(0,16);
  j=await rpc('lookup_operation',{operationKey:key});
 }
 if(!j){const p=await rpc('prepare_operation',{capabilityId:id,arguments:{processId,...args},authorizationScope:scope});assert.equal(p.context.state.instanceHandle,instance);assert.equal(path.resolve(p.context.state.projectPath).toLowerCase(),path.resolve(manifest.project).toLowerCase());j=await rpc('start_job',{preparedId:p.preparedId,operationKey:key});}
 while(['queued','running','cancel_requested'].includes(j.state)){await new Promise(r=>setTimeout(r,200));j=await rpc('get_job',{jobId:j.id});}
 record.jobs.push({capability:id,jobId:j.id,state:j.state});assert.equal(j.state,'completed',JSON.stringify(j.result));return j.result.outputs;
}
const maps=await bridge(processId,{action:'list_maps',expectedInstance:instance,expectedProject:manifest.project});
const scene=maps.maps.find(m=>m.name===manifest.scene.name);assert.ok(scene);
if(context.state.map?.uri!==scene.uri)await perform('activate_map',{mapUri:scene.uri},'activate-scene');
async function waitForStableContext(purpose){
 let previous='';
 for(let sample=0;sample<30;sample++){
  const current=await rpc('inspect_context',{processId,contextPurpose:purpose});
  assert.equal(current.state.instanceHandle,instance);
  if(current.fingerprint===previous)return;
  previous=current.fingerprint;
  await new Promise(resolve=>setTimeout(resolve,250));
 }
 assert.fail('Scene is still changing; preserve it and reconcile before '+purpose);
}
await waitForStableContext('set_camera');
const desired=manifest.scene.cameraRequested;
let camera=(await bridge(processId,{action:'get_camera'})).camera;
if(!Object.entries(desired).every(([k,v])=>Math.abs(camera[k]-v)<0.0001))await perform('set_camera',desired,'fit-camera');
camera=(await bridge(processId,{action:'get_camera'})).camera;
assert.ok(Object.entries(desired).every(([k,v])=>Math.abs(camera[k]-v)<0.0001),'Later camera change requires reconciliation, not blind replay');
await waitForStableContext('export_map');
const outputPath=path.join(path.dirname(manifestFile),'generated-scene.png');
await perform('export_map',{outputPath,format:'png',width:1600,height:1000,dpi:150},'export-scene');
const state=await bridge(processId,{action:'get_project_state'});assert.equal(state.hasEdits,false,'Preserve pending data edits');
await perform('save_project',{confirmEntireProject:true},'save-project');
record.camera=camera;record.output=outputPath;record.outputSha256=crypto.createHash('sha256').update(await fs.readFile(outputPath)).digest('hex');record.projectSha256=crypto.createHash('sha256').update(await fs.readFile(manifest.project)).digest('hex');record.actualPixelReview='REQUIRED';record.savedState=await bridge(processId,{action:'get_project_state'});
await fs.writeFile(path.join(path.dirname(manifestFile),'native_scene_receipt.json'),JSON.stringify(record,null,2));
console.log(JSON.stringify({project:manifest.project,output:outputPath,camera,saveReported:true,visualReviewRequired:true}));

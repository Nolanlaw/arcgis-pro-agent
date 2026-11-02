import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Engine} from '../src/engine.mjs';

async function setup(t){
 const parent=await fs.mkdtemp(path.join(fileURLToPath(new URL('../work/',import.meta.url)),'project-open-'));
 const root=path.join(parent,'runtime');await fs.mkdir(path.join(root,'state/receipts'),{recursive:true});
 const projectPath=path.join(root,'control.aprx');await fs.writeFile(projectPath,'synthetic APRX bytes');
 let loaded=false,modal=false,writes=0;const requests=[];
 const engine=new Engine(root,{recover:false,invoke:async(pid,r)=>{
  requests.push(r);
  if(r.action==='ping')return {software:'ArcGISPro',protocol:'arcgis-pro-agent/v1',version:'0.4.2',connectorBuild:'test',actions:['open_project']};
  if(r.action==='inspect_context')return {fingerprint:loaded?'loaded':'start-page',state:{instanceHandle:'100:200',projectPath:loaded?projectPath:null,hasProject:loaded,targets:[],layers:[]}};
  assert.equal(r.action,'open_project');assert.equal(r.expectedInstance,'100:200');assert.equal(r.expectedProject,null);
  assert.equal(r.expectedFingerprint,'start-page');assert.equal(r.confirmStartPageOnly,true);assert.equal(r.projectDigest.length,64);
  if(loaded)throw Error('STALE_PROJECT: a project was opened after preparation');
  if(modal)throw Error('UI_MODAL_ACTIVE: an owned dialog opened after preparation');
  writes++;loaded=true;return {opened:true,path:projectPath,_bridge:{instanceHandle:'100:200'}};
 }});
 t.after(async()=>{engine.close();assert.ok(parent.startsWith(path.resolve(fileURLToPath(new URL('../work/',import.meta.url)))+path.sep));await fs.rm(parent,{recursive:true,force:true});});
 const args={processId:100,projectPath,confirmStartPageOnly:true};
 const prepare=()=>engine.prepare({capabilityId:'open_project',arguments:args,authorizationScope:'own start-page test instance only'});
 return {engine,args,projectPath,prepare,setLoaded:()=>{loaded=true;},setModal:()=>{modal=true;},writes:()=>writes,requests};
}
async function settled(engine,job){for(let n=0;n<200;n++){if(!['queued','running'].includes(engine.get(job.id).state))return engine.get(job.id);await new Promise(r=>setTimeout(r,5));}throw Error('Job did not settle');}

test('opening a project requires explicit start-page-only confirmation',async t=>{
 const {engine,args,prepare}=await setup(t);delete args.confirmStartPageOnly;
 await assert.rejects(prepare());
 assert.ok(engine.search('open_project').capabilities.some(x=>x.id==='open_project'));
});
test('opening preserves an already loaded project and rejects source drift before native execution',async t=>{
 const {engine,projectPath,prepare,setLoaded,writes}=await setup(t);const op=await prepare();
 await fs.writeFile(projectPath,'changed bytes');const job=await settled(engine,engine.start({preparedId:op.preparedId,operationKey:'source-drift'}));
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/STALE_INPUT/);assert.equal(writes(),0);
 setLoaded();await assert.rejects(prepare(),/start page|loaded project|START_PAGE/i);
});
test('project opening uses the bound instance and reuses a stable operation receipt',async t=>{
 const {engine,prepare,writes}=await setup(t);const op=await prepare(),first=engine.start({preparedId:op.preparedId,operationKey:'open-owned'});
 const finished=await settled(engine,first);assert.equal(finished.result.execution_status,'succeeded',JSON.stringify(finished.result));
 assert.equal(engine.start({preparedId:op.preparedId,operationKey:'open-owned'}).id,first.id);assert.equal(writes(),1);
});
test('a project opened while the request was queued is preserved',async t=>{
 const {engine,prepare,setLoaded,writes}=await setup(t);const op=await prepare();setLoaded();
 const job=await settled(engine,engine.start({preparedId:op.preparedId,operationKey:'changed-start-page'}));
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/STALE_PROJECT/);assert.equal(writes(),0);
});
test('a dialog opened while the request was queued rejects before project opening',async t=>{
 const {engine,prepare,setModal,writes}=await setup(t);const op=await prepare();setModal();
 const job=await settled(engine,engine.start({preparedId:op.preparedId,operationKey:'changed-dialog'}));
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/UI_MODAL_ACTIVE/);assert.equal(writes(),0);
});

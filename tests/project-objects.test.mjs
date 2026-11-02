import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {Engine} from '../src/engine.mjs';
import {authoringDescriptions} from '../src/native_authoring.mjs';

async function setup(t, supported=true) {
 const root=await fs.mkdtemp(path.join(os.tmpdir(),'arcgis-project-objects-'));
 await fs.mkdir(path.join(root,'state','receipts'),{recursive:true});
 const mutations=[];
 const invoke=async(pid,r)=>{
  if(r.action==='ping')return {software:'ArcGISPro',protocol:'arcgis-pro-agent/v1',version:'0.4.2',actions:supported?Object.keys(authoringDescriptions):[]};
  if(r.action==='inspect_context')return {fingerprint:'snapshot1',state:{instanceHandle:'10:start',projectPath:'E:/own.aprx',targets:[]}};
  mutations.push(r);return {imported:true};
 };
 const e=new Engine(root,{invoke});
 t.after(async()=>{e.close();await fs.rm(root,{recursive:true,force:true});});
 return {root,e,mutations,prepare:(id,args)=>e.prepare({capabilityId:id,arguments:{processId:10,...args},authorizationScope:'owned test project'})};
}
async function done(e,id) {
 for(let n=0;n<200;n++){const j=e.get(id);if(!['queued','running'].includes(j.state)){while(e.active.size)await new Promise(r=>setTimeout(r,2));return j;}await new Promise(r=>setTimeout(r,3));}
 throw Error('Job did not settle');
}
test('older add-in cannot advertise unsupported project-object operations',async t=>{
 const {prepare}=await setup(t,false);
 await assert.rejects(prepare('create_presentation',{name:'Deck',confirm:true}),/does not implement/);
});
test('native task imports require a reviewed project-local source',async t=>{
 const {root,prepare}=await setup(t);
 const outside=path.join(path.dirname(root),path.basename(root)+'.esriTasks');
 await fs.writeFile(outside,'fixture');t.after(()=>fs.unlink(outside));
 await assert.rejects(prepare('task_import',{path:outside,confirm:true}),/Stage reviewed native object/);
});
test('changed task file is rejected before crossing the native write boundary',async t=>{
 const {root,prepare,e,mutations}=await setup(t);
 const source=path.join(root,'reviewed.esriTasks');await fs.writeFile(source,'reviewed bytes');
 const p=await prepare('task_import',{path:source,confirm:true});
 await fs.writeFile(source,'changed bytes');
 const j=await done(e,e.start({preparedId:p.preparedId,operationKey:'import-reviewed-task'}).id);
 assert.equal(j.result.execution_status,'rejected_before_execution');assert.match(JSON.stringify(j.result),/STALE_INPUT/);assert.equal(mutations.length,0);
});
test('native page and subreport inputs cannot silently select a different object',async t=>{
 const {prepare}=await setup(t);const expectedDigest='a'.repeat(64);
 await assert.rejects(prepare('presentation_add_page',{objectUri:'deck',expectedDigest,pageType:'map',confirm:true}),/mapUri/);
 await assert.rejects(prepare('presentation_add_page',{objectUri:'deck',expectedDigest,pageType:'blank',path:'other',confirm:true}),/staged path/);
 await assert.rejects(prepare('report_add_subreport',{objectUri:'report',subreportUri:'report',expectedDigest,confirm:true}),/itself/);
});
test('page writes reject an older connector that advertises actions but cannot compare referenced page contents',async t=>{
 const {prepare,mutations}=await setup(t);
 await assert.rejects(prepare('presentation_update_page',{objectUri:'deck',expectedDigest:'a'.repeat(64),pageIndex:0,holdTime:2,confirm:true}),/presentation page comparison/);
 assert.equal(mutations.length,0);
});

import test from 'node:test';import assert from 'node:assert/strict';
import fs from 'node:fs/promises';import path from 'node:path';import os from 'node:os';
import {Engine} from '../src/engine.mjs';
async function setup(t){
 const root=await fs.mkdtemp(path.join(os.tmpdir(),'arcgis-native-inplace-')),gdb=path.join(root,'workspace','working.gdb'),dataset=path.join(gdb,'Survey','Fabric');
 await fs.mkdir(gdb,{recursive:true});await fs.mkdir(path.join(root,'state'),{recursive:true});const bytes=path.join(gdb,'a.gdbtable');await fs.writeFile(bytes,'source');let writes=0;
 const invoke=async(pid,r)=>{
  if(r.action==='ping')return{software:'ArcGISPro',protocol:'arcgis-pro-agent/v1',version:'0.4.2',features:['typed_gp_args']};
  if(r.action==='inspect_context')return{fingerprint:'current',state:{instanceHandle:'1:start',projectPath:path.join(root,'workspace','working.aprx'),hasEdits:false,layers:[{identity:{uri:'fabric'},source:{sourcePath:dataset}}],targets:[{uri:'fabric',source:{sourcePath:dataset}}]}};
  writes++;return{executionStatus:'succeeded',_bridge:{instanceHandle:'1:start'}};
 };
 const e=new Engine(root,{invoke});e.catalog={tools:['AnalyzeParcelsByLeastSquaresAdjustment_parcel']};t.after(async()=>{e.close();await fs.rm(root,{recursive:true,force:true});});
 const args={processId:1,toolName:'parcel.AnalyzeParcelsByLeastSquaresAdjustment',parameters:[{layerUri:'fabric'},'CONSISTENCY_CHECK'],executionMode:'in_place',confirmInPlace:true,confirm:true};
 return{e,args,bytes,dataset,writes:()=>writes,prepare:a=>e.prepare({capabilityId:'run_gp_generic',arguments:a,authorizationScope:'owned working copy only'})};
}
test('Native in-place GP needs no invented output and freezes the actual target geodatabase',async t=>{
 const{e,args,bytes,dataset,prepare}=await setup(t);const description=await e.describe('run_gp_generic');assert.deepEqual(description.schema.properties.executionMode.enum,['create','in_place']);const p=await prepare(args);
 assert.equal(p.args.outputPath,undefined);assert.deepEqual(p.args.inPlacePaths,[dataset]);assert.deepEqual(p.args.inputDigests.map(x=>x.path),[bytes]);
 await assert.rejects(prepare({...args,confirmInPlace:undefined}),/confirmInPlace/);
 await assert.rejects(prepare({...args,parameters:['not a bound source','CONSISTENCY_CHECK']}),/explicit.*layer|bound.*target/i);
});
test('Changing a native in-place working copy after prepare rejects the job before native execution',async t=>{
 const{e,args,bytes,prepare,writes}=await setup(t),p=await prepare(args);await fs.writeFile(bytes,'changed');let job=e.start({preparedId:p.preparedId,operationKey:'native-inplace-test'});
 for(let n=0;n<200&&['running','queued'].includes(job.state);n++){await new Promise(r=>setTimeout(r,3));job=e.get(job.id);}
 assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/STALE_INPUT/);assert.equal(writes(),0);
});

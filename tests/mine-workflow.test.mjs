import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Engine} from '../src/engine.mjs';

async function setup(t){
 const parent=await fs.mkdtemp(path.join(fileURLToPath(new URL('../work/',import.meta.url)),'mine-contract-'));
 const root=path.join(parent,'project');await fs.mkdir(path.join(root,'state'),{recursive:true});await fs.mkdir(path.join(root,'inputs'));
 const spec={schema:'arcgis-agent/real-mine-v1',collarsAGS:'collars.ags',surveys:{A:'a.las',B:'b.las'},publishedReference:{path:'reference.asc'},referenceFiles:['reference.asc','reference.prj'],coordinateContract:{horizontalEPSG:27700,verticalUnits:'m',horizontalUnits:'m',verticalDatum:'Ordnance Datum; AGS LOCA_DATM mOD'}};
 for(const name of ['collars.ags','a.las','b.las','reference.asc','reference.prj'])await fs.writeFile(path.join(root,'inputs',name),'frozen '+name);
 const specPath=path.join(root,'inputs','spec.json'),projectPath=path.join(root,'template.aprx');await fs.writeFile(specPath,JSON.stringify(spec));await fs.writeFile(projectPath,'template bytes');
 const engine=new Engine(root,{recover:false,invoke:async()=>{throw Error('No native call expected');}});let nativeCalls=0;engine.worker=async()=>{nativeCalls++;throw Error('No worker expected');};
 t.after(async()=>{engine.close();assert.ok(path.resolve(parent).startsWith(path.resolve(fileURLToPath(new URL('../work/',import.meta.url)))+path.sep));await fs.rm(parent,{recursive:true,force:true});});
 const args={specPath,projectPath,outputPath:path.join(root,'new-model')};
 const prepare=()=>engine.prepare({capabilityId:'worker.real_mine',arguments:args,authorizationScope:'synthetic staged input contract test'});
 return {engine,root,parent,spec,args,prepare,nativeCalls:()=>nativeCalls};
}

test('measured mine workflow is discoverable with explicit inputs and new output',async t=>{
 const {engine,prepare}=await setup(t);const description=await engine.describe('worker.real_mine');
 assert.deepEqual(description.schema.required,['specPath','projectPath','outputPath']);assert.ok(engine.search('real_mine').capabilities.some(c=>c.id==='worker.real_mine'));
 assert.equal((await prepare()).capabilityId,'worker.real_mine');
});

test('AGS, every LAS, reference files and template are frozen; queued source drift never starts ArcPy',async t=>{
 const {engine,root,args,prepare,nativeCalls}=await setup(t);const op=await prepare();
 assert.equal(op.args.inputDigests.length,7);
 await fs.writeFile(path.join(root,'inputs','b.las'),'changed survey');
 const started=engine.start({preparedId:op.preparedId,operationKey:'changed-survey'});
 for(let n=0;n<200;n++){if(!['queued','running'].includes(engine.get(started.id).state))break;await new Promise(r=>setTimeout(r,5));}
 const job=engine.get(started.id);assert.equal(job.result.execution_status,'rejected_before_execution');assert.match(job.result.error,/STALE_INPUT/);assert.equal(nativeCalls(),0);
 assert.equal(await fs.access(args.outputPath).then(()=>true,()=>false),false);
});

test('mine dependency escape is rejected during preparation',async t=>{
 const {parent,spec,args,prepare}=await setup(t);await fs.writeFile(path.join(parent,'outside.las'),'outside workspace');spec.surveys.A='../../outside.las';await fs.writeFile(args.specPath,JSON.stringify(spec));
 await assert.rejects(prepare(),/Stage workflow inputs|inside this project/);
});

test('mine model refuses an undeclared format and unsupported vertical frame before execution',async t=>{
 const {spec,args,prepare}=await setup(t);spec.schema='unknown';await fs.writeFile(args.specPath,JSON.stringify(spec));await assert.rejects(prepare(),/real-mine-v1/);
 spec.schema='arcgis-agent/real-mine-v1';spec.coordinateContract.verticalDatum='UNKNOWN';await fs.writeFile(args.specPath,JSON.stringify(spec));await assert.rejects(prepare(),/Ordnance|mOD|coordinate/i);
});

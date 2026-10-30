// Exercise the recipient's actual Agent entry using only Node's standard library.
import assert from 'node:assert/strict';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import fs from 'node:fs/promises';

const root=path.resolve(process.argv[2]);
const manifest=JSON.parse(await fs.readFile(path.join(root,'manifest.json'),'utf8'));
const expectedVersion=manifest.version;
const child=spawn(path.join(root,'runtime/node.exe'),[path.join(root,'app/bootstrap.mjs')],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe']});
const pending=new Map();let stderr='',sequence=0;
child.stderr.on('data',data=>stderr+=data);
createInterface({input:child.stdout}).on('line',line=>{
 try{
  const response=JSON.parse(line), waiter=pending.get(response.id);
  if(waiter){pending.delete(response.id);clearTimeout(waiter.timer);response.error?waiter.reject(Error(JSON.stringify(response.error))):waiter.resolve(response.result);}
 }catch(error){for(const waiter of pending.values())waiter.reject(error);}
});
child.on('error',error=>{for(const waiter of pending.values())waiter.reject(error);});
child.on('exit',code=>{for(const waiter of pending.values())waiter.reject(Error('MCP ended before response: '+code));});
function request(method,params){
 const id=++sequence;
 return new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{pending.delete(id);reject(Error('MCP timeout: '+method));},20000);
  pending.set(id,{resolve,reject,timer});
  child.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n');
 });
}
try{
 const initialized=await request('initialize',{protocolVersion:'2024-11-05',capabilities:{},clientInfo:{name:'clean-share-acceptance',version:'1.0.0'}});
 assert.equal(initialized.serverInfo.version,expectedVersion);
 child.stdin.write(JSON.stringify({jsonrpc:'2.0',method:'notifications/initialized'})+'\n');
 const listed=await request('tools/list',{}), names=listed.tools.map(tool=>tool.name);
 assert.ok(names.includes('discover_instances')&&names.includes('prepare_operation')&&names.includes('get_job_progress'));
 const result=await request('tools/call',{name:'discover_instances',arguments:{}});
 assert.ok(!result.isError,JSON.stringify(result));
 if(process.argv.includes('--require-pro'))assert.ok(result.structuredContent.instances.some(instance=>instance.compatible&&instance.connectorBuild===manifest.nativeVersion));
 const model=await request('tools/call',{name:'describe_capability',arguments:{capabilityId:'worker.geology_model'}});
 assert.ok(!model.isError&&JSON.stringify(model).includes('validationPoints'),'Structural model input contract missing');
 for(const id of ['worker.workflow','query_geometry','create_layout','layout_add_legend','ui_snapshot','ui_action']){const d=await request('tools/call',{name:'describe_capability',arguments:{capabilityId:id}});assert.ok(!d.isError&&d.structuredContent.schema,'Missing bundled capability '+id);}
 const mapCim=await request('tools/call',{name:'describe_capability',arguments:{capabilityId:'get_cim'}});assert.ok(mapCim.structuredContent.schema.properties.mapUri,'Map CIM contract missing');
 const authored=await request('tools/call',{name:'describe_capability',arguments:{capabilityId:'worker.model_create'}});
 assert.ok(!authored.isError&&authored.structuredContent.modelSpecFile.example.steps.length,'ModelBuilder JSON contract missing');
 console.log(JSON.stringify({status:'passed',serverInfo:initialized.serverInfo,tools:names,compatibleInstances:result.structuredContent.instances.filter(i=>i.compatible).map(i=>({processId:i.processId,instanceHandle:i.instanceHandle})),stderr}));
}finally{
 for(const waiter of pending.values())clearTimeout(waiter.timer);
 const closed=new Promise(resolve=>child.once('close',resolve));
 child.stdin.end();
 const timer=setTimeout(()=>child.kill(),3000);
 await closed;clearTimeout(timer);
}

import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import {Client} from '@modelcontextprotocol/client';
import {StdioClientTransport} from '@modelcontextprotocol/client/stdio';
import {ROOT} from '../src/client.mjs';

const configFile=path.resolve(process.argv[2]);
const config=JSON.parse(await fs.readFile(configFile,'utf8'));
const through=process.argv[3]??(config.geology?'geology':'batch');
if(!/^[a-zA-Z0-9_-]+$/.test(config.id)||!['intake','trace','batch','geology'].includes(through))throw Error('Valid recipe ID and stage required');
const hash=crypto.createHash('sha256').update(JSON.stringify(config)).digest('hex');
const directory=path.join(ROOT,'state','workflows');await fs.mkdir(directory,{recursive:true});
const recordFile=path.join(directory,config.id+'.json');
let record;try{record=JSON.parse(await fs.readFile(recordFile,'utf8'));if(record.configHash!==hash)throw Error('Recipe changed; reconcile existing jobs and use a new recipe ID');}
catch(e){if(e.code!=='ENOENT')throw e;record={id:config.id,configHash:hash,configFile,jobs:{},steps:{},created:new Date().toISOString()};}
const local=JSON.parse(await fs.readFile(path.join(ROOT,'config.local.json'),'utf8'));
const transport=new StdioClientTransport({command:local.node,args:[path.join(ROOT,'src','mcp.mjs')],stderr:'pipe'});
const client=new Client({name:'drillhole-business-workflow',version:'0.3.0'});let stderr='';transport.stderr.on('data',b=>stderr+=b);
const save=async()=>{record.updated=new Date().toISOString();await fs.writeFile(recordFile,JSON.stringify(record,null,2));};
async function call(name,args={}){const response=await client.callTool({name,arguments:args});if(response.isError)throw Error(response.content?.[0]?.text);const text=response.content[0].text;const value=JSON.parse(text.slice(text.indexOf('\n')+1));assert.deepEqual(value,response.structuredContent,'MCP text/structured mismatch');return value;}
async function run(stage,capabilityId,args){
 const key=config.id+'-'+stage;let existing=record.jobs[stage]?await call('get_job',{jobId:record.jobs[stage]}):await call('lookup_operation',{operationKey:key});
 if(existing?.found===false)existing=null;
 if(!existing){const prepared=await call('prepare_operation',{capabilityId,arguments:args,authorizationScope:'User-authorized complete drillhole intake, measured-survey trajectory and template batch-delivery workflow, project-owned copies only; preserve all original data and unrelated tasks.'});existing=await call('start_job',{preparedId:prepared.preparedId,operationKey:key});}
 record.jobs[stage]=existing.id;await save();
 let job=existing;while(['queued','running','cancel_requested'].includes(job.state)){await new Promise(r=>setTimeout(r,500));job=await call('get_job',{jobId:job.id});}
 record.steps[stage]=job;await save();
 if(job.state!=='completed')throw Error(stage+' requires reconciliation: '+job.state+' '+JSON.stringify(job.result));
 if(job.result.verification_status==='failed')throw Error(stage+' data quality rejected; source-linked report preserved');
 console.log(JSON.stringify({stage,jobId:job.id,execution:job.result.execution_status,verification:job.result.verification_status}));
 return job.result.outputs;
}
try{
 if(record.failure){record.attempts??=[];record.attempts.push({failure:record.failure,at:record.updated});delete record.failure;}
 await client.connect(transport);
 await run('intake','worker.drillhole_intake',config.intake);
 if(through!=='intake')await run('trace','worker.drillhole_trace',{receiptPath:path.join(config.intake.outputPath,'intake_receipt.json'),...config.trace});
 if(['batch','geology'].includes(through)&&config.batch)await run('batch','worker.batch_layout',{geometryPath:path.join(config.trace.outputPath,'geometry.json'),...config.batch});
 if(through==='geology'){
  if(!config.contacts||!config.geology||!config.sectionBook)throw Error('Geology recipe requires contacts, geology and sectionBook');
  await run('contacts','worker.contacts',{geometryPath:path.join(config.trace.outputPath,'geometry.json'),...config.contacts});
  await run('model','worker.geology_model',{contactsPath:path.join(config.contacts.outputPath,'contacts.json'),...config.geology});
  await run('sections','worker.section_book',{modelPath:path.join(config.geology.outputPath,'model.json'),geometryPath:path.join(config.trace.outputPath,'geometry.json'),...config.sectionBook});
 }
 record.reachedStage=through;record.status=['batch','geology'].includes(through)?'EXECUTED_VISUAL_REVIEW_REQUIRED':'STAGE_COMPLETED';
}catch(e){record.failure=e.message;record.status='REQUIRES_RECONCILIATION';console.error(e.message);process.exitCode=1;}
finally{record.stderr=stderr;await save();await client.close();console.log(JSON.stringify({recordFile,status:record.status}));}

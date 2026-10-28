import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

const [runtime, pidText] = process.argv.slice(2);
const pid = Number(pidText), base = path.dirname(runtime);
const configuration = JSON.parse(await fs.readFile(path.join(runtime,'config.local.json'),'utf8'));
const receipt = {startedAt:new Date().toISOString(),runtime,processId:pid,steps:[],jobs:[],progress:[]};
const progressFile=path.join(base,'verification/progress-observations.jsonl');
try {receipt.progress=(await fs.readFile(progressFile,'utf8')).trim().split('\n').filter(Boolean).map(JSON.parse);}catch(error){if(error.code!=='ENOENT')throw error;}
const save = () => fs.writeFile(path.join(base,'verification','mcp-acceptance.json'),JSON.stringify(receipt,null,2));
const client = new Client({name:'arcgis-tool-loop-acceptance',version:'0.6.0'});
const transport = new StdioClientTransport({command:configuration.node,args:[path.join(runtime,'src/mcp.mjs')],stderr:'pipe'});
const sleep = ms => new Promise(resolve=>setTimeout(resolve,ms));
const authorizationScope = '用户授权的本次 Agent 接入优化；只使用本任务合成资料和新输出，保留原件与其他任务。';
async function call(name,args={}) {
  const response = await client.callTool({name,arguments:args});
  if(response.isError) throw new Error(name+': '+response.content.map(c=>c.text??'').join('\n'));
  return response.structuredContent;
}
async function run(capabilityId,args={},name=capabilityId,expectedExecution='succeeded') {
  const existing = await call('lookup_operation',{operationKey:'tool-accept-'+name});
  let started = existing?.id ? existing : null;
  if (!started) {
    const prepared = await call('prepare_operation',{capabilityId,arguments:args,authorizationScope});
    started = await call('start_job',{preparedId:prepared.preparedId,operationKey:'tool-accept-'+name});
  }
  receipt.jobs.push({capabilityId,jobId:started.id,operationKey:'tool-accept-'+name});await save();
  let job,sequence=0;
  for(;;) {
    job=await call('get_job',{jobId:started.id});
    if(capabilityId==='run_gp_generic'&&job.state!=='queued') {
      const readStarted=Date.now();
      const progress=await call('get_job_progress',{jobId:started.id,afterSequence:sequence,limit:500});
      sequence=progress.nextSequence??sequence;
      const observation={observedAt:new Date().toISOString(),durationMs:Date.now()-readStarted,observedJobState:job.state,...progress};
      receipt.progress.push(observation);await fs.appendFile(progressFile,JSON.stringify(observation)+'\n');
    }
    if(!['queued','running','cancel_requested'].includes(job.state)) break;
    await sleep(capabilityId==='run_gp_generic'?35:300);
  }
  receipt.steps.push({name,capabilityId,job});await save();
  if(job.result?.execution_status!==expectedExecution) throw new Error(name+': '+JSON.stringify(job.result));
  return job.result.outputs;
}
try {
  await client.connect(transport);
  assert.ok((await client.listTools()).tools.some(t=>t.name==='get_job_progress'));
  let discovery,instance;
  for(let attempt=0;attempt<120;attempt++) {
    discovery=await call('discover_instances');instance=discovery.instances.find(p=>p.processId===pid);
    if(instance?.compatible)break;
    await sleep(1000);
  }
  receipt.discovery=discovery;await save();
  assert.ok(instance?.compatible);assert.equal(instance.connectorBuild,'0.6.0');
  const project=await run('get_project_state',{processId:pid},'project');
  assert.equal(path.resolve(project.path??project.projectPath),path.resolve(base,'fixtures/tool-loop/agent-tools.aprx'));
  const maps=await run('list_maps',{processId:pid},'maps');
  const target=(maps.maps??maps).find(m=>m.name==='Agent tool verification');assert.ok(target);
  await run('activate_map',{processId:pid,mapUri:target.uri},'activate-instance-'+pid);
  const context=await call('inspect_context',{processId:pid});receipt.context=context;await save();
  const points=context.state.layers.find(l=>l.identity.name==='points');assert.ok(points);
  const layerUri=points.identity.uri;
  const catalog=await run('worker.catalog',{},'catalog');assert.ok(catalog.tools.includes('Buffer_analysis'));
  const searched=await call('search_capabilities',{query:'Buffer'});assert.ok(searched.geoprocessing.includes('Buffer_analysis'));receipt.catalogCache=searched.catalogStatus;
  const arcade=await run('evaluate_arcade',{processId:pid,expression:'Round(Area(Polygon({rings: [[[0,0],[10,0],[10,10],[0,10],[0,0]]],spatialReference:{wkid:26909}})),2)'},'arcade');
  // Esri rings use clockwise outer rings; this counterclockwise input has signed area -100.
  assert.equal(arcade.value,-100);
  const bound=await run('evaluate_arcade',{processId:pid,expression:'$feature.grade * 2',variables:{$feature:{grade:7}}},'arcade-bound-dictionary');assert.equal(bound.value,14);
  await run('evaluate_arcade',{processId:pid,expression:'return ( ;'},'arcade-invalid-read','failed');
  await run('set_editing_enabled',{processId:pid,enabled:true},'editing');
  const before=await run('query_features',{processId:pid,layerUri,fields:['grade','label']},'rows-before');
  const first=before.rows.find(r=>r.attributes.label==='first');const second=before.rows.find(r=>r.attributes.label==='second');assert.ok(first&&second);
  await run('edit_feature_batch',{processId:pid,layerUri,confirm:true,updates:[{objectId:first.objectId,values:{grade:11},expectedValues:{grade:1}},{objectId:second.objectId,values:{grade:22},expectedValues:{grade:2}}]},'batch');
  const after=await run('query_features',{processId:pid,layerUri,fields:['grade','label']},'rows-after');
  assert.deepEqual(after.rows.map(r=>r.attributes.grade).sort((a,b)=>a-b),[11,22]);
  let rejected=await call('lookup_operation',{operationKey:'tool-accept-batch-rejected'});
  if(!rejected?.id){
    const stale=await call('prepare_operation',{capabilityId:'edit_feature_batch',arguments:{processId:pid,layerUri,confirm:true,updates:[{objectId:first.objectId,values:{grade:111},expectedValues:{grade:11}},{objectId:second.objectId,values:{grade:222},expectedValues:{grade:-999}}]},authorizationScope});
    rejected=await call('start_job',{preparedId:stale.preparedId,operationKey:'tool-accept-batch-rejected'});
  }
  let rejection;
  do {rejection=await call('get_job',{jobId:rejected.id});if(['queued','running'].includes(rejection.state))await sleep(100);}while(['queued','running'].includes(rejection.state));
  assert.equal(rejection.result.execution_status,'rejected_before_execution');receipt.rejectedBatch=rejection;
  const unchanged=await run('query_features',{processId:pid,layerUri,fields:['grade','label']},'rows-after-rejection');
  assert.deepEqual(unchanged.rows.map(r=>r.attributes.grade).sort((a,b)=>a-b),[11,22]);
  await run('edit_feature_batch',{processId:pid,layerUri,confirm:true,updates:[{objectId:first.objectId,values:{grade:1},expectedValues:{grade:11}},{objectId:second.objectId,values:{grade:2},expectedValues:{grade:22}}]},'restore-fixture-values');
  await run('save_edits',{processId:pid,confirmAllPendingEdits:true},'save-owned-fixture-edits');
  const buffer=await run('run_gp_generic',{processId:pid,toolName:'analysis.Buffer',parameters:[{layerUri},path.join(runtime,'workspace','native-buffer-live.shp'),'10 Meters','FULL','ROUND','NONE'],targetLayerUris:[layerUri],snapshotAllRows:true,outputPath:path.join(runtime,'workspace','native-buffer-live.shp'),confirm:true},'native-buffer-live');
  assert.ok(receipt.progress.some(p=>p.observedJobState==='running'));
  assert.ok(receipt.progress.flatMap(p=>p.events??[]).some(e=>e.eventName==='OnBeginExecute'));
  const bufferJob=receipt.jobs.find(j=>j.operationKey==='tool-accept-native-buffer-live');
  assert.ok(receipt.progress.some(p=>p.jobId===bufferJob.jobId&&p.isRunning&&p.events?.some(e=>e.eventName==='OnBeginExecute')&&p.durationMs<750),'No prompt progress observation during actual native GP execution');
  const history=await run('get_gp_history',{processId:pid,limit:100},'history-live');receipt.history=history;
  assert.ok(history.history.length>0);assert.ok(buffer.historyId);assert.ok(history.history.some(h=>h.id===buffer.historyId));
  await run('worker.raster_statistics',{inputPath:path.join(runtime,'workspace/cells.tif'),outputPath:path.join(runtime,'workspace/statistics.json'),blockSize:16},'raster-statistics');
  await run('worker.topology_audit',{inputPath:path.join(runtime,'workspace/inputs.gdb/polygons'),outputPath:path.join(runtime,'workspace/topology.gdb')},'topology');
  await run('worker.schema_clone',{inputPath:path.join(runtime,'workspace/inputs.gdb/points'),outputPath:path.join(runtime,'workspace/constraints.gdb'),schema:{fields:[{name:'checked',type:'LONG'}],attributeRules:[{name:'positive',expression:'$feature.grade >= 0',errorNumber:2101,errorMessage:'Grade must be nonnegative'}]}},'constraints');
  const csv=path.join(runtime,'workspace/xy.csv');
  try {await fs.writeFile(csv,'x,y,code\n500000,7000000,A\n500100,7000000,B\n',{flag:'wx'});}catch(error){if(error.code!=='EEXIST')throw error;}
  const table=await run('add_table',{processId:pid,path:csv,confirm:true},'add-xy-table');
  const tables=await run('list_tables',{processId:pid},'list-xy-tables');assert.ok(tables.tables.some(t=>t.uri===table.uri));
  await run('run_gp_generic',{processId:pid,toolName:'management.XYTableToPoint',parameters:[{tableUri:table.uri},path.join(runtime,'workspace/xy-points.shp'),'x','y','',{spatialReference:{wkid:26909}}],outputPath:path.join(runtime,'workspace/xy-points.shp'),snapshotAllRows:true,confirm:true},'typed-table-and-crs');
  const extent={xmin:500000,ymin:7000000,xmax:500020,ymax:7000020,wkid:26909};
  const point=(x,y)=>({geometryJson:JSON.stringify({x,y,spatialReference:{wkid:26909}})});
  await run('run_gp_generic',{processId:pid,toolName:'management.CreateFishnet',parameters:[path.join(runtime,'workspace/fishnet.shp'),point(500000,7000000),point(500000,7000010),10,10,0,0,'','NO_LABELS',{extent},'POLYGON'],outputPath:path.join(runtime,'workspace/fishnet.shp'),environment:{outputCoordinateSystem:26909},confirm:true},'typed-geometry-and-extent');
  await run('run_gp_generic',{processId:pid,toolName:'sa.CreateConstantRaster',parameters:[path.join(runtime,'workspace/constant.tif'),7,'INTEGER',10,{extent}],outputPath:path.join(runtime,'workspace/constant.tif'),environment:{outputCoordinateSystem:26909},confirm:true},'typed-raster-extent');
  await run('worker.gp',{tool:'Resample_management',parameters:[path.join(runtime,'workspace/cells.tif'),path.join(runtime,'workspace/resampled.tif'),'20 20','NEAREST'],outputPath:path.join(runtime,'workspace/resampled.tif'),environment:{snapRaster:path.join(runtime,'workspace/cells.tif'),outputCoordinateSystem:26909,parallelProcessingFactor:'0'}},'raster-environment');
  const modelPath=path.join(runtime,'workspace/agent-model-v2.atbx');
  await run('worker.model_create',{specPath:path.join(runtime,'workspace/model-spec.json'),outputPath:modelPath},'model-create-v2');
  const model=await run('worker.model_inspect',{toolboxPath:modelPath},'model-inspect-v2');
  assert.equal(model.tools[0].type,'ModelTool');assert.equal(model.tools[0].processes.length,2);
  const toolbox=await run('worker.toolbox_catalog',{toolboxPath:modelPath},'model-native-parameters-v2');
  assert.ok(toolbox.tools.some(t=>t.name==='BufferTwice'));
  await run('worker.toolbox_run',{toolboxPath:modelPath,tool:'BufferTwice',parameters:[path.join(runtime,'workspace/inputs.gdb/points'),path.join(runtime,'workspace/model-result-v2.shp')],outputPath:path.join(runtime,'workspace/model-result-v2.shp')},'model-execution-v2');
  const legacyToolbox=path.join(runtime,'workspace/synthetic-toolbox.pyt');
  await run('worker.toolbox_catalog',{toolboxPath:legacyToolbox},'legacy-toolbox-metadata');
  await run('worker.toolbox_run',{toolboxPath:legacyToolbox,tool:'MakePoint',parameters:[path.join(runtime,'workspace/legacy-point.shp')],outputPath:path.join(runtime,'workspace/legacy-point.shp')},'legacy-toolbox-execution');
  const editable=path.join(runtime,'workspace/native-create.shp');
  await run('worker.gp',{tool:'CopyFeatures_management',parameters:[path.join(runtime,'workspace/inputs.gdb/points'),editable],outputPath:editable},'copy-native-create-input');
  const editableLayer=await run('add_layer',{processId:pid,source:editable,name:'Atomic create test'},'add-create-layer');
  await run('set_editing_enabled',{processId:pid,enabled:true},'editing-current-'+pid);
  const created=await run('edit_feature_batch',{processId:pid,layerUri:editableLayer.uri,confirm:true,updates:[],creates:[{geometryJson:JSON.stringify({x:500200,y:7000000,spatialReference:{wkid:26909}}),values:{grade:3,label:'third'}}]},'native-batch-create');
  const createdRows=await run('query_features',{processId:pid,layerUri:editableLayer.uri,fields:['grade','label']},'created-rows');
  const inserted=createdRows.rows.find(r=>r.attributes.label==='third');assert.ok(inserted);assert.equal(inserted.attributes.grade,3);assert.ok(created.created.includes(inserted.objectId));
  await run('save_edits',{processId:pid,confirmAllPendingEdits:true},'save-created-owned-data');
  await run('save_project',{processId:pid,confirmEntireProject:true},'save-owned-test-project');
  receipt.status='execution_completed_requires_independent_readback';receipt.completedAt=new Date().toISOString();await save();
  console.log(JSON.stringify({status:receipt.status,jobs:receipt.jobs.length,evidence:path.join(base,'verification/mcp-acceptance.json')}));
} catch(error) {receipt.status='failed';receipt.error=error.stack;await save();throw error;}
finally {await client.close();}

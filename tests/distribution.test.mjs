import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import crypto from 'node:crypto';
import {detectEnvironment,verifyIntegrity,installAddin,configure} from '../distribution/manager.mjs';

const fixtureParent=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../work/distribution');
await fs.mkdir(fixtureParent,{recursive:true});
const temporary=prefix=>fs.mkdtemp(path.join(fixtureParent,prefix));
async function configurableFixture(){
  const root=await temporary('unit binding '),pro=path.join(root,'Pro');
  const required=['runtime/node.exe','addin/LocalProConnector.esriAddinX','app/bootstrap.mjs','app/manager.mjs','src/mcp.mjs','src/daemon.mjs','src/arcpy_worker.py'];
  for(const relative of [...required,'Pro/bin/ArcGISPro.exe','Pro/bin/Python/envs/arcgispro-py3/python.exe']){
    await fs.mkdir(path.dirname(path.join(root,relative)),{recursive:true});await fs.writeFile(path.join(root,relative),'fixture');
  }
  await fs.writeFile(path.join(root,'manifest.json'),JSON.stringify({version:'0.3.1',files:required.map(p=>({path:p,bytes:7,sha256:crypto.createHash('sha256').update('fixture').digest('hex')}))}));
  const adapters={windows:async()=>({platform:'win32',architecture:'x64',proCandidates:[{root:pro,source:'HKCU'}]}),inspect:async()=>({version:'3.7',arcpyVersion:'3.7',product:'ArcInfo',openpyxl:true})};
  return {root,pro,adapters};
}

test('first install discovers per-user Pro and binds bundled runtime in a moved Unicode directory', async () => {
  const root=await temporary('unit 分享 包 ');
  const pro=path.join(root,'Custom Pro');
  for(const relative of ['runtime/node.exe','Custom Pro/bin/ArcGISPro.exe','Custom Pro/bin/Python/envs/arcgispro-py3/python.exe']) {
    const file=path.join(root,relative);await fs.mkdir(path.dirname(file),{recursive:true});await fs.writeFile(file,'fixture');
  }
  const result=await detectEnvironment(root,{
    windows:async()=>({platform:'win32',architecture:'x64',proCandidates:[{root:pro,source:'HKCU'}],proProcesses:[],documents:path.join(root,'Documents'),codexCandidates:[]}),
    inspect:async()=>({version:'3.7.0.1901',arcpyVersion:'3.7',product:'ArcInfo',openpyxl:true}),
  });
  assert.equal(result.proRoot,pro);
  assert.equal(result.node,path.join(root,'runtime/node.exe'));
  assert.equal(result.proPython,path.join(pro,'bin/Python/envs/arcgispro-py3/python.exe'));
  assert.equal(result.discoverySource,'HKCU');
  assert.equal(await fs.stat(path.join(root,'config.local.json')).then(()=>true).catch(()=>false),false,'Read-only detection must not persist personal settings');
});

test('missing Pro and unsupported versions do not create local configuration',async()=>{
  const root=await temporary('unit unsupported '),pro=path.join(root,'Pro');
  for(const file of ['runtime/node.exe','Pro/bin/ArcGISPro.exe','Pro/bin/Python/envs/arcgispro-py3/python.exe']){
    await fs.mkdir(path.dirname(path.join(root,file)),{recursive:true});await fs.writeFile(path.join(root,file),'fixture');
  }
  const windows=async()=>({platform:'win32',architecture:'x64',proCandidates:[{root:pro,source:'HKLM'}],proProcesses:[]});
  await assert.rejects(detectEnvironment(root,{windows,inspect:async()=>({version:'3.6',arcpyVersion:'3.6',product:'ArcInfo',openpyxl:true})}),/UNSUPPORTED_PRO_VERSION/);
  await assert.rejects(detectEnvironment(root,{windows:async()=>({platform:'win32',architecture:'x64',proCandidates:[]})}),/PRO_NOT_READY/);
  assert.equal(await fs.access(path.join(root,'config.local.json')).then(()=>true).catch(()=>false),false);
});

test('an empty integrity manifest cannot authorize an incomplete installation',async()=>{
  const root=await temporary('unit empty manifest ');
  await fs.writeFile(path.join(root,'manifest.json'),JSON.stringify({version:'0.3.1',files:[]}));
  await assert.rejects(verifyIntegrity(root),/PACKAGE_MANIFEST_INCOMPLETE/);
});

test('a 0.7 package cannot omit the workflow and UIA components',async()=>{
  const {root}=await configurableFixture();
  const file=path.join(root,'manifest.json'),manifest=JSON.parse(await fs.readFile(file,'utf8'));
  manifest.version='0.7.0';
  await fs.writeFile(file,JSON.stringify(manifest));
  await assert.rejects(verifyIntegrity(root),/PACKAGE_MANIFEST_INCOMPLETE/);
});

test('a running Pro blocks first real-profile installation and existing mismatched packages are preserved',async()=>{
  const root=await temporary('unit busy '),documents=path.join(root,'Documents');
  await fs.mkdir(path.join(root,'addin'),{recursive:true});await fs.writeFile(path.join(root,'addin/LocalProConnector.esriAddinX'),'new-package');
  const facts={documents,proProcesses:[{processId:123}]};
  await assert.rejects(installAddin(root,{},facts),/PRO_RUNNING/);
  const target=path.join(documents,'ArcGIS/AddIns/ArcGISPro/{969AD37B-DF15-46C7-ABF6-A4338D351C58}/LocalProConnector.esriAddinX');
  assert.equal(await fs.access(target).then(()=>true).catch(()=>false),false);
  await fs.mkdir(path.dirname(target),{recursive:true});await fs.writeFile(target,'keep-existing');
  await assert.rejects(installAddin(root,{},facts),/ADDIN_CONFLICT/);
  assert.equal(await fs.readFile(target,'utf8'),'keep-existing');
});

test('a 0.9 package requires the model adapter and every declared UIA runtime DLL',async()=>{
  const {root}=await configurableFixture();
  const file=path.join(root,'manifest.json'),manifest=JSON.parse(await fs.readFile(file,'utf8'));
  manifest.version='0.9.0';
  const extra=['src/gp_workflow.py','src/uia_client.mjs','src/gp_values.py','src/section_path.py',
    'src/native_models.py','docs/coverage-current.json','runtime/uia/ArcGISAgentUIA.dll',
    'runtime/uia/ArcGISAgentUIA.runtimeconfig.json','runtime/uia/WgcSharp.dll'];
  const deps={runtimeTarget:{name:'test-runtime'},targets:{'test-runtime':{
    'helper/1':{runtime:{'ArcGISAgentUIA.dll':{}}},'wgc/1':{runtime:{'lib/WgcSharp.dll':{}}}}}};
  for(const relative of [...extra,'runtime/uia/ArcGISAgentUIA.deps.json']){
    const bytes=Buffer.from(relative.endsWith('.deps.json')?JSON.stringify(deps):'fixture');
    await fs.mkdir(path.dirname(path.join(root,relative)),{recursive:true});
    await fs.writeFile(path.join(root,relative),bytes);
    manifest.files.push({path:relative,bytes:bytes.length,sha256:crypto.createHash('sha256').update(bytes).digest('hex')});
  }
  await fs.writeFile(file,JSON.stringify(manifest));
  assert.equal((await verifyIntegrity(root)).version,'0.9.0');
  for(const missing of ['src/native_models.py','runtime/uia/WgcSharp.dll']){
    await fs.writeFile(file,JSON.stringify({...manifest,files:manifest.files.filter(f=>f.path!==missing)}));
    await assert.rejects(verifyIntegrity(root),/PACKAGE_MANIFEST_INCOMPLETE/);
  }
});

test('isolated installation copies the real payload idempotently without touching real Documents',async()=>{
  const root=await temporary('unit isolated '),profile=path.join(root,'clean-profile');
  await fs.mkdir(path.join(root,'addin'),{recursive:true});await fs.writeFile(path.join(root,'addin/LocalProConnector.esriAddinX'),'checked-payload');
  const facts={documents:path.join(root,'real-documents'),proProcesses:[{processId:123}]};
  const first=await installAddin(root,{},facts,{profileRoot:profile});
  const second=await installAddin(root,{},facts,{profileRoot:profile});
  assert.equal(first.status,'installed');assert.equal(second.status,'already_installed');assert.equal(second.modified,false);
  assert.equal(await fs.readFile(first.target,'utf8'),'checked-payload');
  assert.equal(await fs.access(facts.documents).then(()=>true).catch(()=>false),false);
});

test('an explicit different Pro path cannot be silently ignored after an installation was bound',async()=>{
  const {root,adapters}=await configurableFixture();
  await configure(root,adapters);
  const before=await fs.readFile(path.join(root,'config.local.json'),'utf8');
  await assert.rejects(configure(root,{proRoot:path.join(root,'Other Pro')}),/EXPLICIT_PATH_CONFLICT/);
  assert.equal(await fs.readFile(path.join(root,'config.local.json'),'utf8'),before);
});

test('changed Pro executable invalidates cached environment instead of running an unvalidated version',async()=>{
  const {root,pro,adapters}=await configurableFixture();
  await configure(root,adapters);
  await fs.writeFile(path.join(pro,'bin/ArcGISPro.exe'),'updated-version');
  await assert.rejects(configure(root),/ENVIRONMENT_CHANGED/);
});

test('bootstrap entrypoint starts the MCP stdio server via startArcgisMcpStdio',async()=>{
  const mcp=await import('../src/mcp.mjs');
  assert.equal(typeof mcp.startArcgisMcpStdio,'function');
  const bootstrapSource=await fs.readFile(path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../distribution/bootstrap.mjs'),'utf8');
  assert.match(bootstrapSource,/startArcgisMcpStdio\s*\(/);
});

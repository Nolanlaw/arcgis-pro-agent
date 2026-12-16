import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';

const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const outputIndex=process.argv.indexOf('--output');
if(outputIndex<0||!process.argv[outputIndex+1])throw Error('Use --output <new task-owned package directory>');
const output=path.resolve(process.argv[outputIndex+1]);
const {version,license}=JSON.parse(await fs.readFile(path.join(ROOT,'package.json'),'utf8'));
const nativeIndex=process.argv.indexOf('--native');
if(nativeIndex<0||!process.argv[nativeIndex+1])throw Error('Use --native <reviewed Pro connector esriAddinX>');
const native=path.resolve(process.argv[nativeIndex+1]);
const nativeMetadata=await fs.readFile(path.join(ROOT,'vendor/arcgis-pro-mcp/addin/Config.daml'),'utf8');
const nativeVersion=/<AddInInfo\b[^>]*\bversion="([^"]+)"/.exec(nativeMetadata)?.[1];
if(!nativeVersion)throw Error('Missing native connector version in Config.daml');
const uiaIndex=process.argv.indexOf('--uia');
if(uiaIndex<0||!process.argv[uiaIndex+1])throw Error('Use --uia <reviewed UIA helper build directory>; see BUILD.md');
const uia=path.resolve(process.argv[uiaIndex+1]);
const require=createRequire(import.meta.url);
const esbuildPath=require.resolve('esbuild');
const nodeModules=path.resolve(path.dirname(esbuildPath),'../..');
const assetIndex=process.argv.indexOf('--assets');
if(assetIndex<0||!process.argv[assetIndex+1])throw Error('Use --assets <pristine extracted Release directory>; see BUILD.md');
const assets=path.resolve(process.argv[assetIndex+1]);
const {verifyIntegrity}=await import('../distribution/manager.mjs');
await verifyIntegrity(assets);
const assetDependencies=JSON.parse(await fs.readFile(path.join(assets,'licenses/dependencies.json'),'utf8'));
if(assetDependencies.node!=='24.22.1'||assetDependencies.python.openpyxl!=='3.1.5'||assetDependencies.python.et_xmlfile!=='2.0.0')throw Error('Review changed runtime assets before rebuilding');
const sha=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const selected=new Set();
async function put(relative,bytes){
  selected.add(relative);const file=path.join(output,relative);await fs.mkdir(path.dirname(file),{recursive:true});
  try{if(sha(await fs.readFile(file))===sha(bytes))return;}catch(error){if(error.code!=='ENOENT')throw error;}
  await fs.writeFile(file,bytes);
}
async function copy(source,target){await put(target,await fs.readFile(path.join(ROOT,source)));}
async function tree(source,target){
  for(const entry of await fs.readdir(source,{withFileTypes:true})){
    if(entry.name==='__pycache__'||entry.name.endsWith('.pyc'))continue;
    // pip-generated console launchers embed the build interpreter path.
    // These components are imported as libraries; their launchers are unused.
    if(entry.name==='bin'&&['python-ags4-component','lasio-component'].includes(path.basename(source)))continue;
    const origin=path.join(source,entry.name),dest=target+'/'+entry.name;
    if(entry.isSymbolicLink())throw Error('Source link refused: '+origin);
    if(entry.isDirectory())await tree(origin,dest);else await put(dest,await fs.readFile(origin));
  }
}
await fs.mkdir(output,{recursive:true});
await fs.mkdir(path.join(ROOT,'evidence/distribution'),{recursive:true});
for(const relative of ['config.local.json','state','workspace']){
  if(await fs.access(path.join(output,relative)).then(()=>true).catch(()=>false))throw Error('Build staging was used at runtime; preserve it and choose a fresh build stage');
}
for(const filename of ['manager.mjs','bootstrap.mjs','windows.ps1','probe-python.py','demo-template.py','demo-geology.py','README.md','THIRD_PARTY_NOTICES.md']){
  const dest = filename === 'README.md' ? 'DISTRIBUTION_MANUAL.md' : (filename.endsWith('.md') ? filename : 'app/'+filename);
  await copy('distribution/'+filename, dest);
}
await put('addin/LocalProConnector.esriAddinX',await fs.readFile(native));
await copy('src/uia_client.mjs','src/uia_client.mjs');
const uiaDependencies=JSON.parse(await fs.readFile(path.join(uia,'ArcGISAgentUIA.deps.json'),'utf8'));
const uiaTarget=uiaDependencies.targets[uiaDependencies.runtimeTarget.name];
if(!uiaTarget)throw Error('Missing UIA dependency target');
const uiaFiles=new Set(['ArcGISAgentUIA.dll','ArcGISAgentUIA.runtimeconfig.json','ArcGISAgentUIA.deps.json']);
for(const library of Object.values(uiaTarget))for(const asset of Object.keys(library.runtime??{})){
  const filename=path.basename(asset);
  if(!/^[A-Za-z0-9_.-]+\.dll$/.test(filename))throw Error('Unexpected UIA runtime asset: '+asset);
  uiaFiles.add(filename);
}
for(const filename of [...uiaFiles].sort()){
  const source=path.join(uia,filename),stat=await fs.lstat(source);
  if(!stat.isFile()||stat.isSymbolicLink())throw Error('Expected a regular UIA build artifact: '+source);
  await put('runtime/uia/'+filename,await fs.readFile(source));
}
await put('runtime/node.exe',await fs.readFile(path.join(assets,'runtime/node.exe')));
await put('licenses/node-LICENSE.txt',await fs.readFile(path.join(assets,'licenses/node-LICENSE.txt')));
await copy('LICENSE','LICENSE');
await copy('README.md','README.md');
await copy('README.zh-CN.md','README.zh-CN.md');
await copy('VALIDATION.md','VALIDATION.md');
await copy('AGENT_GUIDE.md','AGENT_GUIDE.md');
await copy('CAPABILITIES.md','CAPABILITIES.md');
await copy('docs/COVERAGE.md','docs/COVERAGE.md');
await copy('docs/coverage-current.json','docs/coverage-current.json');
await copy('docs/coverage-0.8.0.json','docs/coverage-0.8.0.json');
await copy('docs/BENCHMARK.md','docs/BENCHMARK.md');
await copy('docs/SOTA-ARCHITECTURE.md','docs/SOTA-ARCHITECTURE.md');
await copy('vendor/arcgis-pro-mcp/LICENSE','licenses/arcgis-pro-mcp-LICENSE.txt');
for(const file of [
  'arcpy_worker.py','warm_arcpy_worker.py','camel_ast_audit.py','camel_runner.py','carto_critic.py',
  'open_geo_coprocessor.py','portal_bridge.py','spatial.py','drillholes.py','cartography.py',
  'sections.py','section_path.py','contacts.py','geology.py','real_mine.py','real_mine_native.py',
  'structural_model.py','model_products.py','runtime_tools.py','native_models.py','gp_values.py',
  'model_section.py','tool_workflows.py','tool_models.py','gp_workflow.py',
]){
  if(file==='arcpy_worker.py'){
    const source=await fs.readFile(path.join(ROOT,'src',file),'utf8');
    const match=source.match(/^([ \t]*)import arcpy(\r?\n)/m);
    if(!match)throw Error('Worker import boundary changed; review version guard');
    const indent=match[1],eol=match[2];
    const guard=match[0]+`${indent}if arcpy.GetInstallInfo()['Version'].split('.')[:2] != ['3', '7']:${eol}${indent}    raise ValueError('UNSUPPORTED_PRO_VERSION: this distribution supports Pro 3.7')${eol}`;
    await put('src/'+file,Buffer.from(source.replace(match[0],guard)));
  }else await copy('src/'+file,'src/'+file);
}
for(const coreFile of [
  'camel_sandbox.md','camel_table_sample.py','camel_windows.py','mount_acl.py',
  'project_snapshot.py','recipe_native.py','recipe_verification.py',
  'warm_worker_policy.json','worker_process.py',
]){
  await copy('src/core/'+coreFile,'src/core/'+coreFile);
}
for(const entry of await fs.readdir(path.join(ROOT,'recipes'),{withFileTypes:true})){
  if(entry.isFile()&&entry.name.endsWith('.recipe.json'))await copy('recipes/'+entry.name,'recipes/'+entry.name);
}
await tree(path.join(ROOT,'src/drillhole_reuse'),'src/drillhole_reuse');
await tree(path.join(ROOT,'src/modelbuilder_reuse'),'src/modelbuilder_reuse');
for(const component of ['python-ags4-component','lasio-component'])await tree(path.join(ROOT,'vendor',component),'vendor/'+component);
await tree(path.join(ROOT,'vendor/raster-deep-learning-component'),'vendor/raster-deep-learning-component');
await copy('vendor/wgcsharp/LICENSE','licenses/uia/WgcSharp-LICENSE.txt');
await copy('vendor/wgcsharp/NOTICE.md','licenses/uia/WgcSharp-NOTICE.md');
await tree(path.join(ROOT,'vendor/wgcsharp/licenses'),'licenses/uia/dependencies');
await tree(path.join(ROOT,'examples/skilled-user'),'examples/skilled-user');
await tree(path.join(ROOT,'examples/extensions'),'examples/extensions');
await tree(path.join(ROOT,'examples/local-workflows'),'examples/local-workflows');
const depsInfo=Object.fromEntries(['openpyxl','et_xmlfile'].map(name=>[name,{version:assetDependencies.python[name]}]));
for(const name of Object.keys(depsInfo)){
 await tree(path.join(assets,'python_libs',name),'python_libs/'+name);
 await tree(path.join(assets,'licenses',name),'licenses/'+name);
}
const geologyDependencies={};
const pythonSource=await fs.access(path.join(ROOT,'python_libs/LoopStructural')).then(()=>path.join(ROOT,'python_libs')).catch(()=>path.join(assets,'python_libs'));
for(const entry of await fs.readdir(pythonSource,{withFileTypes:true})){
 if(entry.name==='bin'||entry.name==='__pycache__'||entry.name.endsWith('.pyc'))continue;
 const source=path.join(pythonSource,entry.name),target='python_libs/'+entry.name;
 if(entry.isSymbolicLink())throw Error('Python dependency link refused: '+source);
 if(entry.isDirectory())await tree(source,target);else await put(target,await fs.readFile(source));
 if(entry.isDirectory()&&entry.name.endsWith('.dist-info')){
  const metadata=await fs.readFile(path.join(source,'METADATA'),'utf8');
  const name=metadata.match(/^Name:\s*(.+)$/m)?.[1]?.trim(),release=metadata.match(/^Version:\s*(.+)$/m)?.[1]?.trim();
  if(!name||!release)throw Error('Incomplete Python distribution metadata: '+entry.name);
  geologyDependencies[name]=release;
 }
}
if(geologyDependencies.LoopStructural!=='1.9.0')throw Error('Review the pinned LoopStructural dependency before building');
const localPatch=JSON.parse(await fs.readFile(path.join(ROOT,'patches/manifest.json'),'utf8'));
if(sha(await fs.readFile(path.join(pythonSource,localPatch.file.replace(/^python_libs\//,''))))!==localPatch.patchedSha256)throw Error('Local LoopStructural source changed; review and record the patch first');
await copy('patches/manifest.json','licenses/local-patches/manifest.json');
await copy('patches/'+localPatch.patch,'licenses/local-patches/'+localPatch.patch);
const esbuild=await import(pathToFileURL(esbuildPath));
const usedPackages=new Set();
const entrypoints=['src/mcp.mjs','src/daemon.mjs','src/client.mjs','src/http_gateway.mjs','scripts/setup-hosts.mjs','scripts/run-drillhole-workflow.mjs','scripts/confirm-business-native.mjs'];
for(const entry of entrypoints){
  const result=await esbuild.build({absWorkingDir:ROOT,entryPoints:[entry],outfile:path.join(output,entry),bundle:true,platform:'node',format:'esm',target:'node24',sourcemap:false,metafile:true,write:false,
    banner:{js:"import {createRequire as __shareCreateRequire} from 'node:module'; const require=__shareCreateRequire(import.meta.url);"+(entry==='src/daemon.mjs'?"\nimport {fileURLToPath as __shareFilePath} from 'node:url'; process.env.PYTHONPATH=__shareFilePath(new URL('../python_libs',import.meta.url));":"")},
    plugins:[{name:'portable-entrypoints',setup(build){build.onLoad({filter:/[\\/]vendor[\\/]arcgis-pro-mcp[\\/]server\.mjs$/},async args=>{
      const source=await fs.readFile(args.path,'utf8');
      const guard='if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url))';
      if(!source.includes(guard))throw Error('Upstream imported-entry guard changed; review before bundling');
      return {contents:source.replace(guard,'if (false)'),loader:'js'};
    });}}]});
  await put(entry,result.outputFiles[0].contents);
  for(const input of Object.keys(result.metafile.inputs)){
    const pieces=input.replaceAll('\\','/').split('node_modules/');
    if(pieces.length>1){const rest=pieces.at(-1).split('/');usedPackages.add(rest[0].startsWith('@')?rest.slice(0,2).join('/'):rest[0]);}
  }
}
const licenses=[];
for(const name of [...usedPackages].sort()){
  const folder=path.join(nodeModules,name),metadata=JSON.parse(await fs.readFile(path.join(folder,'package.json'),'utf8'));
  const licenseFiles=(await fs.readdir(folder)).filter(n=>/^(licen[sc]e|copying|notice)/i.test(n));
  for(const file of licenseFiles){
    const source=path.join(folder,file),target='licenses/npm/'+name.replaceAll('/','__')+'/'+file;
    if((await fs.stat(source)).isDirectory())await tree(source,target);else await put(target,await fs.readFile(source));
  }
  licenses.push({name,version:metadata.version,license:metadata.license||'See retained notices',licenseFiles});
}
await put('licenses/dependencies.json',Buffer.from(JSON.stringify({node:assetDependencies.node,npm:licenses,python:{...Object.fromEntries(Object.entries(depsInfo).map(([name,value])=>[name,value.version])),...geologyDependencies}},null,2)));
await put('package.json',Buffer.from(JSON.stringify({name:'arcgis-pro-agent',version,license,private:true,type:'module',engines:{node:'>=24'}},null,2)));
for(const [name,command] of [['安装.cmd','install'],['诊断.cmd','doctor'],['运行合成示例.cmd','demo'],['运行地质示例.cmd','geology-demo']]){
  const cmd='@echo off\r\nsetlocal\r\nchcp 65001 >nul\r\n"%~dp0runtime\\node.exe" "%~dp0app\\manager.mjs" '+command+' %*\r\nset "result=%ERRORLEVEL%"\r\npause\r\nexit /b %result%\r\n';
  await put(name,Buffer.from(cmd));
}
const files=[];
for(const relative of [...selected].sort()){
  const bytes=await fs.readFile(path.join(output,relative));
  files.push({path:relative,bytes:bytes.length,sha256:sha(bytes)});
}
const wireVersion = nativeVersion.startsWith('2.') ? nativeVersion : '0.4.2';
const protocol = nativeVersion.startsWith('2.') ? 'arcgis-pro-agent/v2' : 'arcgis-pro-agent/v1';
await fs.writeFile(path.join(output,'manifest.json'),JSON.stringify({name:'ArcGIS Pro Agent',version,nativeVersion,wireVersion,protocol,platform:'win-x64',supportedPro:'3.7.x',files},null,2));
await fs.writeFile(path.join(ROOT,'evidence/distribution/build.json'),JSON.stringify({at:new Date().toISOString(),output,version,files:files.length,bytes:files.reduce((s,f)=>s+f.bytes,0),allowlist:[...selected].sort(),excluded:['config.local.json','state/','workspace/','work/','evidence/','personal datasets/projects','host user configuration and logs'],coreSourceModified:true},null,2));
console.log(JSON.stringify({output,version,files:files.length,logicalBytes:files.reduce((s,f)=>s+f.bytes,0)}));

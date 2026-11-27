import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {probeUIA} from '../src/uia_client.mjs';

const exec = promisify(execFile);
export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ADDIN_ID = '{969AD37B-DF15-46C7-ABF6-A4338D351C58}';
const exists = file => fs.access(file).then(()=>true).catch(e=>{if(e.code!=='ENOENT')throw e;return false;});
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const samePath = (a,b) => path.resolve(a).toLowerCase()===path.resolve(b).toLowerCase();
const proDirectory = value => {
  const resolved=path.resolve(value.replace(/^"|"$/g,''));
  return path.basename(resolved).toLowerCase()==='arcgispro.exe'?path.dirname(path.dirname(resolved)):resolved;
};
const environmentIdentity = async configuration => ({
  proExe:hash(await fs.readFile(path.join(configuration.proRoot,'bin/ArcGISPro.exe'))),
  proPython:hash(await fs.readFile(configuration.proPython)),
});
const ps = path.join(process.env.SystemRoot || 'C:/Windows','System32/WindowsPowerShell/v1.0/powershell.exe');
const readJson = async file => JSON.parse((await fs.readFile(file,'utf8')).replace(/^\uFEFF/,''));
async function writeNewJson(file,value) {
  await fs.mkdir(path.dirname(file),{recursive:true});
  await fs.writeFile(file,JSON.stringify(value,null,2)+'\n',{flag:'wx'});
}
async function windowsInfo(root) {
  if(process.platform!=='win32')throw Error('UNSUPPORTED_PLATFORM: Windows x64 is required');
  const result=await exec(ps,['-NoProfile','-NonInteractive','-File',path.join(root,'app/windows.ps1')],{windowsHide:true,encoding:'utf8',timeout:30000});
  return JSON.parse(result.stdout.replace(/^\uFEFF/,''));
}
async function inspectPro(root,proRoot,python) {
  const result=await exec(python,['-u',path.join(root,'app/probe-python.py'),root],{windowsHide:true,encoding:'utf8',timeout:180000,maxBuffer:1024*1024,env:{...process.env,PYTHONIOENCODING:'utf-8'}});
  const probe=JSON.parse(result.stdout.trim());
  if(!probe.installDir||!samePath(probe.installDir,proRoot))throw Error('ARCPY_INSTALLATION_MISMATCH: the selected Python belongs to a different Pro installation');
  return probe;
}
export async function detectEnvironment(root, {windows=windowsInfo,inspect=inspectPro,proRoot,python}={}) {
  root=path.resolve(root);
  const facts=await windows(root);
  if(facts.platform!=='win32'||facts.architecture!=='x64')throw Error('UNSUPPORTED_PLATFORM: this package supports Windows x64');
  const node=path.join(root,'runtime/node.exe');
  if(!await exists(node))throw Error('INCOMPLETE_PACKAGE: extract the complete ZIP including runtime/node.exe');
  const candidates=proRoot?[{root:proRoot,source:'explicit'}]:facts.proCandidates;
  const failures=[];
  for(const candidate of candidates){
    const installation=proDirectory(candidate.root);
    const executable=path.join(installation,'bin/ArcGISPro.exe');
    const proPython=python?path.resolve(python):path.join(installation,'bin/Python/envs/arcgispro-py3/python.exe');
    if(!await exists(executable)||!await exists(proPython)){failures.push({source:candidate.source,error:'Pro executable or bundled Python missing'});continue;}
    try{
      const probe=await inspect(root,installation,proPython);
      if(!/^3\.7(?:\.|$)/.test(probe.version)||!/^3\.7(?:\.|$)/.test(probe.arcpyVersion))throw Error('UNSUPPORTED_PRO_VERSION: this release is validated for Pro 3.7');
      if(!probe.product||/NotInitialized|Unavailable|NotLicensed/i.test(probe.product))throw Error('ARCPY_LICENSE_UNAVAILABLE: open and license ArcGIS Pro before using the worker');
      if(!probe.openpyxl)throw Error('XLSX_DEPENDENCY_MISSING: package python_libs is incomplete');
      const uia=await exists(path.join(root,'runtime/uia/ArcGISAgentUIA.dll'))?await probeUIA(root):null;
      return {packageRoot:root,node,proRoot:installation,proPython,discoverySource:candidate.source,probe,uia,windows:facts};
    }catch(error){failures.push({source:candidate.source,error:error.message});}
  }
  throw Error('PRO_NOT_READY: '+(failures.length?JSON.stringify(failures):'No Pro installation found in HKCU/HKLM, running processes or standard locations. Start Pro or use --pro-root <installation>.'));
}
export async function verifyIntegrity(root) {
  const manifest=await readJson(path.join(root,'manifest.json'));
  const required=['runtime/node.exe','addin/LocalProConnector.esriAddinX','app/bootstrap.mjs','app/manager.mjs','src/mcp.mjs','src/daemon.mjs','src/arcpy_worker.py'];
  const [major,minor]=String(manifest.version).split('.').map(Number);
  if(major>0||minor>=7)required.push('src/gp_workflow.py','src/uia_client.mjs','runtime/uia/ArcGISAgentUIA.dll','runtime/uia/ArcGISAgentUIA.runtimeconfig.json','runtime/uia/ArcGISAgentUIA.deps.json');
  if(major>0||minor>=8)required.push('src/gp_values.py','src/section_path.py');
  if(major>0||minor>=9){
    required.push('src/native_models.py','docs/coverage-current.json');
    const deps=await readJson(path.join(root,'runtime/uia/ArcGISAgentUIA.deps.json'));
    const target=deps.targets?.[deps.runtimeTarget?.name];
    if(!target)throw Error('PACKAGE_UIA_DEPENDENCIES_INVALID');
    for(const library of Object.values(target))for(const asset of Object.keys(library.runtime??{})){
      const filename=path.basename(asset);
      if(!/^[A-Za-z0-9_.-]+\.dll$/.test(filename))throw Error('PACKAGE_UIA_DEPENDENCIES_INVALID');
      required.push('runtime/uia/'+filename);
    }
  }
  if(major>=2)required.push('src/warm_arcpy_worker.py','src/camel_runner.py','src/core/worker_process.py','src/http_gateway.mjs');
  if(!Array.isArray(manifest.files)||required.some(p=>!manifest.files.some(f=>f.path===p)))throw Error('PACKAGE_MANIFEST_INCOMPLETE');
  for(const file of manifest.files){
    const full=path.resolve(root,file.path);
    if(!full.startsWith(path.resolve(root)+path.sep))throw Error('INVALID_MANIFEST_PATH');
    const stat=await fs.lstat(full);
    if(!stat.isFile()||stat.isSymbolicLink()||stat.size!==file.bytes||hash(await fs.readFile(full))!==file.sha256)throw Error('PACKAGE_INTEGRITY_FAILED: '+file.path);
  }
  return {status:'verified',files:manifest.files.length,version:manifest.version};
}
export async function configure(root, options={}) {
  await verifyIntegrity(root);
  const file=path.join(root,'config.local.json');
  if(await exists(file)){
    const current=await readJson(file);
    if(!samePath(current.packageRoot,root)||!samePath(current.node,path.join(root,'runtime/node.exe')))throw Error('INSTALLATION_MOVED: stop this installation and run install from a new extraction; do not replay old jobs');
    if((options.proRoot&&!samePath(proDirectory(options.proRoot),current.proRoot))||(options.python&&!samePath(options.python,current.proPython)))throw Error('EXPLICIT_PATH_CONFLICT: this installation is already bound; use a fresh extraction instead of silently switching existing jobs');
    if(!await exists(current.proPython)||!await exists(path.join(current.proRoot,'bin/ArcGISPro.exe')))throw Error('ENVIRONMENT_CHANGED: Pro/Python path no longer exists; retain old jobs and reconfigure a fresh extraction');
    if(JSON.stringify(await environmentIdentity(current))!==JSON.stringify(current.environmentIdentity))throw Error('ENVIRONMENT_CHANGED: the Pro/Python executable changed after validation; retain old jobs and configure a fresh extraction');
    return current;
  }
  const detected=await detectEnvironment(root,options);
  const configuration={packageRoot:path.resolve(root),node:detected.node,proRoot:detected.proRoot,proPython:detected.proPython,discoverySource:detected.discoverySource,probe:detected.probe};
  configuration.environmentIdentity=await environmentIdentity(configuration);
  await writeNewJson(file,configuration);
  return configuration;
}
export async function installAddin(root,configuration,facts,{profileRoot}={}) {
  const documents=profileRoot?path.join(path.resolve(profileRoot),'Documents'):facts.documents;
  if(!documents)throw Error('DOCUMENTS_NOT_FOUND: Windows documents folder could not be resolved');
  if(profileRoot&&samePath(documents,facts.documents))throw Error('ISOLATED_PROFILE_OVERLAPS_REAL_DOCUMENTS');
  const source=path.join(root,'addin/LocalProConnector.esriAddinX');
  const target=path.join(documents,'ArcGIS/AddIns/ArcGISPro',ADDIN_ID,'LocalProConnector.esriAddinX');
  const expected=hash(await fs.readFile(source));
  if(await exists(target)){
    if(hash(await fs.readFile(target))!==expected)throw Error('ADDIN_CONFLICT: an existing different connector is preserved. Close Pro and review that installation before replacement.');
    return {status:'already_installed',target,sha256:expected,modified:false};
  }
  if(facts.proProcesses.length&&!profileRoot)throw Error('PRO_RUNNING: save and close Pro normally before first installation; no process will be stopped');
  await fs.mkdir(path.dirname(target),{recursive:true});
  await fs.copyFile(source,target,fs.constants.COPYFILE_EXCL);
  if(hash(await fs.readFile(target))!==expected)throw Error('ADDIN_READBACK_FAILED');
  return {status:'installed',target,sha256:expected,modified:true,needsProRestart:true,isolatedTarget:!!profileRoot};
}
export async function registerCodex(root,executable,{profileRoot}={}) {
  if(!executable) return {status:'manual_configuration_required',file:path.join(root,'state/agent-config.json')};
  const env={...process.env,...(profileRoot?{CODEX_HOME:path.join(path.resolve(profileRoot),'.codex')}: {})};
  if(profileRoot)await fs.mkdir(env.CODEX_HOME,{recursive:true});
  const name='arcgis_pro_agent';
  let existing;
  try { existing=JSON.parse((await exec(executable,['mcp','get',name,'--json'],{windowsHide:true,encoding:'utf8',env})).stdout); }
  catch(error){
    // Only a confirmed absent entry permits registration. Other CLI failures
    // must not be treated as permission to replace configuration.
    const detail=String(error.stderr||error.message);
    if(!/No MCP server named/i.test(detail))throw Error('CODEX_LOOKUP_FAILED: '+detail);
  }
  const command=path.join(root,'runtime/node.exe'),args=[path.join(root,'app/bootstrap.mjs')];
  if(existing){
    if(existing.transport?.type!=='stdio'||!samePath(existing.transport.command,command)||JSON.stringify(existing.transport.args)!==JSON.stringify(args))throw Error('MCP_NAME_CONFLICT: existing arcgis_pro_agent entry preserved; select one installation in your Agent settings');
    return {status:'already_registered',name,modified:false};
  }
  await exec(executable,['mcp','add',name,'--',command,...args],{windowsHide:true,encoding:'utf8',env});
  const readback=JSON.parse((await exec(executable,['mcp','get',name,'--json'],{windowsHide:true,encoding:'utf8',env})).stdout);
  if(readback.transport?.type!=='stdio'||!samePath(readback.transport.command,command)||JSON.stringify(readback.transport.args)!==JSON.stringify(args))throw Error('MCP_REGISTRATION_READBACK_FAILED');
  return {status:'registered',name,modified:true,isolatedProfile:!!profileRoot};
}
async function writeAgentConfiguration(root) {
  await fs.mkdir(path.join(root,'state'),{recursive:true});
  const command=path.join(root,'runtime/node.exe'),args=[path.join(root,'app/bootstrap.mjs')];
  await fs.writeFile(path.join(root,'state/agent-config.json'),JSON.stringify({mcpServers:{arcgis_pro_agent:{command,args}}},null,2));
  await fs.writeFile(path.join(root,'state/codex-mcp.toml'),'[mcp_servers.arcgis_pro_agent]\ncommand = '+JSON.stringify(command.replaceAll('\\','/'))+'\nargs = ['+JSON.stringify(args[0].replaceAll('\\','/'))+']\nstartup_timeout_sec = 30\ntool_timeout_sec = 180\n');
}
function parseArguments(argv) {
  const options={};
  for(let i=0;i<argv.length;i++){
    const name=argv[i];
    if(name==='--skip-codex'){options.skipCodex=true;continue;}
    const key={'--pro-root':'proRoot','--python':'python','--profile-root':'profileRoot','--codex':'codex'}[name];
    if(!key||!argv[i+1])throw Error('Unknown or incomplete option: '+name);
    options[key]=argv[++i];
  }
  return options;
}
async function main() {
  const command=process.argv[2]||'doctor',options=parseArguments(process.argv.slice(3));
  if(!['install','doctor','demo','geology-demo','shutdown'].includes(command))throw Error('Choose install, doctor, demo, geology-demo or shutdown');
  console.error('正在检查软件包完整性、ArcGIS Pro 路径和 ArcPy 环境…');
  const integrity=await verifyIntegrity(ROOT);
  const configuration=await configure(ROOT,options);
  process.env.PYTHONPATH=path.join(ROOT,'python_libs');
  const facts=await windowsInfo(ROOT);
  if(command==='install'){
    const addin=await installAddin(ROOT,configuration,facts,options);
    await writeAgentConfiguration(ROOT);
    const codex=options.skipCodex?{status:'skipped'}:await registerCodex(ROOT,options.codex||facts.codexCandidates.find(p=>p.toLowerCase().endsWith('.exe')),options);
    const receipt={status:'installed',at:new Date().toISOString(),integrity,addin,codex,configuration};
    await fs.writeFile(path.join(ROOT,'state/installation.json'),JSON.stringify(receipt,null,2));
    console.log(JSON.stringify(receipt,null,2));return;
  }
  if(command==='demo'||command==='geology-demo'){
    const geology=command==='geology-demo',output=path.join(ROOT,'workspace',(geology?'geology-demo-':'demo-')+Date.now());
    await fs.mkdir(output,{recursive:true});
    const generated=await exec(configuration.proPython,['-u',path.join(ROOT,'app',geology?'demo-geology.py':'demo-template.py'),ROOT,output],{windowsHide:true,encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:1024*1024});
    await fs.writeFile(path.join(output,'prepare.log'),generated.stdout+'\n'+generated.stderr);
    const result=await exec(configuration.node,[path.join(ROOT,'scripts/run-drillhole-workflow.mjs'),path.join(output,'recipe.json')],{windowsHide:true,encoding:'utf8',maxBuffer:2*1024*1024});
    await fs.writeFile(path.join(output,'workflow.log'),result.stdout+'\n'+result.stderr);
    console.log(JSON.stringify({status:'executed_visual_review_required',output,project:path.join(output,'atlas',geology?'section_atlas.aprx':'drillhole_atlas.aprx'),book:path.join(output,'atlas',geology?'section_atlas.pdf':'drillhole_atlas.pdf')}));return;
  }
  const {rpc}=await import(pathToFileURL(path.join(ROOT,'src/client.mjs')));
  if(command==='shutdown'){console.log(JSON.stringify(await rpc('shutdown',{}, {start:false})));return;}
  const environment=await detectEnvironment(ROOT,options);
  const status=await rpc('status');
  const instances=await rpc('discover_instances');
  console.log(JSON.stringify({status:instances.instances.some(i=>i.compatible)?'CONNECTED':'ENVIRONMENT_READY_OPEN_PRO',integrity,environment,companion:status,instances:instances.instances},null,2));
}
if(process.argv[1]&&samePath(process.argv[1],fileURLToPath(import.meta.url)))main().catch(error=>{console.error(JSON.stringify({status:'failed',error:error.message}));process.exitCode=1;});

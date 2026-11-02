import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';

// Export software sources by role. Runtime data and local evidence are never inputs.
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const output=path.resolve(process.argv[2]||path.join(root,'work/source-export'));
const markers=process.argv.slice(3);
try { await fs.lstat(output); throw Error('Choose a new output directory; existing files are preserved'); }
catch(error){if(error.code!=='ENOENT')throw error;}
const files=new Set(['LICENSE','package.json','package-lock.json','README.md','BUILD.md','VALIDATION.md','AGENT_GUIDE.md','THIRD_PARTY_NOTICES.md']);
files.add('docs/mcp-config.example.toml');
files.add('docs/COVERAGE.md');
files.add('docs/coverage-current.json');
files.add('docs/coverage-0.8.0.json');
files.add('CAPABILITIES.md');
async function select(folder,pattern){
  for(const entry of await fs.readdir(path.join(root,folder),{withFileTypes:true})){
    if(entry.isSymbolicLink())throw Error('Source links require review: '+folder+'/'+entry.name);
    if(entry.isFile()&&pattern.test(entry.name))files.add(folder+'/'+entry.name);
  }
}
async function selectTree(folder){
 for(const entry of await fs.readdir(path.join(root,folder),{withFileTypes:true})){
  if(entry.name==='__pycache__'||entry.name.endsWith('.pyc'))continue;
  if(entry.name==='bin'&&['vendor/python-ags4-component','vendor/lasio-component'].includes(folder))continue;
  if(entry.isSymbolicLink())throw Error('Source link refused: '+folder+'/'+entry.name);
  if(entry.isDirectory())await selectTree(folder+'/'+entry.name);else files.add(folder+'/'+entry.name);
 }
}
await select('src',/\.(mjs|py)$/);
await select('src/uia-helper',/\.(cs|csproj)$|^packages\.lock\.json$/);
await select('src/drillhole_reuse',/\.py$/);
await select('src/modelbuilder_reuse',/\.py$|^LICENSE$|^UPSTREAM\.json$/);
await select('distribution',/\.(mjs|py|ps1|md)$/);
await select('vendor/arcgis-pro-mcp',/^(LICENSE|server\.mjs|bridge\.mjs|tools\.mjs)$/);
await select('vendor/arcgis-pro-mcp/addin',/\.(cs|csproj|daml)$/);
for(const component of ['python-ags4-component','lasio-component'])await selectTree('vendor/'+component);
for(const component of ['wgcsharp','raster-deep-learning-component'])await selectTree('vendor/'+component);
await select('patches',/\.(patch|json)$/);
await select('examples/extensions',/\.(py|json|md)$/);
await select('examples/skilled-user',/\.(py|json|md)$/);
await select('examples/local-workflows',/\.(py|json|md)$/);
await select('tests',/^(test_.*\.py|.*\.test\.mjs|verify_geology_business\.py|verify_section_pdfs\.py|verify_product_mutations\.py)$/);
files.add('tests/fixtures/synthetic-toolbox.pyt');
for(const name of ['prepare_tool_workflows.py','accept_agent_tools.mjs','verify_agent_tools.py'])files.add('tests/'+name);
for(const name of ['build-share.mjs','record-loop-patch.py','run-drillhole-workflow.mjs','confirm-business-native.mjs','check-share-stdio.mjs','check-share-business.py','check-share-pdf.py','audit-share-package.py','export-source.mjs'])files.add('scripts/'+name);
const payload=[];
for(const relative of [...files].sort()){
  const origin=path.join(root,relative),info=await fs.lstat(origin);
  if(!info.isFile()||info.isSymbolicLink())throw Error('Expected a regular source file: '+relative);
  const bytes=await fs.readFile(origin);
  for(const marker of markers){
    if(['utf8','utf16le'].some(encoding=>bytes.toString(encoding).toLowerCase().includes(marker.toLowerCase())))throw Error('Private marker in '+relative);
  }
  payload.push({path:relative,bytes,sha256:crypto.createHash('sha256').update(bytes).digest('hex')});
}
await fs.mkdir(output,{recursive:true});
for(const file of payload){
  const target=path.join(output,file.path);await fs.mkdir(path.dirname(target),{recursive:true});await fs.writeFile(target,file.bytes,{flag:'wx'});
}
await fs.writeFile(path.join(output,'.gitignore'),'node_modules/\npython_libs/\nwork/\nworkspace/\nstate/\nevidence/\nconfig.local.json\n.serena/\n**/__pycache__/\n**/*.pyc\n**/bin/\n**/obj/\n');
const manifest=payload.map(({path,bytes,sha256})=>({path,bytes:bytes.length,sha256}));
const receipt=path.join(root,'evidence/distribution/source-export.json');await fs.mkdir(path.dirname(receipt),{recursive:true});
await fs.writeFile(receipt,JSON.stringify({output,version:JSON.parse(await fs.readFile(path.join(root,'package.json'),'utf8')).version,files:manifest},null,2));
console.log(JSON.stringify({output,sourceFiles:payload.length+1,receipt}));

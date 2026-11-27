import fs from 'node:fs/promises';
import path from 'node:path';
import * as z from 'zod/v4';

const scalar = z.union([z.string(), z.number().finite(), z.boolean(), z.null()]);
const parameter = z.lazy(() => z.union([
  scalar, z.array(parameter).max(10000),
  z.strictObject({type:z.literal('spatial_reference'),wkid:z.number().int().positive()}),
  z.strictObject({type:z.literal('spatial_reference'),wkt:z.string().min(1).max(131072)}),
  z.strictObject({type:z.literal('value_table'),columns:z.array(z.string().min(1)).min(1).max(256),rows:z.array(z.array(scalar).max(256)).max(10000)})
    .refine(v=>v.rows.every(r=>r.length===v.columns.length),{message:'ValueTable rows must match the declared columns'}),
  z.strictObject({type:z.literal('field_mappings'),value:z.string().min(1).max(1048576),inputs:z.array(z.string().min(1)).min(1).max(256)}),
  z.strictObject({type:z.literal('geometry'),json:z.record(z.string(),z.unknown())})
]));

export const gpRequestSchema = z.strictObject({
  tool:z.string().regex(/^[A-Za-z][A-Za-z0-9_]*$/),
  parameters:z.array(parameter).max(256),
  executionMode:z.enum(['create','query','in_place']).default('create'),
  outputPath:z.string().min(1).optional(), outputPaths:z.array(z.string().min(1)).max(256).optional(),
  inPlacePaths:z.array(z.string().min(1)).max(256).optional(), confirmInPlace:z.literal(true).optional(),
  resources:z.array(z.string().min(1)).optional(),
  environment:z.strictObject({
    cellSize:z.union([z.number().positive(),z.enum(['MAXOF','MINOF'])]).optional(),
    snapRaster:z.string().min(1).optional(),mask:z.string().min(1).optional(),
    parallelProcessingFactor:z.string().regex(/^(?:(?:100|[1-9]?[0-9])%|[0-9]+)$/).optional(),
    processorType:z.enum(['CPU','GPU']).optional(),
    outputCoordinateSystem:z.number().int().positive().optional(),
    resamplingMethod:z.enum(['NEAREST','BILINEAR','CUBIC','MAJORITY']).optional(),
    compression:z.enum(['NONE','LZ77','LZW','DEFLATE']).optional()
  }).optional()
}).superRefine((v,ctx)=>{
  if(v.executionMode==='create'&&!v.outputPath&&!v.outputPaths?.length)ctx.addIssue({code:'custom',message:'create requires an explicit outputPath or outputPaths'});
  if(v.executionMode==='in_place'&&(!v.confirmInPlace||!v.inPlacePaths?.length))ctx.addIssue({code:'custom',message:'in_place requires confirmInPlace:true and explicit working-copy targets'});
  if(v.executionMode!=='in_place'&&(v.inPlacePaths?.length||v.confirmInPlace))ctx.addIssue({code:'custom',message:'Working-copy mutation targets require in_place mode'});
});

function strings(value, out = []) {
  if(typeof value==='string')out.push(value);
  else if(Array.isArray(value))for(const item of value)strings(item,out);
  else if(value&&typeof value==='object'){
    if(value.type==='value_table')strings(value.rows,out);
    else if(value.type==='field_mappings')strings(value.inputs,out);
    // WKT, geometry JSON and a serialized FieldMappings definition are not paths.
  }
  return out;
}
const pathKey = p => path.resolve(p).toLowerCase();
const absolute = s => path.isAbsolute(s)||/^[a-z]:[\\/]|^\\\\/i.test(s);
const constructors = new Set(['createfilegdb_management','createfolder_management','createfeatureclass_management','createtable_management','createfeaturedataset_management','createmobilegdb_management','createrasterdataset_management','createsqlitedatabase_management','createfileknowledgegraph_kg']);

export function datasetContainerPath(value) {
  const resolved = path.resolve(value);
  const { root } = path.parse(resolved);
  const parts = resolved.slice(root.length).split(path.sep);
  const container = parts.findIndex(part => /\.(gdb|geodatabase)$/i.test(part));
  return container < 0 ? resolved : path.join(root, ...parts.slice(0, container + 1));
}

// Validate future output ancestors too: a staged spelling must not follow a
// junction into another project. GDB feature classes use their containing GDB.
export async function prepareGp(engine, args) {
  if(/^Project_management$/i.test(args.tool))throw Error('USE_CHECKED_REPROJECT: use worker.reproject with explicit datum handling');
  const root=engine.root, outputs=[...new Set([...(args.outputPath?[args.outputPath]:[]),...(args.outputPaths??[])])];
  const leaves=strings(args.parameters);
  const location=constructors.has(args.tool.toLowerCase())&&typeof args.parameters[0]==='string'&&typeof args.parameters[1]==='string'?path.resolve(args.parameters[0]):null;
  const sources=new Set(), files=new Set(), resources=new Set(args.resources??[]);
  const checked = async value => {
    const target=path.resolve(value);
    if(!engine.inside(target))throw Error('Stage absolute file arguments inside this project');
    let ancestor=target;
    for(;;){
      try{const real=await fs.realpath(ancestor);if(real!==root&&!engine.inside(real))throw Error('GP path resolves outside this project');return target;}
      catch(e){if(e.code!=='ENOENT'&&e.code!=='ENOTDIR')throw e;const parent=path.dirname(ancestor);if(parent===ancestor)throw e;ancestor=parent;}
    }
  };
  for(const output of outputs){
    await checked(output);
    const assembled=location&&pathKey(path.join(location,args.parameters[1]))===pathKey(output);
    if(!leaves.some(p=>pathKey(p)===pathKey(output))&&!assembled)throw Error('Declared outputPath must occur in explicit GP parameters');
    try{await fs.stat(output);throw Error('GP output already exists; declare a new output');}catch(e){if(e.code!=='ENOENT'&&e.code!=='ENOTDIR')throw e;}
    resources.add(output);
  }
  for(const value of leaves)for(const part of value.split(';')){
    const item=part.trim().replace(/^["']|["']$/g,'');
    if(absolute(item)){
      const target=await checked(item);
      if(!outputs.some(p=>pathKey(p)===pathKey(target))&&(!location||pathKey(target)!==pathKey(location)))sources.add(target);
      resources.add(target);
    }
  }
  for(const key of ['snapRaster','mask'])if(args.environment?.[key]){const p=await checked(args.environment[key]);sources.add(p);resources.add(p);}
  for(const p of args.inPlacePaths??[]){
    const target=await checked(p),rel=path.relative(path.join(root,'workspace'),target);
    if(!rel||rel.startsWith('..')||path.isAbsolute(rel))throw Error('In-place targets must be explicit workspace working copies');
    if(!leaves.some(p=>pathKey(p)===pathKey(target)))throw Error('In-place target must occur in explicit GP parameters');
    sources.add(target); resources.add(target);
  }
  const gather=async current=>{
    const real=await fs.realpath(current);
    if(!engine.inside(real))throw Error('GP input resolves outside this project');
    const stat=await fs.stat(real);
    if(stat.isDirectory())for(const name of (await fs.readdir(real)).sort()){if(!name.toLowerCase().endsWith('.lock'))await gather(path.join(real,name));}
    else files.add(real);
  };
  for(const input of sources){
    const source=datasetContainerPath(input);
    if(source!==input)resources.add(source);
    await gather(source);
    if(path.extname(source).toLowerCase()==='.shp')for(const ext of ['.shx','.dbf','.prj','.cpg']){
      try{await gather(source.slice(0,-4)+ext);}catch(e){if(e.code!=='ENOENT')throw e;}
    }
  }
  args.inputDigests=[];
  for(const file of [...files].sort())args.inputDigests.push({path:file,sha256:await engine.fileDigest(file)});
  args.resources=[...resources];
}

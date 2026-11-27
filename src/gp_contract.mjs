import fs from 'node:fs/promises';
import path from 'node:path';
import * as z from 'zod/v4';
import { datasetContainerPath, localPath } from './core/mounts.mjs';
import { gpParameterFields, requireGpParameters } from './core/named_gp_params.mjs';

export { datasetContainerPath } from './core/mounts.mjs';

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
  ...gpParameterFields(parameter),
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
  requireGpParameters(v,ctx);
  if(v.executionMode==='create'&&!v.outputPath&&!v.outputPaths?.length)ctx.addIssue({code:'custom',message:'create requires an explicit outputPath or outputPaths'});
  if(v.executionMode==='query'&&(v.outputPath||v.outputPaths?.length))ctx.addIssue({code:'custom',message:'query cannot declare file outputs'});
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
const pathKey = p => process.platform === 'win32' ? p.toLowerCase() : p;
const absolute = s => path.isAbsolute(s)||/^[a-z]:|^[\\/]{2}/i.test(s);
const constructors = new Set(['createfilegdb_management','createfolder_management','createfeatureclass_management','createtable_management','createfeaturedataset_management','createmobilegdb_management','createrasterdataset_management','createsqlitedatabase_management','createfileknowledgegraph_kg']);
const queryTools = /^(?:getcount|getrasterproperties|getcellvalue)(?:_management)?$/i;

export const isGpQuery = args => args.executionMode === 'query' && queryTools.test(args.tool) &&
  !args.outputPath && !args.outputPaths?.length && !args.inPlacePaths?.length && !args.confirmInPlace;

export async function admitGpPaths(acl, args, { checkMode = true } = {}) {
  if (checkMode && args.executionMode === 'query' && !isGpQuery(args)) throw Error('READ_ONLY_REQUIRED: query requires an admitted scalar GP tool without file outputs');
  const leaves = strings(args.parameters).flatMap(value => value.split(';').map(part => part.trim().replace(/^["']|["']$/g, ''))).filter(Boolean);
  const outputs = [...new Set([...(args.outputPath ? [args.outputPath] : []), ...(args.outputPaths ?? [])])];
  const key = value => pathKey(path.resolve(acl.workspace.declaredPath, value));
  const sources = new Set(), resources = new Set(args.resources ?? []);
  const outputKeys = new Set(outputs.map(key));
  const location = constructors.has(args.tool.toLowerCase()) && typeof args.parameters[0] === 'string' &&
    typeof args.parameters[1] === 'string' ? args.parameters[0] : null;
  for (const output of outputs) {
    const target = acl.check(output, { write: true }).path;
    const assembled = location && key(path.join(location, localPath(args.parameters[1]))) === key(output);
    if (!leaves.some(leaf => key(leaf) === key(output)) && !assembled) throw Error('Declared outputPath must occur in explicit GP parameters');
    if (await fs.stat(target).then(() => true, error => {
      if (['ENOENT', 'ENOTDIR'].includes(error.code)) return false;
      throw error;
    })) throw Error('GP output already exists; declare a new output');
    resources.add(target);
  }
  if (location) resources.add(acl.check(location, { write: true, directory: true }).path);
  for (const item of leaves) {
    const pathLike = absolute(item) || /[\\/]/.test(item) || path.extname(item) !== '';
    if (!pathLike) continue;
    // Absolute ArcGIS dataset paths may name nonphysical members of a GDB/SDE.
    // Relative names can also be non-path GP strings. Admit existing files or
    // physical containers as inputs after validating the spelling either way.
    localPath(item);
    if (outputKeys.has(key(item)) || (location && key(location) === key(item))) continue;
    if (!absolute(item)) {
      const relative = datasetContainerPath(path.resolve(acl.workspace.declaredPath, item));
      if (!await fs.lstat(relative).then(() => true, error => {
        if (['ENOENT', 'ENOTDIR'].includes(error.code)) return false;
        throw error;
      })) continue;
    }
    let resolved;
    try { ({ path: resolved } = acl.check(item)); }
    catch (error) {
      if (!error.message.startsWith('MOUNT_READ_DENIED: path is outside')) throw error;
      throw Error('MOUNT_READ_DENIED: Stage absolute file arguments inside this project or an admitted mount: ' + item, { cause: error });
    }
    sources.add(item); resources.add(resolved); resources.add(datasetContainerPath(resolved));
  }
  for (const key of ['snapRaster', 'mask']) if (args.environment?.[key]) {
    const source = args.environment[key];
    resources.add(acl.check(source).path); sources.add(source);
  }
  for (const item of args.inPlacePaths ?? []) {
    const { path: resolved } = acl.inPlace(item);
    if (!leaves.some(leaf => key(leaf) === key(item))) throw Error('In-place target must occur in explicit GP parameters');
    sources.add(item); resources.add(resolved);
  }
  return { sources: [...sources], resources: [...resources] };
}

export async function prepareGp(engine, args) {
  if(/^Project_management$/i.test(args.tool))throw Error('USE_CHECKED_REPROJECT: use worker.reproject with explicit datum handling');
  const { sources, resources } = await admitGpPaths(engine.mounts, args);
  args.resources = resources;
  return sources;
}

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { Engine } from '../src/engine.mjs';

async function fixture(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'arcgis-gp-contract-'));
  await fs.mkdir(path.join(root, 'state'), {recursive:true});
  const engine = new Engine(root);
  t.after(async () => {engine.close(); await fs.rm(root, {recursive:true, force:true});});
  const input = path.join(root, 'input.csv');
  await fs.writeFile(input, 'id,x,y\n1,3,4\n');
  const prepare = args => engine.prepare({capabilityId:'worker.gp', arguments:args, authorizationScope:'isolated GP contract test'});
  return {root, engine, input, prepare};
}

test('typed multivalue and ValueTable paths are frozen and every declared output is admitted', async t => {
  const {root, input, prepare} = await fixture(t);
  const outputs = [path.join(root, 'joined.csv'), path.join(root, 'summary.csv')];
  const op = await prepare({tool:'Example_analysis', parameters:[
    [input], {type:'value_table', columns:['DEFile','GPString'], rows:[[input,'code']]},
    {type:'spatial_reference',wkid:26909}, ...outputs
  ], outputPaths:outputs});
  assert.deepEqual(op.args.outputPaths, outputs);
  assert.deepEqual(op.args.inputDigests.map(d=>d.path), [input]);
  assert.ok(op.args.inputDigests[0].sha256.length === 64);
  assert.ok(op.args.resources.includes(input));
});

test('query calls need no invented file output and retain their input snapshot', async t => {
  const {input, prepare} = await fixture(t);
  const op = await prepare({tool:'GetCount_management', parameters:[input], executionMode:'query'});
  assert.equal(op.args.executionMode, 'query');
  assert.equal(op.args.outputPath, undefined);
  assert.equal(op.args.inputDigests[0].path, input);
});

test('CPU and GPU processing are explicit scoped environment choices', async t => {
  const {root,input,prepare}=await fixture(t);
  const outputPath=path.join(root,'classification.tif');
  const op=await prepare({tool:'ClassifyPixelsUsingDeepLearning_ia',parameters:[input,outputPath],outputPath,
    environment:{processorType:'CPU',parallelProcessingFactor:'0'}});
  assert.equal(op.args.environment.processorType,'CPU');
  await assert.rejects(prepare({tool:'Example_analysis',parameters:[input,outputPath],outputPath,
    environment:{processorType:'AUTO'}}));
});

test('native location/name constructors admit a new dataset without freezing the output location as an input',async t=>{
  const {root,prepare}=await fixture(t);
  const location=path.join(root,'workspace');await fs.mkdir(location);
  const outputPath=path.join(location,'new.gdb');
  const op=await prepare({tool:'CreateFileGDB_management',parameters:[location,'new.gdb'],outputPath});
  assert.deepEqual(op.args.inputDigests,[]);
  assert.ok(op.args.resources.includes(location));
});

test('nested typed inputs cannot escape staging, including a junction and FieldMappings', async t => {
  const {root, input, prepare} = await fixture(t);
  const outputPath = path.join(root, 'new.csv');
  await assert.rejects(prepare({tool:'Merge_management', parameters:[['C:/unrelated/original.csv'],outputPath],outputPath}), /Stage|outside/);
  await assert.rejects(prepare({tool:'Merge_management',parameters:[input,outputPath,{type:'field_mappings',value:'anything',inputs:['C:/unrelated/original.csv']}],outputPath}), /Stage|outside/);
  const outside = await fs.mkdtemp(path.join(os.tmpdir(), 'arcgis-gp-outside-'));
  t.after(()=>fs.rm(outside,{recursive:true,force:true}));
  await fs.writeFile(path.join(outside,'source.csv'),'original');
  await fs.symlink(outside,path.join(root,'linked'),process.platform==='win32'?'junction':'dir');
  await assert.rejects(prepare({tool:'CopyRows_management',parameters:[path.join(root,'linked','source.csv'),outputPath],outputPath}), /outside/);
});

test('in-place mode requires explicit working-copy targets and confirmation', async t => {
  const {root, input, prepare} = await fixture(t);
  const base = {tool:'CalculateField_management',parameters:[input,'x','1'],executionMode:'in_place',inPlacePaths:[input]};
  await assert.rejects(prepare(base), /confirm|Confirm/);
  await assert.rejects(prepare({...base,confirmInPlace:true}), /workspace|working/);
  const working = path.join(root,'workspace','copy.csv');
  await fs.mkdir(path.dirname(working)); await fs.copyFile(input,working);
  const op = await prepare({...base,parameters:[working,'x','1'],inPlacePaths:[working],confirmInPlace:true});
  assert.deepEqual(op.args.inPlacePaths,[working]);
  assert.equal(await fs.readFile(input,'utf8'), 'id,x,y\n1,3,4\n');
});

test('preparing a GP operation refuses undeclared or already existing outputs', async t => {
  const {root,input,prepare} = await fixture(t);
  await assert.rejects(prepare({tool:'CopyRows_management',parameters:[input],outputPaths:[path.join(root,'missing.csv')]}), /output.*occur|explicit.*parameter/i);
  await assert.rejects(prepare({tool:'CopyRows_management',parameters:[input,input],outputPaths:[input]}), /already exists|new/);
});

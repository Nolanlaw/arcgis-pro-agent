import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs/promises';import os from 'node:os';import path from 'node:path';
import {Engine} from '../src/engine.mjs';

test('Contents selection requires exact unique layer identities and explicit confirmation',async()=>{
 const root=await fs.mkdtemp(path.join(os.tmpdir(),'arcgis-layer-selection-'));await fs.mkdir(path.join(root,'state'));
 const engine=new Engine(root,{recover:false,invoke:async()=>{throw Error('Schema check must not invoke native code');},sessions:async()=>[]});
 try{
  const description=await engine.describe('select_layers');const schema=description.schema;
  assert.deepEqual(schema.required,['processId','targetLayerUris','confirm']);
  for(const args of [{processId:123,targetLayerUris:[],confirm:true},{processId:123,targetLayerUris:['CIMPATH=A.json','CIMPATH=A.json'],confirm:true},{processId:123,targetLayerUris:['CIMPATH=A.json']},{processId:123,targetLayerUris:['CIMPATH=A.json'],confirm:false}]){
   await assert.rejects(()=>engine.prepare({capabilityId:'select_layers',arguments:args}),/array|Duplicate|confirm|literal|input|Required|Invalid|small/i);
  }
 }finally{engine.close();await fs.rm(root,{recursive:true,force:true});}
});

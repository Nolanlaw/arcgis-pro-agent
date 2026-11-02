import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { Engine } from '../src/engine.mjs';

async function setup(t) {
  const root=await fs.mkdtemp(path.join(os.tmpdir(),'arcgis-window-contract-'));
  await fs.mkdir(path.join(root,'state','receipts'),{recursive:true});
  let revision='r1', calls=[];
  const invoke=async (pid,r)=>{
    if(r.action==='ping')return {software:'ArcGISPro',protocol:'arcgis-pro-agent/v1',version:'0.4.2'};
    if(r.action==='inspect_context')return {fingerprint:revision,state:{instanceHandle:'10:start',projectPath:'E:/own.aprx',targets:[]}};
    throw Error('Window helper must not enter the native pipe');
  };
  const uia={ready:async()=>({features:['ui_capture','ui_window_action']}),request:async(action,r)=>{calls.push({action,r});return {_ui:{instanceHandle:'10:start'},frameId:'frame',captureStatus:'requires_visual_readback'};},close(){}};
  const e=new Engine(root,{invoke,uia});
  t.after(async()=>{e.close();await fs.rm(root,{recursive:true,force:true});});
  const prepare=(capabilityId,args)=>e.prepare({capabilityId,arguments:{processId:10,...args},authorizationScope:'task-owned bound Pro window'});
  return {e,prepare,calls,change:()=>revision='r2'};
}
async function done(e,id){for(let n=0;n<200;n++){const j=e.get(id);if(!['queued','running'].includes(j.state)){while(e.active.size)await new Promise(r=>setTimeout(r,2));return j;}await new Promise(r=>setTimeout(r,3));}throw Error('Job did not complete');}

test('window capture reaches the bound helper and holds no native write resource',async t=>{
  const {e,prepare,calls}=await setup(t);
  const p=await prepare('ui_capture',{});
  assert.deepEqual(e.resourceKeys({capabilityId:'ui_capture',args:p.args}),['uia-read:10']);
  const j=await done(e,e.start({preparedId:p.preparedId,operationKey:'capture-own-window'}).id);
  assert.equal(j.result.execution_status,'succeeded');
  assert.equal(calls[0].action,'ui_capture');
  assert.equal(calls[0].r.expectedProject,'E:/own.aprx');
});

test('pointer fallback requires a frame and its exact coordinates; a changed project blocks input',async t=>{
  const {e,prepare,calls,change}=await setup(t);
  await assert.rejects(prepare('ui_window_action',{frameId:'frame',verb:'click',confirm:true}),/coordinate|x|y/);
  await assert.rejects(prepare('ui_window_action',{frameId:'frame',verb:'key',key:'CTRL_ALT_DELETE',confirm:true}),/Invalid|key/);
  const p=await prepare('ui_window_action',{frameId:'frame',verb:'drag',x:10,y:20,endX:40,endY:60,confirm:true});
  change();
  const j=await done(e,e.start({preparedId:p.preparedId,operationKey:'stale-window-drag'}).id);
  assert.equal(j.result.execution_status,'rejected_before_execution');
  assert.equal(calls.length,0);
});

test('window-action result reconciliation stays with its helper',async t=>{
  const {e,prepare,calls}=await setup(t);
  const p=await prepare('ui_window_action',{frameId:'frame',verb:'key',key:'ESC',confirm:true});
  await done(e,e.start({preparedId:p.preparedId,operationKey:'own-window-escape'}).id);
  const q=await prepare('get_ui_result',{uiOperationKey:'own-window-escape'});
  const result=await done(e,e.start({preparedId:q.preparedId,operationKey:'read-own-window-escape'}).id);
  assert.equal(result.result.execution_status,'succeeded');
  assert.deepEqual(calls.map(c=>c.action),['ui_window_action','get_ui_result']);
});

test('foreground rejection sends no input and is recorded as rejected before execution',async t=>{
  const {e,prepare}=await setup(t);
  e.uia.request=async()=>{throw Error('UI_FOREGROUND_MISMATCH: target window must already be foreground');};
  const p=await prepare('ui_window_action',{frameId:'frame',verb:'key',key:'ESC',confirm:true});
  const j=await done(e,e.start({preparedId:p.preparedId,operationKey:'wrong-foreground'}).id);
  assert.equal(j.state,'failed');
  assert.equal(j.result.execution_status,'rejected_before_execution');
});

test('partial window input remains outcome_unknown and cannot become a completed job',async t=>{
  const {e,prepare}=await setup(t);
  e.uia.request=async()=>({_ui:{instanceHandle:'10:start'},executionStatus:'unknown',sent:1,requested:2});
  const p=await prepare('ui_window_action',{frameId:'frame',verb:'key',key:'ESC',confirm:true});
  const j=await done(e,e.start({preparedId:p.preparedId,operationKey:'partial-input'}).id);
  assert.equal(j.state,'outcome_unknown');
  assert.equal(j.result.execution_status,'unknown');
});

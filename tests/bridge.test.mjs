import test from 'node:test';
import assert from 'node:assert/strict';
import net from 'node:net';
import {randomUUID} from 'node:crypto';
import {bridge} from '../vendor/arcgis-pro-mcp/bridge.mjs';

test('native progress bypasses a running GP connection without releasing the write',async()=>{
  const identity='test-'+randomUUID();
  const pipe='\\\\.\\pipe\\CodexArcGISPro-'+identity;
  let release,started;
  const gate=new Promise(resolve=>{release=resolve;});
  const running=new Promise(resolve=>{started=resolve;});
  const server=net.createServer(socket=>{
    let buffer='';socket.setEncoding('utf8');
    socket.on('data',async chunk=>{
      buffer+=chunk;if(!buffer.includes('\n'))return;
      const request=JSON.parse(buffer.split('\n')[0]);
      if(request.action==='run_gp_generic'){started();await gate;}
      socket.end(JSON.stringify({_bridge:{requestId:request.requestId},isRunning:request.action==='get_operation_events',events:[{phase:'executing'}]})+'\n');
    });
  });
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(pipe,resolve);});
  let gp,progress,timer;
  try {
    gp=bridge(identity,{action:'run_gp_generic',requestId:'running-gp'});
    await running;
    progress=bridge(identity,{action:'get_operation_events',requestId:'reader'});
    const observed=await Promise.race([progress,new Promise(resolve=>{timer=setTimeout(()=>resolve(null),700);})]);
    assert.ok(observed,'Progress was serialized behind the write connection');
    assert.equal(observed.isRunning,true);
  } finally {
    clearTimeout(timer);release();await gp;await progress;
    await new Promise(resolve=>server.close(resolve));
  }
});

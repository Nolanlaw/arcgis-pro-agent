import test from 'node:test';
import assert from 'node:assert/strict';
import { toolResult } from '../src/mcp_result.mjs';

const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+y1ioAAAAASUVORK5CYII=';
test('a captured window is returned once as MCP image and omitted from JSON text',()=>{
  const original={id:'own-capture',state:'completed',result:{execution_status:'succeeded',outputs:{frameId:'frame',pngBase64:png,_ui:{source:'out_of_process_UIA'}}}};
  const r=toolResult('get_job',original);
  assert.equal(r.content[1].type,'image'); assert.equal(r.content[1].mimeType,'image/png'); assert.equal(r.content[1].data,png);
  assert.ok(!r.content[0].text.includes(png));
  assert.equal(r.structuredContent.result.outputs.pngBase64,undefined);
  assert.equal(r.structuredContent.result.outputs.frameId,'frame');
  assert.equal(original.result.outputs.pngBase64,png);
});
test('malformed capture payload cannot masquerade as an image',()=>{
  assert.throws(()=>toolResult('get_job',{result:{outputs:{frameId:'frame',pngBase64:'bm90IHB uZw==',_ui:{source:'out_of_process_UIA'}}}}),/PNG|base64/);
});
test('ordinary tool results keep the existing text and structured readback contract',()=>{
  const r=toolResult('lookup_operation',{found:false});
  assert.deepEqual(r.structuredContent,{found:false});
  assert.deepEqual(JSON.parse(r.content[0].text.split('\n').slice(1).join('\n')),{found:false});
});

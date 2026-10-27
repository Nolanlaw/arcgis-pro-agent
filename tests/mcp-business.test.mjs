import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {Client} from '@modelcontextprotocol/client';
import {StdioClientTransport} from '@modelcontextprotocol/client/stdio';
import {ROOT} from '../src/client.mjs';

test('business recovery can distinguish a genuinely absent operation in both MCP representations',async()=>{
 const local=JSON.parse(await fs.readFile(ROOT+'/config.local.json','utf8'));
 const transport=new StdioClientTransport({command:local.node,args:[ROOT+'/src/mcp.mjs'],stderr:'pipe'});
 const client=new Client({name:'business-contract-check',version:'1'});
 try{await client.connect(transport);const response=await client.callTool({name:'lookup_operation',arguments:{operationKey:'never-created-business-contract-key'}});
  assert.ok(!response.isError);const body=JSON.parse(response.content[0].text.split('\n').slice(1).join('\n'));
  assert.deepEqual(body,{found:false});assert.deepEqual(response.structuredContent,body);
 }finally{await client.close();}
});

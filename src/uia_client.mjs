import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';

const exec=promisify(execFile);
export async function probeUIA(root,{command,helper=path.join(root,'runtime/uia/ArcGISAgentUIA.dll')}={}) {
  await fs.access(helper).catch(()=>{throw Error('UIA_HELPER_UNAVAILABLE: install the current UIA helper component');});
  const candidates=command?[command]:[process.env.DOTNET_ROOT&&path.join(process.env.DOTNET_ROOT,'dotnet.exe'),path.join(process.env.ProgramW6432??process.env.ProgramFiles??'C:/Program Files','dotnet/dotnet.exe')].filter(Boolean);
  const failures=[];
  for(const host of [...new Set(candidates)]) {
    try {
      const {stdout}=await exec(host,[helper,'--probe'],{windowsHide:true,encoding:'utf8',timeout:10000,maxBuffer:65536});
      const result=JSON.parse(stdout.trim());
      if(result.status!=='ready'||result.architecture!=='X64'||!/^\.NET 10\./.test(result.framework))throw Error('Unexpected helper runtime or architecture');
      return {host,...result};
    }catch(error){failures.push({host,error:String(error.stderr||error.message).slice(0,500)});}
  }
  throw Error('UIA_HELPER_UNAVAILABLE: Pro 3.7 requires the x64 .NET 10 Desktop Runtime. '+JSON.stringify(failures));
}

/** One private stdio child; no network listener or automatic mutation retry. */
export class UIAClient {
  constructor(root,{command,helper,timeoutMs=30000}={}) {
    this.root=root;this.command=command;this.helper=helper??path.join(root,'runtime/uia/ArcGISAgentUIA.dll');
    this.timeoutMs=timeoutMs;this.pending=new Map();this.child=null;this.starting=null;
  }
  async ready() {
    const result=await probeUIA(this.root,{command:this.command,helper:this.helper});
    this.command=result.host;
    return result;
  }
  async start() {
    if(this.child)return;
    if(this.starting)return this.starting;
    this.starting=(async()=>{
      await this.ready();
      const child=spawn(this.command,[this.helper],{windowsHide:true,stdio:['pipe','pipe','pipe']});
      this.child=child;this.stderr='';let buffer='';
      const failed=error=>{if(this.child===child)this.child=null;for(const [id,p] of this.pending){if(p.child!==child)continue;clearTimeout(p.timer);p.reject(error);this.pending.delete(id);}};
      child.on('error',failed);child.on('exit',(code,signal)=>failed(Error(`UIA helper exited (${code??signal}); reconcile any submitted actions before continuing`)));
      child.stderr.on('data',chunk=>{this.stderr=(this.stderr+chunk.toString()).slice(-16384);});
      child.stdout.setEncoding('utf8');
      child.stdout.on('data',chunk=>{
        buffer+=chunk;
        if(buffer.length>8*1024*1024){failed(Error('UIA helper response exceeds budget; reconcile pending actions'));return;}
        while(buffer.includes('\n')) {
          const end=buffer.indexOf('\n'),line=buffer.slice(0,end);buffer=buffer.slice(end+1);
          try {
            const response=JSON.parse(line),pending=this.pending.get(response.id);
            if(!pending)continue; // Late replies never trigger another invocation.
            this.pending.delete(response.id);clearTimeout(pending.timer);
            response.error?pending.reject(Error(response.error)):pending.resolve(response.result);
          }catch(error){failed(Error('Malformed UIA helper response: '+error.message));return;}
        }
      });
    })();
    try{await this.starting;}finally{this.starting=null;}
  }
  async request(action,args,beforeDispatch) {
    await this.start();
    beforeDispatch?.();
    const id=crypto.randomUUID(),child=this.child;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{this.pending.delete(id);reject(Error(['ui_action','ui_window_action'].includes(action)?'UIA_OUTCOME_UNKNOWN: read get_ui_result and actual state; never replay automatically':'UIA_READ_TIMEOUT: the SDK channel remains separate; inspect helper and Pro state'));},this.timeoutMs);
      this.pending.set(id,{resolve,reject,timer,child});
      child.stdin.write(JSON.stringify({id,action,arguments:args})+'\n',error=>{if(error){clearTimeout(timer);this.pending.delete(id);reject(error);}});
    });
  }
  close(){this.child?.stdin.end();}
}

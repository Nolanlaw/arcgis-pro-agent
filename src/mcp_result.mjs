import crypto from 'node:crypto';

export function toolResult(name,value) {
  const content=[], frame=value?.result?.outputs;
  let body=value;
  if(['get_job','inspect_artifacts'].includes(name)&&frame?.frameId&&frame._ui?.source==='out_of_process_UIA'&&frame.pngBase64){
    const encoded=frame.pngBase64;
    if(typeof encoded!=='string'||encoded.length>6*1024*1024||encoded.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded))throw Error('Invalid or oversized window PNG base64');
    const bytes=Buffer.from(encoded,'base64');
    if(bytes.toString('base64')!==encoded||bytes.length>4*1024*1024||bytes.length<24||!bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])))throw Error('Invalid window PNG');
    body=structuredClone(value);
    delete body.result.outputs.pngBase64;
    body.result.outputs.image={mimeType:'image/png',bytes:bytes.length,sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
    content.push({type:'image',mimeType:'image/png',data:encoded});
  }
  const summary=name==='get_job'||name==='inspect_artifacts'
    ? 'job='+body.id+'; state='+body.state+'; execution='+(body.result?.execution_status??'pending')+'; verification='+(body.result?.verification_status??'unverified')+'; persistence='+(body.result?.persistence_status??'unverified')
    : name+': '+JSON.stringify(body).slice(0,1200);
  content.unshift({type:'text',text:summary+'\n'+JSON.stringify(body)});
  return {content,structuredContent:body};
}

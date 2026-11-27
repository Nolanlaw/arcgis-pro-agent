import crypto from 'node:crypto';

const imageTools = new Set(['get_job', 'inspect_artifacts', 'execute_operation', 'read_capability']);
const hasFrame = (name, frame) => imageTools.has(name) && frame?.frameId &&
  frame._ui?.source === 'out_of_process_UIA' && frame.pngBase64;

export function inlineBudget(value = process.env.ARCGIS_PRO_AGENT_INLINE_BUDGET_BYTES ?? '16384') {
  const bytes = Number(value);
  if (!Number.isSafeInteger(bytes) || bytes <= 0) throw Error('ARCGIS_PRO_AGENT_INLINE_BUDGET_BYTES must be a positive integer');
  return bytes;
}

export async function compactPayload(name, value, artifacts, budget) {
  if (hasFrame(name, value?.result?.outputs)) return value; // the requested image has its own content block
  const json = JSON.stringify(value);
  if (Buffer.byteLength(json, 'utf8') <= budget) return value;
  const envelope = {};
  for (const key of ['readId', 'capabilityId', 'id', 'jobId', 'operation_key', 'operationKey', 'state', 'completedWithinWait']) {
    const scalar = value?.[key];
    if (typeof scalar === 'boolean' || (typeof scalar === 'string' && scalar.length <= 200)) envelope[key] = scalar;
  }
  if (value?.result && typeof value.result.execution_status === 'string') {
    envelope.result = Object.fromEntries(['execution_status', 'verification_status', 'persistence_status']
      .filter(key => typeof value.result[key] === 'string' && value.result[key].length <= 200)
      .map(key => [key, value.result[key]]));
  }
  return { ...envelope, artifactHandle: await artifacts.save(json) };
}

export function toolResult(name,value) {
  const content=[], frame=value?.result?.outputs;
  let body=value;
  if(hasFrame(name,frame)){
    const encoded=frame.pngBase64;
    if(typeof encoded!=='string'||encoded.length>6*1024*1024||encoded.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(encoded))throw Error('Invalid or oversized window PNG base64');
    const bytes=Buffer.from(encoded,'base64');
    if(bytes.toString('base64')!==encoded||bytes.length>4*1024*1024||bytes.length<24||!bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])))throw Error('Invalid window PNG');
    body=structuredClone(value);
    delete body.result.outputs.pngBase64;
    body.result.outputs.image={mimeType:'image/png',bytes:bytes.length,sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
    content.push({type:'image',mimeType:'image/png',data:encoded});
  }
  if (body.artifactHandle) {
    const summary = name + (body.state ? ' · ' + body.state : '') + ' · result available as an artifact';
    return { content: [{ type: 'text', text: summary + '\n' + JSON.stringify(body) }], structuredContent: body };
  }
  const summary=name==='get_job'||name==='inspect_artifacts'
    ? 'job='+body.id+'; state='+body.state+'; execution='+(body.result?.execution_status??'pending')+'; verification='+(body.result?.verification_status??'unverified')+'; persistence='+(body.result?.persistence_status??'unverified')
    : name+': '+JSON.stringify(body).slice(0,1200);
  content.unshift({type:'text',text:summary+'\n'+JSON.stringify(body)});
  return {content,structuredContent:body};
}

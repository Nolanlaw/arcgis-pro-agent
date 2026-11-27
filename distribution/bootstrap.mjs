import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {ROOT,configure} from './manager.mjs';

// Bootstrap only this installation. It does not register agents, replace add-ins,
// alter model settings, or print non-protocol messages to stdout.
try {
  await configure(ROOT);
  process.env.PYTHONPATH=path.join(ROOT,'python_libs');
  const mod = await import(pathToFileURL(path.join(ROOT,'src/mcp.mjs')));
  if (typeof mod.startArcgisMcpStdio === 'function') mod.startArcgisMcpStdio();
} catch(error) {
  console.error('ArcGIS Pro Agent: '+error.message+'; run 安装.cmd or 诊断.cmd');
  process.exitCode=1;
}

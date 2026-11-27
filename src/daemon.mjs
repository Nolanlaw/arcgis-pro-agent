import net from 'node:net';
import fs from 'node:fs/promises';
import path from 'node:path';
import { Engine } from './engine.mjs';
import { resolveRuntimePaths, ROOT } from './client.mjs';

const paths = resolveRuntimePaths(ROOT);
await fs.mkdir(path.join(paths.stateDir, 'receipts'), { recursive: true });
// Windows named-pipe binding is exclusive and the OS releases it on process exit.
// Claim it before opening/recovering the job database. Legacy daemon.lock files
// are no longer ownership evidence and are left untouched, including corrupt ones.
let engine;
const server = net.createServer(socket => {
  socket.setEncoding('utf8'); let buffer = ''; let handled = false;
  socket.on('error', () => {});
  socket.on('data', async chunk => {
    if (handled) return; buffer += chunk;
    if (buffer.length > 2 * 1024 * 1024) { handled = true; socket.destroy(); return; }
    const end = buffer.indexOf('\n'); if (end < 0) return; handled = true;
    let request;
    try {
      request = JSON.parse(buffer.slice(0, end)); const a = request.args ?? {}; let result;
      switch (request.action) {
        case 'status': result = { pid: process.pid, activeJobs: [...engine.active.keys()], queued: engine.db.prepare("SELECT count(*) n FROM jobs WHERE state='queued'").get().n, protocol: 'arcgis-pro-agent/v1',
          stateDir: paths.stateDir, installRoot: paths.installRoot, workspaceRoot: paths.workspaceRoot }; break;
        case 'discover_instances': result = await engine.discover(); break;
        case 'inspect_context': result = await engine.context(a); break;
        case 'search_capabilities': result = engine.search(a.query, a.limit); break;
        case 'describe_capability': result = await engine.describe(a.capabilityId); break;
        case 'prepare_operation': result = await engine.prepare(a); break;
        case 'restore_operation': result = await engine.restore(a); break;
        case 'start_job': case 'execute_workflow': result = engine.start(a); break;
        case 'get_job': case 'inspect_artifacts': result = engine.get(a.jobId); break;
        case 'get_job_progress': result = await engine.progress(a.jobId,a.afterSequence,a.limit); break;
        case 'cancel_job': result = await engine.cancel(a.jobId); break;
        case 'reconcile_outcome': result = engine.reconcileOutcome(a); break;
        case 'lookup_operation': result = engine.decode(engine.db.prepare('SELECT * FROM jobs WHERE operation_key=?').get(a.operationKey)); break;
        case 'shutdown':
          if (engine.active.size || engine.db.prepare("SELECT count(*) n FROM jobs WHERE state='queued'").get().n) throw new Error('Jobs remain active/queued; wait or cancel before shutdown');
          result = { stopped: true }; server.close(); engine.close();
          break;
        default: throw new Error('Unknown companion action');
      }
      socket.end(JSON.stringify({ id: request.id, result }) + '\n');
    } catch (e) { socket.end(JSON.stringify({ id: request?.id ?? null, error: e.message }) + '\n'); }
  });
});
server.on('error', e => {
  if (e.code === 'EADDRINUSE') return; // Another starter owns the same companion.
  console.error(e); process.exitCode = 1;
});
server.listen(paths.pipe, () => {
  try {
    engine = new Engine(paths.workspaceRoot, { installRoot: paths.installRoot, stateDir: paths.stateDir, configPath: paths.configPath });
    console.error(JSON.stringify({ event: 'ready', pid: process.pid, pipe: paths.pipe }));
  } catch (e) {
    console.error(e); process.exitCode = 1; server.close();
  }
});

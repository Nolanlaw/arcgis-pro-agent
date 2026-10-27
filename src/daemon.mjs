import net from 'node:net';
import fs from 'node:fs/promises';
import path from 'node:path';
import { Engine } from './engine.mjs';
import { PIPE, ROOT } from './client.mjs';

await fs.mkdir(path.join(ROOT, 'state', 'receipts'), { recursive: true });
const lockPath = path.join(ROOT, 'state', 'daemon.lock');
const lockValue = JSON.stringify({ pid: process.pid, created: new Date().toISOString() });
try { await fs.writeFile(lockPath, lockValue, { flag: 'wx' }); }
catch (e) {
  if (e.code !== 'EEXIST') throw e;
  const before = await fs.readFile(lockPath, 'utf8'); const owner = JSON.parse(before);
  let alive = true; try { process.kill(owner.pid, 0); } catch (failure) { if (failure.code === 'ESRCH') alive = false; }
  if (alive) process.exit(0);
  if (await fs.readFile(lockPath, 'utf8') !== before) throw new Error('Companion lock changed; reconcile owner');
  await fs.unlink(lockPath); await fs.writeFile(lockPath, lockValue, { flag: 'wx' });
}
const engine = new Engine(ROOT);
try { engine.catalog = JSON.parse(await fs.readFile(path.join(ROOT, 'state', 'catalog.json'), 'utf8')); } catch {}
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
        case 'status': result = { pid: process.pid, activeJobs: [...engine.active.keys()], queued: engine.db.prepare("SELECT count(*) n FROM jobs WHERE state='queued'").get().n, protocol: 'arcgis-pro-agent/v1' }; break;
        case 'discover_instances': result = await engine.discover(); break;
        case 'inspect_context': result = await engine.context(a); break;
        case 'search_capabilities': result = engine.search(a.query, a.limit); break;
        case 'describe_capability': result = await engine.describe(a.capabilityId); break;
        case 'prepare_operation': result = await engine.prepare(a); break;
        case 'restore_operation': result = await engine.restore(a); break;
        case 'start_job': case 'execute_workflow': result = engine.start(a); break;
        case 'get_job': case 'inspect_artifacts': result = engine.get(a.jobId); break;
        case 'cancel_job': result = await engine.cancel(a.jobId); break;
        case 'lookup_operation': result = engine.decode(engine.db.prepare('SELECT * FROM jobs WHERE operation_key=?').get(a.operationKey)); break;
        case 'shutdown':
          if (engine.active.size || engine.db.prepare("SELECT count(*) n FROM jobs WHERE state='queued'").get().n) throw new Error('Jobs remain active/queued; wait or cancel before shutdown');
          result = { stopped: true }; server.close(); engine.close();
          if (await fs.readFile(lockPath, 'utf8') === lockValue) await fs.unlink(lockPath);
          break;
        default: throw new Error('Unknown companion action');
      }
      socket.end(JSON.stringify({ id: request.id, result }) + '\n');
    } catch (e) { socket.end(JSON.stringify({ id: request?.id ?? null, error: e.message }) + '\n'); }
  });
});
server.listen(PIPE, () => console.error(JSON.stringify({ event: 'ready', pid: process.pid, pipe: PIPE })));
server.on('error', e => { console.error(e); process.exitCode = 1; });

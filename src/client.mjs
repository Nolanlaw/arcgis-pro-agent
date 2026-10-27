import net from 'node:net';
import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const PIPE = '\\\\.\\pipe\\ArcGISProAgent-' + crypto.createHash('sha256').update(ROOT.toLowerCase()).digest('hex').slice(0, 16);
function once(action, args) {
  const id = crypto.randomUUID();
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(PIPE); let sent = false, buffer = '';
    const timer = setTimeout(() => socket.destroy(new Error('Companion request timed out; query the stable operationKey/job ID before resubmitting')), 120000);
    socket.setEncoding('utf8');
    socket.once('connect', () => { sent = true; socket.write(JSON.stringify({ id, action, args }) + '\n'); });
    socket.on('data', chunk => {
      buffer += chunk;
      if (buffer.length > 8 * 1024 * 1024) return socket.destroy(new Error('Companion response exceeds budget'));
      const end = buffer.indexOf('\n'); if (end < 0) return;
      try { const response = JSON.parse(buffer.slice(0, end));
        if (response.id !== id) throw new Error('Response correlation mismatch');
        if (response.error) throw new Error(response.error);
        resolve(response.result);
      } catch (e) { reject(e); }
      socket.destroy();
    });
    socket.once('error', e => { if (sent) delete e.code; reject(e); });
    socket.once('close', () => { clearTimeout(timer); reject(new Error('Companion closed before a complete correlated response; reconcile before retry')); });
  });
}
export async function rpc(action, args = {}, { start = true } = {}) {
  try { return await once(action, args); }
  catch (e) {
    if (!start || !['ENOENT', 'ECONNREFUSED'].includes(e.code)) throw e;
    await fs.mkdir(path.join(ROOT, 'state', 'receipts'), { recursive: true });
    const config = JSON.parse(await fs.readFile(path.join(ROOT, 'config.local.json'), 'utf8'));
    const log = await fs.open(path.join(ROOT, 'state', 'daemon.log'), 'a');
    const child = spawn(config.node, [path.join(ROOT, 'src', 'daemon.mjs')], { windowsHide: true, detached: true, stdio: ['ignore', log.fd, log.fd] });
    child.unref(); await log.close();
    // Only connection failures before sending are retryable.
    for (let n = 0; n < 50; n++) {
      await new Promise(resolve => setTimeout(resolve, 100));
      try { return await once(action, args); } catch (failure) { if (!['ENOENT', 'ECONNREFUSED', 'EBUSY'].includes(failure.code)) throw failure; }
    }
    throw new Error('Companion did not start; inspect state/daemon.log');
  }
}

import net from 'node:net';
import crypto from 'node:crypto';
import { readFileSync } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export function resolveRuntimePaths(installRoot = ROOT, overrides = {}) {
  installRoot = path.resolve(installRoot);
  const firstPath = (...values) => values.find(value => typeof value === 'string' && value.trim() !== '');
  const configPath = path.resolve(installRoot, firstPath(overrides.configPath, process.env.ARCGIS_PRO_AGENT_CONFIG, 'config.local.json'));
  let config;
  try { config = JSON.parse(readFileSync(configPath, 'utf8')); } catch { /* Configuration is only required to launch a runtime. */ }
  const stateDir = path.resolve(installRoot, firstPath(overrides.stateDir, process.env.ARCGIS_PRO_AGENT_STATE_DIR, config?.stateDir, 'state'));
  const workspaceRoot = path.resolve(installRoot, firstPath(overrides.workspaceRoot, process.env.ARCGIS_PRO_AGENT_WORKSPACE_ROOT, config?.workspaceRoot, installRoot));
  const pipe = firstPath(overrides.pipe, process.env.ARCGIS_PRO_AGENT_PIPE, config?.pipeName)
    ?? '\\\\.\\pipe\\ArcGISProAgent-' + crypto.createHash('sha256').update(stateDir.toLowerCase()).digest('hex').slice(0, 16);
  return { installRoot, configPath, stateDir, workspaceRoot, pipe };
}

const defaultPaths = resolveRuntimePaths(ROOT);
export const PIPE = defaultPaths.pipe;

function once(pipe, action, args) {
  const id = crypto.randomUUID();
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(pipe); let sent = false, buffer = '';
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
export async function rpc(action, args = {}, { start = true, paths = defaultPaths } = {}) {
  try { return await once(paths.pipe, action, args); }
  catch (e) {
    if (!start || !['ENOENT', 'ECONNREFUSED'].includes(e.code)) throw e;
    const config = JSON.parse(await fs.readFile(paths.configPath, 'utf8'));
    if (typeof config?.node !== 'string' || !config.node.trim()) throw new Error('Configured Node executable required to start the companion');
    await fs.mkdir(path.join(paths.stateDir, 'receipts'), { recursive: true });
    const logPath = path.join(paths.stateDir, 'daemon.log');
    const log = await fs.open(logPath, 'a');
    let startupError;
    try {
      const child = spawn(config.node, [path.join(paths.installRoot, 'src', 'daemon.mjs')], {
        windowsHide: true, detached: true, stdio: ['ignore', log.fd, log.fd],
        env: { ...process.env, ARCGIS_PRO_AGENT_CONFIG: paths.configPath,
          ARCGIS_PRO_AGENT_STATE_DIR: paths.stateDir, ARCGIS_PRO_AGENT_WORKSPACE_ROOT: paths.workspaceRoot, ARCGIS_PRO_AGENT_PIPE: paths.pipe },
      });
      child.once('error', error => { startupError = error; });
      child.unref();
    } finally { await log.close(); }
    // Only connection failures before sending are retryable.
    for (let n = 0; n < 50; n++) {
      await new Promise(resolve => setTimeout(resolve, 100));
      if (startupError) throw startupError;
      try { return await once(paths.pipe, action, args); } catch (failure) { if (!['ENOENT', 'ECONNREFUSED', 'EBUSY'].includes(failure.code)) throw failure; }
    }
    throw new Error('Companion did not start; inspect ' + logPath);
  }
}

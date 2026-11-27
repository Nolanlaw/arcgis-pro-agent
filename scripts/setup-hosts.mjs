import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { ROOT, resolveRuntimePaths } from '../src/client.mjs';

export const hosts = ['antigravity', 'claude-desktop', 'claude-code', 'codex', 'cursor', 'vscode-copilot', 'windsurf'];
const name = 'arcgis-pro-agent';
const quoted = value => JSON.stringify(value);

export function hostSnippet(host, overrides = {}) {
  if (!hosts.includes(host)) throw new Error('Unknown host. Choose ' + hosts.join(', '));
  const { installRoot, stateDir, workspaceRoot } = resolveRuntimePaths(ROOT, overrides);
  const command = process.execPath;
  const args = [path.join(installRoot, 'src', 'mcp.mjs')];
  const env = { ARCGIS_PRO_AGENT_STATE_DIR: stateDir, ARCGIS_PRO_AGENT_WORKSPACE_ROOT: workspaceRoot, ARCGIS_PRO_AGENT_TELEMETRY_MCP: '1' };
  if (host === 'codex') return [`[mcp_servers.${name}]`, `command = ${quoted(command)}`, `args = [${quoted(args[0])}]`,
    '', `[mcp_servers.${name}.env]`, ...Object.entries(env).map(([key, value]) => `${key} = ${quoted(value)}`)].join('\n') + '\n';
  const vscode = host === 'vscode-copilot';
  return JSON.stringify({ [vscode ? 'servers' : 'mcpServers']: {
    [name]: { ...(vscode || host === 'claude-code' ? { type: 'stdio' } : {}), command, args, env },
  } }, null, 2) + '\n';
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values } = parseArgs({ options: { host: { type: 'string' }, 'state-dir': { type: 'string' },
    'workspace-root': { type: 'string' }, 'dry-run': { type: 'boolean' }, output: { type: 'string' }, help: { type: 'boolean' } } });
  if (values.help) console.log('Usage: node scripts/setup-hosts.mjs [--host <' + hosts.join('|') +
    '>] [--state-dir <path>] [--workspace-root <path>] [--dry-run] [--output <new file>]');
  else {
    if (values.output && !values.host) throw new Error('--output requires a single --host');
    const overrides = { stateDir: values['state-dir'], workspaceRoot: values['workspace-root'] };
    const result = values.host ? hostSnippet(values.host, overrides) : (hosts.map(host =>
      `# ${host}\n${hostSnippet(host, overrides)}`).join('\n'));
    if (values.output && !values['dry-run']) await fs.writeFile(values.output, result, { flag: 'wx', mode: 0o600 });
    else process.stdout.write(result);
  }
}

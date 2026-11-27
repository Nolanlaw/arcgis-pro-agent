import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';

const execFileAsync = promisify(execFile);
const ROOT = fileURLToPath(new URL('../', import.meta.url));
const SCRIPT = path.join(ROOT, 'scripts/install-from-source.mjs');
const SCRATCH = path.join(ROOT, 'work');

const windows = { skip: process.platform !== 'win32', timeout: 180000 };

test('install-from-source --dry-run detects Pro 3.7, .NET 10 SDK and previews host config without mutating disk', windows, async t => {
  await fs.mkdir(SCRATCH, { recursive: true });
  const sandbox = await fs.mkdtemp(path.join(SCRATCH, 'install-source-dry-'));
  t.after(() => fs.rm(sandbox, { recursive: true, force: true }));

  const stateDir = path.join(sandbox, 'state');
  const workspaceRoot = path.join(sandbox, 'workspace');
  const configPath = path.join(sandbox, 'config.local.json');

  const { stdout } = await execFileAsync(process.execPath, [
    SCRIPT,
    '--dry-run',
    '--host', 'codex',
    '--state-dir', stateDir,
    '--workspace-root', workspaceRoot,
    '--config-path', configPath,
    '--profile-root', path.join(sandbox, 'profile'),
    '--no-download-sdk',
  ], { cwd: ROOT, windowsHide: true, encoding: 'utf8', timeout: 60000 });

  const plan = JSON.parse(stdout);
  assert.equal(plan.status, 'dry_run_ready');
  assert.equal(plan.dryRun, true);
  assert.match(plan.pro.probe.version, /^3\.7/);
  assert.ok(plan.dotnet.sdks.some(s => /^10\./.test(s)));
  assert.match(plan.steps.hostConfig.preview, /\[mcp_servers\.arcgis-pro-agent\]/);
  await assert.rejects(fs.access(configPath), { code: 'ENOENT' });
  await assert.rejects(fs.access(stateDir), { code: 'ENOENT' });
});

test('install-from-source executes end-to-end build, isolated Add-in install, UIA probe and host configs', windows, async t => {
  await fs.mkdir(SCRATCH, { recursive: true });
  const sandbox = await fs.mkdtemp(path.join(SCRATCH, 'install-source-e2e-'));
  t.after(() => fs.rm(sandbox, { recursive: true, force: true }));

  const stateDir = path.join(sandbox, 'state');
  const workspaceRoot = path.join(sandbox, 'workspace');
  const profileRoot = path.join(sandbox, 'profile');
  const configPath = path.join(sandbox, 'config.local.json');
  const uiaDir = path.join(sandbox, 'runtime/uia');

  const { stdout } = await execFileAsync(process.execPath, [
    SCRIPT,
    '--host', 'all',
    '--state-dir', stateDir,
    '--workspace-root', workspaceRoot,
    '--profile-root', profileRoot,
    '--config-path', configPath,
    '--uia-dir', uiaDir,
    '--no-download-sdk',
  ], { cwd: ROOT, windowsHide: true, encoding: 'utf8', timeout: 150000 });

  const receipt = JSON.parse(stdout);
  assert.equal(receipt.status, 'installed');
  assert.equal(receipt.steps.config.written, true);
  assert.equal(receipt.steps.addin.status, 'installed');
  assert.equal(receipt.steps.uia.status, 'ready');
  assert.equal(receipt.steps.uia.probe.status, 'ready');
  assert.equal(Object.keys(receipt.steps.hostConfig.files).length, 7);

  // Confirm isolated Add-in exists inside profileRoot (never touching real Documents)
  assert.ok(receipt.steps.addin.target.startsWith(profileRoot));
  const addinStat = await fs.stat(receipt.steps.addin.target);
  assert.ok(addinStat.size > 50000);
});

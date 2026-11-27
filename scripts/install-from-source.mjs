import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { hostSnippet, hosts } from './setup-hosts.mjs';
import { probeUIA } from '../src/uia_client.mjs';

const execFileAsync = promisify(execFile);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ADDIN_ID = '{969AD37B-DF15-46C7-ABF6-A4338D351C58}';
const PS = path.join(process.env.SystemRoot || 'C:/Windows', 'System32/WindowsPowerShell/v1.0/powershell.exe');

const sha256File = async file => crypto.createHash('sha256').update(await fs.readFile(file)).digest('hex');
const fileExists = file => fs.access(file).then(() => true).catch(() => false);

async function detectWindowsFacts() {
  const { stdout } = await execFileAsync(PS, [
    '-NoProfile', '-NonInteractive', '-File', path.join(ROOT, 'distribution/windows.ps1'),
  ], { windowsHide: true, encoding: 'utf8', timeout: 30000 });
  return JSON.parse(stdout.replace(/^\uFEFF/, ''));
}

async function detectPro(explicitProRoot, facts) {
  const candidates = [];
  if (explicitProRoot) candidates.push(path.resolve(explicitProRoot));
  for (const item of facts.proCandidates || []) {
    const p = path.basename(item.root).toLowerCase() === 'arcgispro.exe'
      ? path.dirname(path.dirname(item.root))
      : item.root;
    candidates.push(path.resolve(p));
  }
  for (const fallback of ['C:/Program Files/ArcGIS/Pro', 'D:/ArcGIS/Pro', 'E:/ArcGIS/Pro37', 'E:/ArcGIS/Pro']) {
    if (fsSync.existsSync(fallback)) candidates.push(path.resolve(fallback));
  }
  const unique = [...new Set(candidates.map(p => p.toLowerCase()))].map(
    lower => candidates.find(c => c.toLowerCase() === lower),
  );
  const errors = [];
  for (const proRoot of unique) {
    const proExe = path.join(proRoot, 'bin/ArcGISPro.exe');
    const proPython = path.join(proRoot, 'bin/Python/envs/arcgispro-py3/python.exe');
    if (!(await fileExists(proExe)) || !(await fileExists(proPython))) continue;
    try {
      const { stdout } = await execFileAsync(proPython, [
        '-B', '-X', 'utf8', '-c',
        'import arcpy, json; info=arcpy.GetInstallInfo(); print(json.dumps({"version": info.get("Version"), "installDir": info.get("InstallDir"), "product": arcpy.ProductInfo()}))',
      ], { windowsHide: true, encoding: 'utf8', timeout: 60000 });
      const probe = JSON.parse(stdout.trim().split(/\r?\n/).at(-1));
      if (!probe.product || /NotInitialized|Unavailable|NotLicensed/i.test(probe.product)) {
        errors.push({ proRoot, error: 'ArcGIS Pro license is not active: ' + probe.product });
        continue;
      }
      return { proRoot, proExe, proPython, probe };
    } catch (err) {
      errors.push({ proRoot, error: err.message });
    }
  }
  throw new Error('ARCGIS_PRO_NOT_FOUND: ' + JSON.stringify(errors));
}

async function resolveDotnetSdk({ explicitDotnet, allowDownload, dryRun }) {
  const localDir = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData/Local'), 'dotnet-sdk-local');
  const candidates = [
    explicitDotnet,
    path.join(localDir, 'dotnet.exe'),
    'dotnet',
  ].filter(Boolean);

  for (const candidate of candidates) {
    try {
      const { stdout } = await execFileAsync(candidate, ['--list-sdks'], { windowsHide: true, encoding: 'utf8', timeout: 15000 });
      const sdks = stdout.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
      const hasNet10 = sdks.some(line => /^10\./.test(line));
      if (hasNet10) {
        return { dotnet: candidate, sdks, installedPortable: false };
      }
    } catch {
      // Try next candidate
    }
  }

  if (!allowDownload) {
    throw new Error('DOTNET_10_SDK_MISSING: Install .NET 10 SDK or re-run without --no-download-sdk to install a user-local portable SDK.');
  }
  if (dryRun) {
    return { dotnet: path.join(localDir, 'dotnet.exe'), sdks: [], wouldInstallPortableTo: localDir };
  }

  await fs.mkdir(localDir, { recursive: true });
  const installer = path.join(localDir, 'dotnet-install.ps1');
  const script = `
$ErrorActionPreference = "Stop"
if (-not (Test-Path '${installer.replace(/'/g, "''")}')) {
  Invoke-WebRequest -Uri "https://dot.net/v1/dotnet-install.ps1" -OutFile '${installer.replace(/'/g, "''")}'
}
& powershell -NoProfile -ExecutionPolicy Bypass -File '${installer.replace(/'/g, "''")}' -Channel 10.0 -InstallDir '${localDir.replace(/'/g, "''")}'
`;
  await execFileAsync(PS, ['-NoProfile', '-Command', script], { windowsHide: true, timeout: 300000 });
  const dotnetExe = path.join(localDir, 'dotnet.exe');
  const { stdout } = await execFileAsync(dotnetExe, ['--list-sdks'], { windowsHide: true, encoding: 'utf8', timeout: 15000 });
  const sdks = stdout.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  if (!sdks.some(line => /^10\./.test(line))) {
    throw new Error('PORTABLE_DOTNET_INSTALL_FAILED: .NET 10 SDK not found after dotnet-install.ps1');
  }
  return { dotnet: dotnetExe, sdks, installedPortable: true, portableDir: localDir };
}

export async function installFromSource(options = {}) {
  if (process.platform !== 'win32') throw new Error('UNSUPPORTED_PLATFORM: Windows x64 is required');
  const dryRun = Boolean(options.dryRun);
  const host = options.host || 'all';
  if (host !== 'all' && !hosts.includes(host)) {
    throw new Error('Unknown --host. Choose one of: all, ' + hosts.join(', '));
  }

  const stateDir = path.resolve(options.stateDir || path.join(ROOT, 'state'));
  const workspaceRoot = path.resolve(options.workspaceRoot || path.join(ROOT, 'workspace'));
  const configPath = path.resolve(options.configPath || path.join(ROOT, 'config.local.json'));
  const uiaOutDir = path.resolve(options.uiaDir || path.join(ROOT, 'runtime/uia'));
  const addinBuildOut = path.resolve(options.addinBuildOut || path.join(ROOT, 'work/addin-build/LocalProConnector.esriAddinX'));

  const facts = await detectWindowsFacts();
  const pro = await detectPro(options.proRoot, facts);
  const needDotnet = !options.skipAddin || !options.skipUia;
  const sdk = needDotnet
    ? await resolveDotnetSdk({ explicitDotnet: options.dotnet, allowDownload: !options.noDownloadSdk, dryRun })
    : { skipped: true };

  const documentsDir = options.profileRoot
    ? path.join(path.resolve(options.profileRoot), 'Documents')
    : facts.documents;
  const addinTarget = path.join(documentsDir, 'ArcGIS/AddIns/ArcGISPro', ADDIN_ID, 'LocalProConnector.esriAddinX');

  const receipt = {
    status: dryRun ? 'dry_run_ready' : 'installed',
    dryRun,
    at: new Date().toISOString(),
    repoRoot: ROOT,
    stateDir,
    workspaceRoot,
    configPath,
    pro,
    dotnet: sdk,
    steps: {},
  };

  if (dryRun) {
    receipt.steps.config = { action: 'write_if_missing_or_forced', path: configPath };
    receipt.steps.addin = options.skipAddin
      ? { skipped: true }
      : { action: 'build_and_install', buildOut: addinBuildOut, target: addinTarget, proRunningCount: (facts.proProcesses || []).length };
    receipt.steps.uia = options.skipUia
      ? { skipped: true }
      : { action: 'build_and_probe', outputDir: uiaOutDir };
    receipt.steps.hostConfig = {
      host,
      preview: host === 'all'
        ? Object.fromEntries(hosts.map(h => [h, hostSnippet(h, { stateDir, workspaceRoot })]))
        : hostSnippet(host, { stateDir, workspaceRoot }),
    };
    return receipt;
  }

  await fs.mkdir(stateDir, { recursive: true });
  await fs.mkdir(workspaceRoot, { recursive: true });

  // 1. Write or preserve config.local.json
  const hasConfig = await fileExists(configPath);
  if (!hasConfig || options.forceConfig) {
    await fs.mkdir(path.dirname(configPath), { recursive: true });
    await fs.writeFile(configPath, JSON.stringify({
      node: process.execPath,
      proRoot: pro.proRoot,
      proPython: pro.proPython,
    }, null, 2) + '\n', 'utf8');
    receipt.steps.config = { written: true, path: configPath };
  } else {
    receipt.steps.config = { preservedExisting: true, path: configPath };
  }

  // 2. Build & install v2.0.0 C# Pro Add-in
  if (options.skipAddin) {
    receipt.steps.addin = { skipped: true };
  } else {
    const { stdout: buildStdout } = await execFileAsync(process.execPath, [
      path.join(ROOT, 'scripts/build-addin.mjs'),
      '--dotnet', sdk.dotnet,
      '--pro-root', pro.proRoot,
      '--output', addinBuildOut,
    ], { cwd: ROOT, windowsHide: true, encoding: 'utf8', timeout: 120000 });
    const buildInfo = JSON.parse(buildStdout.trim());
    const newSha = buildInfo.sha256;

    const proRunning = !options.profileRoot && (facts.proProcesses || []).length > 0;
    const existingTarget = await fileExists(addinTarget);
    const existingSha = existingTarget ? await sha256File(addinTarget) : null;
    if (existingSha === newSha) {
      receipt.steps.addin = { status: 'already_up_to_date', target: addinTarget, sha256: newSha, build: buildInfo };
    } else if (proRunning) {
      throw new Error('PRO_RUNNING: Save and close ArcGIS Pro before installing/upgrading LocalProConnector.esriAddinX; the built package is ready at ' + addinBuildOut);
    } else {
      let backupPath = null;
      if (existingTarget) {
        const backupDir = path.join(stateDir, 'addin-backups');
        await fs.mkdir(backupDir, { recursive: true });
        backupPath = path.join(backupDir, `LocalProConnector.${existingSha.slice(0, 12)}.bak`);
        await fs.copyFile(addinTarget, backupPath);
      }
      await fs.mkdir(path.dirname(addinTarget), { recursive: true });
      await fs.copyFile(addinBuildOut, addinTarget);
      const installedSha = await sha256File(addinTarget);
      if (installedSha !== newSha) throw new Error('ADDIN_INSTALL_READBACK_MISMATCH');
      receipt.steps.addin = { status: 'installed', target: addinTarget, sha256: installedSha, backupPath, build: buildInfo };
    }
  }

  // 3. Build & probe UIA Helper
  if (options.skipUia) {
    receipt.steps.uia = { skipped: true };
  } else {
    await fs.mkdir(uiaOutDir, { recursive: true });
    const objDir = path.join(ROOT, 'work/uia-build-obj') + path.sep;
    await execFileAsync(sdk.dotnet, [
      'build', path.join(ROOT, 'src/uia-helper/UiaHelper.csproj'),
      '-c', 'Release',
      '-p:BaseIntermediateOutputPath=' + objDir,
      '-o', uiaOutDir,
    ], { cwd: ROOT, windowsHide: true, encoding: 'utf8', timeout: 120000 });
    const uiaRoot = path.dirname(path.dirname(uiaOutDir));
    const uiaProbe = uiaOutDir === path.join(uiaRoot, 'runtime', 'uia')
      ? await probeUIA(uiaRoot)
      : JSON.parse((await execFileAsync(sdk.dotnet, [path.join(uiaOutDir, 'ArcGISAgentUIA.dll'), '--probe'], { windowsHide: true, encoding: 'utf8', timeout: 15000 })).stdout.trim());
    receipt.steps.uia = { status: 'ready', outputDir: uiaOutDir, probe: uiaProbe };
  }

  // 4. Generate host config snippets into <stateDir>/host-configs/
  const hostDir = path.join(stateDir, 'host-configs');
  await fs.mkdir(hostDir, { recursive: true });
  const targetHosts = host === 'all' ? hosts : [host];
  const generatedFiles = {};
  for (const h of targetHosts) {
    const ext = h === 'codex' ? '.toml' : '.json';
    const outFile = path.join(hostDir, `${h}${ext}`);
    const content = hostSnippet(h, { stateDir, workspaceRoot });
    await fs.writeFile(outFile, content, { encoding: 'utf8', mode: 0o600 });
    generatedFiles[h] = outFile;
  }
  receipt.steps.hostConfig = { host, files: generatedFiles };

  const receiptFile = path.join(stateDir, 'source-install-receipt.json');
  await fs.writeFile(receiptFile, JSON.stringify(receipt, null, 2) + '\n', 'utf8');
  receipt.receiptFile = receiptFile;
  return receipt;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { values } = parseArgs({
    options: {
      host: { type: 'string' },
      'pro-root': { type: 'string' },
      dotnet: { type: 'string' },
      'state-dir': { type: 'string' },
      'workspace-root': { type: 'string' },
      'profile-root': { type: 'string' },
      'config-path': { type: 'string' },
      'uia-dir': { type: 'string' },
      'dry-run': { type: 'boolean' },
      'skip-addin': { type: 'boolean' },
      'skip-uia': { type: 'boolean' },
      'no-download-sdk': { type: 'boolean' },
      'force-config': { type: 'boolean' },
      help: { type: 'boolean' },
    },
  });
  if (values.help) {
    console.log('Usage: node scripts/install-from-source.mjs [--host <all|' + hosts.join('|') + '>] [--pro-root <path>] [--dotnet <path>] [--state-dir <path>] [--workspace-root <path>] [--dry-run] [--skip-addin] [--skip-uia] [--no-download-sdk] [--force-config]');
  } else {
    installFromSource({
      host: values.host,
      proRoot: values['pro-root'],
      dotnet: values.dotnet,
      stateDir: values['state-dir'],
      workspaceRoot: values['workspace-root'],
      profileRoot: values['profile-root'],
      configPath: values['config-path'],
      uiaDir: values['uia-dir'],
      dryRun: values['dry-run'],
      skipAddin: values['skip-addin'],
      skipUia: values['skip-uia'],
      noDownloadSdk: values['no-download-sdk'],
      forceConfig: values['force-config'],
    }).then(r => console.log(JSON.stringify(r, null, 2)))
      .catch(err => {
        console.error(JSON.stringify({ status: 'failed', error: err.message }));
        process.exitCode = 1;
      });
  }
}

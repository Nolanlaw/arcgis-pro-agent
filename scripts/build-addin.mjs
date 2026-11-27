import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const root = fileURLToPath(new URL('../', import.meta.url));
const project = path.join(root, 'vendor', 'arcgis-pro-mcp', 'addin', 'Connector.csproj');
const files = ['Config.daml', 'Install/ProConnector.dll'];
const sha256 = buffer => createHash('sha256').update(buffer).digest('hex');

const zipAndValidate = String.raw`
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$manifest = Join-Path $env:PRO_CONNECTOR_BIN 'Config.daml'
$assembly = Join-Path $env:PRO_CONNECTOR_BIN 'ProConnector.dll'
$xml = New-Object System.Xml.XmlDocument
$xml.Load($manifest)
[void]$xml.Schemas.Add('http://schemas.esri.com/DADF/Registry', $env:PRO_CONNECTOR_XSD)
$xml.Validate($null)
$zip = [IO.Compression.ZipFile]::Open($env:PRO_CONNECTOR_ZIP, 'Create')
try {
  function Write-PackageEntry($name, $sourcePath) {
    $entry = $zip.CreateEntry($name, 'Optimal')
    $entry.LastWriteTime = [DateTimeOffset]'2000-01-01T00:00:00+00:00'
    $source = [IO.File]::OpenRead($sourcePath)
    try {
      $target = $entry.Open()
      try { $source.CopyTo($target) } finally { $target.Dispose() }
    } finally { $source.Dispose() }
  }
  Write-PackageEntry 'Config.daml' $manifest
  Write-PackageEntry 'Install/ProConnector.dll' $assembly
} finally { $zip.Dispose() }
$zip = [IO.Compression.ZipFile]::OpenRead($env:PRO_CONNECTOR_ZIP)
try {
  $sha = [Security.Cryptography.SHA256]::Create()
  try {
    $entries = @($zip.Entries | ForEach-Object {
      $stream = $_.Open()
      try {
        $hash = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
        [PSCustomObject]@{ name = $_.FullName; bytes = $_.Length; sha256 = $hash }
      } finally { $stream.Dispose() }
    })
    ConvertTo-Json -InputObject $entries -Compress
  } finally { $sha.Dispose() }
} finally { $zip.Dispose() }
`;

function run(executable, args, extraEnv = {}) {
  const result = spawnSync(executable, args, {
    cwd: root, encoding: 'utf8', windowsHide: true, maxBuffer: 16 * 1024 * 1024,
    env: { ...process.env, ...extraEnv },
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    const error = new Error(`${path.basename(executable)} exited ${result.status}\n${result.stdout}${result.stderr}`);
    error.exitCode = result.status;
    throw error;
  }
  return result.stdout;
}

async function findDotnet(explicit) {
  if (explicit) return /[/\\]/.test(explicit) ? path.resolve(explicit) : explicit;
  const local = process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'dotnet-sdk-local', 'dotnet.exe');
  if (local && await fs.access(local).then(() => true, () => false)) return local;
  return 'dotnet.exe';
}

async function build() {
  const { values } = parseArgs({ options: {
    dotnet: { type: 'string' }, 'pro-root': { type: 'string' }, target: { type: 'string', default: 'net10' },
    output: { type: 'string', default: 'work/addin-build/LocalProConnector.esriAddinX' },
  } });
  const { target } = values;
  if (!['net10', 'net8'].includes(target)) throw Error('--target must be net10 or net8');
  const output = path.resolve(values.output);
  if (!/\.esriAddinX$/i.test(output)) throw Error('--output must name an .esriAddinX file');
  const proRoot = path.resolve(values['pro-root'] ?? path.join(process.env.ProgramFiles ?? 'C:/Program Files', 'ArcGIS', 'Pro'));
  const xsd = path.join(proRoot, 'bin', 'ArcGIS.Desktop.Framework.xsd');
  const dotnet = await findDotnet(values.dotnet);
  await fs.mkdir(path.dirname(output), { recursive: true });
  const parent = await fs.realpath(path.dirname(output));
  const stage = await fs.mkdtemp(path.join(parent, '.pro-connector-'));
  try {
    const bin = path.join(stage, 'release');
    const tmpZip = path.join(stage, 'connector.zip');
    const buildLog = run(dotnet, ['build', project, '-c', 'Release', '-p:ProTarget=' + target, '-p:ProRoot=' + proRoot,
      '--artifacts-path', path.join(stage, 'artifacts'), '-o', bin, '--disable-build-servers', '--nologo'],
    { DOTNET_CLI_UI_LANGUAGE: 'en-US', DOTNET_NOLOGO: '1' });
    const warnings = Number(/(\d+) Warning\(s\)/.exec(buildLog)?.[1]);
    const errors = Number(/(\d+) Error\(s\)/.exec(buildLog)?.[1]);
    assert(Number.isInteger(warnings) && errors === 0, 'Missing successful compiler summary');
    const entries = JSON.parse(run('powershell.exe', ['-NoProfile', '-NonInteractive', '-EncodedCommand',
      Buffer.from(zipAndValidate, 'utf16le').toString('base64')], {
      PRO_CONNECTOR_BIN: bin, PRO_CONNECTOR_ZIP: tmpZip, PRO_CONNECTOR_XSD: xsd,
    }));
    assert.deepEqual(entries.map(entry => entry.name), files);
    const buffers = await Promise.all(files.map(file => fs.readFile(path.join(bin, path.basename(file)))));
    for (const [index, buffer] of buffers.entries()) {
      assert.equal(entries[index].bytes, buffer.length);
      assert.equal(entries[index].sha256, sha256(buffer));
      for (const hostPath of [root, proRoot, process.env.USERPROFILE, path.isAbsolute(dotnet) ? path.dirname(dotnet) : null].filter(Boolean)) {
        for (const marker of new Set([hostPath, hostPath.replaceAll('\\', '/'), hostPath.replaceAll('/', '\\')])) {
          for (const encoding of ['utf8', 'utf16le']) assert(!buffer.includes(Buffer.from(marker, encoding)), `Host path in ${files[index]}`);
        }
      }
    }
    const desktopVersion = /\bdesktopVersion="([\d.]+)"/.exec(buffers[0].toString('utf8'))?.[1];
    const majorMinor = target === 'net8' ? /^3\.[3-6]\.0$/ : /^3\.(?:[7-9]|[1-9]\d+)\.0$/;
    assert(majorMinor.test(desktopVersion ?? ''), 'Packaged manifest does not match selected SDK target');
    const archive = await fs.readFile(tmpZip);
    const hash = sha256(archive);
    await fs.rename(tmpZip, output);
    assert.equal(sha256(await fs.readFile(output)), hash);
    return { output, target, targetFramework: target === 'net8' ? 'net8.0-windows' : 'net10.0-windows', desktopVersion,
      compile: { exitCode: 0, warnings, errors }, entries, bytes: archive.length, sha256: hash };
  } finally {
    const resolved = await fs.realpath(stage);
    if (path.dirname(resolved) !== parent || !path.basename(resolved).startsWith('.pro-connector-')) throw Error('Unexpected build staging path');
    await fs.rm(resolved, { recursive: true, force: true, maxRetries: 3 });
  }
}

try {
  console.log(JSON.stringify(await build(), null, 2));
} catch (error) {
  console.error(JSON.stringify({ error: error.message, exitCode: error.exitCode ?? 1 }, null, 2));
  process.exitCode = error.exitCode ?? 1;
}

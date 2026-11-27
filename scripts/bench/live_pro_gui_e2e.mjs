import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { Engine } from '../../src/engine.mjs';
import { reviewCartography } from '../../src/core/carto_critic.mjs';
import { bridge } from '../../vendor/arcgis-pro-mcp/bridge.mjs';

const execFileAsync = promisify(execFile);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const RUN_DIR = path.join(ROOT, 'work/live-pro-gui-e2e');
const FIXTURE_DIR = path.join(RUN_DIR, 'fixture');
const OUT_DIR = path.join(RUN_DIR, 'outputs');
const BACKUP_DIR = path.join(RUN_DIR, 'backup');
const STATE_DIR = path.join(RUN_DIR, 'state');

const PRO_EXE = process.env.ARCGIS_PRO_EXE || 'E:/ArcGIS/Pro37/bin/ArcGISPro.exe';
const PRO_PYTHON = process.env.ARCGIS_PRO_PYTHON || 'E:/ArcGIS/Pro37/bin/Python/envs/arcgispro-py3/python.exe';
const NEW_ADDIN = path.join(ROOT, 'work/addin-build/LocalProConnector.esriAddinX');
const USER_ADDIN_DIR = path.join(process.env.USERPROFILE, 'Documents/ArcGIS/AddIns/ArcGISPro/{969AD37B-DF15-46C7-ABF6-A4338D351C58}');
const USER_ADDIN_FILE = path.join(USER_ADDIN_DIR, 'LocalProConnector.esriAddinX');
const BACKUP_ADDIN_FILE = path.join(BACKUP_DIR, 'LocalProConnector.v090.bak');
const argvInit = process.argv.slice(2);
const aprxArgIdx = argvInit.indexOf('--aprx');
const APRX_PATH = aprxArgIdx >= 0 ? path.resolve(argvInit[aprxArgIdx + 1]) : path.join(FIXTURE_DIR, 'hundred_layers.aprx');
const REPORT_PATH = path.join(RUN_DIR, 'live-pro-report.json');

const sha256File = async file => crypto.createHash('sha256').update(await fs.readFile(file)).digest('hex');
const median = values => {
  const s = [...values].sort((a, b) => a - b);
  return s.length ? s[Math.floor(s.length / 2)] : 0;
};
const p95 = values => {
  const s = [...values].sort((a, b) => a - b);
  return s.length ? s[Math.min(s.length - 1, Math.ceil(s.length * 0.95) - 1)] : 0;
};
const round2 = n => Math.round(n * 100) / 100;

async function captureProWindowScreenshot(pid, outPng) {
  const psScript = `
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class WinCap {
  public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc p, IntPtr lParam);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int max);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);
}
"@
$bestHwnd = [IntPtr]::Zero
$bestArea = 0
$bestTitle = ""
[WinCap]::EnumWindows({
  param($h, $l)
  [uint32]$wpid = 0
  [WinCap]::GetWindowThreadProcessId($h, [ref]$wpid) | Out-Null
  if ($wpid -eq ${pid} -and [WinCap]::IsWindowVisible($h)) {
    $sb = New-Object System.Text.StringBuilder 256
    [WinCap]::GetWindowText($h, $sb, 256) | Out-Null
    $title = $sb.ToString()
    if ($title -and $title -notlike "*Shadow*") {
      $r = New-Object WinCap+RECT
      [WinCap]::GetWindowRect($h, [ref]$r) | Out-Null
      $area = [Math]::Max(0, $r.Right - $r.Left) * [Math]::Max(0, $r.Bottom - $r.Top)
      if ($area -gt $bestArea) { $script:bestArea = $area; $script:bestHwnd = $h; $script:bestTitle = $title }
    }
  }
  $true
}, [IntPtr]::Zero) | Out-Null
if ($bestHwnd -eq [IntPtr]::Zero) { throw "No visible ArcGIS Pro window found for pid ${pid}" }
$rect = New-Object WinCap+RECT
[WinCap]::GetWindowRect($bestHwnd, [ref]$rect) | Out-Null
$w = [Math]::Max(1, $rect.Right - $rect.Left)
$h = [Math]::Max(1, $rect.Bottom - $rect.Top)
$bmp = New-Object System.Drawing.Bitmap($w, $h)
$gfx = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $gfx.GetHdc()
$ok = [WinCap]::PrintWindow($bestHwnd, $hdc, 2)
$gfx.ReleaseHdc($hdc)
$bmp.Save("${outPng.replace(/\\/g, '\\\\')}", [System.Drawing.Imaging.ImageFormat]::Png)
$gfx.Dispose()
$bmp.Dispose()
Write-Output "$bestTitle|$w,$h,$ok"
`;
  const { stdout } = await execFileAsync('powershell.exe', ['-NoProfile', '-Command', psScript], { windowsHide: true });
  return stdout.trim();
}

async function run() {
  const argv = process.argv.slice(2);
  const pidFlagIdx = argv.indexOf('--pid');
  const externalPid = pidFlagIdx >= 0 ? Number.parseInt(argv[pidFlagIdx + 1], 10) : null;
  const skipInstallRestore = argv.includes('--no-install-restore');

  await fs.rm(OUT_DIR, { recursive: true, force: true });
  await fs.rm(STATE_DIR, { recursive: true, force: true });
  await fs.mkdir(OUT_DIR, { recursive: true });
  await fs.mkdir(BACKUP_DIR, { recursive: true });
  await fs.mkdir(STATE_DIR, { recursive: true });

  const hadOriginalAddin = !skipInstallRestore && await fs.access(USER_ADDIN_FILE).then(() => true).catch(() => false);
  let originalSha = null;
  if (hadOriginalAddin) {
    await fs.copyFile(USER_ADDIN_FILE, BACKUP_ADDIN_FILE);
    originalSha = await sha256File(BACKUP_ADDIN_FILE);
  }
  const newAddinSha = await sha256File(NEW_ADDIN);

  let proPid = externalPid;
  let engine = null;
  const report = {
    startedUtc: new Date().toISOString(),
    proExe: PRO_EXE,
    aprxPath: APRX_PATH,
    addinBackup: { hadOriginalAddin, originalSha, newAddinSha, restoredVerified: skipInstallRestore ? 'managed_externally' : false },
    checks: {},
  };

  try {
    // 1. Install newly compiled v2.0.0 Add-in temporarily (unless already managed externally)
    if (!skipInstallRestore) {
      await fs.mkdir(USER_ADDIN_DIR, { recursive: true });
      await fs.copyFile(NEW_ADDIN, USER_ADDIN_FILE);
      assert.equal(await sha256File(USER_ADDIN_FILE), newAddinSha, 'New Add-in copy verification failed');
    }

    // 2. Attach to external visible Pro PID or launch via Start-Process -WindowStyle Normal
    const launchT0 = performance.now();
    let pid = externalPid;
    if (!pid) {
      const { stdout: pidOut } = await execFileAsync('powershell.exe', [
        '-NoProfile', '-Command',
        `$p = Start-Process -FilePath '${PRO_EXE.replace(/'/g, "''")}' -ArgumentList '"${APRX_PATH.replace(/"/g, '\\"')}"' -WindowStyle Normal -PassThru; Write-Output $p.Id`,
      ], { windowsHide: true });
      pid = Number.parseInt(pidOut.trim(), 10);
      proPid = pid;
    }
    assert.ok(Number.isInteger(pid) && pid > 0, `Invalid ArcGISPro.exe PID: ${pid}`);

    // Configure local Engine pointing at isolated state & workspace under RUN_DIR
    const configPath = path.join(RUN_DIR, 'config.local.json');
    await fs.writeFile(configPath, JSON.stringify({
      node: process.execPath,
      proPython: PRO_PYTHON,
    }, null, 2));
    engine = new Engine(ROOT, {
      installRoot: ROOT,
      stateDir: STATE_DIR,
      workspaceRoot: RUN_DIR,
      configPath,
      sessions: async () => ({ sessions: [{ processId: pid, mainWindowTitle: 'ArcGIS Pro' }] }),
    });

    // 3. Wait for Add-in v2.0.0 pipe & 100-layer project load (up to 150s)
    let ping = null;
    let initialWorld = null;
    const deadline = Date.now() + 150_000;
    while (Date.now() < deadline) {
      try {
        const discovered = await engine.discover();
        const inst = discovered.instances.find(i => i.processId === pid);
        if (inst?.compatible && inst.protocol === 'arcgis-pro-agent/v2') {
          ping = inst;
          const snap = await bridge(pid, { action: 'get_world_snapshot', requestId: crypto.randomUUID() });
          if (snap.projectPath && snap.layerCount >= 100 && !snap.stale) {
            initialWorld = snap;
            break;
          }
        }
      } catch {
        // Still starting up
      }
      await delay(1000);
    }
    assert.ok(ping, 'Timed out waiting for ArcGIS Pro v2.0.0 Add-in pipe');
    assert.ok(initialWorld, 'Timed out waiting for 100-layer project snapshot');
    const startupSec = round2((performance.now() - launchT0) / 1000);

    // Activate map pane only if MapView.Active is not already LiveProE2EMap
    const mapsRes = await bridge(pid, { action: 'list_maps', requestId: crypto.randomUUID() });
    const mainMap = mapsRes.maps.find(m => m.name === 'LiveProE2EMap') || mapsRes.maps[0];
    assert.ok(mainMap, 'LiveProE2EMap not found');
    if (initialWorld.activeMapUri !== mainMap.uri) {
      const actStart = await engine.executeOperation({
        capabilityId: 'activate_map',
        arguments: { processId: pid, mapUri: mainMap.uri },
        authorizationScope: 'Live Pro 3.7 GUI E2E test',
        operationKey: 'live-e2e-activate-map',
        waitMs: 35000,
      });
      assert.equal(actStart.state, 'completed', JSON.stringify(actStart));
    }

    // Wait for WorldSnapshot to stabilize with activeMapUri
    for (let i = 0; i < 30; i++) {
      const snap = await bridge(pid, { action: 'get_world_snapshot', requestId: crypto.randomUUID() });
      if (snap.activeMapUri === mainMap.uri && !snap.stale) { initialWorld = snap; break; }
      await delay(300);
    }

    report.checks.handshake = {
      pid,
      startupSec,
      protocol: ping.protocol,
      version: ping.version,
      connectorBuild: ping.connectorBuild,
      targetFramework: ping.targetFramework,
      sdkVersion: ping.sdkVersion,
      featureCount: ping.features?.length ?? 0,
      hasAllV2Features: ['four_lane_concurrency', 'resource_etag_events', 'world_snapshot_cache', 'predicate_spatial_query',
        'keyset_pagination', 'batch_cursor_edit', 'chained_edit_operation', 'patch_cim_rfc6902', 'diagnose_locks',
        'layout_extended_authoring', 'export_extended_formats', 'companion_dockpane'].every(f => ping.features?.includes(f)),
      layerCount: initialWorld.layerCount,
    };
    assert.equal(report.checks.handshake.hasAllV2Features, true, 'Missing advertised v2 features');

    // 4. Test A: 100-Layer Context & Snapshot Performance Comparison
    const tFull0 = performance.now();
    const ctxFull = await bridge(pid, { action: 'inspect_context', includeCimDigests: true, requestId: crypto.randomUUID() });
    const fullMs = performance.now() - tFull0;
    const fullBytes = Buffer.byteLength(JSON.stringify(ctxFull), 'utf8');

    const tLite0 = performance.now();
    const ctxLite = await bridge(pid, { action: 'inspect_context', includeCimDigests: false, requestId: crypto.randomUUID() });
    const liteMs = performance.now() - tLite0;
    const liteBytes = Buffer.byteLength(JSON.stringify(ctxLite), 'utf8');

    // Warm cached inspect_context + 5x Lane C get_world_snapshot
    const cachedSamples = [];
    for (let i = 0; i < 5; i++) {
      const t0 = performance.now();
      const res = await bridge(pid, { action: 'inspect_context', mode: 'cached', includeCimDigests: false, requestId: crypto.randomUUID() });
      cachedSamples.push(performance.now() - t0);
      assert.equal(res.state.layers.length, 100);
    }
    const snapSamples = [];
    for (let i = 0; i < 5; i++) {
      const t0 = performance.now();
      const res = await engine.readCapability({ capabilityId: 'get_world_snapshot', arguments: { processId: pid }, authorizationScope: 'Live Pro 3.7 GUI E2E test' });
      snapSamples.push(performance.now() - t0);
      assert.equal(res.result.outputs.layerCount, 100);
    }

    report.checks.hundredLayerContext = {
      layerCount: ctxFull.state.layers.length,
      fullIncludeCimDigestsMs: round2(fullMs),
      fullBytes,
      liteNoCimDigestsMs: round2(liteMs),
      liteBytes,
      cachedModeMedianMs: round2(median(cachedSamples)),
      cachedModeP95Ms: round2(p95(cachedSamples)),
      worldSnapshotLaneCMedianMs: round2(median(snapSamples)),
      worldSnapshotLaneCP95Ms: round2(p95(snapSamples)),
      reductionPctFullToCached: round2((1 - median(cachedSamples) / fullMs) * 100),
    };

    const parcelsLayer = ctxLite.state.layers.find(l => l.identity.name === 'Parcels');
    const layer002 = ctxLite.state.layers.find(l => l.identity.name === 'Layer_002');
    const layer003 = ctxLite.state.layers.find(l => l.identity.name === 'Layer_003');
    assert.ok(parcelsLayer && layer002 && layer003, 'Expected Parcels, Layer_002, Layer_003');

    // 5. Test B: Real Pro 3.7 4-Lane Concurrency (Long GP in GPThread while concurrent Lane C & R reads complete before GP ends)
    const fishnetOut = path.join(OUT_DIR, 'fishnet_stress.shp');
    const gpT0 = performance.now();
    const gpPromise = bridge(pid, {
      action: 'run_gp_generic',
      operationKey: 'live-e2e-gp-fishnet-' + crypto.randomUUID(),
      toolName: 'management.CreateFishnet',
      confirm: true,
      parameters: [
        fishnetOut,
        '500000 3500000',
        '500000 3501000',
        '10',
        '10',
        '80',
        '80',
        '500800 3500800',
        'NO_LABELS',
        '#',
        'POLYGON',
      ],
      requestId: crypto.randomUUID(),
    }).then(res => ({ res, endMs: performance.now() - gpT0 }));

    // Wait 120ms so GP is genuinely executing in Pro GPThread, then launch concurrent Lane C & Lane R calls
    await delay(120);
    const concurrentCalls = await Promise.all([
      (async () => { const s = performance.now(); const r = await bridge(pid, { action: 'ping', requestId: crypto.randomUUID() }); return { action: 'ping', durationMs: round2(performance.now() - s), doneAtGpOffsetMs: round2(performance.now() - gpT0), ok: r.connected === true }; })(),
      (async () => { const s = performance.now(); const r = await bridge(pid, { action: 'get_world_snapshot', requestId: crypto.randomUUID() }); return { action: 'get_world_snapshot', durationMs: round2(performance.now() - s), doneAtGpOffsetMs: round2(performance.now() - gpT0), ok: r.layerCount >= 100 }; })(),
      (async () => { const s = performance.now(); const r = await bridge(pid, { action: 'dockpane_status', requestId: crypto.randomUUID() }); return { action: 'dockpane_status', durationMs: round2(performance.now() - s), doneAtGpOffsetMs: round2(performance.now() - gpT0), ok: typeof r.isPaused === 'boolean' }; })(),
      (async () => { const s = performance.now(); const r = await bridge(pid, { action: 'query_features', layerUri: parcelsLayer.identity.uri, limit: 10, requestId: crypto.randomUUID() }); return { action: 'query_features', durationMs: round2(performance.now() - s), doneAtGpOffsetMs: round2(performance.now() - gpT0), ok: r.returned === 10 }; })(),
      (async () => { const s = performance.now(); const r = await bridge(pid, { action: 'inspect_context', mode: 'cached', includeCimDigests: false, requestId: crypto.randomUUID() }); return { action: 'inspect_context(cached)', durationMs: round2(performance.now() - s), doneAtGpOffsetMs: round2(performance.now() - gpT0), ok: r.state.layers.length >= 100 }; })(),
    ]);
    const gpDone = await gpPromise;
    assert.ok(concurrentCalls.every(c => c.ok), 'One or more concurrent 4-Lane reads failed');
    const finishedBeforeGpEnded = concurrentCalls.filter(c => c.doneAtGpOffsetMs < gpDone.endMs).length;
    report.checks.fourLaneLiveConcurrency = {
      gpTool: 'management.CreateFishnet (80x80=6400 polygons)',
      gpDurationMs: round2(gpDone.endMs),
      concurrentReads: concurrentCalls,
      completedBeforeGpFinished: `${finishedBeforeGpEnded}/${concurrentCalls.length}`,
      allFinishedBeforeGp: finishedBeforeGpEnded === concurrentCalls.length,
    };

    // 6. Test C: Predicate AST + Spatial Filter + Keyset Pagination + 50-Row Batch Edit + Diagnose Locks + Unrelated Layer Zero-False-STALE
    const predPage1 = await engine.readCapability({
      capabilityId: 'query_features',
      authorizationScope: 'Live Pro 3.7 GUI E2E test',
      arguments: {
        processId: pid,
        layerUri: parcelsLayer.identity.uri,
        limit: 5,
        offset: 0,
        afterObjectId: null,
        predicate: {
          op: 'and',
          children: [
            { op: 'in', field: 'ZONE_CODE', values: ['CORE', 'MINING'] },
            { op: 'ge', field: 'SCORE', value: 50 },
          ],
        },
        spatialFilter: {
          envelope: { xmin: 500000, ymin: 3500000, xmax: 500800, ymax: 3500700, wkid: 32650 },
          spatialRelationship: 'intersects',
        },
      },
    });
    assert.equal(predPage1.result.outputs.returned, 5, 'Expected 5 rows on Keyset page 1');
    assert.ok(predPage1.result.outputs.nextAfterObjectId, 'Expected nextAfterObjectId on page 1');

    const predPage2 = await engine.readCapability({
      capabilityId: 'query_features',
      authorizationScope: 'Live Pro 3.7 GUI E2E test',
      arguments: {
        processId: pid,
        layerUri: parcelsLayer.identity.uri,
        limit: 5,
        offset: 0,
        afterObjectId: predPage1.result.outputs.nextAfterObjectId,
        predicate: {
          op: 'and',
          children: [
            { op: 'in', field: 'ZONE_CODE', values: ['CORE', 'MINING'] },
            { op: 'ge', field: 'SCORE', value: 50 },
          ],
        },
        spatialFilter: {
          envelope: { xmin: 500000, ymin: 3500000, xmax: 500800, ymax: 3500700, wkid: 32650 },
          spatialRelationship: 'intersects',
        },
      },
    });
    const ids1 = new Set(predPage1.result.outputs.rows.map(r => r.objectId));
    const ids2 = predPage2.result.outputs.rows.map(r => r.objectId);
    assert.ok(ids2.length > 0 && ids2.every(id => !ids1.has(id)), 'Keyset page 2 must be disjoint from page 1');

    // Enable editing if not already enabled, then run 50-row atomic batch edit (single batch precheck + single batch readback cursor)
    const projStateNow = await bridge(pid, { action: 'get_project_state', requestId: crypto.randomUUID() });
    if (!projStateNow.editingEnabled) {
      const editEnableRes = await engine.executeOperation({
        capabilityId: 'set_editing_enabled',
        arguments: { processId: pid, enabled: true },
        authorizationScope: 'Live E2E batch edit test',
        operationKey: 'live-e2e-enable-editing',
        waitMs: 10000,
      });
      assert.equal(editEnableRes.state, 'completed', JSON.stringify(editEnableRes));
    }

    const batchRowsRes = await bridge(pid, { action: 'query_features', layerUri: parcelsLayer.identity.uri, limit: 50, fields: ['BATCH_TAG'], requestId: crypto.randomUUID() });
    const batchUpdates = batchRowsRes.rows.map(row => ({
      objectId: row.objectId,
      values: { BATCH_TAG: 'v2_batch_cursor_ok' },
      expectedValues: { BATCH_TAG: row.attributes.BATCH_TAG },
    }));
    const batchT0 = performance.now();
    const batchRes = await engine.executeOperation({
      capabilityId: 'edit_feature_batch',
      arguments: { processId: pid, layerUri: parcelsLayer.identity.uri, updates: batchUpdates, confirm: true },
      authorizationScope: 'Live E2E 50-row batch edit',
      operationKey: 'live-e2e-batch-50',
      waitMs: 15000,
    });
    const batchMs = performance.now() - batchT0;
    assert.equal(batchRes.state, 'completed', JSON.stringify(batchRes));
    assert.equal(batchRes.result.outputs.modified, 50);
    assert.equal(batchRes.result.outputs.readbackMatches, true);

    const lockDiag = await engine.readCapability({
      capabilityId: 'diagnose_locks',
      authorizationScope: 'Live Pro 3.7 GUI E2E test',
      arguments: { processId: pid, layerUri: parcelsLayer.identity.uri },
    });
    assert.ok(lockDiag.result.outputs.mapReferences.length >= 100, 'Expected >=100 map references in diagnose_locks');

    // Resource-level ETag precision: mutate Layer_003, verify Parcels ETag stays valid (0 false STALE_ETAG)
    const snapBeforeUnrelated = await bridge(pid, { action: 'get_world_snapshot', requestId: crypto.randomUUID() });
    const parcelsEtagBefore = snapBeforeUnrelated.revisions[parcelsLayer.identity.uri];
    assert.ok(parcelsEtagBefore, 'Parcels ETag missing');
    const hide003 = await engine.executeOperation({
      capabilityId: 'set_visibility',
      arguments: { processId: pid, layerUri: layer003.identity.uri, visible: !layer003.identity.visible },
      authorizationScope: 'Live E2E unrelated layer edit',
      operationKey: 'live-e2e-toggle-003-' + Date.now(),
      waitMs: 10000,
    });
    assert.equal(hide003.state, 'completed');
    await delay(250);
    // Patch Parcels using parcelsEtagBefore — MUST SUCCEED with zero false STALE_ETAG!
    // (In ArcGIS CIM, default transparency 0 may be omitted from JSON until set, so check /name and add/set /transparency=15.)
    const patchAfterUnrelated = await engine.executeOperation({
      capabilityId: 'patch_cim',
      arguments: {
        processId: pid,
        layerUri: parcelsLayer.identity.uri,
        expectedEtags: { [parcelsLayer.identity.uri]: parcelsEtagBefore },
        expectedValues: { '/name': 'Parcels' },
        operations: [{ op: 'add', path: '/transparency', value: 15 }],
        confirm: true,
      },
      authorizationScope: 'Live E2E ETag isolation check',
      operationKey: 'live-e2e-etag-isolation-patch',
      waitMs: 10000,
    });
    assert.equal(patchAfterUnrelated.state, 'completed', JSON.stringify(patchAfterUnrelated));
    const parcelsAfterEtagPatch = JSON.parse((await bridge(pid, { action: 'get_cim', layerUri: parcelsLayer.identity.uri, requestId: crypto.randomUUID() })).cimJson);
    assert.equal(parcelsAfterEtagPatch.transparency, 15, 'Expected transparency=15 after ETag-isolated patch_cim');

    report.checks.queryBatchLockEtag = {
      predicateSpatialPage1: predPage1.result.outputs.returned,
      predicateSpatialPage2: predPage2.result.outputs.returned,
      keysetDisjoint: true,
      batch50RowsMs: round2(batchMs),
      batchReadbackMatches: batchRes.result.outputs.readbackMatches,
      diagnoseLocksGdb: lockDiag.result.outputs.geodatabasePath,
      diagnoseLocksFileCount: lockDiag.result.outputs.locks.length,
      diagnoseLocksMapRefs: lockDiag.result.outputs.mapReferences.length,
      diagnoseLocksFindings: lockDiag.result.outputs.findings.map(f => f.code),
      unrelatedLayerEditZeroFalseStaleEtag: true,
    };

    // 7. Test D: Native WPF DockPane Show + Human Pause Gate + Cross-Field Merge + Same-Field CIM_CONFLICT
    await engine.executeOperation({
      capabilityId: 'dockpane_control',
      arguments: { processId: pid, command: 'show' },
      authorizationScope: 'Live E2E open DockPane',
      operationKey: 'live-e2e-dock-show',
      waitMs: 10000,
    });
    await engine.executeOperation({
      capabilityId: 'dockpane_control',
      arguments: { processId: pid, command: 'publish_plan', summary: 'Live Pro 3.7 E2E: Parcels cartography & A4 atlas layout' },
      authorizationScope: 'Live E2E publish plan to DockPane',
      operationKey: 'live-e2e-dock-plan',
      waitMs: 10000,
    });
    let dockShown = null;
    for (let i = 0; i < 20; i++) {
      dockShown = (await engine.readCapability({ capabilityId: 'dockpane_status', authorizationScope: 'Live Pro 3.7 GUI E2E test', arguments: { processId: pid } })).result.outputs;
      if (dockShown.isVisible) break;
      await delay(250);
    }
    assert.equal(dockShown.isVisible, true, 'Agent Companion WPF DockPane did not become visible in Pro 3.7');

    // Pause agent writes via DockPane
    await engine.executeOperation({
      capabilityId: 'dockpane_control',
      arguments: { processId: pid, command: 'pause', reason: 'Human reviewing Parcels symbology in Pro' },
      authorizationScope: 'Live E2E pause in DockPane',
      operationKey: 'live-e2e-dock-pause',
      waitMs: 10000,
    });

    // Attempt write while paused -> MUST be rejected with HUMAN_PAUSED_IN_DOCKPANE
    let pausedError = null;
    try {
      await bridge(pid, {
        action: 'set_transparency',
        layerUri: parcelsLayer.identity.uri,
        transparency: 55,
        requestId: crypto.randomUUID(),
      });
    } catch (err) {
      pausedError = err.message;
    }
    assert.match(pausedError || '', /HUMAN_PAUSED_IN_DOCKPANE/, `Expected HUMAN_PAUSED_IN_DOCKPANE, got: ${pausedError}`);

    // Resume writes
    await engine.executeOperation({
      capabilityId: 'dockpane_control',
      arguments: { processId: pid, command: 'resume' },
      authorizationScope: 'Live E2E resume in DockPane',
      operationKey: 'live-e2e-dock-resume',
      waitMs: 10000,
    });

    // Simulate human changing /transparency to 40 in Pro
    const humanEdit = await bridge(pid, {
      action: 'set_transparency',
      layerUri: parcelsLayer.identity.uri,
      transparency: 40,
      requestId: crypto.randomUUID(),
    });
    assert.equal(humanEdit.transparency, 40);

    // Different-field patch (/description) while preserving human /transparency=40 -> MUST SUCCEED
    const diffFieldPatch = await engine.executeOperation({
      capabilityId: 'patch_cim',
      arguments: {
        processId: pid,
        layerUri: parcelsLayer.identity.uri,
        expectedValues: { '/name': 'Parcels' },
        operations: [{ op: 'add', path: '/description', value: 'Agent non-conflicting metadata update' }],
        confirm: true,
      },
      authorizationScope: 'Live E2E cross-field merge',
      operationKey: 'live-e2e-diff-field-patch',
      waitMs: 10000,
    });
    assert.equal(diffFieldPatch.state, 'completed', JSON.stringify(diffFieldPatch));
    const afterDiffCim = JSON.parse((await bridge(pid, { action: 'get_cim', layerUri: parcelsLayer.identity.uri, requestId: crypto.randomUUID() })).cimJson);
    assert.equal(afterDiffCim.transparency, 40, 'Human transparency edit must be preserved after different-field CIM patch');
    assert.equal(afterDiffCim.description, 'Agent non-conflicting metadata update');

    // Same-field conflict (/transparency expected 15, actual 40) -> MUST fail with CIM_CONFLICT & show in DockPane conflicts
    let conflictError = null;
    try {
      await bridge(pid, {
        action: 'patch_cim',
        layerUri: parcelsLayer.identity.uri,
        expectedValues: { '/transparency': 15 },
        operations: [{ op: 'replace', path: '/transparency', value: 60 }],
        confirm: true,
        operationKey: 'live-e2e-same-field-conflict',
        requestId: crypto.randomUUID(),
      });
    } catch (err) {
      conflictError = err.message;
    }
    assert.match(conflictError || '', /CIM_CONFLICT/, `Expected CIM_CONFLICT, got: ${conflictError}`);

    const dockAfterConflict = (await engine.readCapability({ capabilityId: 'dockpane_status', authorizationScope: 'Live Pro 3.7 GUI E2E test', arguments: { processId: pid } })).result.outputs;
    assert.ok(dockAfterConflict.conflicts.length >= 1, 'DockPane conflicts list must record CIM_CONFLICT');

    // Zoom to Parcels and capture real Pro 3.7 window screenshot showing Map + Agent Companion WPF DockPane
    await bridge(pid, { action: 'zoom_to', target: 'layer', layerUri: parcelsLayer.identity.uri, requestId: crypto.randomUUID() });
    await delay(1000);
    const proScreenshot = path.join(OUT_DIR, 'pro-dockpane-live.png');
    let screenshotMeta = null;
    try {
      screenshotMeta = await captureProWindowScreenshot(pid, proScreenshot);
    } catch (err) {
      screenshotMeta = 'capture_error: ' + err.message;
    }

    report.checks.dockPaneAndHumanCoop = {
      dockPaneVisible: dockShown.isVisible,
      pauseGateRejected: pausedError,
      differentFieldPatchPreservedHumanEdit: afterDiffCim.transparency === 40 && afterDiffCim.description === 'Agent non-conflicting metadata update',
      sameFieldConflictDetected: conflictError,
      dockPaneConflictCount: dockAfterConflict.conflicts.length,
      proWindowScreenshot: proScreenshot,
      screenshotMeta,
    };

    // 8. Test E: Extended Layout Authoring + Publication PDF / PNG / Preview Export + CartoCritic + Independent Readback
    // Style Parcels with graduated colors first so the rendered map is vivid and thematic
    await engine.executeOperation({
      capabilityId: 'set_graduated_renderer',
      arguments: {
        processId: pid,
        layerUri: parcelsLayer.identity.uri,
        field: 'SCORE',
        classes: 5,
        method: 'Quantile',
        startColor: '#EFF3FF',
        endColor: '#08519C',
      },
      authorizationScope: 'Live E2E thematic symbology',
      operationKey: 'live-e2e-symbology',
      waitMs: 10000,
    });

    const layoutName = 'LiveE2EAtlas_' + String(Date.now()).slice(-6);
    const layoutRes = await engine.executeOperation({
      capabilityId: 'create_layout',
      arguments: { processId: pid, name: layoutName, width: 297, height: 210, pageUnits: 'millimeters', confirm: true },
      authorizationScope: 'Live E2E layout',
      operationKey: 'live-e2e-create-layout-' + layoutName,
      waitMs: 10000,
    });
    assert.equal(layoutRes.state, 'completed', JSON.stringify(layoutRes));
    const layoutUri = layoutRes.result.outputs.uri;

    const layoutSteps = [
      ['layout_add_map_frame', { layoutUri, name: 'MainMapFrame', mapUri: mainMap.uri, envelope: { xmin: 10, ymin: 20, xmax: 212, ymax: 184 }, cameraExtent: { xmin: 499940, ymin: 3499940, xmax: 501260, ymax: 3501060, wkid: 32650 }, confirm: true }],
      ['layout_add_text', { layoutUri, name: 'MapTitle', text: 'ArcGIS Pro 3.7 Live E2E Thematic Atlas (Parcels)', envelope: { xmin: 10, ymin: 188, xmax: 287, ymax: 202 }, fontName: 'Segoe UI', fontSize: 16, fontStyle: 'Bold', color: '#1B365D', horizontalAlignment: 'Center', confirm: true }],
      ['layout_add_text', { layoutUri, name: 'FooterNote', text: 'CRS: WGS 1984 UTM Zone 50N (EPSG:32650) | Layout: <dyn type="layout" property="name"/>', envelope: { xmin: 10, ymin: 8, xmax: 212, ymax: 16 }, fontName: 'Segoe UI', fontSize: 9, fontStyle: 'Regular', color: '#333333', horizontalAlignment: 'Left', confirm: true }],
      ['layout_add_legend', { layoutUri, name: 'MainLegend', mapFrameName: 'MainMapFrame', layerUris: [parcelsLayer.identity.uri], envelope: { xmin: 218, ymin: 120, xmax: 287, ymax: 184 }, confirm: true }],
      ['layout_add_scale_bar', { layoutUri, name: 'MainScaleBar', mapFrameName: 'MainMapFrame', envelope: { xmin: 218, ymin: 94, xmax: 287, ymax: 112 }, confirm: true }],
      ['layout_add_north_arrow', { layoutUri, name: 'MainNorthArrow', mapFrameName: 'MainMapFrame', envelope: { xmin: 242, ymin: 64, xmax: 263, ymax: 88 }, confirm: true }],
      ['layout_add_table_frame', { layoutUri, name: 'ParcelsTable', mapFrameName: 'MainMapFrame', layerUri: parcelsLayer.identity.uri, fields: ['ZONE_CODE', 'SCORE', 'STATUS'], envelope: { xmin: 218, ymin: 8, xmax: 287, ymax: 58 }, confirm: true }],
    ];
    async function execOpWait(req, maxExtraMs = 60000) {
      let res = await engine.executeOperation(req);
      const waitEnd = Date.now() + maxExtraMs;
      while (res.completedWithinWait === false && ['queued', 'running', 'cancel_requested'].includes(res.state) && Date.now() < waitEnd) {
        await delay(250);
        res = engine.get(res.jobId);
      }
      return res;
    }

    for (const [cap, args] of layoutSteps) {
      const r = await execOpWait({
        capabilityId: cap,
        arguments: { processId: pid, ...args },
        authorizationScope: 'Live E2E layout authoring',
        operationKey: 'live-e2e-' + cap + '-' + args.name + '-' + Date.now(),
        waitMs: 45000,
      }, 60000);
      assert.equal(r.state, 'completed', `${cap} failed: ${JSON.stringify(r)}`);
    }

    const listedElements = (await engine.readCapability({ capabilityId: 'list_layout_elements', authorizationScope: 'Live Pro 3.7 GUI E2E test', arguments: { processId: pid, layoutUri } })).result.outputs;
    assert.equal(listedElements.elements.length, 7, 'Expected all 7 authored layout elements');

    // Run deterministic CartoCritic directly on the real Pro-returned layout geometry!
    const criticResult = reviewCartography({
      template: 'thematic_statistical_atlas',
      purpose: 'publication_atlas',
      page: { width: 297, height: 210, units: 'millimeters' },
      crs: 'EPSG:32650',
      scale: { mode: 'fit_to_extent' },
      export: { requireEmbeddedFonts: true, requiresVector: true, minimumRasterDpi: 150 },
      elements: listedElements.elements.map(el => ({
        id: el.name,
        type: el.name === 'MainMapFrame' ? 'map_frame'
          : el.name === 'MainLegend' ? 'legend'
          : el.name === 'MainScaleBar' ? 'scale_bar'
          : el.name === 'MainNorthArrow' ? 'north_arrow'
          : el.name === 'ParcelsTable' ? 'table'
          : el.name === 'FooterNote' ? 'crs_statement' : 'title',
        bbox: {
          x: el.envelope.xmin,
          y: el.envelope.ymin,
          width: el.envelope.xmax - el.envelope.xmin,
          height: el.envelope.ymax - el.envelope.ymin,
        },
        ...(el.text ? { text: el.text } : {}),
        ...(el.fontSize ? { fontSizePt: el.fontSize } : {}),
        ...(el.name === 'MainLegend' ? { mapFrame: 'MainMapFrame', entries: [{ layer: 'Parcels' }] } : {}),
        ...(['MainScaleBar', 'MainNorthArrow', 'ParcelsTable'].includes(el.name) ? { mapFrame: 'MainMapFrame' } : {}),
      })),
      layers: [{ id: 'Parcels', visible: true, legendRequired: true, role: 'data', mapFrame: 'MainMapFrame', kind: 'vector', classes: [] }],
    });

    // Export Publication PDF (embedded fonts + vector compression + GeoPDF), PNG (150 DPI), and fast JPEG Preview
    const pdfOut = path.join(OUT_DIR, 'live-atlas-publication.pdf');
    const pngOut = path.join(OUT_DIR, 'live-atlas-150dpi.png');
    const previewOut = path.join(OUT_DIR, 'live-atlas-preview.jpg');

    const expPdf = await execOpWait({
      capabilityId: 'export_layout',
      arguments: { processId: pid, layoutUri, outputPath: pdfOut, format: 'pdf', dpi: 200, embedFonts: true, compressVectorGraphics: true, geoRefInfo: true, layersAndAttributes: 'LayersOnly' },
      authorizationScope: 'Live E2E export PDF',
      operationKey: 'live-e2e-export-pdf-' + Date.now(),
      waitMs: 45000,
    }, 90000);
    assert.equal(expPdf.state, 'completed', JSON.stringify(expPdf));

    const expPng = await execOpWait({
      capabilityId: 'export_layout',
      arguments: { processId: pid, layoutUri, outputPath: pngOut, format: 'png', dpi: 150 },
      authorizationScope: 'Live E2E export PNG',
      operationKey: 'live-e2e-export-png-' + Date.now(),
      waitMs: 45000,
    }, 90000);
    assert.equal(expPng.state, 'completed', JSON.stringify(expPng));

    const expPreview = await execOpWait({
      capabilityId: 'export_layout',
      arguments: { processId: pid, layoutUri, outputPath: previewOut, format: 'jpeg', dpi: 96, preview: true },
      authorizationScope: 'Live E2E export preview JPEG',
      operationKey: 'live-e2e-export-preview-' + Date.now(),
      waitMs: 30000,
    }, 60000);
    assert.equal(expPreview.state, 'completed', JSON.stringify(expPreview));

    // Independent Python verification of exported PDF / PNG / JPEG / Window Screenshot
    const { stdout: verifyOut } = await execFileAsync(PRO_PYTHON, [
      path.join(ROOT, 'scripts/bench/verify_live_exports.py'),
      pdfOut, pngOut, previewOut, proScreenshot,
    ], { windowsHide: true });
    const exportAudit = JSON.parse(verifyOut);
    assert.equal(exportAudit.pdf.validPdf, true, 'Invalid exported PDF');
    assert.equal(exportAudit.pdf.hasEmbeddedFonts, true, 'PDF missing embedded fonts');
    assert.equal(exportAudit.pdf.hasGeoRefMetadata, true, 'PDF missing GeoPDF spatial reference');
    assert.equal(exportAudit.layoutPng.nonBlank, true, 'Exported layout PNG appears blank');
    assert.equal(exportAudit.previewJpeg.nonBlank, true, 'Exported preview JPEG appears blank');

    report.checks.layoutExportAndCritic = {
      authoredElements: listedElements.elements.map(e => ({ name: e.name, type: e.type })),
      cartoCriticPassed: criticResult.passed,
      cartoCriticFindingCount: criticResult.findings.length,
      exportAudit,
    };

    report.finishedUtc = new Date().toISOString();
    report.passed = true;
  } finally {
    if (engine) {
      try { await engine.close(); } catch { /* ignore running-job close guard during failure teardown */ }
    }
    if (!externalPid && proPid) {
      try {
        await execFileAsync('taskkill', ['/PID', String(proPid), '/T', '/F'], { windowsHide: true });
      } catch { /* process may have already exited */ }
      await delay(2000);
    }
    // Always restore original v0.9.0 Add-in and verify exact SHA-256 match
    if (!skipInstallRestore && hadOriginalAddin) {
      for (let attempt = 0; attempt < 5; attempt++) {
        try {
          await fs.copyFile(BACKUP_ADDIN_FILE, USER_ADDIN_FILE);
          break;
        } catch {
          await delay(1000);
        }
      }
      const restoredSha = await sha256File(USER_ADDIN_FILE);
      report.addinBackup.restoredSha = restoredSha;
      report.addinBackup.restoredVerified = restoredSha === originalSha;
      if (restoredSha !== originalSha) {
        throw new Error(`CRITICAL: Failed to restore original Add-in! expected=${originalSha} actual=${restoredSha}`);
      }
    }
    await fs.writeFile(REPORT_PATH, JSON.stringify(report, null, 2));
  }
  console.log(JSON.stringify(report, null, 2));
}

run().catch(err => {
  console.error(err);
  process.exitCode = 1;
});

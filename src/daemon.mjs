import net from 'node:net';
import fs from 'node:fs/promises';
import path from 'node:path';
import { Engine, supportedProtocols, ArtifactStore, compactPayload, inlineBudget, exportDiagnosticsBundle, recentTraces } from './engine.mjs';
import { resolveRuntimePaths, ROOT } from './client.mjs';

const paths = resolveRuntimePaths(ROOT);
const artifacts = new ArtifactStore(paths.stateDir);
const inlineBudgetBytes = inlineBudget();
await fs.mkdir(path.join(paths.stateDir, 'receipts'), { recursive: true });
// Windows named-pipe binding is exclusive and the OS releases it on process exit.
// Claim it before opening/recovering the job database. Legacy daemon.lock files
// are no longer ownership evidence and are left untouched, including corrupt ones.
let engine;

async function dispatch(action, a) {
  let result;
  switch (action) {
    case 'status': result = { pid: process.pid, activeJobs: [...engine.active.keys()], queued: engine.queuedCount(), protocol: supportedProtocols[0], supportedProtocols,
      stateDir: paths.stateDir, installRoot: paths.installRoot, workspaceRoot: paths.workspaceRoot,
      configPath: paths.configPath, mcpProtocol: '2026-07-28' }; break;
    case 'capability_catalog': result = engine.capabilityCatalog(); break;
    case 'discover_instances': result = await engine.discover(); break;
    case 'inspect_context': result = await engine.context(a); break;
    case 'search_capabilities': result = engine.search(a.query, a.limit); break;
    case 'describe_capability': result = await engine.describe(a.capabilityId); break;
    case 'diagnose_error': result = engine.diagnose(a); break;
    case 'explain_plan': case 'carto_critic_review':
    case 'plan_project_diff': case 'detect_project_drift': case 'build_project_apply_plan': case 'diagnose_map_drawing':
      result = await engine.localAnalysis(action, a); break;
    case 'prepare_operation': result = await engine.prepare(a); break;
    case 'restore_operation': result = await engine.restore(a); break;
    case 'start_job': case 'execute_workflow': result = engine.start(a); break;
    case 'get_job': case 'inspect_artifacts': result = engine.get(a.jobId); break;
    case 'get_job_progress': result = await engine.progress(a.jobId,a.afterSequence,a.limit); break;
    case 'read_capability': result = await engine.readCapability(a); break;
    case 'execute_operation': result = await engine.executeOperation(a); break;
    case 'execute_gis_code': result = await engine.executeGisCode(a); break;
    case 'operation_wait_state': result = engine.journal.operationState(a.operationKey); break;
    case 'cancel_job': result = await engine.cancel(a.jobId); break;
    case 'reconcile_outcome': result = engine.reconcileOutcome(a); break;
    case 'lookup_operation': result = engine.lookupOperation(a.operationKey); break;
    case 'telemetry_recent': result = recentTraces(paths.stateDir); break;
    case 'export_diagnostics_bundle':
      result = await exportDiagnosticsBundle({ stateDir: paths.stateDir, configPath: paths.configPath, jobId: a.jobId }); break;
    case 'shutdown':
      if (engine.active.size || engine.pendingStarts.size || engine.queuedCount()) throw new Error('Jobs remain active/queued; wait or cancel before shutdown');
      server.close(); await engine.close(); result = { stopped: true };
      break;
    default: throw new Error('Unknown companion action');
  }
  return result;
}

const server = net.createServer(socket => {
  socket.setEncoding('utf8'); let buffer = ''; let handled = false;
  socket.on('error', () => {});
  socket.on('data', async chunk => {
    if (handled) return; buffer += chunk;
    if (buffer.length > 2 * 1024 * 1024) { handled = true; socket.destroy(); return; }
    const end = buffer.indexOf('\n'); if (end < 0) return; handled = true;
    let request;
    try {
      request = JSON.parse(buffer.slice(0, end));
      const formatted = request.action === 'mcp_tool' || request.action === 'mcp_resource';
      const action = formatted ? request.args.action : request.action;
      const a = (formatted ? request.args.input : request.args) ?? {};
      const run = () => dispatch(action, a);
      let result = ['status', 'shutdown', 'operation_wait_state', 'telemetry_recent'].includes(action)
        ? await run()
        : await engine.telemetry.run('daemon.dispatch', { parent: request.args?.traceparent ?? null, kind: 2,
          jobId: a.jobId, attributes: { 'arcgis.action': action } }, async span => {
          const value = await run();
          const id = value?.jobId ?? value?.readId ?? (action === 'start_job' ? value?.id : undefined);
          if (id) span.bindJob(id);
          return value;
        });
      if (formatted) {
        const codeAct = action === 'execute_gis_code' ? result?.result?.outputs : null;
        result = await compactPayload(action, result ?? { found: false }, artifacts, inlineBudgetBytes);
        if (codeAct && result.artifactHandle) result.summary = codeAct.summary;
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

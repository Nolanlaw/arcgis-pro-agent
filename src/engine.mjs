import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { bridge, connectorLane } from '../vendor/arcgis-pro-mcp/bridge.mjs';
import { listSessions } from '../vendor/arcgis-pro-mcp/server.mjs';
import {UIAClient} from './uia_client.mjs';
import { admitGpPaths, gpRequestSchema, isGpQuery, prepareGp } from './gp_contract.mjs';
import { CapabilityRegistry } from './core/capability_registry.mjs';
import { JournalStore, notStarted, unknownOutcome } from './core/journal_store.mjs';
import { negotiateConnectorHandshake, requireConnectorFeatures } from './core/protocol.mjs';
import { WorkerSupervisor } from './core/worker_supervisor.mjs';
import { datasetContainerPath, loadMounts } from './core/mounts.mjs';
import { evidencePolicy, evidenceReceipt, fileSha256, fingerprintInputs } from './core/evidence_tiers.mjs';
import { assessSemanticsTransfer } from './core/semantics_contract.mjs';
import { compileGpArguments, gpToolKey } from './core/named_gp_params.mjs';
import { SemanticSearch } from './core/semantic_search.mjs';
import { diagnoseError, RootCauseCircuitBreaker } from './core/error_diagnostics.mjs';
import { CamelSandbox } from './core/camel_sandbox.mjs';
import { compileCartographyPlan } from './core/cartography_dsl.mjs';
import { reviewCartography } from './core/carto_critic.mjs';
import { diffCim, mergeCimChanges } from './core/cim_diff.mjs';
import { compileRftFusion } from './core/rft_fusion.mjs';
import { explainSpatialPlan, validateSpatialEnvelope } from './core/spatial_explain.mjs';
import { applyProjectPlan, buildApplyPlan, detectProjectDrift, diagnoseMapDrawing, planProjectDiff } from './core/project_diff.mjs';
import { auditGeoreferencing, compileCimChartContract, filterBimElements, filterLasPoints, profileNumericField } from './core/domain_contracts.mjs';
import { TraceRecorder } from './core/telemetry.mjs';

export { supportedProtocols } from './core/protocol.mjs';
export { ArtifactStore } from './core/artifact_store.mjs';
export { compactPayload, inlineBudget } from './mcp_result.mjs';
export { exportDiagnosticsBundle, recentTraces } from './core/telemetry.mjs';

export const canonical = value => JSON.stringify(value, (_, v) => v && !Array.isArray(v) && typeof v === 'object' ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b))) : v);
const digest = value => crypto.createHash('sha256').update(canonical(value)).digest('hex');
const now = () => new Date().toISOString();
const terminal = new Set(['completed', 'failed', 'cancelled', 'outcome_unknown']);
const frozenFileTransfers = new Set(['worker.reproject', 'worker.schema_clone', 'worker.workflow',
  'worker.topology_audit', 'worker.gp', 'worker.open_geo_export', 'run_gp_generic', 'run_geoprocessing', 'export_features']);
const nativeDataWrites = new Set(['save_edits', 'edit_feature_batch', 'create_feature', 'update_attributes']);
const aclInputKeys = ['inputPath', 'resultPath'];
const stagedWriteKeys = ['outputPath', 'reportPath', 'expectedOutputPath'];
const executeFile = promisify(execFile);
class CancelledBeforeDispatch extends Error {}
class SpatialWorkflowBlocked extends Error {}
export class Engine {
  constructor(root, options = {}) {
    const { invoke = bridge, sessions = listSessions, recover = true, uia } = options;
    this.installRoot = path.resolve(options.installRoot ?? root);
    this.root = this.workspaceRoot = path.resolve(options.workspaceRoot ?? root);
    this.stateDir = path.resolve(options.stateDir ?? path.join(path.resolve(root), 'state'));
    this.configPath = path.resolve(this.installRoot, options.configPath ?? 'config.local.json');
    this.telemetry = new TraceRecorder(this.stateDir);
    this.invoke = (pid, request) => this.telemetry.run('pro.pipe', { kind: 3, attributes: { 'arcgis.action': request.action } },
      () => invoke.call(this, pid, request));
    this.sessions = sessions;
    this.uia = uia ?? new UIAClient(this.installRoot);
    this.active = new Map(); this.pumping = false;
    this.pendingStarts = new Map();
    this.mounts = loadMounts({ ...this, mounts: options.mounts, config: options.config });
    this.capabilities = options.capabilityRegistry ?? new CapabilityRegistry();
    this.gpMetadata = new Map();
    this.diagnosticCircuit = new RootCauseCircuitBreaker(options.diagnostics);
    this.previousDiagnostics = new Map();
    this.journal = new JournalStore(this.stateDir, {
      // DockPane commands update the control plane and never take a project lock.
      workspaceRoot: this.workspaceRoot, recover, isReadOnly: (id, args) => connectorLane(id) === 'C' || this.capabilities.isReadOnly(id, args),
      diagnoseFailure: (op, result) => this.annotateDiagnostics(op, result),
    });
    this.db = this.journal.db;
    this.workerSupervisor = new WorkerSupervisor(this, options.workerPool);
    this.codeAct = new CamelSandbox(this, { ...options.config?.codeAct, ...options.codeAct });
    this.restoreCatalog();
    setImmediate(() => this.pump());
  }
  withTx(fn) { return this.journal.withTx(fn); }
  recoverInterruptedJobs() { return this.journal.recoverInterruptedJobs(); }
  restoreQuarantines(releasedKeys) { return this.journal.restoreQuarantines(releasedKeys); }
  quarantineResources(job, keys, reason) { return this.journal.quarantineResources(job, keys, reason); }
  catalogSource() {
    const config = JSON.parse(fsSync.readFileSync(this.configPath, 'utf8'));
    if (typeof config.proPython !== 'string' || !path.isAbsolute(config.proPython)) throw new Error('Configured Pro Python path required');
    const python = fsSync.realpathSync(config.proPython);
    const locations = [python];
    for (let parent = path.dirname(python); path.dirname(parent) !== parent; parent = path.dirname(parent)) {
      if (path.basename(parent).toLowerCase() === 'bin') {
        locations.push(path.join(parent, 'ArcGIS.Core.dll'), path.join(path.dirname(parent), 'Resources', 'ArcToolbox', 'Toolboxes'));
        break;
      }
    }
    const entries = locations.map(location => {
      try {
        const stat = fsSync.statSync(location);
        return stat.isDirectory() ? { path: location, entries: fsSync.readdirSync(location).sort().map(name => {
          const item = fsSync.statSync(path.join(location, name)); return [name, item.size, item.mtimeMs];
        }) } : { path: location, size: stat.size, mtimeMs: stat.mtimeMs };
      } catch (error) { if (error.code === 'ENOENT') return { path: location, missing: true }; throw error; }
    });
    return digest(entries);
  }
  restoreCatalog() {
    this.catalog = null; this.catalogStatus = { state: 'missing', reason: 'Run worker.catalog to discover installed tools' };
    try {
      const cached = JSON.parse(fsSync.readFileSync(path.join(this.stateDir, 'catalog.json'), 'utf8'));
      if (cached.schemaVersion !== 1 || !Array.isArray(cached.value?.tools) || !cached.value.tools.every(t => typeof t === 'string')) throw new Error('Unsupported or malformed catalog cache');
      if (cached.source !== this.catalogSource()) { this.catalogStatus = { state: 'stale', reason: 'Pro interpreter or installed toolbox signature changed; refresh worker.catalog' }; return; }
      this.catalog = cached.value; this.catalogStatus = { state: 'loaded', discoveredAt: cached.discoveredAt };
    } catch (error) { if (error.code !== 'ENOENT') this.catalogStatus = { state: 'invalid', reason: error.message }; }
  }
  async persistCatalog(value) {
    this.catalog = value; this.catalogStatus = { state: 'live', discoveredAt: now() };
    this.gpMetadata.clear();
    try {
      const envelope = { schemaVersion: 1, source: this.catalogSource(), discoveredAt: this.catalogStatus.discoveredAt, value };
      const target = path.join(this.stateDir, 'catalog.json');
      const temporary = `${target}.${crypto.randomUUID()}.tmp`;
      try { await fs.writeFile(temporary, JSON.stringify(envelope), { flag: 'wx' }); await fs.rename(temporary, target); }
      finally { await fs.unlink(temporary).catch(error => { if (error.code !== 'ENOENT') throw error; }); }
    } catch (error) { this.catalogStatus = { ...this.catalogStatus, persistence: 'unavailable', reason: error.message }; }
  }
  decode(row) { return this.journal.decode(row); }
  get(id) { return this.journal.get(id); }
  lookupOperation(operationKey) { return this.journal.lookupOperation(operationKey); }
  queuedCount() { return this.journal.queuedCount(); }
  async progress(id, afterSequence = 0, limit = 100) {
    const job = this.get(id);
    const operation = this.journal.operationFor(job);
    if (operation.capabilityId === 'execute_gis_code') {
      const events = this.db.prepare("SELECT sequence, state, at, detail FROM events WHERE job_id=? AND sequence>? AND state IN ('codeact_step','codeact_gp_dispatch') ORDER BY sequence LIMIT ?")
        .all(id, afterSequence, Math.max(1, Math.min(500, limit)))
        .map(({ detail, ...event }) => ({ ...event, detail: JSON.parse(detail) }));
      return { jobId: id, state: job.state, nativeProgress: false, events };
    }
    if(['task_import','task_export','presentation_export','knowledge_create','knowledge_link_chart','exploration_create','exploration_remove','parcel_record_create','parcel_activate_record','parcel_build','animation_create','animation_keyframe','animation_remove_keyframe','animation_view_filter','animation_export'].includes(operation.capabilityId)) {
      const c=operation.context;
      const live=await this.invoke(operation.args.processId,{action:'get_ui_result',uiOperationKey:job.operation_key,requestId:crypto.randomUUID(),expectedInstance:c.state.instanceHandle,expectedProject:c.state.projectPath});
      if(live._bridge?.instanceHandle!==c.state.instanceHandle)throw Error('Native instance identity mismatch');
      return {jobId:id,state:job.state,nativeProgress:true,nativeOperation:live};
    }
    if (operation.capabilityId !== 'run_gp_generic') return { jobId:id,state:job.state,nativeProgress:false,note:'This operation reports durable job state; no native GP callback is attached.' };
    const context = operation.context;
    const live = await this.invoke(operation.args.processId, {action:'get_operation_events',operationKey:job.operation_key,afterSequence,limit,
      requestId:crypto.randomUUID(),expectedInstance:context.state.instanceHandle,expectedProject:context.state.projectPath});
    if (live._bridge?.instanceHandle !== context.state.instanceHandle) throw new Error('Native instance identity mismatch');
    this.journal.recordProgress(id, live.events);
    return {jobId:id,state:job.state,nativeProgress:true,...live};
  }
  recordEvent(id, state, detail, time) { return this.journal.recordEvent(id, state, detail, time); }
  change(id, state, result, time) { return this.journal.change(id, state, result, time); }
  async discover() {
    const { sessions } = await this.sessions();
    return { instances: await Promise.all(sessions.map(async s => {
      try { const ping = await this.invoke(s.processId, { action: 'ping', requestId: crypto.randomUUID() });
        return { ...s, ...ping, compatible: negotiateConnectorHandshake(ping).compatible };
      } catch (e) { return { ...s, compatible: false, error: e.message }; }
    })) };
  }
  async connect(processId) {
    if (!Number.isSafeInteger(processId) || processId <= 0) throw new Error('Explicit processId required');
    const ping = await this.invoke(processId, { action: 'ping', requestId: crypto.randomUUID() });
    const negotiated = negotiateConnectorHandshake(ping);
    if (!negotiated.compatible) throw new Error('Incompatible software/add-in protocol; do not mutate');
    return { ping, connector: negotiated.connector };
  }
  async context(args, connection) {
    const { connector } = connection ?? await this.connect(args.processId);
    requireConnectorFeatures(connector, 'inspect_context', args);
    const observed = await this.invoke(args.processId, { ...args, action: 'inspect_context', requestId: crypto.randomUUID() });
    return { ...observed, connector };
  }
  search(query = '', limit = 12) {
    limit = Math.max(1, Math.min(30, limit));
    const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    const catalog = this.catalog;
    this.semanticSearch ??= new SemanticSearch();
    if (this.searchCatalog !== catalog || this.searchRegistrySize !== this.capabilities.size) {
      this.semanticSearch.index(this.capabilities.searchEntries(), catalog?.tools ?? null);
      this.searchCatalog = catalog;
      this.searchRegistrySize = this.capabilities.size;
    }
    const ranked = this.semanticSearch.search(query);
    const legacyCapabilities = this.capabilities.search(terms, limit);
    const capabilityMatches = ranked.filter(item => item.kind === 'capability' || item.kind === 'recipe')
      .filter(item => this.capabilities.get(item.id)?.searchable !== false)
      .map(({ id, description }) => {
        const entry = this.capabilities.get(id);
        return { id, description, ...(entry.native ? { readOnly: entry.readOnly } : {}),
          ...(entry.recipe && { recipe: entry.recipe }), implemented: true };
      });
    const matches = [...new Map([...legacyCapabilities, ...capabilityMatches].map(item => [item.id, item])).values()].slice(0, limit);
    const tools = terms.length ? ranked.filter(item => item.kind === 'geoprocessing' && (!catalog || item.installed))
      .map(item => item.id).slice(0, limit) : (catalog?.tools ?? []).slice(0, limit);
    return { capabilities: matches, geoprocessing: tools, installedToolCount: catalog?.tools?.length ?? null, catalogStatus: this.catalogStatus,
      note: catalog ? 'GP names from installed Pro; describe selected tools before calling run_gp_generic.' : 'Offline suggestions; run worker.catalog to confirm availability.',
      ranked: ranked.slice(0, limit), searchEngine: 'fts5_bilingual_hybrid' };
  }
  capabilityCatalog() {
    return { capabilities: this.capabilities.search([], Infinity), installedToolCount: this.catalog?.tools?.length ?? null,
      catalogStatus: this.catalogStatus };
  }
  async describe(id) { return this.capabilities.describe(id); }
  diagnose(request) {
    const { error, signals, scopeKey } = this.capabilities.parse('diagnose_error', request);
    const diagnosis = diagnoseError(error, signals);
    return { ...diagnosis, ...(scopeKey && this.diagnosticCircuit.status(scopeKey, diagnosis)) };
  }
  async localAnalysis(capabilityId, request) {
    const args = this.capabilities.parse(capabilityId, request);
    switch (capabilityId) {
      case 'compile_cartography_plan': return compileCartographyPlan(args.spec);
      case 'diff_cim': return diffCim(args.base, args.target, args);
      case 'merge_cim_changes': return mergeCimChanges(args.base, args.ours, args.theirs, args);
      case 'compile_rft_fusion': return compileRftFusion(args);
      case 'explain_plan': return explainSpatialPlan(args.plan);
      case 'validate_spatial_envelope': return validateSpatialEnvelope(args);
      case 'plan_project_diff': return planProjectDiff(args.desired, args.current);
      case 'detect_project_drift': return detectProjectDrift(args.lastApplied, args.liveObserved);
      case 'build_project_apply_plan': return buildApplyPlan(args);
      case 'diagnose_map_drawing': return diagnoseMapDrawing(args.layers);
      case 'compile_cim_chart_contract': return compileCimChartContract(args);
      case 'profile_numeric_field': return profileNumericField(args);
      case 'filter_las_points': return filterLasPoints(args);
      case 'filter_bim_elements': return filterBimElements(args);
      case 'audit_georeferencing': return auditGeoreferencing(args);
      case 'carto_critic_review': {
        const { layout, pdfPath, visualInput, visualResponse } = args;
        let pdfEvidence;
        if (pdfPath) {
          const staged = this.mounts.check(pdfPath, { workspaceOnly: true }).path;
          if (!/\.pdf$/i.test(staged)) throw Error('Stage a PDF inside this project');
          const config = JSON.parse(await fs.readFile(this.configPath, 'utf8'));
          if (!path.isAbsolute(config.proPython ?? '')) throw Error('Configured Pro Python path required for PDF inspection');
          const activeId = crypto.randomUUID();
          this.active.set(activeId, {});
          try {
            const { stdout } = await executeFile(config.proPython,
              ['-B', path.join(this.installRoot, 'src', 'carto_critic.py'), '--pdf', staged],
              { cwd: this.root, windowsHide: true, timeout: 45000, maxBuffer: 8 * 1024 * 1024 });
            pdfEvidence = JSON.parse(stdout);
          } catch (error) {
            const detail = error.stderr?.trim().split(/\r?\n/).at(-1) || error.code || error.message;
            throw Error('PDF_INSPECTION_FAILED: ' + detail, { cause: error });
          } finally {
            this.active.delete(activeId);
          }
        }
        return reviewCartography(layout, { pdfEvidence, visualInput, visualResponse });
      }
      default: throw Error('Unknown local analysis capability');
    }
  }
  async checkSpatialWorkflow({ spatialPlan, outputPath }) {
    let directory = path.dirname(this.mounts.check(outputPath, { write: true, directory: true }).path);
    let stats;
    for (;;) {
      try {
        stats = await fs.statfs(directory, { bigint: true });
        break;
      } catch (error) {
        const parent = path.dirname(directory);
        if (!['ENOENT', 'ENOTDIR'].includes(error.code) || parent === directory) throw error;
        directory = parent;
      }
    }
    const outputVolumeFreeBytes = Math.min(Number(stats.bavail * stats.bsize),
      spatialPlan.outputVolumeFreeBytes ?? Number.MAX_SAFE_INTEGER);
    const explanation = explainSpatialPlan({ ...spatialPlan, outputVolumeFreeBytes });
    if (explanation.blocked) throw new SpatialWorkflowBlocked(explanation.code + ': ' + explanation.reasons.map(item => item.reason).join('. '));
    return explanation;
  }
  recovery(id) { return this.capabilities.recovery(id); }
  operationIntent({ capabilityId, arguments: args = {}, checks = [], authorizationScope, evidenceTier, strictHash, semantics }) {
    if (typeof authorizationScope !== 'string' || !authorizationScope.trim()) throw new Error('Current task authorization scope required');
    if (!Array.isArray(checks)) throw Error('INVALID_REQUEST: checks must be an array');
    args = structuredClone(this.capabilities.parse(capabilityId, args));
    return { capabilityId, args, checks, authorizationScope, evidenceTier: evidencePolicy(evidenceTier, strictHash),
      ...(semantics !== undefined && { semantics }) };
  }
  checkWrites(capabilityId, args, context) {
    const writes = new Map();
    const add = (value, inPlace = false) => {
      if (!value) return;
      const verified = inPlace ? this.mounts.inPlace(value) : this.mounts.check(value, { write: true });
      writes.set(value, verified.path);
    };
    for (const key of stagedWriteKeys) add(args[key]);
    for (const value of args.outputPaths ?? []) add(value);
    for (const value of args.inPlacePaths ?? []) add(value, true);
    if (context?.state && this.mounts.mounts.length) {
      if (capabilityId === 'save_project' && path.isAbsolute(context.state.projectPath ?? '')) add(context.state.projectPath);
      if (nativeDataWrites.has(capabilityId)) {
        for (const target of [...(context.state.targets ?? []), ...(context.state.layers ?? []), ...(context.state.tables ?? [])]) {
          const uri = target.identity?.uri ?? target.uri;
          const source = target.source?.sourcePath;
          if (source && (capabilityId === 'save_edits' || uri === args.layerUri) && path.isAbsolute(source)) add(source);
        }
      }
    }
    return [...writes].map(([path, real]) => ({ path, real }));
  }
  async prepare(request, options) {
    const payload = await this.telemetry.run('engine.prepare', { attributes: { 'arcgis.capability': request.capabilityId } },
      () => this.plan(this.operationIntent(request), options));
    const { input_evidence, ...semanticPayload } = payload;
    // Timings and correlation IDs describe an observed attempt, independent of its intent.
    const { context } = payload;
    const hash = digest({ ...semanticPayload, context: context ? { fingerprint: context.fingerprint, state: context.state } : null });
    const id = crypto.randomUUID();
    this.telemetry.run('journal.prepare', {}, () => this.journal.addOperation(id, hash, payload));
    return { preparedId: id, hash, ...payload };
  }
  async plan(intent, { observedContext = null } = {}) {
    const { capabilityId, checks, authorizationScope, evidenceTier } = intent;
    const capability = this.capabilities.get(capabilityId);
    let args = structuredClone(intent.args);
    if (capabilityId === 'worker.gp' || capabilityId === 'run_gp_generic') {
      args = compileGpArguments(args, this.gpMetadata.get(gpToolKey(args.tool ?? args.toolName)));
      if (capabilityId === 'worker.gp') args = gpRequestSchema.parse(args);
    }
    const sources = new Set(), mountWarnings = new Set(), pinned = new Set();
    const input = (filename, workspaceOnly = false) => {
      const admitted = this.mounts.check(filename, { workspaceOnly });
      if (admitted.warning) mountWarnings.add(admitted.warning);
      sources.add(filename);
      return admitted.path;
    };
    delete args.inputDigests;
    let codeActInputs;
    let spatialExplain;
    if (capabilityId === 'execute_gis_code') {
      codeActInputs = this.codeAct.bind(args);
      args.resources = codeActInputs.map(({ real }) => real);
      for (const binding of codeActInputs) input(binding.declared);
    }
    this.checkWrites(capabilityId, args, null);
    if (capability.recipe) {
      const recipe = this.capabilities.recipes.plan(capability.recipe, args);
      this.mounts.check(args.outputPath, { write: true, workspaceOnly: true, directory: true });
      for (const filename of recipe.inputPaths) {
        const real = input(filename);
        if (/\.(aprx|json|xml|lyrx)$/i.test(real)) pinned.add(real);
      }
      // A connection artifact is delegated to ArcPy by path; do not hash or
      // open its contents in the journal evidence pipeline.
      if (recipe.connectionPath) {
        const connection = this.mounts.check(recipe.connectionPath);
        if (connection.warning) mountWarnings.add(connection.warning);
      }
    }
    if (['worker.open_geo_query', 'worker.open_geo_export', 'worker.project_snapshot', 'worker.project_apply'].includes(capabilityId)) {
      args.inputPath = input(args.inputPath);
    }
    if (capabilityId === 'worker.portal_stage_service_draft') {
      args.projectPath = input(args.projectPath);
      pinned.add(args.projectPath);
    }
    if (capabilityId === 'worker.project_apply') {
      applyProjectPlan(args.current, args.plan, args.confirmationToken);
      pinned.add(args.inputPath);
    }
    if (capabilityId === 'worker.workflow' && args.spatialPlan) spatialExplain = await this.checkSpatialWorkflow(args);
    if (capabilityId === 'carto_critic_review' && args.pdfPath) args.pdfPath = input(args.pdfPath, true);
    if (capabilityId === 'open_project') {
      args.projectPath=input(args.projectPath, true);
      if(path.extname(args.projectPath).toLowerCase()!=='.aprx')throw Error('Stage the APRX inside this project');
      const info=await fs.stat(args.projectPath);
      if(!info.isFile()||info.size>128*1024*1024)throw Error('Use a staged APRX file no larger than128MiB');
      pinned.add(args.projectPath);
    }
    if (capabilityId === 'edit_feature_batch') {
      args.objectIds = args.updates.map(row=>row.objectId);
      if (new Set(args.objectIds).size !== args.objectIds.length) throw new Error('Duplicate object IDs in edit batch');
      for (const row of args.updates) for (const field of Object.keys(row.values)) if (!(field in row.expectedValues)) throw new Error('Each changed field requires an expected value');
    }
    if(capabilityId==='add_table') args.path = input(args.path);
    if(capabilityId.startsWith('knowledge_')&&args.path){
      args.path=input(args.path, true);
    }
    if(capabilityId==='run_gp_generic') {
      args.targetLayerUris=[...new Set([...(args.targetLayerUris??[]),...(args.parameters??[]).filter(p=>p?.layerUri).map(p=>p.layerUri)])];
      args.targetTableUris=[...new Set([...(args.targetTableUris??[]),...(args.parameters??[]).filter(p=>p?.tableUri).map(p=>p.tableUri)])];
    }
    if (['worker.raster_statistics','worker.dataset_schema','worker.schema_clone','worker.topology_audit','worker.workflow'].includes(capabilityId)) {
      let inputs = [args.inputPath];
      if (capabilityId === 'worker.workflow') {
        args.specPath = input(args.specPath);
        const specification = JSON.parse(await fs.readFile(args.specPath,'utf8'));
        if (!specification.inputs || typeof specification.inputs !== 'object' || Array.isArray(specification.inputs)) throw new Error('Workflow inputs must be a named object');
        inputs = [args.specPath,...Object.values(specification.inputs)];
        for (const environment of [specification.environment,...(specification.steps ?? []).map(step=>step.environment)]) {
          for (const key of ['mask','snapRaster']) if (environment && Object.hasOwn(environment,key)) inputs.push(environment[key]);
        }
      }
      for (const filename of inputs) {
        try { input(filename); }
        catch (error) {
          if (!error.message.startsWith('MOUNT_READ_DENIED:')) throw error;
          throw Error('MOUNT_READ_DENIED: Stage workflow inputs inside this project or an admitted mount: ' + filename, { cause: error });
        }
      }
    }
    if (['worker.drillhole_intake','worker.drillhole_trace','worker.batch_layout','worker.section_book','worker.section','worker.contacts','worker.geology_model','worker.real_mine','worker.model_section','worker.toolbox_catalog','worker.toolbox_run','worker.model_create','worker.model_inspect'].includes(capabilityId)) {
      let files = capabilityId === 'worker.drillhole_intake' ? Object.values(args.paths ?? {workbook:args.workbook}) : capabilityId === 'worker.drillhole_trace' ? [args.receiptPath] : ['worker.section','worker.contacts'].includes(capabilityId) ? [args.geometryPath] : ['worker.geology_model','worker.model_section'].includes(capabilityId) ? [args.modelPath] : ['worker.toolbox_catalog','worker.toolbox_run'].includes(capabilityId) ? [args.toolboxPath] : [args.projectPath,args.geometryPath];
      if (capabilityId === 'worker.section_book') files=[args.projectPath,args.modelPath,...(args.geometryPath?[args.geometryPath]:[])];
      if (capabilityId === 'worker.model_create') files=[args.specPath];
      if (capabilityId === 'worker.model_inspect') files=[args.toolboxPath];
      if (capabilityId === 'worker.real_mine') {
        const specificationPath=input(args.specPath, true);
        const spec=JSON.parse(await fs.readFile(specificationPath,'utf8'));
        if(spec.schema!=='arcgis-agent/real-mine-v1')throw Error('Expected arcgis-agent/real-mine-v1 specification');
        const crs=spec.coordinateContract;
        if(crs?.horizontalEPSG!==27700||crs.horizontalUnits!=='m'||crs.verticalUnits!=='m'||!(/Ordnance Datum|mOD/.test(crs.verticalDatum??''))||(crs.verticalEPSG!==undefined&&crs.verticalEPSG!==5701))throw Error('real-mine-v1 requires declared EPSG27700 metres and Ordnance Datum/mOD (EPSG5701)');
        const dependencies=[spec.collarsAGS,...Object.values(spec.surveys??{}),spec.publishedReference?.path,...(spec.referenceFiles??[])];
        if(!Object.keys(spec.surveys??{}).length||dependencies.some(p=>typeof p!=='string'||!p.length))throw Error('Declare AGS collars, LAS surveys and published reference file paths');
        files=[specificationPath,args.projectPath,...dependencies.map(p=>path.resolve(path.dirname(specificationPath),p))];
      }
      if (capabilityId === 'worker.drillhole_trace') {
        const receipt = JSON.parse(await fs.readFile(input(args.receiptPath, true),'utf8'));
        files.push(...Object.values(receipt.normalized_outputs ?? {}).map(p=>path.resolve(this.root,p)));
      }
      if (capabilityId === 'worker.geology_model' && args.contactsPath) files.push(args.contactsPath);
      if (capabilityId === 'worker.geology_model') {
        const model = JSON.parse(await fs.readFile(input(args.modelPath, true),'utf8'));
        if (model.terrain) files.push(path.resolve(this.root,model.terrain.path));
      }
      for (const file of [...new Set(files)]) {
        const resolved = input(file, true);
        // Reviewed code and prepared geology receipts also have independent worker-side pins.
        if (capabilityId.startsWith('worker.toolbox_') || !capabilityId.startsWith('worker.model_') ||
            capabilityId === 'worker.model_section') pinned.add(resolved);
      }
    }
    if (['worker.toolbox_catalog','worker.toolbox_run'].includes(capabilityId)) {
      if (!['.pyt','.tbx','.atbx'].includes(path.extname(args.toolboxPath).toLowerCase())) throw new Error('Reviewed toolbox must be a staged .pyt, .tbx or .atbx file');
      if (capabilityId === 'worker.toolbox_run') {
        if (!args.parameters.some(p => typeof p === 'string' && path.resolve(p) === path.resolve(args.outputPath))) throw new Error('Declared outputPath must occur in toolbox parameters');
        for (const p of args.parameters) if (typeof p === 'string' && path.isAbsolute(p)) this.mounts.check(p, { workspaceOnly: true });
      }
    }
    if (capabilityId === 'run_geoprocessing' && args.tool === 'project') throw new Error('USE_CHECKED_REPROJECT: freeze the intended scope with CopyFeatures, then use worker.reproject with explicit CRS and transformation');
    if (capabilityId === 'worker.gp') for (const source of await prepareGp(this, args)) input(source);
    if (['worker.reproject', 'worker.geometry_audit'].includes(capabilityId)) {
      for (const key of aclInputKeys) if (args[key]) input(args[key]);
    }
    if (capabilityId === 'worker.verify') {
      for (const check of args.checks ?? []) {
        const admitted = this.mounts.check(check.path);
        if (admitted.warning) mountWarnings.add(admitted.warning);
        try { await fs.stat(datasetContainerPath(admitted.path)); sources.add(check.path); }
        catch (error) { if (!['ENOENT', 'ENOTDIR'].includes(error.code)) throw error; }
      }
    }
    if(capabilityId==='task_import'||(capabilityId==='presentation_add_page'&&args.path)) {
      try { args.path = input(args.path, true); }
      catch (error) {
        if (!error.message.startsWith('MOUNT_READ_DENIED:')) throw error;
        throw Error('MOUNT_READ_DENIED: Stage reviewed native object inputs inside this project', { cause: error });
      }
    }
    if (capabilityId === 'diagnose_locks' && args.datasetPath) args.datasetPath = this.mounts.check(args.datasetPath).path;
    if (capabilityId === 'layout_add_picture') {
      args.path = input(args.path, true);
      pinned.add(args.path);
    }
    let context = null;
    if (!capabilityId.startsWith('worker.') && !capability.local) {
      const connection = observedContext ? null : await this.connect(args.processId);
      const connector = observedContext?.connector ?? connection?.connector;
      requireConnectorFeatures(connector, capabilityId, args);
      if (capability.requiresConnectorAction && !connector?.actions?.includes(capabilityId)) throw new Error('Connected add-in does not implement this capability; install the current connector build');
      const lane = connectorLane(capabilityId);
      const liveUi = capabilityId === 'get_ui_result' && ['ui_action', 'ui_window_action'].includes(this.journal.operationForKey(args.uiOperationKey)?.capabilityId);
      const scopedCim = capabilityId === 'patch_cim' && (args.expectedValues || args.expectedDigest || args.expectedEtags);
      const fastRead = lane === 'C' && !liveUi || lane === 'R' && capabilityId !== 'inspect_context' && this.capabilities.isReadOnly(capabilityId, args);
      const instanceHandle = connection?.ping.instanceHandle ?? connection?.ping._bridge?.instanceHandle;
      // The native read checks its own target on the MCT. A preceding full
      // inspect_context would serialize CIM and scan rows before every read.
      if (observedContext) context = observedContext;
      else if (connector?.features?.includes('four_lane_concurrency') && instanceHandle && fastRead) {
        context = { state: { instanceHandle }, connector };
      } else {
        context = await this.context({ ...args, contextPurpose: capabilityId, ...(scopedCim && { includeCimDigests: false }) }, connection);
      }
      if(capabilityId==='open_project') {
        if(!context.connector?.actions?.includes('open_project'))throw Error('Install a connector with native project opening');
        if(context.state.hasProject!==false||context.state.projectPath)throw Error('START_PAGE_REQUIRED: preserve the loaded project; select a Pro instance on its start page');
        if(context.state.modalActive)throw Error('UI_MODAL_ACTIVE: close the intended dialog before opening a project');
      }
      if(capability.helper){
        const helper=await this.uia.ready();
        if(['ui_capture','ui_window_action'].includes(capabilityId)&&!helper?.features?.includes(capabilityId))throw Error('UIA helper does not support this window capability; install the current helper build');
      }
      if(['get_cim','set_cim'].includes(capabilityId)&&args.mapUri&&!context.connector?.features?.includes('map_cim'))throw Error('Connected connector does not support map CIM; install the current connector');
      if((['presentation_add_page','presentation_update_page'].includes(capabilityId)||(capabilityId==='set_project_object_cim'&&args.kind==='presentation'))&&!context.connector?.features?.includes('presentation_page_comparison'))throw Error('Install the current connector with presentation page comparison before changing page state');
      if(capabilityId==='open_gp_tool'&&args.expectedOutputPath) {
        if(!context.connector?.features?.includes('ui_gp_history_binding'))throw Error('Install the current connector for declared-output UI history binding');
        if(!args.parameters.some(p=>typeof p==='string'&&path.resolve(p)===path.resolve(args.expectedOutputPath)))throw Error('Expected UI output must be an explicit staged parameter');
        if(await fs.access(args.expectedOutputPath).then(()=>true,()=>false))throw Error('Expected UI output already exists');
      }
      if (capabilityId === 'run_gp_generic' && args.parameters?.some(p=>p&&typeof p==='object'&&!Array.isArray(p)&&!('layerUri' in p)) && !context.connector?.features?.includes('typed_gp_args')) throw new Error('Typed GP arguments require connector build 0.6.0 or newer');
      if (capabilityId === 'save_edits' && context.state.hasEdits && !args.confirmAllPendingEdits) throw new Error('Saving affects all pending edits');
      if (capabilityId === 'run_gp_generic') {
        if (!args.toolName || !Array.isArray(args.parameters)) throw new Error('toolName and ordered parameters required');
        if (/^(management\.Project|Project_management)$/i.test(args.toolName)) throw new Error('USE_CHECKED_REPROJECT: Project can ignore selection/definition query and choose default datum paths. First freeze the intended scope with CopyFeatures, then use worker.reproject with explicit CRS and transformation');
        if (args.requireSelection && !args.parameters.some(p => p && typeof p === 'object' && p.layerUri)) throw new Error('Selection intent requires live layerUri inputs; a file path cannot inherit the selection');
        args.executionMode ??= 'create';
        if (!['create','in_place'].includes(args.executionMode)) throw Error('Native GP executionMode must be create or in_place');
        if (args.executionMode === 'in_place') {
          if (args.confirmInPlace !== true) throw Error('Native in_place GP requires confirmInPlace:true');
          if (args.outputPath) throw Error('Native in_place GP does not invent a new outputPath');
          if (context.state.hasEdits) throw Error('Save pending edits explicitly before running an in-place GP');
          const references=args.parameters.filter(p=>p&&typeof p==='object'&&!Array.isArray(p)&&(p.layerUri||p.tableUri));
          if (!references.length) throw Error('Native in_place GP requires an explicit bound layer or table target');
          const observed=[...(context.state.targets??[]),...(context.state.layers??[]),...(context.state.tables??[])];
          const targets=references.map(p=>{
            const uri=p.layerUri??p.tableUri,t=observed.find(t=>(t.uri??t.identity?.uri)===uri);
            if(!t?.source?.sourcePath)throw Error('Native in_place GP target has no verified local source');
            return t.source.sourcePath;
          });
          const contract={tool:args.toolName.split('.').reverse().join('_'),parameters:[...new Set(targets),...args.parameters.filter(p=>typeof p==='string')],executionMode:'in_place',inPlacePaths:[...new Set(targets)],confirmInPlace:true,environment:args.environment};
          for (const source of await prepareGp(this,contract)) input(source);
          args.inPlacePaths=contract.inPlacePaths;args.resources=contract.resources;
        } else {
          if (!args.outputPath) throw Error('create mode requires a new outputPath');
          if (args.confirmInPlace) throw Error('confirmInPlace requires in_place mode');
          if (!args.parameters.some(p => typeof p === 'string' && path.resolve(p) === path.resolve(args.outputPath))) throw new Error('Declared outputPath must occur in GP parameters');
          if (this.mounts.mounts.length) {
            const tool = args.toolName.split('.').reverse().join('_');
            const admitted = await admitGpPaths(this.mounts, { ...args, tool }, { checkMode: false });
            for (const source of admitted.sources) input(source);
            args.resources = admitted.resources;
          }
        }
        if (!this.catalog?.tools?.some(t => t.toLowerCase() === args.toolName.toLowerCase() || t.toLowerCase() === args.toolName.split('.').reverse().join('_').toLowerCase())) throw new Error('Tool not found in installed catalog');
      }
    } else if (capabilityId === 'worker.script') {
      const scriptPath = input(args.scriptPath, true);
      if (path.extname(scriptPath) !== '.py') throw new Error('Reviewed script must be a Python file inside this project');
      args.scriptPath = scriptPath;
      pinned.add(scriptPath);
    }
    const writeBindings = this.checkWrites(capabilityId, args, context);
    for (const output of [args.outputPath, args.reportPath, ...(args.outputPaths ?? [])].filter(Boolean)) {
      const real = writeBindings.find(binding => binding.path === output).real;
      try { await fs.stat(real); throw new Error('Output already exists; old files cannot prove a new run'); }
      catch (error) { if (!['ENOENT', 'ENOTDIR'].includes(error.code)) throw error; }
    }
    const evidence = sources.size || evidenceTier !== 'auto' || capabilityId === 'worker.gp'
      ? await fingerprintInputs(this.mounts, sources, evidenceTier) : null;
    if (evidence) for (const warning of evidence.warnings) mountWarnings.add(warning);
    if (evidence || pinned.size) {
      const hashes = new Map((evidence?.inputDigests ?? []).map(entry => [entry.path, entry.sha256]));
      for (const file of pinned) if (!hashes.has(file)) hashes.set(file, await this.fileDigest(file));
      args.inputDigests = [...hashes].map(([path, sha256]) => ({ path, sha256 }));
    }
    if (capabilityId === 'open_project') args.projectDigest = args.inputDigests[0].sha256;
    if (capabilityId === 'worker.script') args.scriptSha256 = args.inputDigests.find(entry => entry.path === args.scriptPath).sha256;
    const fileTransfer = frozenFileTransfers.has(capabilityId) && (args.outputPath || args.outputPaths?.length);
    const sourceBackend = capabilityId.startsWith('worker.open_geo_') ? 'open_geo'
      : capabilityId.startsWith('worker.') ? 'arcpy_worker' : 'native_pro';
    const semantics = fileTransfer
      ? { sourceBackend, ...intent.semantics, targetBackend: 'file' }
      : intent.semantics;
    return { capabilityId, args, checks, authorizationScope, context, recovery: this.recovery(capabilityId), intentHash: digest(intent),
      ...(spatialExplain && { spatial_explain: spatialExplain }),
      writeBindings, ...(codeActInputs && { codeActInputs }), ...(evidence && { evidence: { inputs: evidence.inputs, tier: evidence.evidenceTier, hash: evidence.hash,
        paths: evidence.paths, pinned: [...pinned] }, input_evidence: evidenceReceipt(evidence) }),
      ...(mountWarnings.size > 0 && { mountWarnings: [...mountWarnings] }),
      ...(semantics && { semantics_transfer: assessSemanticsTransfer(semantics) }) };
  }
  async restore({ jobId, authorizationScope }) {
    const job = this.get(jobId);
    if (job.state !== 'completed' || job.result?.execution_status !== 'succeeded') throw new Error('Reconcile the original operation before restoring');
    const op = this.journal.operationFor(job);
    const output = job.result.outputs; const args = { processId: op.args.processId, layerUri: op.args.layerUri };
    let capabilityId;
    if (op.capabilityId.includes('renderer') && output.restoreToken) { capabilityId = 'restore_renderer'; args.token = output.restoreToken; }
    else if (op.capabilityId === 'set_visibility') { capabilityId = op.capabilityId; args.visible = output.before; }
    else if (op.capabilityId === 'set_transparency') { capabilityId = op.capabilityId; args.transparency = output.before; }
    else if (op.capabilityId === 'rename_layer') { capabilityId = op.capabilityId; args.name = output.before; }
    else if (op.capabilityId === 'set_camera') { capabilityId = op.capabilityId; delete args.layerUri; Object.assign(args, Object.fromEntries(Object.entries(output.before).filter(([k,v]) => v !== null && ['x','y','z','heading','pitch','roll','scale'].includes(k)))); }
    else if (op.capabilityId === 'set_cim') { capabilityId = 'set_cim'; args.cimJson = output.beforeCimJson; args.confirm = true; for(const key of ['layoutUri','mapUri'])if(op.args[key]){delete args.layerUri;args[key]=op.args[key];} }
    else throw new Error('No automatic restore for this operation; use its recorded operation-specific recovery strategy');
    // Use the same context purpose as the eventual guarded mutation.
    const contextArgs = { ...args, contextPurpose: capabilityId };
    const current = await this.context(contextArgs);
    if (current.state.instanceHandle !== op.context.state.instanceHandle || path.resolve(current.state.projectPath) !== path.resolve(op.context.state.projectPath)) throw new Error('Restore instance/project changed');
    if (current.state.map?.uri !== op.context.state.map?.uri) throw new Error('Restore target map is no longer active; reactivate the original map and inspect it');
    if (typeof current.fingerprint !== 'string' || !current.fingerprint) throw new Error('Restore requires a native context fingerprint');
    const guard = { expectedInstance: current.state.instanceHandle, expectedProject: current.state.projectPath };
    if (capabilityId === 'restore_renderer') {
      const renderer = await this.invoke(op.args.processId, { action: 'get_renderer', layerUri: args.layerUri, ...guard, requestId: crypto.randomUUID() });
      if (canonical(JSON.parse(renderer.rendererJson)) !== canonical(JSON.parse(output.rendererJson))) throw new Error('Renderer changed after this job; preserve the later user style');
    }
    if (capabilityId === 'set_cim') {
      const actual = await this.invoke(op.args.processId, { action: 'get_cim', layerUri: args.layerUri, layoutUri: args.layoutUri, mapUri: args.mapUri, ...guard, requestId: crypto.randomUUID() });
      if (actual.digest !== output.afterDigest) throw new Error('CIM changed after this operation; preserve subsequent edits');
    }
    if (capabilityId === 'restore_renderer' || capabilityId === 'set_cim') {
      // These reads are separate SDK calls. Compare the fingerprint across the
      // read without replacing the original snapshot or its restore guard.
      const afterRead = await this.invoke(op.args.processId, { ...contextArgs, action: 'inspect_context', ...guard, requestId: crypto.randomUUID() });
      if (afterRead.fingerprint !== current.fingerprint || afterRead.state.instanceHandle !== current.state.instanceHandle ||
          afterRead.state.projectPath !== current.state.projectPath || afterRead.state.map?.uri !== current.state.map?.uri) {
        throw new Error('STALE_CONTEXT: Pro changed during restoration checks; compare the current state again');
      }
    }
    const layer = current.state.layers?.find(l => l.identity.uri === op.args.layerUri)?.identity;
    const field = { set_visibility: 'visible', set_transparency: 'transparency', rename_layer: 'name' }[op.capabilityId];
    if (field && (!layer || !Object.hasOwn(output, 'after') || canonical(layer[field]) !== canonical(output.after))) throw new Error('Affected value was changed after this job; preserve the later user edit');
    if (capabilityId === 'set_camera' && canonical(current.state.camera) !== canonical(output.after)) throw new Error('Camera changed since this operation; preserve the later view');
    return this.prepare({ capabilityId, arguments: args, authorizationScope, checks: [] }, { observedContext: current });
  }
  inside(file) { const rel = path.relative(this.root, path.resolve(file)); return rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel); }
  async readCapability({ capabilityId, arguments: args = {}, authorizationScope, evidenceTier }) {
    if (this.capabilities.isReadOnly(capabilityId, args) !== true ||
        (capabilityId === 'worker.gp' && !isGpQuery(args)) ||
        stagedWriteKeys.some(key => args[key]) || args.outputPaths?.length || args.inPlacePaths?.length) {
      throw Error('READ_ONLY_REQUIRED: use execute_operation for a write or a GP mode other than an admitted query');
    }
    const intent = this.operationIntent({ capabilityId, arguments: args, authorizationScope, evidenceTier });
    if (this.capabilities.isReadOnly(capabilityId, intent.args) !== true) throw Error('READ_ONLY_REQUIRED: capability would write');
    const job = { id: crypto.randomUUID(), created: now(), operation_key: null };
    const activity = {};
    this.active.set(job.id, activity);
    return this.telemetry.run('engine.read', { jobId: job.id, attributes: { 'arcgis.capability': capabilityId } }, async () => {
      try {
        const plan = await this.plan(intent);
        const outcome = await this.execute(job, plan, activity);
        this.telemetry.run('journal.read_audit', {}, () => this.journal.recordRead(job.id, intent, outcome.state, job.created));
        return { readId: job.id, capabilityId, state: outcome.state, result: this.annotateResult(plan, activity, outcome.result) };
      } catch (error) {
        this.telemetry.run('journal.read_audit', {}, () => this.journal.recordRead(job.id, intent, 'rejected', job.created));
        throw error;
      } finally {
        this.active.delete(job.id);
      }
    });
  }

  async executeOperation(request) {
    const { operationKey, waitMs = 15000 } = request;
    if (typeof operationKey !== 'string' || !operationKey.trim() || operationKey.length > 200) throw Error('Stable operationKey required');
    if (!Number.isSafeInteger(waitMs) || waitMs < 0 || waitMs > 60000) throw Error('INVALID_REQUEST: waitMs must be 0..60000');
    const intent = this.operationIntent(request), intentHash = digest(intent);
    const reuse = old => {
      const operation = this.journal.operationFor(old);
      if (operation.intentHash !== intentHash) throw Error('Operation key reused with different content');
      return old;
    };
    const launch = async () => {
      const { preparedId } = await this.prepare(request);
      const existing = this.lookupOperation(operationKey);
      return existing ? reuse(existing) : this.start({ preparedId, operationKey });
    };
    let job = this.lookupOperation(operationKey);
    if (job) job = reuse(job);
    else {
      let pending = this.pendingStarts.get(operationKey);
      if (!pending) {
        const started = launch().finally(() => this.pendingStarts.delete(operationKey));
        this.pendingStarts.set(operationKey, pending = { intentHash, started });
      }
      if (pending.intentHash !== intentHash) throw Error('Operation key reused with different content');
      job = await pending.started;
    }
    const stopAt = performance.now() + waitMs;
    while (!terminal.has(job.state) && performance.now() < stopAt) {
      await delay(Math.max(0, Math.min(35, stopAt - performance.now())));
      job = this.get(job.id);
    }
    return terminal.has(job.state)
      ? { ...job, jobId: job.id, operationKey, completedWithinWait: true }
      : { jobId: job.id, operationKey, state: job.state, completedWithinWait: false,
        next: 'Poll get_job / get_job_progress or read arcgis://jobs/{jobId}' };
  }

  executeGisCode(request) {
    const { arguments: args, capabilityId, authorizationScope, operationKey, waitMs, checks, evidenceTier, strictHash, ...direct } = request;
    return this.executeOperation({ capabilityId: 'execute_gis_code', arguments: args ?? direct,
      authorizationScope, operationKey, waitMs, checks, evidenceTier, strictHash });
  }

  start(args) {
    const job = this.telemetry.run('journal.start', {}, span => {
      const started = this.journal.start(args);
      span.bindJob(started.id);
      return started;
    });
    if (job.state === 'queued') setImmediate(() => this.pump());
    return job;
  }
  resourceKeys(op) { return this.journal.resourceKeys(op); }
  writeResourceKeys(op) { return this.journal.writeResourceKeys(op); }
  claim(id) { return this.journal.claim(id); }
  pump() {
    if (this.closed || this.pumping) return; this.pumping = true;
    try {
      for (const row of this.journal.queuedJobs()) {
        const parent = this.journal.traceParent(row.id);
        const claimed = this.telemetry.run('journal.claim', { parent, jobId: row.id }, () => this.claim(row.id));
        if (!claimed) continue;
        const activity = { worker: null, gpInFlight: false, cancelDispatch: null };
        this.active.set(row.id, activity);
        this.telemetry.run('engine.job', { parent, jobId: row.id, resourceKeys: claimed.keys,
          attributes: { 'arcgis.capability': claimed.op.capabilityId } }, () => this.run(claimed, activity))
          .finally(() => { this.active.delete(row.id); this.pump(); })
          .catch(error => console.error('Job journal update failed for ' + row.id, error));
      }
    } finally { this.pumping = false; }
  }
  async run({ job, op, keys }, activity) {
    let outcome;
    try { outcome = await this.execute(job, op, activity); }
    catch (error) {
      outcome = this.capabilities.isReadOnly(op.capabilityId, op.args)
        ? { state: 'failed', result: { ...unknownOutcome(error.message), execution_status: 'failed', persistence_status: 'not_saved_or_not_applicable' } }
        : { state: 'outcome_unknown', result: unknownOutcome(error.message) };
    }
    outcome.result = this.annotateResult(op, activity, outcome.result);
    try { await this.finish(job, keys, outcome); }
    finally { await activity.cancelDispatch; }
    return outcome;
  }
  async finish(job, keys, outcome) {
    return this.telemetry.run('journal.finish', { jobId: job.id, resourceKeys: keys }, async () => {
      await this.journal.finish(job, keys, outcome);
      return outcome;
    });
  }
  annotateResult(op, activity, result) {
    const inputEvidence = activity.inputEvidence ?? op.input_evidence;
    const mountWarnings = [...new Set([...(op.mountWarnings ?? []), ...(result.outputs?.mountWarnings ?? [])])];
    return { ...this.annotateDiagnostics(op, result), ...(inputEvidence && { input_evidence: inputEvidence }),
      ...(op.semantics_transfer && { semantics_transfer: op.semantics_transfer }),
      ...(mountWarnings.length && { mountWarnings }) };
  }
  annotateDiagnostics(op, result) {
    if (op.capabilityId === 'diagnose_error' || result.diagnosis) return result;
    const scopeKey = op.authorizationScope;
    const prior = this.previousDiagnostics.get(op.intentHash);
    if (result.execution_status === 'succeeded') {
      if (prior) {
        this.diagnosticCircuit.recordSuccess(scopeKey, prior.rootCauseId);
        this.previousDiagnostics.delete(op.intentHash);
      }
      return result;
    }
    if (!['failed', 'rejected_before_execution', 'save_failed', 'unknown'].includes(result.execution_status)) return result;
    const value = result.outputs;
    const message = [result.error, value?.error, value?.toolMessages, value?.messages].flat()
      .map(item => typeof item === 'string' ? item : /error/i.test(item?.type ?? '') ? item.text : null)
      .filter(Boolean).join('\n');
    const diagnosis = diagnoseError({ code: value?.errorCode, message }, value?.diagnosticSignals);
    this.previousDiagnostics.set(op.intentHash, diagnosis);
    return { ...result, diagnosis, ...this.diagnosticCircuit.recordFailure(scopeKey, diagnosis) };
  }
  async execute(job, op, activity) {
    let value;
    const readOnly = this.capabilities.isReadOnly(op.capabilityId, op.args);
    const beforeDispatch = () => {
      if (this.isCancelRequested(job.id)) throw new CancelledBeforeDispatch();
    };
    try {
      beforeDispatch();
      const previous = this.previousDiagnostics.get(op.intentHash);
      const circuit = previous && this.diagnosticCircuit.status(op.authorizationScope, previous);
      if (circuit?.circuitOpen) return { state: 'failed', result: { ...notStarted,
        execution_status: 'rejected_before_execution', error: 'ROOT_CAUSE_CIRCUIT_OPEN: resolve the repeated diagnosis before retrying',
        diagnosis: previous, ...circuit } };
      const writes = this.checkWrites(op.capabilityId, op.args, op.context);
      if (op.writeBindings && canonical(writes) !== canonical(op.writeBindings)) throw Error('STALE_OUTPUT: prepared path resolved to a different location');
      if (op.evidence) {
        const driftCode = op.capabilityId === 'worker.script' ? 'STALE_SCRIPT: ' : 'STALE_INPUT: ';
        const current = await fingerprintInputs(this.mounts, op.evidence.inputs, op.evidence.tier).catch(error => {
          throw Error(driftCode + error.message, { cause: error });
        });
        activity.inputEvidence = evidenceReceipt(current);
        if (current.hash !== op.evidence.hash) throw Error(driftCode + 'prepared source changed');
      }
      const checkedByTier = op.evidence?.tier === 'strict_sha256';
      for (const input of op.args.inputDigests ?? []) {
        if (checkedByTier || (op.evidence && !op.evidence.pinned.includes(input.path))) continue;
        this.mounts.check(input.path);
        if (await this.fileDigest(input.path) !== input.sha256) throw new Error('STALE_INPUT: prepared workflow source changed');
      }
      if (op.capabilityId === 'execute_gis_code') {
        const codeAct = await this.telemetry.run('camel.run', { jobId: job.id }, () => this.codeAct.run(job, op, activity, beforeDispatch));
        const execution = { ok: 'succeeded', failed: 'failed', unknown: 'unknown', cancelled: 'cancelled' }[codeAct.status];
        const persistence = codeAct.status === 'unknown' ? 'inspect_staged_effects_before_replay'
          : codeAct.datasets.length ? 'staged_datasets_reported' : 'no_dataset_output';
        value = { ...codeAct, execution_status: execution, persistence_status: persistence };
      } else if (op.capabilityId === 'diagnose_error') {
        value = this.diagnose(op.args);
      } else if (this.capabilities.get(op.capabilityId)?.localAnalysis) {
        value = await this.localAnalysis(op.capabilityId, op.args);
      } else if (this.capabilities.get(op.capabilityId)?.recipe) {
        const { inputDigests, ...parameters } = op.args;
        const entry = this.capabilities.get(op.capabilityId);
        const recipe = this.capabilities.recipes.plan(entry.recipe, parameters);
        beforeDispatch();
        value = await this.worker({ mode: 'recipe', outputPath: parameters.outputPath, recipe, inputDigests },
          job.id, activity, beforeDispatch);
      } else if (op.capabilityId.startsWith('worker.')) {
        if (op.args.scriptPath && await this.fileDigest(this.mounts.check(op.args.scriptPath, { workspaceOnly: true }).path) !== op.args.scriptSha256) throw new Error('STALE_SCRIPT: prepared script bytes changed');
        const { spatialPlan, ...workerArgs } = op.args;
        if (op.capabilityId === 'worker.workflow' && spatialPlan) await this.checkSpatialWorkflow(op.args);
        beforeDispatch();
        value = await this.worker({ ...workerArgs, mode: op.capabilityId.slice(7) }, job.id, activity, beforeDispatch);
        if (op.capabilityId === 'worker.catalog' && value.execution_status === 'succeeded') await this.persistCatalog(value);
        if (op.capabilityId === 'worker.describe' && value.execution_status === 'succeeded' && Array.isArray(value.parameters)) {
          const tool = value.tool ?? op.args.tool;
          this.gpMetadata.set(gpToolKey(tool), { tool, parameters: value.parameters });
        }
      } else {
        const c = op.context;
        const comparedCim = op.capabilityId === 'patch_cim' && (op.args.expectedValues || op.args.expectedDigest || op.args.expectedEtags);
        const request={ ...op.args, action: op.capabilityId, requestId: job.id,
          operationKey: job.operation_key, contextPurpose: op.capabilityId, requestDeadlineUtc: new Date(Date.parse(job.created) + (op.args.queueTimeoutMs ?? 600000)).toISOString(), expectedInstance: c.state.instanceHandle, expectedProject: c.state.projectPath, expectedFingerprint: readOnly || comparedCim || connectorLane(op.capabilityId) === 'C' ? undefined : c.fingerprint };
        const originalUi=op.capabilityId==='get_ui_result'?this.journal.operationForKey(op.args.uiOperationKey):null;
        const useHelper=this.capabilities.get(op.capabilityId)?.helper || ['ui_action','ui_window_action'].includes(originalUi?.capabilityId);
        if(useHelper) {
          beforeDispatch();
          if(!readOnly){const current=await this.context({...op.args,contextPurpose:op.capabilityId});if(current.fingerprint!==c.fingerprint)throw Error('STALE_CONTEXT: inspect the project again before the UI action');}
          beforeDispatch();
          value = await this.telemetry.run('uia.request', { kind: 3, attributes: { 'arcgis.action': op.capabilityId } },
            () => this.uia.request(op.capabilityId, request, beforeDispatch));
          if(value._ui?.instanceHandle!==c.state.instanceHandle)throw Error('UIA instance identity mismatch');
        } else {
          beforeDispatch();
          activity.gpInFlight = op.capabilityId === 'run_gp_generic' || (op.capabilityId === 'run_geoprocessing' && c.connector?.features?.includes('four_lane_concurrency'));
          try { value = await this.invoke(op.args.processId,request); }
          finally { activity.gpInFlight = false; }
          if (value._bridge?.instanceHandle !== c.state.instanceHandle) throw new Error('Native instance identity mismatch');
        }
      }
    } catch (e) {
      if (e instanceof CancelledBeforeDispatch) return { state: 'cancelled', result: notStarted };
      if (readOnly && e.message.startsWith('WORKER_CANCELLED:')) {
        return { state: 'cancelled', result: { execution_status: 'cancelled', verification_status: 'unverified',
          persistence_status: 'not_saved_or_not_applicable', error: e.message } };
      }
      if (e.message.startsWith('SAVE_PROJECT_FAILED:')) {
        return { state: 'failed', result: { execution_status: 'save_failed', verification_status: 'unverified', persistence_status: 'project_not_saved; in_memory_changes_retained; data_save_separate', error: e.message,
          next: 'Inspect the existing in-memory changes and file condition; retry only save_project, never replay the edits' } };
      }
      const precondition = e instanceof SpatialWorkflowBlocked ||
        /STALE_|CIM_CONFLICT:|HUMAN_PAUSED_IN_DOCKPANE:|CHAIN_NOT_AVAILABLE:|MOUNT_(?:READ_DENIED|WRITE_DENIED|INVALID_PATH):|INVALID_REQUEST:|EXPIRED_REQUEST|PROJECT_NOT_READY|START_PAGE_REQUIRED|UNKNOWN_CRS|EMPTY_SELECTION|UI_FOREGROUND_MISMATCH|UI_FOCUS_MISMATCH|UI_FOCUS_MISSING|UI_MODAL_ACTIVE|UI_POINT_OBSCURED|UI_INPUT_BUSY|UI_WINDOW_MISMATCH|UI_WINDOW_MISSING|UI_WINDOW_MINIMIZED|Credential controls require direct user input|Native command is unavailable in the current context|Target feature layer not found in active map|Concurrent change or expected value mismatch/.test(e.message);
      return { state: precondition || readOnly ? 'failed' : 'outcome_unknown', result: {
        execution_status: precondition ? 'rejected_before_execution' : readOnly ? 'failed' : 'unknown',
        verification_status: 'unverified', persistence_status: readOnly ? 'not_saved_or_not_applicable' : 'unverified', error: e.message,
        next: precondition ? 'Read current context and prepare again' : readOnly ? 'Correct the read request and prepare it again' : 'Inspect existing outputs and state; never replay this write automatically' } };
    }
    const execution = value.executionStatus ?? value.execution_status ?? 'succeeded';
    const declaredOutputs = [...new Set([...(op.args.outputPath?[op.args.outputPath]:[]),...(op.args.outputPaths??[])])];
    let residuals = null;
    if (op.capabilityId === 'run_gp_generic' && ['cancelled','failed'].includes(execution) && declaredOutputs.length) {
      try {
        const audit = await this.worker({mode:'verify', checks:declaredOutputs.map(path=>({path}))}, job.id, activity);
        residuals = {inspection_status:audit.execution_status === 'succeeded' ? 'readback_completed' : 'failed', checks:audit.checks ?? [], ...(audit.error ? {error:audit.error}:{})};
      } catch (e) { residuals = {inspection_status:'failed',checks:[],error:e.message}; }
    }
    const checks = [];
    for (const check of op.checks) {
      try {
        let actual;
        if (check.action === 'file') {
          const filename = this.mounts.check(check.path).path;
          const st = await fs.stat(filename);
          actual = { exists: st.isFile(), bytes: st.size, sha256: await this.fileDigest(filename) };
        } else {
          if (!this.capabilities.get(check.action)?.verificationRead) throw new Error('Verification must use a read-only action');
          actual = await this.invoke(op.args.processId, { ...check.arguments, action: check.action, expectedInstance: op.context.state.instanceHandle, expectedProject: op.context.state.projectPath, requestId: crypto.randomUUID() });
        }
        let observed = actual;
        for (const key of check.pointer?.split('/').slice(1) ?? []) observed = observed?.[key.replaceAll('~1', '/').replaceAll('~0', '~')];
        const passed = 'equals' in check ? canonical(observed) === canonical(check.equals) : 'minimum' in check ? typeof observed === 'number' && observed >= check.minimum : false;
        checks.push({ ...check, passed, actual });
      } catch (e) { checks.push({ ...check, passed: false, error: e.message }); }
    }
    const verification = checks.length ? checks.every(c => c.passed) ? 'passed' : checks.some(c => c.passed) ? 'partial' : 'failed' : value.verification_status ?? 'unverified';
    const warnings = value.messages?.filter?.(m => /warning/i.test(m.type)) ?? [];
    const rawWarningCount = value.warningCount ?? value.warning_count ?? warnings.length;
    const residualWarnings = [];
    if (residuals?.checks.some(c=>c.exists || c.physical_components?.length)) residualWarnings.push({type:'ResidualOutput',text:'Stopped/failed GP left staged output; see declared_outputs and residuals. It is not an accepted analysis result.'});
    if (residuals?.inspection_status === 'failed') residualWarnings.push({type:'ResidualInspectionFailed',text:'Native GP stopped/failed, but staged output inspection did not finish. Inspect declared_outputs before recovery.'});
    warnings.push(...residualWarnings);
    const codeAct = op.capabilityId === 'execute_gis_code';
    const result = { execution_status: execution, verification_status: verification, persistence_status: codeAct ? value.persistence_status
      : residuals ? 'staged_residuals_inspected_or_reported; output_not_accepted' : value.saved ? 'save_reported; independent reopen still required' : value.persisted || value.outputPath || declaredOutputs.length ? 'output_reported; verify readback' : value.persistence_status ?? 'not_saved_or_not_applicable',
      outputs: value, declared_outputs:declaredOutputs, residuals, checks, warnings, warning_count: rawWarningCount + residualWarnings.length, recovery: op.recovery,
      ...(codeAct && value.error && { error: value.errorCode + ': ' + value.error }),
      changes: value.rows ?? value.before ?? null };
    return { state: execution === 'cancelled' ? 'cancelled' : execution === 'failed' ? 'failed' : execution === 'unknown' ? 'outcome_unknown' : 'completed', result };
  }
  isCancelRequested(id) { return this.journal.isCancelRequested(id); }
  async cancel(id) {
    const job = this.journal.requestCancellation(id);
    const activity = this.active.get(id);
    if (job.state === 'cancel_requested' && activity) {
      if (activity.cancelCodeAct) activity.cancelDispatch ??= this.dispatchWorkerCancellation(job, activity.cancelCodeAct);
      else if (activity.gpInFlight) activity.cancelDispatch ??= this.dispatchGpCancellation(job, activity);
      else {
        const cancelWorker = this.workerSupervisor.cancellation(id);
        if (cancelWorker) activity.cancelDispatch ??= this.dispatchWorkerCancellation(job, cancelWorker);
      }
      await activity.cancelDispatch;
    }
    return this.get(id);
  }
  async dispatchWorkerCancellation(job, cancelWorker) {
    this.journal.recordCancelDispatch(job.id, 1, 'dispatching');
    try { await cancelWorker(); }
    catch (error) {
      this.journal.recordCancelDispatch(job.id, 1, 'dispatch_failed', error.message);
      return;
    }
    this.journal.recordCancelDispatch(job.id, 1, 'tree_stopped');
  }
  async dispatchGpCancellation(job, activity) {
    const op = this.journal.operationFor(job);
    for (let attempt = 1; attempt <= 3 && activity.gpInFlight; attempt++) {
      this.journal.recordCancelDispatch(job.id, attempt, 'dispatching');
      let status, error;
      try {
        const reply = await this.invoke(op.args.processId, { action: 'cancel_operation', operationKey: job.operation_key, requestId: crypto.randomUUID(),
          expectedInstance: op.context.state.instanceHandle, expectedProject: op.context.state.projectPath });
        status = reply.cancelRequested === true ? 'accepted' : reply.cancelRequested === false ? 'not_registered' : 'unconfirmed_response';
      } catch (failure) {
        status = 'dispatch_failed'; error = failure.message;
      }
      this.journal.recordCancelDispatch(job.id, attempt, status, error);
      if (status !== 'not_registered') break;
      if (attempt < 3 && activity.gpInFlight) await delay(25);
    }
  }
  reconcileOutcome(args) {
    const reconciled = this.journal.reconcileOutcome(args);
    setImmediate(() => this.pump());
    return reconciled;
  }
  async fileDigest(file) {
    return fileSha256(file);
  }
  async worker(request, jobId, activity, beforeDispatch) {
    return this.workerSupervisor.run(request, jobId, activity, beforeDispatch);
  }
  close() {
    if (this.closePromise) return this.closePromise;
    if (this.active.size || this.pendingStarts.size) throw new Error('Running jobs must finish or be reconciled before shutdown');
    this.uia.close?.();
    this.closed = true;
    this.semanticSearch?.close();
    this.journal.close();
    this.telemetry.close();
    return this.closePromise = this.workerSupervisor.close();
  }
}

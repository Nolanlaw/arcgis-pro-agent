import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as z from 'zod/v4';
import { ArtifactStore } from './artifact_store.mjs';
import { compileGpArguments } from './named_gp_params.mjs';
import { datasetContainerPath, gpRequestSchema, prepareGp } from '../gp_contract.mjs';

const encoding = 'utf8';
const frameLimit = 1024 * 1024;
const launcherCandidates = [
  fileURLToPath(new URL('./worker_process.py', import.meta.url)),
  fileURLToPath(new URL('./core/worker_process.py', import.meta.url)),
];
const launcherPath = launcherCandidates.find(p => existsSync(p)) ?? launcherCandidates[0];
const isolationIds = new Set(['windows_appcontainer', 'windows_restricted_job_object']);
const pathKey = value => process.platform === 'win32' ? value.toLowerCase() : value;
const text = z.string().min(1).max(4096);
const toolName = z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,127}$/);
const dataset = /\.(?:gdb|geodatabase|shp|dbf|csv|tsv|tif|tiff|img|gpkg|xlsx|xls|las|laz)$/i;
const noToolbox = /\.(?:sde|pyt|tbx|atbx|ags|url|lnk)(?:[\\/]|$)/i;

// Exact installed aliases and understood file argument slots. Generic ArcPy
// carries arbitrary toolbox/model execution and is wider than this broker.
const gpTools = {
  Buffer_analysis: { sources: [0], output: 1, max: 7 },
  PairwiseBuffer_analysis: { sources: [0], output: 1, max: 6 },
  Clip_analysis: { sources: [0, 1], output: 2, max: 4 },
  PairwiseClip_analysis: { sources: [0, 1], output: 2, max: 4 },
  Erase_analysis: { sources: [0, 1], output: 2, max: 4 },
  PairwiseErase_analysis: { sources: [0, 1], output: 2, max: 4 },
  Intersect_analysis: { sources: [0], multivalue: 0, output: 1, max: 5 },
  PairwiseIntersect_analysis: { sources: [0], multivalue: 0, output: 1, max: 5 },
  Union_analysis: { sources: [0], multivalue: 0, output: 1, max: 5 },
  Dissolve_management: { sources: [0], output: 1, max: 6 },
  Merge_management: { sources: [0], multivalue: 0, output: 1, max: 2 },
  CopyFeatures_management: { sources: [0], output: 1, max: 2 },
  CopyRows_management: { sources: [0], output: 1, max: 2 },
  MultipartToSinglepart_management: { sources: [0], output: 1, max: 2 },
  FeatureToPoint_management: { sources: [0], output: 1, max: 3 },
  PolygonToLine_management: { sources: [0], output: 1, max: 3 },
  GetCount_management: { sources: [0], max: 1 },
  GetRasterProperties_management: { sources: [0], max: 3 },
};
export const codeActGpTools = Object.freeze(Object.keys(gpTools));

export const codeActSchema = z.strictObject({
  code: z.string().min(1).max(65536),
  inputPaths: z.array(text).max(64).default([]),
  outputPaths: z.array(text).max(64).default([]),
  allowedTools: z.array(toolName).max(64).default([]),
  strictAppContainer: z.boolean().default(false),
  timeoutMs: z.number().int().min(100).max(600000).default(120000),
  maxSteps: z.number().int().min(1).max(100).default(40),
  maxOutputBytes: z.number().int().min(1024).max(frameLimit).default(512 * 1024),
});

const scalar = z.union([z.string().max(4096), z.number().finite(), z.boolean(), z.null()]);
const positional = z.array(z.union([scalar, z.array(scalar).max(64), z.array(z.array(scalar).max(4)).max(64)])).max(32);
const methods = {
  search_tools: { params: ['query', 'limit'], schema: z.strictObject({
    query: z.string().max(200).default(''), limit: z.number().int().min(1).max(15).default(8),
  }) },
  describe_tool: { params: ['tool'], scope: true, schema: z.strictObject({ tool: text }) },
  dataset_schema: { params: ['path'], scope: true, schema: z.strictObject({ path: text }) },
  verify: { params: ['path', 'sums'], scope: true, schema: z.strictObject({
    path: text, sums: z.array(text).max(16).optional(),
  }) },
  read_table_sample: { params: ['path', 'fields', 'limit'], scope: true, schema: z.strictObject({
    path: text, fields: z.array(z.string().min(1).max(128)).min(1).max(16),
    limit: z.number().int().min(1).max(100).default(25),
  }) },
  gp: { params: ['tool', 'parameters', 'outputPath'], scope: true, schema: z.strictObject({
    tool: toolName, parameters: positional.optional(), namedParameters: z.record(z.string(), positional.element).optional(),
    outputPath: text.optional(), executionMode: z.enum(['create', 'query']).optional(),
  }) },
  record_step: { params: ['description'], schema: z.strictObject({ description: z.string().min(1).max(200) }) },
  emit_result: { params: ['value'], schema: z.strictObject({ value: z.json() }) },
};
const wire = z.strictObject({ value: z.json(), tainted: z.boolean() });
const rpc = z.strictObject({
  jsonrpc: z.literal('2.0'), id: z.number().int().positive(), method: z.string(),
  params: z.strictObject({
    args: z.array(wire).max(8), kwargs: z.record(z.string(), wire), controlTainted: z.boolean(),
  }),
});

class SandboxError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}
const failure = (code, message) => new SandboxError(code, message);
const inputDenied = message => failure('CAMEL_SCOPE_VIOLATION', message);

function normalizeRequest(frame) {
  const call = rpc.parse(frame);
  if (!Object.hasOwn(methods, call.method)) throw failure('CAMEL_PROTOCOL_ERROR', 'Unknown GIS method');
  const { args, kwargs, controlTainted } = call.params;
  const { params, schema, scope } = methods[call.method];
  // Check provenance before unwrapping, including rejected/unknown keywords
  // such as authorizationScope, mount, or overwrite. The script supplies only
  // values. The parent alone owns the scope and the actual filesystem grants.
  if (scope && (controlTainted || [...args, ...Object.values(kwargs)].some(item => item.tainted))) {
    throw failure('CAMEL_TAINT_VIOLATION', 'Untrusted data or data-dependent control reached ' + call.method);
  }
  if (args.length > params.length || params.slice(0, args.length).some(name => Object.hasOwn(kwargs, name))) {
    throw failure('CAMEL_INVALID_ARGUMENTS', 'GIS method received extra or duplicate arguments');
  }
  const named = Object.fromEntries(Object.entries(kwargs).map(([name, arg]) => [name, arg.value]));
  const positional = Object.fromEntries(args.map((arg, index) => [params[index], arg.value]));
  const inputs = schema.safeParse({ ...named, ...positional });
  if (!inputs.success) throw failure('CAMEL_INVALID_ARGUMENTS', 'Invalid arguments for ' + call.method);
  return { id: call.id, method: call.method, args: inputs.data,
    tainted: controlTainted || [...args, ...Object.values(kwargs)].some(item => item.tainted) };
}

async function* frames(stream, maxBytes) {
  let buffer = Buffer.alloc(0), total = 0;
  for await (const chunk of stream) {
    total += chunk.length;
    if (total > maxBytes) throw failure('CAMEL_OUTPUT_LIMIT', 'Compute RPC output budget exceeded');
    buffer = Buffer.concat([buffer, chunk]);
    for (let newline = buffer.indexOf(10); newline !== -1; newline = buffer.indexOf(10)) {
      let frame;
      try { frame = JSON.parse(buffer.subarray(0, newline).toString(encoding)); }
      catch { throw failure('CAMEL_PROTOCOL_ERROR', 'Invalid JSON from the compute process'); }
      buffer = buffer.subarray(newline + 1);
      yield frame;
    }
  }
  if (buffer.length) throw failure('CAMEL_PROTOCOL_ERROR', 'Compute process left an incomplete RPC frame');
}

export class CamelSandbox {
  constructor(engine, options = {}) {
    this.engine = engine;
    this.options = options;
    this.artifacts = new ArtifactStore(engine.stateDir);
  }

  path(value, write = false) {
    const admitted = this.engine.mounts.check(value, { write });
    if (!dataset.test(datasetContainerPath(admitted.path)) || admitted.sde || noToolbox.test(admitted.path)) {
      throw inputDenied('CodeAct requires explicit local dataset paths');
    }
    return admitted.path;
  }

  bind(args) {
    for (const tool of args.allowedTools) {
      if (!Object.hasOwn(gpTools, tool)) throw inputDenied('Tool is outside the CodeAct GP allowlist: ' + tool);
    }
    const inputs = args.inputPaths.map(declared => ({ declared, real: this.path(declared) }));
    for (const declared of args.outputPaths) this.path(declared, true);
    return inputs;
  }

  async policy() {
    if (this.options.enabled === false || process.env.ARCGIS_PRO_AGENT_ENABLE_CODEACT?.trim().toLowerCase() === 'false') {
      throw failure('CAMEL_DISABLED', 'CodeAct is disabled by the deployment policy');
    }
    if (process.platform !== 'win32') throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'CodeAct requires Windows Job Objects');
    let config;
    try { config = JSON.parse(await fs.readFile(this.engine.configPath, encoding)); }
    catch { throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'CodeAct requires the configured Pro Python runtime'); }
    if (config.codeAct?.enabled === false) throw failure('CAMEL_DISABLED', 'CodeAct is disabled by the deployment policy');
    if (typeof config.proPython !== 'string' || !path.isAbsolute(config.proPython) || !process.env.SystemRoot) {
      throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'CodeAct requires an absolute Pro Python executable and Windows SystemRoot');
    }
    return { python: config.proPython, strict: this.options.strictAppContainer === true || config.codeAct?.strictAppContainer === true };
  }

  async run(job, op, activity, beforeDispatch) {
    const track = new CodeActRun(this, job, op, beforeDispatch);
    activity.cancelCodeAct = async () => {
      await track.stop(failure('CAMEL_CANCELLED', 'CodeAct cancellation requested'));
      await track.closed;
    };
    try {
      return await track.run();
    } finally {
      activity.cancelCodeAct = null;
    }
  }
}

class CodeActRun {
  constructor(sandbox, job, op, beforeDispatch) {
    this.sandbox = sandbox;
    this.engine = sandbox.engine;
    this.job = job;
    this.op = op;
    this.beforeDispatch = beforeDispatch;
    this.outputs = new Set();
    this.steps = [];
    this.handles = [];
    this.reportBytes = 0;
    this.responseBytes = 0;
    this.metadata = new Map();
    this.aborted = new Promise(resolve => { this.abort = resolve; });
  }

  stop(error) {
    if (!this.stopReason) {
      this.stopReason = error;
      this.abort(error);
    }
    this.child?.kill('SIGKILL');
    if (!this.stoppingWorker && this.inFlight?.dispatched) {
      if (this.inFlight.write) this.uncertain = true;
      const cancel = this.engine.workerSupervisor.cancellation(this.inFlight.id);
      if (cancel) this.stoppingWorker = cancel().catch(() => { this.uncertain ||= this.inFlight?.write === true; });
    }
    return this.stoppingWorker ?? Promise.resolve();
  }

  active() {
    if (this.stopReason) throw this.stopReason;
    this.beforeDispatch();
  }

  access(value, write = false) {
    const resolved = this.sandbox.path(value, write);
    const key = pathKey(resolved);
    const candidates = write ? this.op.writeBindings : this.op.codeActInputs;
    if (candidates.some(binding => pathKey(binding.real) === key)) return resolved;
    if (!write && this.outputs.has(resolved)) return resolved;
    throw inputDenied(write ? 'Output is outside the declared CodeAct outputs' : 'Input is outside the declared CodeAct datasets');
  }

  allowTool(name) {
    if (!this.op.args.allowedTools.includes(name)) throw inputDenied('Tool is outside the declared CodeAct tools');
    return gpTools[name];
  }

  async worker(request, { write = false, onDispatch } = {}) {
    this.active();
    const id = randomUUID();
    const context = { id, write, dispatched: false };
    this.inFlight = context;
    try {
      const operation = this.engine.worker(request, id, null, () => {
        this.active();
        onDispatch?.();
        context.dispatched = true;
      });
      const response = await Promise.race([operation, this.aborted.then(error => { throw error; })]);
      if (response.execution_status !== 'succeeded') {
        throw failure('CAMEL_GP_FAILED', String(response.error ?? 'ArcPy worker rejected the request').slice(0, 750));
      }
      this.active();
      return response;
    } catch (error) {
      if (write && context.dispatched) this.uncertain = true;
      throw error;
    } finally {
      this.inFlight = null;
    }
  }

  async describe(tool) {
    const capability = this.engine.capabilities.get(tool);
    if (capability) return this.engine.describe(tool);
    this.allowTool(tool);
    let cached = this.metadata.get(tool);
    if (!cached) {
      const { parameters, parameterOrder } = await this.worker({ mode: 'describe', tool });
      cached = { tool, parameters, parameterOrder };
      this.metadata.set(tool, cached);
    }
    return cached;
  }

  async gp(args, step) {
    const layout = this.allowTool(args.tool);
    if (args.namedParameters !== undefined) {
      const description = await this.describe(args.tool);
      if (description.parameters.some(parameter => parameter.callIndex >= layout.max && Object.hasOwn(args.namedParameters, parameter.name))) {
        throw inputDenied('Named parameters exceed the audited CodeAct signature');
      }
      args = compileGpArguments(args, description);
      args.parameters = args.parameters.slice(0, layout.max);
    }
    if (!Array.isArray(args.parameters) || args.parameters.length > layout.max) {
      throw failure('CAMEL_INVALID_ARGUMENTS', 'Supply the supported installed GP parameter signature');
    }
    const create = layout.output !== undefined;
    const request = gpRequestSchema.parse({ ...args, executionMode: args.executionMode ?? (create ? 'create' : 'query') });
    if (request.executionMode !== (create ? 'create' : 'query')) throw inputDenied('Tool cannot run in the requested CodeAct mode');
    const sources = new Set();
    for (const index of layout.sources) {
      if (index !== layout.multivalue) {
        const source = this.access(request.parameters[index]);
        request.parameters[index] = source;
        sources.add(pathKey(source));
        continue;
      }
      const value = request.parameters[index];
      const items = typeof value === 'string' ? value.split(';') : value;
      if (!Array.isArray(items) || !items.length) throw failure('CAMEL_INVALID_ARGUMENTS', 'Expected a multivalue dataset list');
      request.parameters[index] = items.map(item => {
        // Ranked multivalues use a two-cell ArcPy row.
        if (Array.isArray(item) && (item.length !== 2 || !Number.isSafeInteger(item[1]))) {
          throw failure('CAMEL_INVALID_ARGUMENTS', 'Expected [dataset, integer rank]');
        }
        const resolved = this.access(Array.isArray(item) ? item[0] : item);
        sources.add(pathKey(resolved));
        return Array.isArray(item) ? [resolved, item[1]] : resolved;
      });
    }
    if (create) {
      request.outputPath = this.access(request.outputPath, true);
      if (this.access(request.parameters[layout.output], true) !== request.outputPath) throw inputDenied('Declared output does not match the tool output slot');
      request.parameters[layout.output] = request.outputPath;
    }
    for (const source of await prepareGp(this.engine, request)) {
      if (!sources.has(pathKey(this.access(source)))) throw inputDenied('An optional GP argument references an undeclared dataset slot');
    }
    step.tool = request.tool;
    if (create) step.outputPath = request.outputPath;
    const response = await this.worker({ ...request, mode: 'gp' }, {
      write: create,
      onDispatch: () => this.engine.recordEvent(this.job.id, 'codeact_gp_dispatch', {
        step: step.sequence, tool: request.tool, outputPath: request.outputPath,
      }),
    });
    if (response.worker?.pool) step.executor = response.worker.pool;
    if (create) this.outputs.add(request.outputPath);
    return { tool: response.tool, outputs: response.outputs, derivedValues: response.derivedValues };
  }

  async dispatch(call, step) {
    const { method, args } = call;
    switch (method) {
      case 'search_tools': {
        const response = this.engine.search(args.query, args.limit);
        return {
          ...response,
          ranked: response.ranked.map(item => ({
            ...item, ...(item.kind === 'geoprocessing' && { codeActAllowed: this.op.args.allowedTools.includes(item.id) }),
          })),
        };
      }
      case 'describe_tool':
        return this.describe(args.tool);
      case 'dataset_schema':
        return this.worker({ mode: 'dataset_schema', inputPath: this.access(args.path) });
      case 'verify': {
        const reply = await this.worker({ mode: 'verify', checks: [{ path: this.access(args.path), sums: args.sums }] });
        return reply.checks?.[0] ?? null;
      }
      case 'read_table_sample': {
        const reply = await this.worker({ mode: 'camel_table_sample', inputPath: this.access(args.path), fields: args.fields, limit: args.limit });
        return { rows: reply.rows, fields: reply.fields, truncated: reply.truncated };
      }
      case 'gp':
        return this.gp(args, step);
      case 'record_step':
        step.description = call.tainted ? 'Untrusted data summary' : args.description;
        return { sequence: step.sequence };
      case 'emit_result': {
        const report = JSON.stringify({ jobId: this.job.id, step: step.sequence,
          dataTrust: call.tainted ? 'untrusted_data' : 'script_value', value: args.value });
        this.reportBytes += Buffer.byteLength(report, encoding);
        if (this.reportBytes > this.op.args.maxOutputBytes) throw failure('CAMEL_OUTPUT_LIMIT', 'Artifact output budget exceeded');
        const handle = await this.sandbox.artifacts.save(report);
        this.handles.push(handle);
        return handle;
      }
    }
  }

  send(frame, limit) {
    const data = JSON.stringify(frame) + '\n';
    this.responseBytes += Buffer.byteLength(data, encoding);
    if (Buffer.byteLength(data, encoding) > frameLimit || this.responseBytes > limit) {
      throw failure('CAMEL_OUTPUT_LIMIT', 'GIS response budget exceeded');
    }
    this.child.stdin.write(data);
  }

  result(error) {
    const status = this.uncertain ? 'unknown' : error?.code === 'CAMEL_CANCELLED' ? 'cancelled' : error ? 'failed' : 'ok';
    return {
      status, ...(error && { errorCode: error.code ?? 'CAMEL_RUNTIME_ERROR', error: error.message }),
      isolation: this.isolation ?? null,
      summary: { steps: this.steps.length, succeededSteps: this.steps.filter(step => step.status === 'succeeded').length,
        datasetCount: this.outputs.size, artifactCount: this.handles.length },
      stepTrace: this.steps,
      datasets: [...this.outputs],
      artifactHandles: this.handles,
    };
  }

  async run() {
    const { code, maxSteps, maxOutputBytes, timeoutMs } = this.op.args;
    let directory, parent, timer, finished, reportedError, stderrBytes = 0;
    try {
      const { python, strict } = await this.sandbox.policy();
      this.active();
      parent = await fs.realpath(this.engine.stateDir);
      directory = await fs.mkdtemp(path.join(parent, 'codeact-'));
      this.active();
      const flags = strict || this.op.args.strictAppContainer ? ['--strict-appcontainer'] : [];
      this.child = spawn(python, ['-I', '-S', '-B', '-u', '-X', 'utf8', launcherPath, '--camel',
        String(process.pid), directory, ...flags], {
        env: { SystemRoot: process.env.SystemRoot }, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
      });
      const child = this.child;
      const closed = new Promise(resolve => {
        child.once('error', error => { reportedError ??= failure('CAMEL_ISOLATION_UNAVAILABLE', error.message); });
        child.once('close', (code, signal) => resolve({ code, signal }));
      });
      this.closed = closed;
      child.stdin.on('error', () => {}); // The corresponding process exit is checked below.
      child.stderr.on('data', chunk => {
        stderrBytes += chunk.length;
        if (stderrBytes > maxOutputBytes) this.stop(failure('CAMEL_OUTPUT_LIMIT', 'Compute stderr budget exceeded'));
      });
      timer = setTimeout(() => this.stop(failure('CAMEL_TIMEOUT', 'CodeAct exceeded its wall-clock timeout')), timeoutMs);
      let ready = false;
      // Source has its own input cap. RPC traffic and emitted artifacts have
      // separate budgets, so a factored workflow need not duplicate its source.
      for await (const frame of frames(child.stdout, maxOutputBytes + 4096)) {
        this.active();
        if (frame?.launcherError && typeof frame.launcherError.message === 'string') {
          throw failure(frame.launcherError.code, frame.launcherError.message);
        }
        if (!this.isolation) {
          const info = frame?.launcher;
          if (info?.launcherPid !== child.pid || !Number.isSafeInteger(info.pid) || info.activeProcessLimit !== 1
              || info.isolationMechanism !== 'windows_job_object' || !isolationIds.has(info.identity)
              || (info.identity === 'windows_appcontainer' ? info.networkCapabilityCount !== 0 : !info.appContainerFallbackReason)) {
            throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'The launcher did not attest required CodeAct isolation');
          }
          if (flags.length && info.identity !== 'windows_appcontainer') throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'Strict AppContainer policy rejected fallback');
          this.isolation = info;
        } else if (!ready) {
          const info = frame?.ready;
          if (info?.pid !== this.isolation.pid || info.arcpyLoaded !== false || info.arcpyAvailable !== false || info.socketExtensionAvailable !== false
              || info.environmentKeys?.length !== 1 || info.environmentKeys[0].toUpperCase() !== 'SYSTEMROOT') {
            throw failure('CAMEL_ISOLATION_UNAVAILABLE', 'Compute environment attestation failed');
          }
          Object.assign(this.isolation, info);
          ready = true;
          this.send({ code }, frameLimit);
          this.responseBytes = 0;
        } else if (typeof frame?.done === 'boolean') {
          if (finished) throw failure('CAMEL_PROTOCOL_ERROR', 'Duplicate CodeAct completion frame');
          finished = true;
          if (!frame.done && !reportedError) reportedError = failure(frame.code ?? 'CAMEL_SCRIPT_ERROR', frame.message ?? 'CodeAct source was rejected');
          child.stdin.end();
        } else {
          if (finished || reportedError) throw failure('CAMEL_PROTOCOL_ERROR', 'Unexpected request after CodeAct completion');
          if (this.steps.length >= maxSteps) throw failure('CAMEL_STEP_LIMIT', 'Maximum GIS steps reached');
          if (frame?.id !== this.steps.length + 1) throw failure('CAMEL_PROTOCOL_ERROR', 'Out-of-sequence GIS request');
          const step = { sequence: frame.id, method: Object.hasOwn(methods, frame.method) ? frame.method : 'unknown' };
          this.steps.push(step);
          try {
            const value = await this.engine.telemetry.run('camel.gis_broker', {
              attributes: { 'arcgis.broker.method': step.method, 'arcgis.broker.sequence': step.sequence },
            }, () => this.dispatch(normalizeRequest(frame), step));
            this.active();
            this.send({ jsonrpc: '2.0', id: frame.id, result: { value: value ?? null, tainted: true } }, maxOutputBytes);
            step.status = 'succeeded';
          } catch (error) {
            reportedError = this.stopReason ?? (error instanceof SandboxError ? error : failure('CAMEL_REQUEST_FAILED', error.message));
            step.status = 'failed';
            step.errorCode = reportedError.code;
            throw reportedError;
          } finally {
            this.engine.recordEvent(this.job.id, 'codeact_step', step);
          }
        }
      }
      const exit = await closed;
      if (!finished || exit.code !== 0) {
        throw reportedError ?? failure('CAMEL_COMPUTE_EXIT', 'CodeAct process exited without a complete response');
      }
    } catch (error) {
      await this.stop(error);
    } finally {
      await this.closed;
      clearTimeout(timer);
      if (directory) {
        const resolved = await fs.realpath(directory);
        if (path.dirname(resolved) !== parent || !path.basename(resolved).startsWith('codeact-')) throw Error('Unexpected CodeAct stage directory');
        await fs.rm(resolved, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 });
      }
    }
    return this.result(this.stopReason ?? reportedError);
  }
}

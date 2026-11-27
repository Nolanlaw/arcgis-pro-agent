import { AsyncLocalStorage } from 'node:async_hooks';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { existsSync, mkdirSync } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { diagnoseError } from './error_diagnostics.mjs';

const context = new AsyncLocalStorage();
const redacted = '[REDACTED]';
const spanLimit = 4096;
const eventLimit = 1000;
const traceFilename = 'telemetry.sqlite';
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const credentialText = /\b(?:Bearer|Basic)\s+\S+|\b(?:gh[opusr]_|github_pat_|sk-|xox[baprs]-|AKIA)[\w-]+|-----BEGIN [A-Z ]*PRIVATE KEY-----|\beyJ[\w-]+\.[\w-]+\.[\w-]+|\b(?:password|passwd|pwd|passphrase|secret|(?:access|refresh|auth)[_ -]?token|token|api[_ -]?key|authorization|cookie|credential)["']?\s*(?:=|:)\s*\S+|\b[a-z][\w+.-]*:\/\/[^/\s]*:[^/\s]*@|\b[^\s]*\.sde\b|\bdsn\s*=|\b(?:sde|database)\s*;[^\n]*\b(?:user|uid)\s*=/i;
const privateText = /(?:[a-z]:[\\/]|\\\\[^\s]+|\/(?:home|Users|root|mnt|media|private|var\/home)\b|[\\/](?:Users|home)[\\/]|~[\\/])|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b/i;
const failedStates = new Set(['error', 'failed', 'unknown', 'outcome_unknown', 'rejected_before_execution', 'save_failed']);

export function parseTraceparent(value) {
  if (typeof value !== 'string' || value.length > 512) return null;
  const match = /^([a-f0-9]{2})-([a-f0-9]{32})-([a-f0-9]{16})-([a-f0-9]{2})(-.*)?$/.exec(value);
  if (!match || match[0].length !== value.length || match[1] === 'ff' || (match[1] === '00' && match[5]) ||
      /^0+$/.test(match[2]) || /^0+$/.test(match[3])) return null;
  return { traceId: match[2], spanId: match[3], flags: parseInt(match[4], 16) };
}

export function currentTraceparent() {
  const span = context.getStore();
  return span ? `00-${span.traceId}-${span.spanId}-${span.flags.toString(16).padStart(2, '0')}` : undefined;
}

function decoded(value) {
  for (let layer = 0; layer < 3 && /%[a-f0-9]{2}/i.test(value); layer++) {
    try { value = decodeURIComponent(value); }
    catch { break; }
  }
  return value;
}

function sensitiveKey(key) {
  return /token|password|passwd|pwd|passphrase|secret|apikey|accesskey|privatekey|authorization|cookie|credential|connectionstring|connectionproperties/i
    .test(decoded(key).replace(/[^a-z]/gi, ''));
}

function suspiciousText(value) {
  if (credentialText.test(value) || privateText.test(value)) return true;
  // Recognise percent-encoded secrets and paths without returning decoded input.
  const expanded = decoded(value);
  return expanded !== value && (credentialText.test(expanded) || privateText.test(expanded));
}

export function sanitizeDiagnostics(value) {
  if (typeof value === 'string') return suspiciousText(value) ? redacted : value;
  if (Array.isArray(value)) return value.map(sanitizeDiagnostics);
  if (value && typeof value === 'object') {
    let removed = 0;
    const entries = [];
    for (const [key, item] of Object.entries(value)) {
      if (sensitiveKey(key) || suspiciousText(key)) removed++;
      else entries.push([key, sanitizeDiagnostics(item)]);
    }
    if (removed) entries.push(['redactedFieldCount', removed]);
    return Object.fromEntries(entries);
  }
  return value;
}

function hasHighEntropy(value) {
  for (const word of value.match(/[a-z0-9+/_=-]{24,}/gi) ?? []) {
    if (word.length < 32 && !/[a-z]/.test(word)) continue; // ArcGIS diagnostic constants.
    const counts = new Map();
    for (const char of word) counts.set(char, (counts.get(char) ?? 0) + 1);
    let entropy = 0;
    for (const count of counts.values()) {
      const fraction = count / word.length;
      entropy -= fraction * Math.log2(fraction);
    }
    if (entropy >= 3.8) return true;
  }
  return false;
}

export function assertDiagnosticsSafe(value, key = '') {
  if (Array.isArray(value)) {
    for (const item of value) assertDiagnosticsSafe(item, key);
  } else if (value && typeof value === 'object') {
    for (const [field, item] of Object.entries(value)) {
      if (sensitiveKey(field)) throw new Error('DIAGNOSTICS_REDACTION_BLOCKED');
      assertDiagnosticsSafe(field);
      assertDiagnosticsSafe(item, field);
    }
  } else if (typeof value === 'string' && value !== redacted) {
    const structuredId = (['id', 'jobId', 'operationId', 'stringValue'].includes(key) && uuid.test(value)) ||
      (key === 'traceId' && /^[a-f0-9]{32}$/.test(value)) ||
      (['spanId', 'parentSpanId'].includes(key) && /^[a-f0-9]{16}$/.test(value)) ||
      (key === 'stringValue' && /^(?:file|data|resource):sha256:[a-f0-9]{64}$/.test(value));
    if (suspiciousText(value) || (!structuredId && hasHighEntropy(decoded(value)))) throw new Error('DIAGNOSTICS_REDACTION_BLOCKED');
  }
  return value;
}

function attribute(key, value) {
  if (typeof value === 'string') {
    if (key === 'arcgis.job.id' && uuid.test(value)) return { key, value: { stringValue: value } };
    if (value.length <= 120) return { key, value: { stringValue: assertDiagnosticsSafe(sanitizeDiagnostics(value)) } };
  } else if (typeof value === 'boolean') return { key, value: { boolValue: value } };
  else if (Number.isFinite(value)) return { key, value: { doubleValue: value } };
  return null;
}

function resourceKey(value) {
  if (/^(?:pro|uia-read):\d+$/.test(value)) return value;
  const kind = value.startsWith('file:') ? 'file' : value.startsWith('data:') ? 'data' : 'resource';
  return `${kind}:sha256:${createHash('sha256').update(value).digest('hex')}`;
}

const otlp = spans => ({ resourceSpans: [{ resource: { attributes: [attribute('service.name', 'arcgis-pro-agent')] },
  scopeSpans: [{ scope: { name: 'arcgis-pro-agent.timeline' }, spans }] }] });

export class TraceRecorder {
  constructor(stateDir) { this.stateDir = stateDir; }

  run(name, { parent, jobId, attributes = {}, resourceKeys = [], kind = 1 } = {}, action) {
    const outer = context.getStore();
    const previous = parent === undefined ? outer : parseTraceparent(parent);
    const started = process.hrtime.bigint();
    const epoch = BigInt(Date.now()) * 1_000_000n;
    const span = { traceId: previous?.traceId ?? randomBytes(16).toString('hex'), spanId: randomBytes(8).toString('hex'),
      flags: previous?.flags ?? 1, jobId: parent === undefined ? outer?.jobId ?? jobId : jobId };
    const finish = (result, error) => {
      try {
        const value = result?.structuredContent ?? result;
        const outcome = value?.result ?? value;
        const status = value?.state ?? outcome?.execution_status ?? value?.status;
        const failure = Boolean(error || result?.isError || failedStates.has(status) || failedStates.has(outcome?.execution_status));
        const diagnosis = outcome?.diagnosis ?? (failure ? diagnoseError(error ?? { code: result?.errorCode, message: outcome?.error }) : undefined);
        const attrs = { ...attributes, 'arcgis.job.id': span.jobId, 'arcgis.state': status,
          'arcgis.root_cause_id': diagnosis?.rootCauseId, 'arcgis.error_code': diagnosis?.errorCode };
        const safeAttributes = [];
        for (const [key, value] of Object.entries(attrs)) {
          try { const safe = attribute(key, value); if (safe) safeAttributes.push(safe); }
          catch { /* Drop an opaque attribute independently of the span. */ }
        }
        if (resourceKeys.length) safeAttributes.push({ key: 'arcgis.resource.keys', value: { arrayValue: {
          values: resourceKeys.slice(0, 32).map(value => ({ stringValue: resourceKey(value) })),
        } } });
        this.record(span.jobId, { traceId: span.traceId, spanId: span.spanId, ...(previous && { parentSpanId: previous.spanId }),
          flags: span.flags, name, kind, startTimeUnixNano: epoch.toString(), endTimeUnixNano: (epoch + process.hrtime.bigint() - started).toString(),
          attributes: safeAttributes, status: { code: failure ? 2 : 1 } });
      } catch (error) {
        // A local telemetry I/O failure must never change the GIS operation's outcome.
        if (!this.warned) { this.warned = true; console.error('ArcGIS trace recording unavailable'); }
      }
    };
    return context.run(span, () => {
      let result;
      try { result = action({ bindJob: id => { span.jobId ??= id; } }); }
      catch (error) { finish(undefined, error); throw error; }
      if (result && typeof result.then === 'function') return result.then(value => { finish(value); return value; },
        error => { finish(undefined, error); throw error; });
      finish(result);
      return result;
    });
  }

  record(jobId, span) {
    if (!this.db) {
      mkdirSync(this.stateDir, { recursive: true });
      const db = new DatabaseSync(path.join(this.stateDir, traceFilename), { timeout: 100 });
      try {
        db.exec(`PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS spans(sequence INTEGER PRIMARY KEY, job_id TEXT, trace_id TEXT NOT NULL, span_id TEXT NOT NULL,
            data TEXT NOT NULL, UNIQUE(trace_id, span_id));
          CREATE INDEX IF NOT EXISTS spans_job ON spans(job_id);`);
      } catch (error) { db.close(); throw error; }
      this.db = db;
      this.insert = db.prepare('INSERT INTO spans(job_id,trace_id,span_id,data) VALUES (?,?,?,?)');
      this.trim = db.prepare('DELETE FROM spans WHERE sequence <= ?');
    }
    const { lastInsertRowid } = this.insert.run(uuid.test(jobId ?? '') ? jobId : null, span.traceId, span.spanId, JSON.stringify(span));
    this.trim.run(lastInsertRowid - spanLimit);
  }

  close() { this.db?.close(); this.db = null; }
}

function readSpans(stateDir, query) {
  const file = path.join(stateDir, traceFilename);
  if (!existsSync(file)) return [];
  const db = new DatabaseSync(file, { readOnly: true, timeout: 1000 });
  try { return query(db); }
  finally { db.close(); }
}

export function recentTraces(stateDir, limit = 60) {
  const spans = readSpans(stateDir, db => db.prepare('SELECT data FROM spans ORDER BY sequence DESC LIMIT ?')
    .all(limit).map(row => JSON.parse(row.data)).reverse());
  return assertDiagnosticsSafe(sanitizeDiagnostics(otlp(spans)));
}

function jobSpans(stateDir, jobId, traceparent) {
  return readSpans(stateDir, db => {
    const selected = new Map();
    const lookup = db.prepare('SELECT job_id, data FROM spans WHERE trace_id=? AND span_id=?');
    const ancestors = (traceId, spanId) => {
      while (spanId && !selected.has(traceId + spanId)) {
        const row = lookup.get(traceId, spanId);
        if (!row || (row.job_id && row.job_id !== jobId)) break;
        const span = JSON.parse(row.data);
        selected.set(traceId + spanId, span);
        spanId = span.parentSpanId;
      }
    };
    for (const span of db.prepare('SELECT trace_id, span_id FROM spans WHERE job_id=?').all(jobId)) ancestors(span.trace_id, span.span_id);
    const parent = parseTraceparent(traceparent);
    if (parent) ancestors(parent.traceId, parent.spanId);
    return [...selected.values()].sort((a, b) => a.startTimeUnixNano.localeCompare(b.startTimeUnixNano));
  });
}

function summarizeResult(value) {
  if (!value || typeof value !== 'object') return null;
  const diagnostic = value.diagnosis ?? (typeof value.error === 'string' ? diagnoseError(value.error) : undefined);
  return { execution: value.execution_status, verification: value.verification_status,
    persistence: value.persistence_status, warningCount: value.warning_count,
    ...(diagnostic && { diagnosis: { rootCauseId: diagnostic.rootCauseId, errorCode: diagnostic.errorCode,
      severity: diagnostic.severity, remediationSteps: diagnostic.remediationSteps } }) };
}

function jobSnapshot(stateDir, jobId) {
  const db = new DatabaseSync(path.join(stateDir, 'jobs.sqlite'), { readOnly: true, timeout: 1000 });
  try {
    db.exec('BEGIN');
    const job = db.prepare('SELECT id,operation_id,state,result,created,updated FROM jobs WHERE id=?').get(jobId);
    if (!job) throw new Error('Unknown job ID');
    const op = JSON.parse(db.prepare('SELECT payload FROM operations WHERE id=?').get(job.operation_id)?.payload ?? '{}');
    const tables = new Set(db.prepare("SELECT name FROM sqlite_schema WHERE type='table'").all().map(row => row.name));
    const controls = tables.has('job_controls') ? db.prepare('SELECT cancel_requested_at, cancel_dispatch_status, reconciled_at, reconciliation_status, receipt_status FROM job_controls WHERE job_id=?').get(jobId) : null;
    const locks = tables.has('resource_locks') ? db.prepare('SELECT resource_key,lock_state,acquired_at,updated_at FROM resource_locks WHERE job_id=?').all(jobId) : [];
    const timeline = db.prepare('SELECT sequence,state,at,detail FROM events WHERE job_id=? ORDER BY sequence DESC LIMIT ?').all(jobId, eventLimit);
    const eventCount = db.prepare('SELECT count(*) total FROM events WHERE job_id=?').get(jobId).total;
    const traceparent = tables.has('job_trace_context') ? db.prepare('SELECT traceparent FROM job_trace_context WHERE job_id=?').get(jobId)?.traceparent : undefined;
    return { traceparent, journal: {
      job: { id: job.id, operationId: job.operation_id, state: job.state, created: job.created, updated: job.updated,
        result: summarizeResult(JSON.parse(job.result)) },
      operation: { capability: op.capabilityId, evidenceTier: op.evidence?.tier, checkCount: op.checks?.length,
        argumentCount: Object.keys(op.args ?? {}).length },
      controls, resourceLocks: locks.map(({ resource_key, ...lock }) => ({ ...lock, resource: { stringValue: resourceKey(resource_key) } })),
      omittedEvents: eventCount - timeline.length,
      events: timeline.reverse().map(({ sequence, state, at, detail }) => {
        const value = JSON.parse(detail);
        return { sequence, state, at, detail: summarizeResult(value),
          ...(Number.isSafeInteger(value?.attempt) && { attempt: value.attempt }) };
      }),
    } };
  } finally { db.close(); }
}

async function configSummary(configPath) {
  let config = {};
  if (configPath) {
    try { config = JSON.parse(await fs.readFile(configPath, 'utf8')); }
    catch { /* The diagnostic still describes the recorded job. */ }
  }
  const mode = process.env.ARCGIS_PRO_AGENT_WORKER_POOL ?? config?.workerPool?.mode ?? 'warm';
  return { configurationAvailable: Boolean(configPath && Object.keys(config ?? {}).length),
    workerPoolMode: ['warm', 'isolated'].includes(mode) ? mode : 'invalid',
    codeActEnabled: config?.codeAct?.enabled !== false && process.env.ARCGIS_PRO_AGENT_ENABLE_CODEACT?.trim().toLowerCase() !== 'false',
    strictAppContainer: config?.codeAct?.strictAppContainer === true };
}

export async function exportDiagnosticsBundle({ stateDir, jobId, outputPath, configPath }) {
  if (typeof jobId !== 'string' || !uuid.test(jobId)) throw new Error('Invalid job ID');
  const { journal, traceparent } = jobSnapshot(stateDir, jobId);
  const spans = jobSpans(stateDir, jobId, traceparent);
  const bundle = assertDiagnosticsSafe(sanitizeDiagnostics({ schemaVersion: 1, jobId, exportedAt: new Date().toISOString(),
    environment: { platform: process.platform, architecture: process.arch, nodeVersion: process.versions.node },
    configuration: await configSummary(configPath), journal, traces: otlp(spans) }));
  const bytes = JSON.stringify(bundle, null, 2) + '\n';
  // Scan the serialized form before opening any output file.
  assertDiagnosticsSafe(JSON.parse(bytes));
  if (outputPath === undefined) {
    const root = await fs.realpath(stateDir);
    const target = path.join(root, 'diagnostics');
    await fs.mkdir(target, { recursive: true, mode: 0o700 });
    if (path.relative(root, await fs.realpath(target)) !== 'diagnostics') throw new Error('Diagnostics directory is redirected');
    outputPath = path.join(target, `${jobId}-${randomUUID()}.json`);
  }
  const file = await fs.open(outputPath, 'wx', 0o600);
  let written = false;
  try {
    await file.writeFile(bytes);
    written = true;
  } finally {
    await file.close();
    if (!written) await fs.unlink(outputPath);
  }
  return { fileName: path.basename(outputPath), jobId, spanCount: spans.length, eventCount: journal.events.length };
}

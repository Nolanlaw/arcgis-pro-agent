import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs/promises';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { datasetContainerPath } from '../gp_contract.mjs';
import { currentTraceparent } from './telemetry.mjs';

const now = () => new Date().toISOString();
export const notStarted = { execution_status: 'not_started', verification_status: 'not_applicable', persistence_status: 'no_side_effects' };
export const unknownOutcome = error => ({ execution_status: 'unknown', verification_status: 'unverified', persistence_status: 'unverified', error });
const reconciliationResolutions = new Set(['confirmed_applied', 'confirmed_not_applied', 'manual_cleanup_completed']);

export class JournalStore {
  constructor(stateDir, { workspaceRoot = stateDir, isReadOnly = () => false, recover = true, diagnoseFailure = (_op, result) => result } = {}) {
    this.stateDir = stateDir;
    this.root = workspaceRoot;
    this.isReadOnly = isReadOnly;
    this.diagnoseFailure = diagnoseFailure;
    mkdirSync(stateDir, { recursive: true });
    this.db = new DatabaseSync(path.join(this.stateDir, 'jobs.sqlite'));
    try {
      this.db.exec('PRAGMA busy_timeout=5000; PRAGMA journal_mode=WAL;');
      this.withTx(() => {
        this.db.exec(`
      CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, hash TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, operation_key TEXT UNIQUE NOT NULL, hash TEXT NOT NULL, operation_id TEXT NOT NULL,
        state TEXT NOT NULL, result TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS events(sequence INTEGER PRIMARY KEY, job_id TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL, detail TEXT);
      CREATE TABLE IF NOT EXISTS resource_locks(resource_key TEXT PRIMARY KEY, job_id TEXT NOT NULL, operation_key TEXT NOT NULL,
        lock_state TEXT NOT NULL CHECK(lock_state IN ('active','quarantined')), acquired_at TEXT NOT NULL, updated_at TEXT NOT NULL, reason TEXT);
      CREATE TABLE IF NOT EXISTS job_controls(job_id TEXT PRIMARY KEY, cancel_requested_at TEXT, cancel_dispatched_at TEXT,
        cancel_dispatch_status TEXT, reconciled_at TEXT, reconciliation_status TEXT, reconciliation_note TEXT, receipt_status TEXT);
      CREATE TABLE IF NOT EXISTS read_audit(id TEXT PRIMARY KEY, capability_id TEXT NOT NULL,
        authorization_scope TEXT NOT NULL, state TEXT NOT NULL, started TEXT NOT NULL, finished TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS job_trace_context(job_id TEXT PRIMARY KEY, traceparent TEXT NOT NULL);`);
        if (recover) this.recoverInterruptedJobs();
      });
    } catch (error) {
      this.db.close();
      throw error;
    }
  }

  withTx(fn) {
    this.db.exec('BEGIN IMMEDIATE');
    try {
      const result = fn();
      this.db.exec('COMMIT');
      return result;
    } catch (error) {
      try { this.db.exec('ROLLBACK'); } catch { /* Preserve the transaction's original error. */ }
      throw error;
    }
  }
  recoverInterruptedJobs() {
    for (const job of this.db.prepare("SELECT id FROM jobs WHERE state IN ('running','cancel_requested') ORDER BY created,id").all()) {
      this.change(job.id, 'outcome_unknown', unknownOutcome('Companion restarted before a terminal result was recorded; inspect the affected resources'));
    }
    this.restoreQuarantines();
    this.db.exec(`DELETE FROM resource_locks WHERE lock_state='active' AND NOT EXISTS (
      SELECT 1 FROM jobs WHERE jobs.id=resource_locks.job_id AND state IN ('running','cancel_requested'))`);
  }
  restoreQuarantines(releasedKeys) {
    // A resource has one lock row. After reconciling its owner, transfer any
    // overlap to the next unresolved job in the same transaction.
    const pending = this.db.prepare(`SELECT j.*, o.payload FROM jobs j JOIN operations o ON o.id=j.operation_id
      LEFT JOIN job_controls c ON c.job_id=j.id WHERE j.state='outcome_unknown' AND c.reconciled_at IS NULL ORDER BY j.created,j.id`).all();
    for (const job of pending) {
      const keys = this.writeResourceKeys(JSON.parse(job.payload)).filter(key => !releasedKeys || releasedKeys.has(key));
      this.quarantineResources(job, keys, this.decode(job).result?.error ?? 'Unreconciled execution outcome');
    }
  }
  quarantineResources(job, keys, reason) {
    const lock = this.db.prepare(`INSERT INTO resource_locks VALUES(?,?,?,'quarantined',?,?,?)
      ON CONFLICT(resource_key) DO UPDATE SET job_id=excluded.job_id, operation_key=excluded.operation_key,
        lock_state='quarantined', updated_at=excluded.updated_at, reason=excluded.reason,
        acquired_at=CASE WHEN resource_locks.job_id=excluded.job_id THEN resource_locks.acquired_at ELSE excluded.acquired_at END
      WHERE resource_locks.lock_state='active' AND (resource_locks.job_id=excluded.job_id OR NOT EXISTS (
        SELECT 1 FROM jobs WHERE jobs.id=resource_locks.job_id AND state IN ('running','cancel_requested')))`);
    const time = now();
    for (const key of keys) lock.run(key, job.id, job.operation_key, time, time, reason);
  }

  decode(row) { return row ? { ...row, result: row.result ? JSON.parse(row.result) : null } : null; }
  get(id) {
    const job = this.decode(this.db.prepare('SELECT * FROM jobs WHERE id=?').get(id));
    if (!job) throw new Error('Unknown job ID');
    return job;
  }

  lookupOperation(operationKey) {
    return this.decode(this.db.prepare('SELECT * FROM jobs WHERE operation_key=?').get(operationKey));
  }

  operationState(operationKey) {
    return this.db.prepare('SELECT id AS jobId, state FROM jobs WHERE operation_key=?').get(operationKey);
  }

  traceParent(id) {
    return this.db.prepare('SELECT traceparent FROM job_trace_context WHERE job_id=?').get(id)?.traceparent ?? null;
  }

  recordRead(id, { capabilityId, authorizationScope }, state, started) {
    this.db.prepare('INSERT INTO read_audit VALUES (?,?,?,?,?,?)').run(id, capabilityId, authorizationScope, state, started, now());
  }

  operationFor(job) {
    return JSON.parse(this.db.prepare('SELECT payload FROM operations WHERE id=?').get(job.operation_id).payload);
  }

  operationForKey(operationKey) {
    const row = this.db.prepare('SELECT o.payload FROM jobs j JOIN operations o ON o.id=j.operation_id WHERE j.operation_key=?').get(operationKey);
    return row ? JSON.parse(row.payload) : null;
  }

  addOperation(id, hash, payload) {
    this.db.prepare('INSERT INTO operations VALUES(?,?,?,?)').run(id, hash, JSON.stringify(payload), now());
  }

  queuedJobs() {
    return this.db.prepare("SELECT id FROM jobs WHERE state='queued' ORDER BY created,id").all();
  }

  queuedCount() {
    return this.db.prepare("SELECT count(*) n FROM jobs WHERE state='queued'").get().n;
  }

  recordProgress(id, events) {
    if (!events?.length) return;
    this.withTx(() => {
      const contains = this.db.prepare("SELECT 1 FROM events WHERE job_id=? AND state='progress' AND json_extract(detail,'$.sequence')=?");
      for (const event of events) if (!contains.get(id, event.sequence)) this.recordEvent(id, 'progress', event);
    });
  }

  recordEvent(id, state, detail = null, time = now()) {
    this.db.prepare('INSERT INTO events(job_id,state,at,detail) VALUES(?,?,?,?)').run(id, state, time, detail === null ? null : JSON.stringify(detail));
  }
  // Called only inside the transaction that also updates controls and locks.
  change(id, state, result = null, time = now()) {
    this.db.prepare('UPDATE jobs SET state=?, result=?, updated=? WHERE id=?').run(state, result === null ? null : JSON.stringify(result), time, id);
    this.recordEvent(id, state, result, time);
    return this.get(id);
  }

  start({ preparedId, operationKey }) {
    if (typeof operationKey !== 'string' || !operationKey.trim() || operationKey.length > 200) throw new Error('Stable operationKey required');
    return this.withTx(() => {
      const op = this.db.prepare('SELECT hash FROM operations WHERE id=?').get(preparedId);
      if (!op) throw new Error('Unknown prepared operation');
      const old = this.db.prepare('SELECT * FROM jobs WHERE operation_key=?').get(operationKey);
      if (old) { if (old.hash !== op.hash) throw new Error('Operation key reused with different content'); return this.decode(old); }
      const id = crypto.randomUUID(), time = now();
      this.db.prepare('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)').run(id, operationKey, op.hash, preparedId, 'queued', null, time, time);
      const traceparent = currentTraceparent();
      if (traceparent) this.db.prepare('INSERT INTO job_trace_context VALUES (?, ?)').run(id, traceparent);
      this.recordEvent(id, 'queued', null, time);
      return this.get(id);
    });
  }

  resourceKeys(op) {
    const { args, context, capabilityId } = op;
    if (['ui_snapshot', 'ui_capture'].includes(capabilityId)) return [`uia-read:${args.processId}`];
    const keys = new Set();
    if (args.processId) keys.add(`pro:${args.processId}`);
    const state = context?.state;
    const targets = [...(state?.targets ?? []), ...[...(state?.layers ?? []), ...(state?.tables ?? [])]
      .filter(target => (target.identity?.uri ?? target.uri) === args.layerUri && args.layerUri)];
    const files = [state?.projectPath, args.projectPath, args.outputPath, args.expectedOutputPath, args.reportPath,
      ...(args.outputPaths ?? []), ...(args.inPlacePaths ?? []), ...(args.resources ?? []),
      ...(args.inputDigests ?? []).map(input => input.path), ...(op.evidence?.paths ?? []),
      ...(op.writeBindings ?? []).map(binding => binding.real)];
    for (const target of targets) {
      const source = target.source?.sourcePath;
      if (typeof source === 'string' && path.isAbsolute(source)) files.push(source);
      else if (source || target.uri || target.identity?.uri) keys.add('data:' + (source || target.uri || target.identity.uri).toLowerCase());
    }
    for (const file of files) {
      if (typeof file !== 'string' || !file) continue;
      const dataset = datasetContainerPath(path.resolve(this.root, file)).toLowerCase();
      keys.add('file:' + dataset.replace(/\.(shx|dbf|prj|cpg|sbn|sbx)$/, '.shp'));
    }
    return [...keys].sort();
  }
  writeResourceKeys(op) {
    return this.isReadOnly(op.capabilityId, op.args) ? [] : this.resourceKeys(op);
  }

  claim(id) {
    return this.withTx(() => {
      const job = this.get(id);
      if (job.state !== 'queued') return null;
      if (this.isCancelRequested(id)) {
        this.change(id, 'cancelled', notStarted);
        return null;
      }
      const operation = this.db.prepare('SELECT payload FROM operations WHERE id=?').get(job.operation_id);
      if (!operation) {
        this.change(id, 'failed', { ...notStarted, execution_status: 'rejected_before_execution', error: 'Prepared operation missing; prepare again' });
        return null;
      }
      const op = JSON.parse(operation.payload);
      const keys = this.writeResourceKeys(op);
      const findLock = this.db.prepare('SELECT job_id, lock_state FROM resource_locks WHERE resource_key=?');
      const locks = keys.map(key => findLock.get(key)).filter(Boolean);
      const blockingJobs = [...new Set(locks.filter(lock => lock.lock_state === 'quarantined').map(lock => lock.job_id))];
      if (blockingJobs.length) {
        this.change(id, 'failed', this.diagnoseFailure(op, { ...notStarted, execution_status: 'rejected_before_execution',
          error: 'RESOURCE_QUARANTINED: inspect the affected resources and call reconcile_outcome for ' + blockingJobs.join(', '),
          quarantine: { blockingJobs } }));
        return null;
      }
      if (locks.length) return null;
      const time = now();
      const insert = this.db.prepare("INSERT INTO resource_locks VALUES(?,?,?,'active',?,?,NULL)");
      for (const key of keys) insert.run(key, id, job.operation_key, time, time);
      return { job: this.change(id, 'running', null, time), op, keys };
    });
  }

  async finish(job, keys, { state, result }) {
    const dir = path.join(this.stateDir, 'receipts');
    const receipt = path.join(dir, job.id + '.json');
    const temporary = receipt + '.' + crypto.randomUUID() + '.tmp';
    let receiptError;
    try {
      await fs.mkdir(dir, { recursive: true });
      await fs.writeFile(temporary, JSON.stringify({ jobId: job.id, operationKey: job.operation_key, ...result }, null, 2), { flag: 'wx' });
      await fs.rename(temporary, receipt);
    } catch (error) {
      receiptError = { type: 'ReceiptWriteFailed', text: error.message };
      await fs.unlink(temporary).catch(() => {});
      result = { ...result, warnings: [...(result.warnings ?? []), receiptError], warning_count: (result.warning_count ?? 0) + 1 };
    }
    this.withTx(() => {
      this.db.prepare(`INSERT INTO job_controls(job_id,receipt_status) VALUES(?,?)
        ON CONFLICT(job_id) DO UPDATE SET receipt_status=excluded.receipt_status`).run(job.id, receiptError ? 'write_failed' : 'written');
      if (receiptError) this.recordEvent(job.id, 'warning', receiptError);
      this.change(job.id, state, result);
      if (state === 'outcome_unknown') this.quarantineResources(job, keys, result.error ?? 'Unreconciled execution outcome');
      else this.db.prepare('DELETE FROM resource_locks WHERE job_id=?').run(job.id);
    });
  }

  isCancelRequested(id) {
    return Boolean(this.db.prepare('SELECT cancel_requested_at FROM job_controls WHERE job_id=?').get(id)?.cancel_requested_at);
  }
  requestCancellation(id) {
    return this.withTx(() => {
      const current = this.get(id);
      if (!['queued', 'running', 'cancel_requested'].includes(current.state)) return current;
      const time = now();
      this.db.prepare(`INSERT INTO job_controls(job_id,cancel_requested_at) VALUES(?,?)
        ON CONFLICT(job_id) DO UPDATE SET cancel_requested_at=COALESCE(job_controls.cancel_requested_at,excluded.cancel_requested_at)`).run(id, time);
      if (current.state === 'queued') return this.change(id, 'cancelled', notStarted, time);
      if (current.state === 'cancel_requested') return current;
      return this.change(id, 'cancel_requested', { note: 'Cancellation requested; stop is not yet confirmed; outputs must be inspected.' }, time);
    });
  }

  recordCancelDispatch(jobId, attempt, status, error) {
    this.withTx(() => {
      const time = now();
      if (status === 'dispatching') {
        this.db.prepare('UPDATE job_controls SET cancel_dispatched_at=?, cancel_dispatch_status=? WHERE job_id=?').run(time, status, jobId);
      } else this.db.prepare('UPDATE job_controls SET cancel_dispatch_status=? WHERE job_id=?').run(status, jobId);
      this.recordEvent(jobId, 'cancel_dispatch', { attempt, status, ...(error !== undefined ? { error } : {}) }, time);
    });
  }

  reconcileOutcome({ jobId, resolution, evidenceSummary, authorizationScope }) {
    if (!reconciliationResolutions.has(resolution)) throw new Error('A supported outcome resolution is required');
    if (typeof evidenceSummary !== 'string' || !evidenceSummary.trim()) throw new Error('Outcome evidence summary required');
    if (typeof authorizationScope !== 'string' || !authorizationScope.trim()) throw new Error('Current task authorization scope required');
    return this.withTx(() => {
      const job = this.get(jobId);
      if (job.state !== 'outcome_unknown') throw new Error('Only outcome_unknown jobs can be reconciled');
      const prior = job.result?.reconciliation;
      if (prior?.resolution === resolution && prior.evidenceSummary === evidenceSummary && prior.authorizationScope === authorizationScope) return job;
      const reconciledAt = now(), reconciliation = { resolution, evidenceSummary, authorizationScope, reconciledAt };
      const releasedKeys = new Set(this.db.prepare("SELECT resource_key FROM resource_locks WHERE job_id=? AND lock_state='quarantined'").all(jobId).map(row => row.resource_key));
      this.db.prepare(`INSERT INTO job_controls(job_id,reconciled_at,reconciliation_status,reconciliation_note) VALUES(?,?,?,?)
        ON CONFLICT(job_id) DO UPDATE SET reconciled_at=excluded.reconciled_at, reconciliation_status=excluded.reconciliation_status,
        reconciliation_note=excluded.reconciliation_note`).run(jobId, reconciledAt, resolution, JSON.stringify({ evidenceSummary, authorizationScope }));
      this.db.prepare('UPDATE jobs SET result=?, updated=? WHERE id=?').run(JSON.stringify({ ...job.result, reconciliation }), reconciledAt, jobId);
      this.recordEvent(jobId, 'reconciled', reconciliation, reconciledAt);
      this.db.prepare("DELETE FROM resource_locks WHERE job_id=? AND lock_state='quarantined'").run(jobId);
      if (releasedKeys.size) this.restoreQuarantines(releasedKeys);
      return this.get(jobId);
    });
  }

  close() {
    this.db.close();
  }
}

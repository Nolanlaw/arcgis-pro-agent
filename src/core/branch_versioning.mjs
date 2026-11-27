import { createHash, randomUUID } from 'node:crypto';

const guid = /^\{?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}?$/i;
const identifier = value => (typeof value === 'string' ? guid.exec(value)?.[1].toUpperCase() : null);
const stableJson = value => JSON.stringify(value, (_, item) => item && typeof item === 'object' && !Array.isArray(item)
  ? Object.fromEntries(Object.entries(item).sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0))
  : item);

export function branchLockRules(enterpriseVersion) {
  const major = /^(\d+)(?:\.\d+){0,2}$/.exec(String(enterpriseVersion))?.[1];
  if (!major) throw Error('A discovered ArcGIS Enterprise release is required');
  const modern = Number(major) >= 12;
  return {
    enterpriseVersion: String(enterpriseVersion),
    sharedReadWithWriter: modern,
    applyEditsRequiresWriteLock: !modern,
    reconcileRequiresExclusiveAccess: true,
    blocksNewLocksAfterReconcile: modern,
    reconcileSavesPendingEdits: modern,
    postRetainsWriteLock: true,
  };
}

function normalizeConflicts(rows) {
  if (!Array.isArray(rows) || !rows.length) throw Error('Conflict details need GlobalIDs, feature classes and field differences');
  const identities = new Set();
  return rows.map(row => {
    const globalId = identifier(row.globalId);
    if (!globalId || typeof row.featureClass !== 'string' || !row.featureClass.trim() ||
        !Array.isArray(row.fields) || !row.fields.length) throw Error('Incomplete branch conflict identity');
    const fields = new Set();
    return {
      globalId: '{' + globalId + '}', featureClass: row.featureClass,
      fields: row.fields.map(item => {
        if (typeof item.field !== 'string' || !item.field.trim() || fields.has(item.field) ||
            !['base', 'edit', 'target'].every(key => Object.hasOwn(item, key))) {
          throw Error('Branch conflicts require distinct fields and base, edit and target values');
        }
        fields.add(item.field);
        const key = stableJson([row.featureClass, globalId, item.field]);
        if (identities.has(key)) throw Error('Duplicate branch conflict');
        identities.add(key);
        return { field: item.field, base: item.base, edit: item.edit, target: item.target };
      }).sort((a, b) => a.field.localeCompare(b.field)),
    };
  }).sort((a, b) => a.featureClass.localeCompare(b.featureClass) || a.globalId.localeCompare(b.globalId));
}

function conflictDecisions(conflicts, approval) {
  if (!approval?.conflictSetId || approval.conflictSetId !== conflicts?.id ||
      !Array.isArray(approval.decisions) || typeof approval.approvedBy !== 'string' || !approval.approvedBy.trim()) {
    throw Error('Explicit approval for the observed conflict set is required');
  }
  const expected = new Set(conflicts.rows.flatMap(row => row.fields.map(({ field }) =>
    stableJson([row.featureClass, identifier(row.globalId), field]))));
  for (const decision of approval.decisions) {
    if (!expected.delete(stableJson([decision.featureClass, identifier(decision.globalId), decision.field])) ||
        !['edit', 'target'].includes(decision.take)) throw Error('Approve one explicit resolution per conflicting field');
  }
  if (expected.size) throw Error('Approve one explicit resolution per conflicting field');
  return { conflictSetId: conflicts.id, approvedBy: approval.approvedBy, decisions: approval.decisions };
}

/**
 * An authorized adapter supplies getVersionStatus and command, plus readConflicts
 * if reconcile does not contain normalized field-level conflicts. An uncertain
 * command may be confirmed only by operation-specific evidence from that adapter.
 */
export class BranchVersioningSession {
  #state = 'idle';
  #lock = 'none';
  #busy = false;
  #rules = null;
  #reconciled = false;
  #reconcileSavedEdits = false;
  #conflicts = null;
  #attempts = new Set();
  #pending = null;
  #retry = null;

  constructor(transport, { versionName, sessionId = randomUUID() }) {
    if (!transport?.getVersionStatus || !transport?.command || !versionName?.includes('.') || !identifier(sessionId)) {
      throw Error('A Version Management transport, qualified version name and session GUID are required');
    }
    this.transport = transport;
    Object.defineProperties(this, {
      versionName: { value: versionName, enumerable: true },
      sessionId: { value: '{' + identifier(sessionId) + '}', enumerable: true },
    });
  }

  snapshot() {
    return structuredClone({
      versionName: this.versionName, sessionId: this.sessionId, state: this.#state,
      lock: this.#pending ? 'unknown' : this.#lock, lockRules: this.#rules,
      reconciled: this.#reconciled, reconcileSavedVersionEdits: this.#reconcileSavedEdits,
      conflicts: this.#conflicts,
      ...(this.#pending && { pending: { action: this.#pending.action, operationKey: this.#pending.operationKey } }),
      ...(this.#retry && { retryOperationKey: this.#retry.operationKey }),
    });
  }

  #identity(extra = {}) {
    return { ...extra, versionName: this.versionName, sessionId: this.sessionId };
  }

  async #status(extra) {
    const observed = await this.transport.getVersionStatus(this.#identity(extra));
    if (observed?.versionName !== this.versionName) throw Error('Version status identity mismatch');
    this.#rules = branchLockRules(observed.enterpriseVersion);
    return observed;
  }

  async #exclusive(operation) {
    if (this.#busy) throw Error('Branch session operation in progress');
    this.#busy = true;
    try {
      return await operation();
    } finally {
      this.#busy = false;
    }
  }

  #guard(states) {
    if (this.#pending) throw Error('OUTCOME_UNKNOWN: query the server version status before any mutation');
    if (!states.includes(this.#state)) throw Error('Branch operation is invalid in state ' + this.#state);
  }

  #checkLocks(action, status) {
    const others = (status.locks ?? []).filter(lock => identifier(lock.sessionId) !== identifier(this.sessionId));
    if (others.some(lock => status.identity && lock.identity === status.identity)) {
      throw Error('This identity already holds a different session lock on the version');
    }
    if ((action === 'startReading' || action === 'startEditing') && status.reconcileLock === true) {
      throw Error('A reconcile currently prevents acquiring a lock');
    }
    if (action === 'startReading' && !this.#rules.sharedReadWithWriter && others.some(lock => lock.type === 'write')) {
      throw Error('An exclusive write lock prevents shared reads on this release');
    }
    if (action === 'startEditing' && others.some(lock => lock.type === 'write' || !this.#rules.sharedReadWithWriter)) {
      throw Error('Existing branch locks prevent the write lock');
    }
    if (action === 'reconcile' && others.length) throw Error('Reconcile requires exclusive access to the branch version');
  }

  #recordConflicts(rows) {
    const normalized = normalizeConflicts(rows);
    this.#conflicts = {
      id: createHash('sha256').update(stableJson([this.versionName, this.sessionId, normalized])).digest('hex'),
      rows: normalized,
    };
  }

  #accept(attempt, response) {
    const { action } = attempt;
    const conflict = action === 'reconcile' && response?.hasConflicts === true && response.didPost === false;
    if (!conflict && response?.success === false && response.error && response.didPost !== true) {
      this.#state = attempt.previous;
      return false;
    }
    if ((!conflict && response?.success !== true) || (action === 'reconcile' &&
        (response.didPost !== false || typeof response.hasConflicts !== 'boolean'))) {
      throw Error('Unconfirmed Version Management response');
    }
    if (action === 'startReading') this.#lock = 'read';
    if (action === 'startEditing') this.#lock = 'write';
    if (action === 'stopEditing') this.#lock = 'read';
    if (action === 'stopReading') this.#lock = 'none';
    if (action === 'reconcile') {
      this.#reconciled = !conflict;
      this.#reconcileSavedEdits ||= !conflict && this.#rules.reconcileSavesPendingEdits;
      this.#conflicts = null;
      if (conflict && response.conflicts) {
        try { this.#recordConflicts(response.conflicts); }
        catch { /* The explicit conflict read remains available. */ }
      }
    }
    if (action === 'resolveConflicts' || action === 'stopEditing') {
      this.#conflicts = null;
      this.#reconciled = false;
    }
    this.#state = conflict ? 'conflicts_detected' : attempt.next;
    return true;
  }

  async #command(action, operationKey, params, next, transitional) {
    if (typeof operationKey !== 'string' || !operationKey.trim()) throw Error('A stable operation key is required');
    const signature = stableJson([action, params]);
    const retry = this.#retry?.operationKey === operationKey && this.#retry.signature === signature;
    if (this.#retry && !retry) throw Error('Retry the confirmed-unapplied command with its original key and arguments');
    if (this.#attempts.has(operationKey) && !retry) throw Error('Branch operation key is already reserved');
    const status = await this.#status();
    this.#checkLocks(action, status);
    const attempt = { action, operationKey, signature, next, previous: this.#state };
    this.#attempts.add(operationKey);
    this.#retry = null;
    if (transitional) this.#state = transitional;
    let accepted;
    try {
      const response = await this.transport.command(action, this.#identity({ ...params, operationKey }));
      accepted = this.#accept(attempt, response);
    } catch {
      this.#state = 'outcome_unknown';
      this.#pending = attempt;
      return this.snapshot();
    }
    if (!accepted) throw Error('Version Management rejected ' + action);
    return this.snapshot();
  }

  startReading(operationKey) {
    return this.#exclusive(() => {
      this.#guard(['idle']);
      return this.#command('startReading', operationKey, {}, 'reading');
    });
  }

  startEditing(operationKey) {
    return this.#exclusive(() => {
      this.#guard(['reading']);
      return this.#command('startEditing', operationKey, {}, 'edit_session_open');
    });
  }

  reconcile(operationKey) {
    return this.#exclusive(() => {
      this.#guard(['edit_session_open']);
      if (this.#reconciled) throw Error('This session already has a reconcile; post or close it');
      return this.#command('reconcile', operationKey,
        { abortIfConflicts: true, conflictDetection: 'byAttribute', withPost: false }, 'edit_session_open', 'reconciling');
    });
  }

  inspectConflicts() {
    return this.#exclusive(async () => {
      this.#guard(['conflicts_detected']);
      if (!this.#conflicts) {
        if (!this.transport.readConflicts) throw Error('The transport must supply field-level conflict details');
        this.#recordConflicts(await this.transport.readConflicts(this.#identity()));
      }
      return this.snapshot();
    });
  }

  approveConflicts(approval, operationKey) {
    return this.#exclusive(() => {
      this.#guard(['conflicts_detected']);
      return this.#command('resolveConflicts', operationKey, conflictDecisions(this.#conflicts, approval), 'edit_session_open');
    });
  }

  post(operationKey) {
    return this.#exclusive(() => {
      this.#guard(['edit_session_open']);
      if (!this.#reconciled) throw Error('An accepted conflict-free reconcile is required before post');
      return this.#command('post', operationKey, {}, 'committed', 'posting');
    });
  }

  close(operationKey) {
    return this.#exclusive(async () => {
      this.#guard(['reading', 'edit_session_open', 'conflicts_detected', 'committed', 'aborted']);
      if (typeof operationKey !== 'string' || !operationKey.trim()) throw Error('A stable close key is required');
      const committed = this.#state === 'committed';
      if (this.#lock === 'write') {
        await this.#command('stopEditing', operationKey + ':edit', { saveEdits: committed }, committed ? 'committed' : 'reading');
        if (this.#pending) return this.snapshot();
      }
      if (this.#lock === 'read') {
        return this.#command('stopReading', operationKey + ':read', {}, committed ? 'committed' : 'aborted');
      }
      return this.snapshot();
    });
  }

  reconcileOutcome() {
    return this.#exclusive(async () => {
      if (!this.#pending) throw Error('No uncertain branch operation to reconcile');
      const attempt = this.#pending;
      const { action, operationKey } = attempt;
      const { operationOutcome: outcome } = await this.#status({ action, operationKey });
      if (outcome?.operationKey !== operationKey || outcome.action !== action ||
          identifier(outcome.sessionId) !== identifier(this.sessionId)) return this.snapshot();
      if (outcome.status === 'applied') {
        try {
          if (outcome.response?.success === false && outcome.response.hasConflicts !== true) return this.snapshot();
          this.#accept(attempt, outcome.response);
          this.#pending = null;
        } catch { return this.snapshot(); }
      } else if (outcome.status === 'not_applied') {
        this.#state = attempt.previous;
        this.#retry = attempt;
        this.#pending = null;
      }
      return this.snapshot();
    });
  }
}

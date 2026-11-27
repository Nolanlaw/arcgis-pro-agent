const rule = (rootCauseId, probe, action, { retryable = false, human = false, severity = 'error' } = {}) => ({
  rootCauseId, severity, recommendedProbes: [probe], remediationSteps: [action], retryable, requiresHumanDecision: human,
});

const rules = {
  '000464': rule('schema_lock_unresolved', 'Run TestSchemaLock and identify the lock owner or mount mode', 'Release only the identified lock or create a new authorized working copy', { human: true }),
  '000732': rule('dataset_unresolved', 'Check arcpy.Exists on the explicit path, mount alias and backend', 'Bind the existing file or dataset member and refresh target metadata'),
  '000210': rule('output_creation_failed', 'Check output parent, free space, format, filename and mount write mode', 'Choose a valid new output in an admitted writable workspace'),
  '000824': rule('extension_unlicensed', 'Check the required extension in the same Pro runtime', 'Use a licensed extension or choose an approved tool that meets the task', { human: true }),
  '000816': rule('tool_invalid', 'Describe the installed tool and validate model/toolbox dependencies', 'Repair or locate the intended toolbox or replace the invalid model step'),
  '000539': rule('python_expression_invalid', 'Check Calculate Field expression mode, field names and the inner exception', 'Correct the expression or code block against the actual schema'),
  '001156': rule('field_value_incompatible', 'Compare the rejected values with destination type, width and nullability', 'Stage a lossless compatible field definition or explicitly transform values', { human: true }),
  '000622': rule('gp_parameter_validation_failed', 'Read nested GP messages and GetParameterInfo for this installed tool', 'Rebind actual callable parameters and revalidate the input'),
  '000628': rule('gp_parameter_value_invalid', 'Compare the failing parameter position, datatype, domain and multi-value shape', 'Bind using callIndex and supply a value in the declared domain'),
  '002041': rule('network_topology_dirty', 'Identify the reported network feature and dirty area in the trace or subnetwork', 'Validate the affected network topology before running the operation again', { human: true }),
  '000725': rule('output_already_exists', 'Check the physical file or geodatabase member and the preceding receipt', 'Use a new output path or reconcile the existing outcome', { human: true }),
  '000358': rule('sql_dialect_or_field_invalid', 'Inspect workspace SQL dialect, field types and the literal/identifier quoting', 'Rebuild the predicate using the actual field names and accepted SQL syntax'),
  '999999': rule('gp_internal_failure_unresolved', 'Capture inner messages, dataset geometry, workspace format and Pro build', 'Isolate the smallest failing input and inspect any staged output before another write', { human: true }),
  '000229': rule('dataset_open_failed', 'Check arcpy.Exists, file format, connection and workspace access', 'Rebind an accessible dataset of a supported type'),
  '000354': rule('invalid_dataset_name', 'Run ValidateTableName in the destination workspace', 'Choose a new valid dataset name with the destination format limits'),
  '000728': rule('field_missing', 'Compare ListFields names, aliases and qualified joined fields', 'Bind the actual field or create it on a working copy first'),
  '000840': rule('gp_input_type_mismatch', 'Compare Describe dataType with the tool parameter type', 'Supply the required layer/table/raster or stage a supported conversion'),
  '000865': rule('unavailable_input', 'Check input existence, type and supported format under the executing identity', 'Stage an admitted usable input or correct the tool parameter'),
  '000800': rule('parameter_domain_mismatch', 'Compare the provided value with the installed parameter filter list', 'Choose an allowed value from the installed tool metadata'),
  '000117': rule('empty_gp_output', 'Read output count, source count, extent, CRS and selection', 'Confirm emptiness is expected or correct the input scope', { severity: 'warning', human: true }),
  STALE_CONTEXT: rule('native_context_changed', 'Inspect current instance, target revision and selection', 'Prepare a new operation against the current context', { retryable: true }),
  STALE_INPUT: rule('prepared_input_changed', 'Compare the prepared and current dataset fingerprints', 'Review the changed input and prepare a new operation', { human: true }),
  RESOURCE_QUARANTINED: rule('unreconciled_write', 'Look up the blocking job and independently read its affected outputs', 'Reconcile the observed outcome before another write', { human: true, severity: 'critical' }),
  UNKNOWN_CRS: rule('crs_unknown', 'Read the dataset spatial reference and reliable source metadata', 'Obtain the source CRS before defining or transforming coordinates', { human: true }),
  EMPTY_SELECTION: rule('selection_is_empty', 'Read the live selection count, definition query and target layer', 'Correct the selection or confirm an intended empty result', { human: true }),
  MOUNT_READ_DENIED: rule('mount_read_denied', 'Resolve the dataset against current read mounts', 'Stage the input within an authorized mount', { human: true }),
  MOUNT_WRITE_DENIED: rule('mount_write_denied', 'Check the admitted target and the exact mount ACL', 'Choose an authorized working copy or new writable destination', { human: true }),
  USE_CHECKED_REPROJECT: rule('checked_reprojection_required', 'Check input/output horizontal and vertical datums and installed transformations', 'Freeze the intended source and use worker.reproject with an explicit transformation', { human: true }),
  MISSING_TRANSFORMATION: rule('datum_transformation_required', 'List installed transformations for the CRS pair and project extent', 'Choose an applicable installed transformation and prepare again', { human: true }),
  CAMEL_TAINT_VIOLATION: rule('untrusted_data_in_gis_control', 'Review the blocked broker method and sensitive argument trace', 'Bind tool names, paths and authorization from the approved task before processing external data', { human: true, severity: 'critical' }),
  CAMEL_AST_REJECTED: rule('codeact_shape_rejected', 'Read the rejected line and the allowed computational subset', 'Use pure computation and one of the typed GIS methods'),
  CAMEL_TIMEOUT: rule('codeact_deadline_exceeded', 'Review the sandbox step trace and any in-flight GP receipt', 'Bound iteration and reconcile staged effects before another attempt', { human: true }),
  CAMEL_DISABLED: rule('codeact_disabled', 'Read the CodeAct opt-out and deployment configuration', 'Use the declared GIS capability directly or ask the deployment owner', { human: true }),
  CAMEL_ISOLATION_UNAVAILABLE: rule('codeact_isolation_unavailable', 'Check Windows AppContainer and Job Object launch in the daemon environment', 'Restore compatible OS isolation before enabling CodeAct', { human: true }),
  MISSING_GP_PARAMETER: rule('gp_required_argument_missing', 'Read the required callable arguments in the installed tool description', 'Supply the named input or declared output'),
  UNKNOWN_GP_PARAMETER: rule('gp_argument_name_unknown', 'Compare the parameter names with GetParameterInfo', 'Use the exact argument name from the installed tool'),
  DERIVED_GP_PARAMETER: rule('gp_derived_argument_supplied', 'Compare the requested parameter callIndex and resultIndex', 'Read the derived output from the result'),
  GP_PARAMETER_METADATA_REQUIRED: rule('gp_metadata_missing', 'Describe the exact installed GP tool', 'Supply its metadata or reuse the session description cache'),
  CONFLICTING_GP_PARAMETERS: rule('gp_argument_forms_conflict', 'Compare the positional array with the named binding', 'Send one argument form or make both agree'),
  INVALID_GP_METADATA: rule('gp_metadata_invalid', 'Check tool identity and contiguous callable indexes', 'Refresh the installed GP description'),
};

const variants = {
  '000464': [
    ['readOnlyMount', /\b(?:read[- ]only mount|MOUNT_WRITE_DENIED)\b/i,
      rule('schema_lock_read_only_mount', 'Identify the mount write mode and working-copy permissions', 'Stage a copy on a writable task mount', { human: true })],
    ['sameProcessCursorOpen', /\b(?:same[- ]process cursor|unreleased cursor|cursor still open)\b/i,
      rule('schema_lock_same_process_cursor', 'Check cursor and editor lifetimes in the worker holding the dataset', 'Close the owning cursor or editing scope and run TestSchemaLock', { retryable: true })],
    ['externalLockOwner', /\b(?:external lock owner|lock held by (?:ArcGIS Pro|PID \d+)|external process confirmed)\b/i,
      rule('schema_lock_external_process', 'Correlate the lock file or Pro map reference with its owning process', 'Ask the owner to release the dataset and run TestSchemaLock', { human: true })],
  ],
  '000210': [
    ['readOnlyMount', /\b(?:read[- ]only mount|MOUNT_WRITE_DENIED)\b/i, rules.MOUNT_WRITE_DENIED],
    ['outputExists', /\boutput (?:dataset )?already exists\b/i, rules['000725']],
    ['diskFull', /\b(?:disk full|insufficient disk space)\b/i, rule('output_disk_full', 'Check free space in output and scratch volumes', 'Free authorized scratch space or select a writable volume with capacity', { human: true })],
  ],
  '000732': [
    ['datasetExists', /\b(?:unsupported data type|data type is not supported)\b/i,
      rule('dataset_type_unsupported', 'Compare the existing dataset format with the tool input type', 'Supply a supported dataset view or convert a staged copy')],
  ],
  '000622': [
    ['datumTransformationMissing', /\b(?:no (?:valid |installed )?datum transformation|datum transformation.*(?:missing|required))\b/i, rules.MISSING_TRANSFORMATION],
    ['unknownCrs', /\b(?:unknown spatial reference|UNKNOWN_CRS)\b/i, rules.UNKNOWN_CRS],
  ],
  '000628': [
    ['datumTransformationMissing', /\b(?:no (?:valid |installed )?datum transformation|datum transformation.*(?:missing|required))\b/i, rules.MISSING_TRANSFORMATION],
    ['parameterOrderMismatch', /\b(?:parameter order|callIndex mismatch)\b/i,
      rule('gp_parameter_order_mismatch', 'Read GetParameterInfo including derived outputs and callIndex', 'Bind named arguments and compare the resulting callable array')],
  ],
  '000539': [
    ['arcadeExpression', /\b(?:Arcade expression|Arcade profile)\b/i,
      rule('arcade_expression_invalid', 'Evaluate the expression in the matching Arcade profile with the real field types', 'Correct Arcade syntax or available variables')],
    ['fieldMissing', /\binvalid field\b/i, rules['000728']],
  ],
};

const esriCodes = /\b\d{6}\b/g;
const fallback = rule('unclassified_failure', 'Read the original error and the job context or backend messages', 'Identify the failed precondition and confirm persistence before any retry', { human: true });

export function diagnoseError(error, signals = {}) {
  const message = typeof error === 'string' ? error : error?.message ?? '';
  const explicit = typeof error === 'object' && error?.code != null ? String(error.code) : null;
  const matchedEsri = [...message.matchAll(esriCodes)].map(([code]) => code).filter(code => Object.hasOwn(rules, code));
  const leading = /^([A-Z][A-Z0-9_]+)(?::|\s|$)/.exec(message)?.[1];
  const errorCode = explicit && Object.hasOwn(rules, explicit) ? explicit
    : matchedEsri.find(code => !['000622', '999999'].includes(code)) ?? matchedEsri[0]
      ?? (leading && Object.hasOwn(rules, leading) ? leading : null)
      ?? (/\bGP output already exists\b|\bOutput already exists\b/i.test(message) ? '000725' : null)
      ?? (/\bMISSING_(?:DATUM_)?TRANSFORM(?:ATION)?\b/.test(message) ? 'MISSING_TRANSFORMATION' : 'UNKNOWN_ERROR');
  for (const [signal, pattern, match] of variants[errorCode] ?? []) {
    if (signals?.[signal] === true || (signals?.[signal] !== false && pattern.test(message))) {
      return { errorCode, ...structuredClone(match), signalMatched: signals?.[signal] === true ? 'probe:' + signal : 'message:' + signal };
    }
  }
  return { errorCode, ...structuredClone(rules[errorCode] ?? fallback), signalMatched: errorCode === 'UNKNOWN_ERROR' ? null : 'code:' + errorCode };
}

export class RootCauseCircuitBreaker {
  #scopes = new Map();
  #threshold;

  constructor({ threshold = 3 } = {}) {
    if (!Number.isSafeInteger(threshold) || threshold < 1) throw Error('Circuit breaker threshold must be a positive integer');
    this.#threshold = threshold;
  }

  status(scopeKey, diagnosis) {
    const consecutiveFailures = this.#scopes.get(scopeKey)?.get(diagnosis.rootCauseId) ?? 0;
    const circuitOpen = consecutiveFailures >= this.#threshold;
    return {
      consecutiveFailures, circuitOpen,
      ...(circuitOpen && { inputRequired: {
        kind: 'human_decision', reason: 'repeated_root_cause', scopeKey, rootCauseId: diagnosis.rootCauseId,
        question: 'Confirm the observed probe results and choose an authorized remediation before retrying.',
        recommendedProbes: diagnosis.recommendedProbes, remediationSteps: diagnosis.remediationSteps,
      } }),
    };
  }

  recordFailure(scopeKey, diagnosis) {
    let causes = this.#scopes.get(scopeKey);
    if (!causes) this.#scopes.set(scopeKey, causes = new Map());
    const { rootCauseId } = diagnosis;
    causes.set(rootCauseId, Math.min(this.#threshold, (causes.get(rootCauseId) ?? 0) + 1));
    return this.status(scopeKey, diagnosis);
  }

  recordSuccess(scopeKey, rootCauseId) {
    if (rootCauseId === undefined) this.#scopes.delete(scopeKey);
    else {
      const causes = this.#scopes.get(scopeKey);
      if (causes?.delete(rootCauseId) && !causes.size) this.#scopes.delete(scopeKey);
    }
  }
}

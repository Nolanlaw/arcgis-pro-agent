import { isDeepStrictEqual } from 'node:util';
import * as z from 'zod/v4';

const metadataEntry = z.looseObject({
  name: z.string().min(1),
  callIndex: z.number().int().min(0).max(255).nullable().optional(),
  required: z.union([z.boolean(), z.enum(['Required', 'Optional', 'Derived', 'required', 'optional', 'derived'])]).optional(),
  parameterType: z.string().optional(),
  direction: z.enum(['Input', 'Output', 'input', 'output']),
  default: z.unknown().optional(),
});
const entries = z.array(metadataEntry).max(256);
export const gpParameterMetadata = z.union([entries, z.looseObject({
  tool: z.string().optional(),
  parameters: entries,
})]);
export const gpToolKey = tool => tool.split('.').reverse().join('_').toLowerCase();

export function gpParameterFields(valueSchema) {
  return {
    parameters: z.array(valueSchema).max(256).optional(),
    namedParameters: z.record(z.string().min(1), valueSchema).optional(),
    parameterMetadata: gpParameterMetadata.optional(),
  };
}

export function requireGpParameters(args, context) {
  if (args.parameters === undefined && args.namedParameters === undefined) {
    context.addIssue({ code: 'custom', message: 'Supply parameters or namedParameters' });
  }
}

export function bindNamedGpParameters(named, description, tool) {
  if (description === undefined) {
    throw Error('GP_PARAMETER_METADATA_REQUIRED: supply parameterMetadata or describe the installed tool in this daemon session');
  }
  const metadata = gpParameterMetadata.parse(description);
  if (!Array.isArray(metadata) && metadata.tool && tool && gpToolKey(metadata.tool) !== gpToolKey(tool)) {
    throw Error('INVALID_GP_METADATA: parameter metadata describes a different tool');
  }
  const byName = new Map(), byIndex = new Map();
  for (const parameter of Array.isArray(metadata) ? metadata : metadata.parameters) {
    const { name, callIndex } = parameter;
    const kind = String(parameter.parameterType ?? parameter.required).toLowerCase();
    const derived = kind === 'derived' || (callIndex === null && parameter.direction.toLowerCase() === 'output');
    if (byName.has(name)) throw Error('INVALID_GP_METADATA: duplicate parameter name ' + name);
    byName.set(name, { derived });
    if (derived) continue;
    if (!Number.isSafeInteger(callIndex) || byIndex.has(callIndex)) {
      throw Error('INVALID_GP_METADATA: missing or duplicate callIndex for ' + name);
    }
    byIndex.set(callIndex, {
      name, required: kind === 'required' || parameter.required === true, defaultValue: parameter.default,
    });
  }
  for (const name of Object.keys(named)) {
    if (!byName.has(name)) throw Error('UNKNOWN_GP_PARAMETER: ' + name);
    if (byName.get(name).derived) throw Error('DERIVED_GP_PARAMETER: ' + name + ' is an output reported by ArcPy');
  }
  const ordered = [];
  for (let index = 0; index < byIndex.size; index++) {
    const parameter = byIndex.get(index);
    if (!parameter) throw Error('INVALID_GP_METADATA: callIndex must be contiguous from zero');
    const supplied = Object.hasOwn(named, parameter.name);
    const value = supplied ? named[parameter.name] : parameter.defaultValue;
    if (parameter.required && (!supplied || value === null || value === undefined || value === '' || value === '#')) {
      throw Error('MISSING_GP_PARAMETER: ' + parameter.name);
    }
    ordered.push(value ?? null);
  }
  return ordered;
}

export function compileGpArguments(args, cachedMetadata) {
  const { namedParameters, parameterMetadata, parameters, ...request } = args;
  if (namedParameters === undefined) return { ...request, parameters };
  const bound = bindNamedGpParameters(namedParameters, parameterMetadata ?? cachedMetadata, args.tool ?? args.toolName);
  if (parameters !== undefined && !isDeepStrictEqual(parameters, bound)) {
    throw Error('CONFLICTING_GP_PARAMETERS: parameters and namedParameters produce different argument lists');
  }
  return { ...request, parameters: bound };
}

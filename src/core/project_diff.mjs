import { createHash } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import * as z from 'zod/v4';

const name = z.string().trim().min(1).max(4096);
const identity = { id: name, name };
const properties = z.record(z.string(), z.json());
const ordered = { order: z.number().int().nonnegative().optional() };
const spatialReference = z.strictObject({
  wkid: z.number().int().nonnegative(), wkt: z.string().max(65536).optional(),
});
export const drawingMetricsSchema = z.strictObject({
  featureCount: z.number().int().nonnegative(),
  symbolComplexity: z.number().min(1).optional(),
  hasSpatialIndex: z.boolean().optional(),
  onTheFlyProjection: z.boolean().optional(),
});
const layer = z.strictObject({
  ...identity, ...ordered, groupId: name.optional(), sourcePath: name.optional(),
  definitionQuery: z.string().max(65536).optional(), visible: z.boolean().optional(),
  transparency: z.number().min(0).max(100).optional(), symbolSummary: properties.optional(),
  spatialReference: spatialReference.optional(), drawing: drawingMetricsSchema.optional(),
});
const map = z.strictObject({
  ...identity, spatialReference: spatialReference.optional(), layers: z.array(layer).max(2000).default([]),
});
const element = z.strictObject({
  ...identity, ...ordered, type: name, visible: z.boolean().optional(), properties: properties.optional(),
});
const layout = z.strictObject({
  ...identity, elements: z.array(element).max(1000).default([]), properties: properties.optional(),
  exportSettings: properties.optional(),
});
export const projectSnapshotSchema = z.strictObject({
  projectPath: name.optional(), maps: z.array(map).max(200).default([]),
  layouts: z.array(layout).max(200).default([]), exportSettings: properties.optional(),
});
const changeSchema = z.strictObject({
  action: z.enum(['add', 'modify', 'remove']), path: z.array(name).min(1).max(6),
  before: z.json().optional(), after: z.json().optional(), requiresConfirmation: z.boolean(),
});
const hash = z.string().regex(/^[a-f0-9]{64}$/);
const diffFields = {
  baseFingerprint: hash, targetFingerprint: hash, changes: z.array(changeSchema).max(30000),
};
export const projectDiffSchema = z.strictObject(diffFields);
export const projectApplyPlanSchema = z.strictObject({
  ...diffFields, requiresConfirmation: z.boolean(), confirmationToken: hash.nullable(),
});
export const drawingLayersSchema = z.array(z.strictObject({ id: name, name, visible: z.boolean().optional(),
  ...drawingMetricsSchema.shape })).max(2000);
const collections = new Set(['maps', 'layouts', 'layers', 'elements']);
const highRisk = new Set(['spatialReference', 'sourcePath', 'definitionQuery', 'groupId', 'symbolSummary', 'exportSettings']);
const lex = (left, right) => left < right ? -1 : left > right ? 1 : 0;

function digest(value) {
  const serialized = JSON.stringify(value, (_, item) => item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => lex(a, b))) : item);
  return createHash('sha256').update(serialized).digest('hex');
}

function index(values) {
  const byId = new Map(values.map(item => [item.id, item]));
  if (byId.size !== values.length) throw Error('Duplicate project item identity');
  return byId;
}

function normalized(snapshot) {
  const { projectPath, ...state } = projectSnapshotSchema.parse(snapshot);
  function sort(items) {
    index(items);
    return items.sort((left, right) => lex(left.id, right.id));
  }
  state.maps = sort(state.maps.map(map => ({ ...map, layers: sort(map.layers
    .map(({ drawing, ...layer }, order) => ({ order, ...layer }))) })));
  state.layouts = sort(state.layouts.map(layout => ({ ...layout, elements: sort(layout.elements
    .map((element, order) => ({ order, ...element }))) })));
  return { projectPath, state };
}

export function planProjectDiff(desired, current) {
  const { state: target } = normalized(desired);
  const { state: base } = normalized(current);
  const changes = [];
  function addChange(path, before, after) {
    if (isDeepStrictEqual(before, after)) return;
    changes.push({
      action: before === undefined ? 'add' : after === undefined ? 'remove' : 'modify', path,
      ...(before !== undefined && { before }), ...(after !== undefined && { after }),
      requiresConfirmation: after === undefined || highRisk.has(path.at(-1)),
    });
  }
  function compare(before, after, parent) {
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort(lex);
    for (const key of keys) {
      const path = [...parent, key];
      if (!collections.has(key)) {
        addChange(path, before[key], after[key]);
        continue;
      }
      const oldItems = index(before[key] ?? []), newItems = index(after[key] ?? []);
      for (const id of [...new Set([...oldItems.keys(), ...newItems.keys()])].sort(lex)) {
        const oldItem = oldItems.get(id), newItem = newItems.get(id);
        if (!oldItem || !newItem) addChange([...path, id], oldItem, newItem);
        else compare(oldItem, newItem, [...path, id]);
      }
    }
  }
  compare(base, target, []);
  return { baseFingerprint: digest(base), targetFingerprint: digest(target), changes };
}

export function detectProjectDrift(lastApplied, liveObserved) {
  const diff = planProjectDiff(liveObserved, lastApplied);
  return { driftDetected: diff.changes.length > 0, ...diff, changes: diff.changes.map(change => ({ ...change, drift: true })) };
}

export function buildApplyPlan(diff) {
  const admitted = projectDiffSchema.parse(diff);
  const requiresConfirmation = admitted.changes.some(change => change.requiresConfirmation);
  return { ...admitted, requiresConfirmation, confirmationToken: requiresConfirmation ? digest(admitted) : null };
}

function applyChange(state, change) {
  const path = [...change.path];
  let parent = state;
  while (path.length > 1) {
    const field = path.shift();
    if (!collections.has(field) || !Array.isArray(parent[field])) throw Error('Invalid project change path');
    const items = parent[field];
    const id = path.shift();
    const position = items.findIndex(item => item.id === id);
    if (path.length === 0) {
      if (!isDeepStrictEqual(items[position], change.before)) throw Error('Project item changed since planning');
      if (change.after !== undefined && change.after.id !== id) throw Error('Project identity differs from planned path');
      if (change.after === undefined) items.splice(position, 1);
      else if (position >= 0) items[position] = change.after;
      else items.push(change.after);
      return;
    }
    parent = items[position];
    if (!parent) throw Error('Project item disappeared since planning');
  }
  const key = path[0];
  if (['__proto__', 'prototype', 'constructor'].includes(key) || collections.has(key) ||
      !isDeepStrictEqual(parent[key], change.before)) throw Error('Project property changed since planning');
  if (change.after === undefined) delete parent[key];
  else parent[key] = change.after;
}

export function applyProjectPlan(current, plan, confirmationToken) {
  const admitted = projectApplyPlanSchema.parse(plan);
  const { requiresConfirmation, confirmationToken: expected, ...diff } = admitted;
  const { state, projectPath } = normalized(current);
  if (digest(state) !== diff.baseFingerprint) throw Error('STALE_PROJECT_PLAN: observed snapshot differs from the plan base');
  const base = structuredClone(state);
  for (const change of diff.changes) applyChange(state, change);
  const recomputed = buildApplyPlan(planProjectDiff(state, base));
  if (!isDeepStrictEqual(recomputed, admitted)) throw Error('Project apply plan failed integrity validation');
  if (requiresConfirmation && confirmationToken !== expected) throw Error('Confirmation token for this project plan is required');
  return { ...(projectPath && { projectPath }), ...state };
}

export function diagnoseMapDrawing(rawLayers) {
  return drawingLayersSchema.parse(rawLayers).filter(layer => layer.visible !== false).map(layer => {
    const { id, name, featureCount, symbolComplexity, hasSpatialIndex, onTheFlyProjection } = layer;
    const score = featureCount * (symbolComplexity ?? 1) * (hasSpatialIndex === false ? 4 : 1) *
      (onTheFlyProjection ? 2.5 : 1);
    const contributors = [];
    if (hasSpatialIndex === false) contributors.push({ factor: 'missing_spatial_index',
      suggestion: 'Build or repair the index on an authorized working copy and compare draw time.' });
    if (onTheFlyProjection === true) contributors.push({ factor: 'on_the_fly_projection',
      suggestion: 'Use a staging copy in the map CRS with the appropriate datum transformation.' });
    if (symbolComplexity > 1) contributors.push({ factor: 'complex_symbology',
      suggestion: 'Simplify multilayer symbols or set scale-dependent display.' });
    if (featureCount >= 100000) contributors.push({ factor: 'feature_count',
      suggestion: 'Limit drawing to the intended rows and scale range, or use a generalized display layer.' });
    const missingMetrics = Object.entries({ symbolComplexity, hasSpatialIndex, onTheFlyProjection })
      .filter(([, value]) => value === undefined).map(([key]) => key);
    return { id, name, score, featureCount, contributors, missingMetrics };
  }).sort((a, b) => b.score - a.score || lex(a.id, b.id));
}

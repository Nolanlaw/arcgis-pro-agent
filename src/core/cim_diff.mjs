import * as z from 'zod/v4';

const absent = Symbol('absent CIM property');
const own = (value, key) => Object.hasOwn(value, key) ? value[key] : absent;
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const copy = value => value === absent ? value : structuredClone(value);
const put = (value, key, child) => Object.defineProperty(value, key, {
  value: child, enumerable: true, configurable: true, writable: true,
});
const at = (path, key) => path + '/' + String(key).replaceAll('~', '~0').replaceAll('/', '~1');
const keys = (...values) => [...new Set(values.flatMap(Object.keys))].sort();
const pointer = z.string().regex(/^(?:\/(?:[^~]|~[01])*)?$/);
const defaultsSchema = z.record(pointer, z.json());

function parsePointer(path) {
  return pointer.parse(path) === '' ? [] : path.slice(1).split('/')
    .map(part => part.replaceAll('~1', '/').replaceAll('~0', '~'));
}

function equal(a, b, defaults = {}, path = '', pattern = path) {
  if (a === b) return true;
  if (a === absent || b === absent) {
    const fallback = own(defaults, path) === absent ? own(defaults, pattern) : defaults[path];
    return fallback !== absent && equal(a === absent ? b : a, fallback);
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((value, i) => equal(value, b[i], defaults, at(path, i), at(pattern, '*')));
  }
  return record(a) && record(b) && keys(a, b).every(key =>
    equal(own(a, key), own(b, key), defaults, at(path, key), at(pattern, key)));
}

export const cimPatchSchema = z.array(z.discriminatedUnion('op', [
  z.strictObject({ op: z.literal('remove'), path: pointer }),
  ...['add', 'replace', 'test'].map(op => z.strictObject({ op: z.literal(op), path: pointer, value: z.json() })),
]));
export const cimDiffSchema = z.strictObject({ base: z.json(), target: z.json(), defaults: defaultsSchema.optional() });
export const cimMergeSchema = z.strictObject({ base: z.json(), ours: z.json(), theirs: z.json(), defaults: defaultsSchema.optional() });

function slot(container, part, append = false) {
  if (Array.isArray(container)) {
    if (part === '-' && append) return container.length;
    const index = Number(part);
    if (/^(0|[1-9]\d*)$/.test(part) && Number.isSafeInteger(index) &&
        (append ? index <= container.length : index < container.length)) return index;
  } else if (record(container)) return part;
  throw Error('Invalid CIM JSON Pointer segment ' + JSON.stringify(part));
}

export function applyCimPatch(document, operations) {
  let result = copy(document === undefined ? absent : document);
  const undo = [];
  for (const { op, path, value } of cimPatchSchema.parse(operations)) {
    const parts = parsePointer(path);
    const root = parts.length === 0;
    let parent = result;
    let parentPath = '';
    for (const part of parts.slice(0, -1)) {
      parent = own(parent, slot(parent, part));
      parentPath = at(parentPath, part);
    }
    const array = Array.isArray(parent);
    const key = root ? null : slot(parent, parts.at(-1), op === 'add');
    const old = root ? result : own(parent, key);
    if (op !== 'add' && old === absent) throw Error('Missing CIM patch target ' + JSON.stringify(path));
    if (op === 'test') {
      if (!equal(old, value)) throw Error('CIM_PATCH_TEST_FAILED at ' + JSON.stringify(path));
      continue;
    }
    const actualPath = root ? '' : at(parentPath, key);
    if (op === 'remove') {
      if (root) result = absent;
      else if (array) parent.splice(key, 1);
      else delete parent[key];
      undo.push([...(root ? [] : [{ op: 'test', path: parentPath, value: copy(parent) }]),
        { op: 'add', path: actualPath, value: copy(old) }]);
    } else {
      const inserts = op === 'add' && (old === absent || (!root && array));
      if (root) result = copy(value);
      else if (inserts && array) parent.splice(key, 0, copy(value));
      else put(parent, key, copy(value));
      undo.push([{ op: 'test', path: actualPath, value: copy(value) }, inserts
        ? { op: 'remove', path: actualPath }
        : { op: 'replace', path: actualPath, value: copy(old) }]);
    }
  }
  return { value: result === absent ? undefined : result, inversePatch: undo.reverse().flat() };
}

function identityField(...arrays) {
  return ['uri', 'URI', 'name', 'label'].find(key => arrays.every(array => {
    const identities = array.map(value => record(value) && own(value, key));
    return identities.every(value => typeof value === 'string' && value !== '') &&
      new Set(identities).size === array.length;
  }));
}

// Defaults are supplied by the caller for specific CIM paths. Use "*" in an
// array position for defaults shared by all elements of that array.
export function diffCim(base, target, { defaults = {} } = {}) {
  const patch = [];
  const remove = (value, path) => patch.push({ op: 'test', path, value: copy(value) }, { op: 'remove', path });
  const add = (value, path) => patch.push({ op: 'add', path, value: copy(value) });
  function visit(a, b, path, pattern) {
    if (equal(a, b, defaults, path, pattern)) return;
    if (a === absent) {
      add(b, path);
    } else if (b === absent) {
      remove(a, path);
    } else if (record(a) && record(b)) {
      for (const key of keys(a, b)) visit(own(a, key), own(b, key), at(path, key), at(pattern, key));
    } else if (Array.isArray(a) && Array.isArray(b)) {
      const current = [...a];
      const id = identityField(a, b);
      if (id) {
        const wanted = new Set(b.map(item => item[id]));
        for (let i = current.length - 1; i >= 0; i--) {
          if (!wanted.has(current[i][id])) {
            remove(current[i], at(path, i));
            current.splice(i, 1);
          }
        }
        for (let i = 0; i < b.length; i++) {
          if (current[i]?.[id] !== b[i][id]) {
            const from = current.findIndex((item, index) => index > i && item[id] === b[i][id]);
            if (from !== -1) {
              remove(current[from], at(path, from));
              current.splice(from, 1);
            }
            add(b[i], at(path, i));
            current.splice(i, 0, b[i]);
          } else visit(current[i], b[i], at(path, i), at(pattern, '*'));
        }
      } else {
        for (let i = 0; i < Math.min(a.length, b.length); i++) {
          visit(a[i], b[i], at(path, i), at(pattern, '*'));
        }
        for (let i = a.length - 1; i >= b.length; i--) remove(a[i], at(path, i));
        for (let i = a.length; i < b.length; i++) add(b[i], at(path, i));
      }
    } else {
      patch.push({ op: 'test', path, value: copy(a) }, { op: 'replace', path, value: copy(b) });
    }
  }
  visit(base, target, '', '');
  return { patch, inversePatch: applyCimPatch(base, patch).inversePatch };
}

function mergeOrder(base, ours, theirs, included) {
  const original = new Set(base);
  const survivors = new Set(base.filter(key => included.has(key)));
  const sequences = [base, ours, theirs].map(order => order.filter(key => survivors.has(key)));
  const [before, left, right] = sequences;
  const movedOurs = !equal(before, left);
  const movedTheirs = !equal(before, right);
  if (movedOurs && movedTheirs && !equal(left, right)) return null;
  const order = movedOurs ? left : right;
  const nodes = new Map([...theirs, ...ours].filter(key => included.has(key))
    .map(key => [key, { next: new Set(), count: 0 }]));
  function edge(a, b) {
    const node = nodes.get(a);
    if (!node.next.has(b)) {
      node.next.add(b);
      nodes.get(b).count++;
    }
  }
  for (let i = 1; i < order.length; i++) edge(order[i - 1], order[i]);
  for (const side of [theirs, ours]) {
    const visible = side.filter(key => nodes.has(key));
    for (let i = 1; i < visible.length; i++) {
      if (!original.has(visible[i - 1]) || !original.has(visible[i])) edge(visible[i - 1], visible[i]);
    }
  }
  const ready = [...nodes.keys()].filter(key => nodes.get(key).count === 0);
  for (const key of ready) {
    for (const next of nodes.get(key).next) if (--nodes.get(next).count === 0) ready.push(next);
  }
  return ready.length === nodes.size ? ready : null;
}

// Treat the live native definition as "theirs". The returned patch and
// compensation are relative to that definition, including any human edits.
export function mergeCimChanges(base, ours, theirs, { defaults = {} } = {}) {
  const conflicts = new Set();
  function merge(a, b, c, path, pattern) {
    if (equal(a, b, defaults, path, pattern)) return c;
    if (equal(a, c, defaults, path, pattern)) return b;
    if (record(a) && record(b) && record(c)) {
      const result = {};
      for (const key of keys(a, b, c)) {
        const value = merge(own(a, key), own(b, key), own(c, key), at(path, key), at(pattern, key));
        if (value !== absent) put(result, key, value);
      }
      return result;
    }
    if ([a, b, c].every(Array.isArray)) {
      const id = identityField(a, b, c);
      if (id) {
        const [before, left, right] = [a, b, c].map(array => new Map(
          array.map((item, index) => [item[id], { item, index }]),
        ));
        const previousConflicts = conflicts.size;
        const merged = new Map();
        for (const key of new Set([...before.keys(), ...left.keys(), ...right.keys()])) {
          const previous = before.get(key), our = left.get(key), their = right.get(key);
          const index = their?.index ?? previous?.index ?? our.index;
          const value = merge(previous?.item ?? absent, our?.item ?? absent, their?.item ?? absent,
            at(path, index), at(pattern, '*'));
          if (value !== absent) merged.set(key, value);
        }
        if (conflicts.size !== previousConflicts) return c;
        const order = mergeOrder([...before.keys()], [...left.keys()], [...right.keys()], merged);
        if (order) return order.map(key => merged.get(key));
      } else if (a.length === b.length && a.length === c.length) {
        return a.map((item, i) => merge(item, b[i], c[i], at(path, i), at(pattern, '*')));
      }
    }
    conflicts.add(path);
    return c;
  }
  const value = merge(base, ours, theirs, '', '');
  if (conflicts.size) {
    const paths = [...conflicts].sort();
    throw Object.assign(Error('CIM_CONFLICT at ' + paths.map(p => JSON.stringify(p)).join(', ')),
      { code: 'CIM_CONFLICT', paths });
  }
  return { value: copy(value), ...diffCim(theirs, value) };
}

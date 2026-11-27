import fs from 'node:fs';
import path from 'node:path';

export const SDE_WARNING = 'sde_file_ro_is_not_db_role_ro';
const containers = /\.(gdb|geodatabase|sde)$/i;
const missing = error => ['ENOENT', 'ENOTDIR'].includes(error.code);
const within = (root, location) => {
  const relative = path.relative(root, location);
  return relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
};

export function localPath(value) {
  if (typeof value !== 'string' || !value.trim() || /[\0\r\n]/.test(value)) throw Error('MOUNT_INVALID_PATH: expected a local path');
  const windows = process.platform === 'win32' || /^[a-z]:|^\\|\\/.test(value.toLowerCase());
  if (/^[\\/]{2}/.test(value)) throw Error('MOUNT_INVALID_PATH: UNC and device paths are not admitted');
  const body = windows ? value.replace(/^[a-z]:[\\/]/i, '') : value;
  const parts = body.split(/[\\/]/);
  if (parts.includes('..')) throw Error('MOUNT_INVALID_PATH: parent traversal is not admitted');
  if (windows && (body.includes(':') || /^[\\/](?![\\/])/.test(value) ||
      parts.some(part => part !== '.' && (/[. ]$/.test(part) || /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)/i.test(part))))) {
    throw Error('MOUNT_INVALID_PATH: ADS, ambiguous names and device paths are not admitted');
  }
  return value;
}

export function datasetContainerPath(value) {
  const resolved = path.resolve(value), { root } = path.parse(resolved);
  const parts = resolved.slice(root.length).split(path.sep);
  const index = parts.findIndex(part => containers.test(part));
  return index < 0 ? resolved : path.join(root, ...parts.slice(0, index + 1));
}

function nearestRealPath(location) {
  const tail = [];
  let ancestor = location;
  for (;;) {
    try { fs.lstatSync(ancestor); }
    catch (error) {
      const parent = path.dirname(ancestor);
      if (!missing(error) || parent === ancestor) throw error;
      tail.unshift(path.basename(ancestor));
      ancestor = parent;
      continue;
    }
    // An existing but broken link is a failure; do not treat it as a new path.
    const real = localPath(fs.realpathSync.native(ancestor));
    const stats = fs.statSync(real);
    if (stats.isFile() && stats.nlink > 1) throw Error('MOUNT_INVALID_PATH: hard-linked datasets are not admitted');
    return path.join(real, ...tail);
  }
}

function mountRecord(item, mode) {
  if (typeof item.id !== 'string' || !item.id.trim() || !['ro', 'rw'].includes(mode) ||
      !path.isAbsolute(localPath(item.path))) throw Error('Invalid mount: expected id, absolute path and mode ro or rw');
  if (item.allowedExtensions !== undefined && (!Array.isArray(item.allowedExtensions) ||
      item.allowedExtensions.some(ext => typeof ext !== 'string' || !/^\.[a-z0-9][a-z0-9.-]*$/i.test(ext)))) {
    throw Error('Invalid mount allowedExtensions');
  }
  if (item.allowSdeWrite !== undefined && typeof item.allowSdeWrite !== 'boolean') throw Error('Invalid mount allowSdeWrite');
  const declaredPath = path.resolve(item.path);
  const real = localPath(fs.realpathSync.native(declaredPath));
  if (!fs.statSync(real).isDirectory()) throw Error('Mount root must be a directory: ' + item.id);
  return { id: item.id, path: real, declaredPath, mode,
    ...(item.allowedExtensions && { allowedExtensions: item.allowedExtensions.map(ext => ext.toLowerCase()) }),
    ...(item.allowSdeWrite === true && { allowSdeWrite: true }),
    ...(typeof item.note === 'string' && { note: item.note }) };
}

function mountEntries(value) {
  if (Array.isArray(value)) return value;
  if (Array.isArray(value?.mounts)) return value.mounts;
  throw Error('Expected a mounts array or an object with a mounts array');
}

export function loadMounts({ workspaceRoot, stateDir, configPath, mounts, config }) {
  const providedFile = typeof mounts === 'string' ? mounts : null;
  if (providedFile !== null) mounts = undefined;
  if (mounts === undefined) {
    let configured = config;
    if (configured === undefined) {
      try { configured = JSON.parse(fs.readFileSync(configPath, 'utf8')); }
      catch (error) { if (error.code !== 'ENOENT') throw error; }
    }
    const supplied = providedFile ?? process.env.ARCGIS_PRO_AGENT_MOUNTS?.trim();
    if (supplied?.startsWith('[') || supplied?.startsWith('{')) mounts = JSON.parse(supplied);
    else {
      const explicit = supplied || configured?.mountsPath;
      const filename = explicit ? path.resolve(path.dirname(configPath), localPath(explicit)) : path.join(stateDir, 'mounts.json');
      try { mounts = JSON.parse(fs.readFileSync(filename, 'utf8')); }
      catch (error) { if (explicit || error.code !== 'ENOENT') throw error; }
    }
  }
  return new MountACL(workspaceRoot, mountEntries(mounts ?? []));
}

export class MountACL {
  constructor(root, entries) {
    this.workspace = mountRecord({ id: 'workspaceRoot', path: root }, 'rw');
    const ids = new Set([this.workspace.id]);
    this.mounts = entries.map(entry => {
      if (!entry || typeof entry !== 'object') throw Error('Invalid mount entry');
      // Read RFC-style spellings as well as the public abbreviated modes.
      const mode = { read_only: 'ro', read_write: 'rw' }[entry.mode] ?? entry.mode;
      if (ids.has(entry.id)) throw Error('Duplicate mount id: ' + entry.id);
      ids.add(entry.id);
      return mountRecord(entry, mode);
    });
    this.roots = [this.workspace, ...this.mounts];
  }

  workerEnvironment() {
    return {
      ARCGIS_PRO_AGENT_READ_MOUNTS: JSON.stringify(this.mounts),
      ARCGIS_PRO_AGENT_WRITE_MOUNTS: JSON.stringify(this.mounts.filter(mount => mount.mode === 'rw')),
    };
  }

  check(value, { write = false, workspaceOnly = false, directory = false, formatOf } = {}) {
    const lexical = path.resolve(this.workspace.declaredPath, localPath(value));
    const code = write ? 'MOUNT_WRITE_DENIED' : 'MOUNT_READ_DENIED';
    const deny = reason => { throw Error(code + ': ' + reason + ': ' + value); };
    const matching = (candidate, real) => this.roots.filter(mount =>
      within(mount.path, candidate) || (!real && within(mount.declaredPath, candidate)));
    const spelled = matching(lexical, false);
    if (spelled.length === 0) deny(workspaceOnly ? 'Stage workflow inputs inside this project' : 'path is outside this project and configured mounts');
    if (write && spelled.some(m => m.mode === 'ro')) deny('read-only mount');
    const resolved = nearestRealPath(lexical);
    const actual = matching(resolved, true);
    if (actual.length === 0) deny('path resolves outside this project and configured mounts');
    if (write && actual.some(m => m.mode === 'ro')) deny('path resolves into a read-only mount');
    if (workspaceOnly && (!spelled.includes(this.workspace) || !actual.includes(this.workspace))) deny('requires a path inside this project');
    const permits = (mount, candidate) => {
      if (directory || !mount.allowedExtensions) return true;
      const filename = datasetContainerPath(formatOf ?? candidate).toLowerCase();
      return mount.allowedExtensions.some(extension => filename.endsWith(extension));
    };
    // An overlapping broader mount cannot discard a nested extension policy.
    if (spelled.some(m => !permits(m, lexical)) || actual.some(m => !permits(m, resolved))) deny('extension is not allowed');
    const sde = /\.sde$/i.test(datasetContainerPath(lexical)) || /\.sde$/i.test(datasetContainerPath(resolved));
    if (write && sde && !actual.some(m => m !== this.workspace && m.mode === 'rw' && m.allowSdeWrite &&
        (within(m.path, lexical) || within(m.declaredPath, lexical)))) deny('.sde writes require an explicit rw mount with allowSdeWrite');
    return { path: resolved, sde, warning: sde && !write ? SDE_WARNING : undefined,
      roots: actual.map(mount => mount.path) };
  }

  inPlace(value) {
    const target = this.check(value, { write: true });
    const copies = path.join(this.workspace.path, 'workspace');
    const externalWritable = this.mounts.some(mount => mount.mode === 'rw' && within(mount.path, target.path));
    if ((!within(copies, target.path) || target.path === copies) && !externalWritable) {
      throw Error('MOUNT_WRITE_DENIED: in-place targets must be explicit workspace working copies or rw mounts');
    }
    return target;
  }
}

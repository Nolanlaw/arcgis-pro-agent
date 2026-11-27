import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { datasetContainerPath } from './mounts.mjs';

export const STRICT_LIMIT_BYTES = 32 * 1024 * 1024;
export const evidenceTiers = ['auto', 'fast_probe', 'immutable_generation', 'strict_sha256'];
const coverage = {
  fast_probe: 'metadata_probe_only_middle_byte_same_size_unverified',
  immutable_generation: 'declared_immutable_generation_and_manifest_sha256_only',
  strict_sha256: 'full_sha256_of_inventoried_file_bytes',
};
const digest = value => crypto.createHash('sha256').update(value).digest('hex');
const shapefileParts = ['.shx', '.dbf', '.prj', '.cpg', '.sbn', '.sbx', '.shp.xml'];
const missing = error => error.code === 'ENOENT';

export function evidencePolicy(evidenceTier = 'auto', strictHash = false) {
  if (!evidenceTiers.includes(evidenceTier) || typeof strictHash !== 'boolean') throw Error('INVALID_REQUEST: invalid input evidence policy');
  return strictHash ? 'strict_sha256' : evidenceTier;
}

export async function fileSha256(filename) {
  const handle = await fs.open(filename, 'r');
  try {
    const before = await handle.stat();
    const hash = crypto.createHash('sha256');
    for await (const chunk of handle.createReadStream({ autoClose: false })) hash.update(chunk);
    const after = await handle.stat();
    if (before.size !== after.size || before.mtimeMs !== after.mtimeMs || before.ctimeMs !== after.ctimeMs) {
      throw Error('STALE_INPUT: source changed during SHA-256: ' + filename);
    }
    return hash.digest('hex');
  } finally { await handle.close(); }
}

async function inventory(acl, source, files) {
  const base = datasetContainerPath(source);
  const checked = acl.check(base);
  const directories = new Set();
  async function visit(filename) {
    const real = acl.check(filename, { formatOf: base }).path;
    if (path.relative(checked.path, real) !== path.relative(base, filename)) {
      throw Error('MOUNT_READ_DENIED: dataset member resolves outside its inventory spelling: ' + filename);
    }
    const stat = await fs.stat(real);
    if (stat.isDirectory()) {
      if (directories.has(real)) throw Error('MOUNT_READ_DENIED: cycle in dataset inventory');
      directories.add(real);
      for (const name of (await fs.readdir(real)).sort()) {
        if (!name.toLowerCase().endsWith('.lock')) await visit(path.join(filename, name));
      }
    } else {
      if (!stat.isFile()) throw Error('Unsupported dataset member: ' + filename);
      files.set(real, { path: real, size: stat.size, mtimeMs: stat.mtimeMs });
    }
  }
  await visit(base);
  if (/\.shp$/i.test(base)) {
    for (const suffix of shapefileParts) {
      const sidecar = base.slice(0, -4) + suffix;
      try { await fs.lstat(sidecar); } catch (error) { if (missing(error)) continue; throw error; }
      const real = acl.check(sidecar, { formatOf: base }).path;
      if (real !== path.join(path.dirname(checked.path), path.basename(sidecar))) {
        throw Error('MOUNT_READ_DENIED: shapefile component resolves outside its dataset spelling: ' + sidecar);
      }
      const stat = await fs.stat(real);
      if (!stat.isFile()) throw Error('Unsupported shapefile component: ' + sidecar);
      files.set(real, { path: real, size: stat.size, mtimeMs: stat.mtimeMs });
    }
  }
  return checked;
}

async function findGeneration(acl, input) {
  const base = input.path;
  const folders = input.roots.sort((a, b) => b.length - a.length);
  const boundary = folders[0];
  const stat = await fs.stat(base);
  let folder = stat.isDirectory() ? base : path.dirname(base);
  for (;;) {
    const manifest = path.join(folder, '.generation.json');
    try {
      const info = await fs.lstat(manifest);
      if (!info.isFile() || info.size > 1024 * 1024) throw Error('INVALID_GENERATION: expected a small .generation.json file');
      const resolved = acl.check(manifest, { formatOf: base }).path;
      const bytes = await fs.readFile(resolved);
      const data = JSON.parse(bytes);
      const generationId = data?.generationId ?? data?.id;
      if (typeof generationId !== 'string' || !generationId.trim() || data.immutable === false) {
        throw Error('INVALID_GENERATION: an immutable generationId is required in ' + manifest);
      }
      return { dataset: base, path: resolved, generationId, sha256: digest(bytes) };
    } catch (error) { if (!missing(error)) throw error; }
    if (folder === boundary || folder === path.dirname(folder)) return null;
    folder = path.dirname(folder);
  }
}

export async function fingerprintInputs(acl, values, requestedTier = 'auto') {
  const started = performance.now();
  const inputs = [...new Set(values)];
  const files = new Map(), datasets = [], warnings = new Set();
  for (const source of inputs) {
    const admitted = acl.check(source);
    if (admitted.warning) warnings.add(admitted.warning);
    datasets.push(await inventory(acl, admitted.path, files));
  }
  const totalBytes = [...files.values()].reduce((sum, file) => sum + file.size, 0);
  let tier = requestedTier;
  let entries;
  if (tier === 'immutable_generation' || (tier === 'auto' && totalBytes > STRICT_LIMIT_BYTES)) {
    const generations = await Promise.all(datasets.map(input => findGeneration(acl, input)));
    if (generations.length && generations.every(Boolean)) {
      tier = 'immutable_generation';
      entries = generations;
    } else if (tier === 'immutable_generation') throw Error('INVALID_GENERATION: every input requires .generation.json');
    else tier = 'fast_probe';
  }
  if (tier === 'auto') tier = 'strict_sha256';
  let inputDigests = [];
  if (tier === 'strict_sha256') {
    for (const file of files.values()) inputDigests.push({ path: file.path, sha256: await fileSha256(file.path) });
    entries = inputDigests;
  } else if (tier === 'fast_probe') {
    const inventory = [...files.values()];
    const catalogTables = inventory.filter(file => path.basename(file.path).toLowerCase() === 'a00000001.gdbtable');
    entries = { files: inventory, catalogTableMetadataSha256: catalogTables.length ? digest(JSON.stringify(catalogTables)) : null };
  }
  return {
    inputs, paths: [...new Set(datasets.map(dataset => dataset.path))],
    hash: digest(JSON.stringify({ tier, paths: datasets.map(dataset => dataset.path), entries })),
    evidenceTier: tier, honestCoverage: coverage[tier], totalBytes, elapsedMs: performance.now() - started,
    inputDigests, warnings: [...warnings],
    ...(tier === 'immutable_generation' && { generations: entries }),
    ...(tier === 'fast_probe' && { catalogTableMetadataSha256: entries.catalogTableMetadataSha256 }),
  };
}

export function evidenceReceipt({ evidenceTier: tier, honestCoverage, totalBytes, elapsedMs,
  generations, catalogTableMetadataSha256 }) {
  return { tier, honestCoverage, totalBytes, elapsedMs,
    ...(generations && { generations }),
    ...(catalogTableMetadataSha256 && { catalogTableMetadataSha256 }) };
}

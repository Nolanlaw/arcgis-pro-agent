import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { Engine } from '../src/engine.mjs';

async function setup() {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'arcgis-catalog-'));
  await fs.mkdir(path.join(root, 'state'));
  await fs.mkdir(path.join(root, 'receipts'));
  const python = path.join(root, 'fake-python.exe');
  await fs.writeFile(python, 'interpreter signature 1');
  await fs.writeFile(path.join(root, 'config.local.json'), JSON.stringify({ proPython: python }));
  const invoke = () => { throw new Error('Startup must not call native Pro'); };
  return { root, python, create: () => new Engine(root, { invoke, sessions: invoke }),
    cleanup: () => fs.rm(root, { recursive: true }) };
}

test('installed catalog survives cold restart without external discovery', async () => {
  const fixture = await setup();
  const engine = fixture.create();
  await engine.persistCatalog({ execution_status: 'succeeded', install: { Version: '3.7' }, tools: ['Buffer_analysis'], environments: [] });
  engine.close();
  const reopened = fixture.create();
  try {
    assert.deepEqual(reopened.search('Buffer').geoprocessing, ['Buffer_analysis']);
    assert.equal(reopened.search().catalogStatus.state, 'loaded');
  } finally { reopened.close(); await fixture.cleanup(); }
});

test('changed interpreter invalidates catalog rather than trusting old tools', async () => {
  const fixture = await setup();
  const engine = fixture.create();
  await engine.persistCatalog({ execution_status: 'succeeded', tools: ['Buffer_analysis'] });
  engine.close();
  await fs.appendFile(fixture.python, 'new version');
  const reopened = fixture.create();
  try {
    assert.equal(reopened.search().installedToolCount, null);
    assert.equal(reopened.search().catalogStatus.state, 'stale');
  } finally { reopened.close(); await fixture.cleanup(); }
});

test('corrupt cache or missing configuration is safe and remains diagnosable', async () => {
  const fixture = await setup();
  await fs.writeFile(path.join(fixture.root, 'state', 'catalog.json'), '{broken');
  let engine = fixture.create();
  assert.equal(engine.search().catalogStatus.state, 'invalid');
  engine.close();
  await fs.unlink(path.join(fixture.root, 'config.local.json'));
  engine = fixture.create();
  try { assert.equal(engine.search().installedToolCount, null); }
  finally { engine.close(); await fixture.cleanup(); }
});

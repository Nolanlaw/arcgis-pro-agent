import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import test from 'node:test';
import { compileCartographyPlan } from '../src/core/cartography_dsl.mjs';
import { reviewCartography } from '../src/core/carto_critic.mjs';
import { applyCimPatch, diffCim, mergeCimChanges } from '../src/core/cim_diff.mjs';

const blindset = JSON.parse(await fs.readFile(new URL('./fixtures/carto-critic-blindset.json', import.meta.url), 'utf8'));
const box = (x, y, width, height) => ({ x, y, width, height });
const element = (type, id, bbox, extra = {}) => ({ type, id, name: id, bbox, ...extra });
const data = { uri: 'CIMPATH=map/layer.xml', id: 'units', name: '岩性单元',
  renderer: { type: 'unique_value', field: 'unit_id', classes: [
    { label: '砂岩', value: 1, color: '#0072B2', pattern: 'sandstone' },
    { label: '灰岩', value: 2, color: '#E69F00' },
  ] } };
function makeSpec(template) {
  const geological = template === 'geological_atlas';
  return {
    template, page: { width: 420, height: 297 },
    layout: { name: 'Atlas', templateAsset: 'sheet', colorModel: 'CMYK' },
    map: { uri: 'CIMPATH=map/map.xml', crs: 'EPSG:32650' },
    assets: [ { id: 'sheet', path: 'templates/Atlas.pagx' }, { id: 'units', path: 'templates/Units.lyrx' },
      { id: 'style', path: 'templates/Cartography.stylx' } ],
    layers: [ { ...data, templateAsset: 'units', role: geological ? 'lithology' : 'thematic',
      maplex: { expression: '$feature.unit_id', allowStacking: false } },
    ...(geological ? [
      { id: 'attitude', name: 'Attitudes', role: 'attitudes', source: 'source.gdb/attitudes', rotationField: 'strike' },
      { id: 'fault', name: 'Faults', role: 'faults', source: 'source.gdb/faults',
        maplex: { expression: '$feature.name', linePlacement: 'CenteredCurvedOnLine', lineFeature: 'General' } },
    ] : [
      { id: 'rate', name: 'Rate', role: 'thematic', source: 'source.gdb/districts',
        renderer: { type: 'graduated', field: 'rate', minimum: 0, breaks: [
          { label: '0–10', upperBound: 10, color: '#b2e2e2' }, { label: '10–20', upperBound: 20, color: '#006d2c' },
        ] } },
      { id: 'size', name: 'Size', role: 'thematic', source: 'source.gdb/districts',
        renderer: { type: 'proportional', field: 'count', color: '#0072b2', minSizePt: 4, maxSizePt: 18 } },
    ]) ],
    elements: [
      element('map_frame', 'frame', box(8, 30, 283, 230), { useTemplateElement: true }),
      element('title', 'title', box(8, 270, 230, 18), { text: geological ? '地质与剖面' : '统计图册' }),
      element('legend', 'legend', box(301, 94, 106, 140), { mapFrame: 'frame' }),
      element('scale_bar', 'scale', box(25, 38, 63, 8), { mapFrame: 'frame' }),
      element('north_arrow', 'north', box(275, 238, 10, 19), { mapFrame: 'frame' }),
      element('crs_statement', 'crs', box(8, 14, 145, 8), { text: 'WGS 84 / UTM 50N' }),
      element('dynamic_text', 'page', box(155, 14, 100, 8), { parts: ['A & B / ', { tag: 'page_name' }, ' / ', { tag: 'scale', mapFrame: 'frame' }] }),
      ...(!geological ? [element('chart_frame', 'chart', box(300, 29, 104, 60), {
        mapFrame: 'frame', layer: 'units', chart: { name: 'Counts', type: 'bar', xField: 'unit_id', aggregation: 'COUNT' },
      })] : []),
    ],
    grids: [{ kind: 'measured', name: 'UTM grid', mapFrame: 'frame', style: { asset: 'style', item: 'UTM grid' } }],
    scale: geological ? { mode: 'publication_fixed', denominator: 50000 } : { mode: 'fit_to_extent', denominator: 43729 },
    mapSeries: geological ? { kind: 'bookmark', mapFrame: 'frame', bookmarks: ['Overview', 'Section A'] }
      : { kind: 'spatial', mapFrame: 'frame', indexLayer: 'units', nameField: 'name', sortField: 'sequence' },
    exports: [
      { format: 'pdf', path: 'output/atlas.pdf', scope: 'series' },
      { format: 'png', path: 'output/sheet.png', transparent: true },
      { format: 'svg', path: 'output/sheet.svgz', compress: true },
      { format: 'aix', path: 'output/sheet.aix' },
      { format: 'geotiff', path: 'output/sheet.tif', mapFrame: 'frame' },
    ],
  };
}

test('both native atlas plans are deterministic and distinguish Pro SDK and ArcPy export options', () => {
  for (const template of ['geological_atlas', 'thematic_statistical_atlas']) {
    const spec = makeSpec(template), plan = compileCartographyPlan(spec);
    assert.deepEqual(plan, compileCartographyPlan(structuredClone(spec)));
    assert.equal(plan.type, 'CartographyPlan');
    assert.deepEqual(plan.assets.map(a => a.type), ['pagx', 'lyrx', 'stylx']);
    assert.equal(plan.nativeSteps[0].operation, 'import_layout_template');
    assert.equal(plan.nativeSteps.at(-1).operation, 'create_map_series');
    assert.match(plan.elementManifest.find(e => e.id === 'page').text, /A &amp; B.+<dyn type="page" property="name"\/>/);
    assert.ok(plan.cimPatches.some(p => p.target.kind === 'CIMLabelClass'));
    const pdf = plan.exports[0];
    for (const key of ['DoEmbedFonts', 'DoCompressVectorGraphics', 'HasGeoRefInfo']) {
      assert.equal(pdf.proSdk.properties[key], true);
      assert.equal(Object.hasOwn(pdf.arcPyLegacy.arguments, key), false);
    }
    assert.equal(pdf.arcPyLegacy.arguments.embed_fonts, true);
    assert.equal(pdf.arcPyLegacy.arguments.compress_vector_graphics, true);
    assert.equal(pdf.arcPyLegacy.arguments.georef_info, true);
    assert.equal(pdf.arcPy.properties.embedFonts, true);
    assert.equal(plan.exports[4].arcPy.properties.geoTIFFTags, true);
    assert.equal(plan.exports[2].arcPy.properties.compressToSVGZ, true);
    if (template === 'thematic_statistical_atlas') {
      assert.equal(plan.elementManifest.find(e => e.id === 'chart').chartType, 'CIMChart');
      assert.ok(plan.cimPatches.some(p => p.target.kind === 'CIMChartFrame' && p.patch.some(o => o.path === '/mapMemberURI')));
    }
  }
});

test('DSL rejects raw CIM injection, incorrect asset kinds and incapable export choices', () => {
  const spec = makeSpec('thematic_statistical_atlas');
  assert.throws(() => compileCartographyPlan({ ...spec, cimJson: '{}' }), /Unrecognized key/);
  assert.throws(() => compileCartographyPlan({ ...spec, layout: { ...spec.layout, templateAsset: 'units' } }), /\.pagx/);
  spec.exports[2].scope = 'series';
  assert.throws(() => compileCartographyPlan(spec), /export SVG and AIX per layout page/);
  spec.exports[2].scope = 'layout';
  spec.exports[0].outputAsImage = true;
  assert.throws(() => compileCartographyPlan(spec), /Rasterized PDF/);
});

test('CIM JSON patches apply atomically and invert escaped fields, additions, removals and positional arrays', () => {
  const base = { 'a/b': { '~term': 1 }, positions: [1, 2, 3], obsolete: { enabled: true } };
  const target = { 'a/b': { '~term': 2 }, positions: [1, 4], new: true };
  const { patch, inversePatch } = diffCim(base, target);
  assert.ok(patch.some(p => p.path === '/a~1b/~0term' && p.op === 'replace'));
  assert.deepEqual(applyCimPatch(base, patch).value, target);
  assert.deepEqual(applyCimPatch(target, inversePatch).value, base);
  assert.throws(() => applyCimPatch(base, [{ op: 'add', path: '/new', value: true },
    { op: 'test', path: '/positions/1', value: 99 }]), /CIM_PATCH_TEST_FAILED at "\/positions\/1"/);
  assert.equal(Object.hasOwn(base, 'new'), false);
  assert.throws(() => applyCimPatch(base, [{ op: 'replace', path: '/positions/01', value: 8 }]), /Pointer segment/);
  const appended = applyCimPatch([1], [{ op: 'add', path: '/-', value: 2 }]);
  assert.deepEqual(appended.inversePatch.at(-1), { op: 'remove', path: '/1' });
  assert.deepEqual(applyCimPatch(appended.value, appended.inversePatch).value, [1]);
});

test('CIM merge preserves native array identity and tracks defaults and exact conflicts', () => {
  const defaults = { '/elements/*/locked': false };
  const base = { elements: [{ URI: 'a', name: 'A', x: 1 }, { URI: 'b', name: 'B', x: 4 }] };
  const ours = { elements: [{ URI: 'a', name: 'A', x: 2, locked: false }, { URI: 'b', name: 'B', x: 4 },
    { URI: 'c', name: 'C', x: 9 }] };
  const theirs = { elements: [{ URI: 'b', name: 'B', x: 4 }, { URI: 'a', name: 'Human A', x: 1 }] };
  const result = mergeCimChanges(base, ours, theirs, { defaults });
  assert.deepEqual(result.value.elements.map(e => [e.URI, e.name, e.x]), [['b', 'B', 4], ['a', 'Human A', 2], ['c', 'C', 9]]);
  assert.equal(result.value.elements[1].locked, undefined);
  assert.deepEqual(applyCimPatch(theirs, result.patch).value, result.value);
  assert.deepEqual(applyCimPatch(result.value, result.inversePatch).value, theirs);
  assert.deepEqual(diffCim(base, { elements: [{ ...base.elements[0], locked: false }, base.elements[1]] }, { defaults }).patch, []);
  const conflict = structuredClone(theirs);
  conflict.elements[1].x = 3;
  assert.throws(() => mergeCimChanges(base, ours, conflict, { defaults }),
    error => error.code === 'CIM_CONFLICT' && assert.deepEqual(error.paths, ['/elements/1/x']) === undefined);
  const deletion = { elements: [base.elements[1]] };
  assert.throws(() => mergeCimChanges(base, deletion, theirs),
    error => error.code === 'CIM_CONFLICT' && assert.deepEqual(error.paths, ['/elements/1']) === undefined);
});

test('CartoCritic blind set controls both normal false alarms/edits and defect misses', t => {
  // The reviewer gets the layouts alone. Load expected findings only when scoring.
  const results = new Map(blindset.layouts.map(({ caseId, layout }) => [caseId, reviewCartography(layout)]));
  const { labels } = blindset;
  assert.ok(labels.length >= 30);
  assert.equal(results.size, labels.length);
  let normal = 0, defective = 0, falseAlarms = 0, misses = 0, expectedFindings = 0, missedFindings = 0;
  const failures = [];
  for (const { caseId, findings } of labels) {
    const result = results.get(caseId);
    const actual = new Set(result.findings.map(issue => issue.code));
    if (findings.length === 0) {
      normal++;
      if (result.candidatePatches.length || actual.size) {
        falseAlarms++;
        failures.push({ caseId, falseAlarms: [...actual] });
      }
    } else {
      defective++;
      const missed = findings.filter(code => !actual.has(code));
      expectedFindings += findings.length;
      missedFindings += missed.length;
      if (missed.length) {
        misses++;
        failures.push({ caseId, missed, actual: [...actual] });
      }
    }
  }
  t.diagnostic(JSON.stringify({ normal, defective, falseAlarms, misses, expectedFindings, missedFindings, failures }));
  assert.ok(falseAlarms / normal <= 0.05);
  assert.ok(misses / defective <= 0.05);
  assert.ok(missedFindings / expectedFindings <= 0.05);
});

test('VLM proposals are bound to findings, exact targets and admissible geometry', () => {
  const badLabel = blindset.labels.find(item => item.findings.includes('PAGE_OVERFLOW'));
  const { layout } = blindset.layouts.find(item => item.caseId === badLabel.caseId);
  const review = reviewCartography(layout);
  const issue = review.findings.find(item => item.code === 'PAGE_OVERFLOW');
  const patch = review.candidatePatches.find(candidate => candidate.issueId === issue.id);
  const image = { artifactId: 'page-render', mimeType: 'image/png' };
  const visualInput = { pageImage: image, crops: [{ issueId: issue.id, bounds: box(1, 1, 20, 15), image }] };
  const response = { version: 1, candidatePatches: [patch] };
  assert.deepEqual(reviewCartography(layout, { visualInput, visualResponse: response }).visual.response.candidatePatches, [patch]);
  const rejects = [
    { ...patch, op: 'run_script', code: 'arbitrary' }, { ...patch, target: 'unrelated' },
    { ...patch, dx: 9999 }, { ...patch, path: '/anything' },
  ];
  for (const action of rejects) assert.throws(() => reviewCartography(layout, {
    visualInput, visualResponse: { ...response, candidatePatches: [action] },
  }));
});

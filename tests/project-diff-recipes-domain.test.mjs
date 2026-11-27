import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { CapabilityRegistry } from '../src/core/capability_registry.mjs';
import { auditGeoreferencing, compileCimChartContract, filterBimElements, filterLasPoints, profileNumericField } from '../src/core/domain_contracts.mjs';
import { applyProjectPlan, buildApplyPlan, detectProjectDrift, diagnoseMapDrawing, planProjectDiff } from '../src/core/project_diff.mjs';
import { RecipeRegistry, validateRecipePromotion } from '../src/core/recipe_registry.mjs';
import { SemanticSearch } from '../src/core/semantic_search.mjs';
import { explainSpatialPlan } from '../src/core/spatial_explain.mjs';
import { Engine } from '../src/engine.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const exec = promisify(execFile);

test('APRX declaration shows add, modify, remove and observed drift, with compared apply', () => {
  const current = {
    projectPath: 'original.aprx',
    maps: [{ id: 'm', name: 'Geology', spatialReference: { wkid: 32650 },
      layers: [{ id: 'faults', name: 'Faults', visible: true, transparency: 5, definitionQuery: '',
        symbolSummary: { renderer: 'unique', hash: 'abc' }, drawing: { featureCount: 100 } },
      { id: 'obsolete', name: 'Old contacts' }] }],
    layouts: [{ id: 'page', name: 'Map', elements: [{ id: 'heading', name: 'Title', type: 'TEXT_ELEMENT',
      properties: { text: 'Old heading' } }], exportSettings: { dpi: 300 } }],
  };
  const desired = structuredClone(current);
  desired.maps[0].layers[0].definitionQuery = 'grade > 1';
  desired.maps[0].layers[0].transparency = 30;
  desired.maps[0].layers[0].symbolSummary.hash = 'new';
  desired.maps[0].layers.splice(1, 1, { id: 'collars', name: 'Collars', visible: true });
  desired.layouts[0].elements[0].properties.text = 'Verified heading';
  desired.layouts[0].exportSettings.dpi = 600;
  const diff = planProjectDiff(desired, current);
  assert.deepEqual(new Set(diff.changes.map(change => change.action)), new Set(['modify', 'add', 'remove']));
  assert.ok(diff.changes.find(change => change.path.at(-1) === 'obsolete').requiresConfirmation);
  assert.ok(diff.changes.find(change => change.path.at(-1) === 'definitionQuery').requiresConfirmation);
  const plan = buildApplyPlan(diff);
  assert.throws(() => applyProjectPlan(current, plan), /Confirmation token/);
  const applied = applyProjectPlan(current, plan, plan.confirmationToken);
  assert.deepEqual(planProjectDiff(desired, applied).changes, []);
  const live = structuredClone(applied);
  live.maps[0].layers.find(layer => layer.id === 'faults').visible = false;
  const drift = detectProjectDrift(applied, live);
  assert.equal(drift.driftDetected, true);
  assert.deepEqual(drift.changes.map(change => [change.path.at(-1), change.before, change.after, change.drift]),
    [['visible', true, false, true]]);
  assert.throws(() => applyProjectPlan(live, plan, plan.confirmationToken), /STALE_PROJECT_PLAN/);
  assert.throws(() => applyProjectPlan(current, { ...plan, requiresConfirmation: false }), /integrity/);
  const onlyCounting = structuredClone(current);
  onlyCounting.maps[0].layers[0].drawing.featureCount++;
  assert.equal(detectProjectDrift(current, onlyCounting).driftDetected, false);
});

test('Drawing diagnosis and sampled EXPLAIN expose causes and preserve conservative size guards', () => {
  const layers = [
    { id: 'hidden', name: 'Hidden', featureCount: 999999, visible: false },
    { id: 'a', name: 'Slow geology', featureCount: 200000, symbolComplexity: 3, hasSpatialIndex: false, onTheFlyProjection: true },
    { id: 'b', name: 'Fast collars', featureCount: 10000, symbolComplexity: 1, hasSpatialIndex: true, onTheFlyProjection: false },
  ];
  const drawing = diagnoseMapDrawing(layers);
  assert.deepEqual(drawing.map(layer => layer.id), ['a', 'b']);
  assert.equal(drawing[0].score, 6000000);
  assert.deepEqual(drawing[0].contributors.map(item => item.factor),
    ['missing_spatial_index', 'on_the_fly_projection', 'complex_symbology', 'feature_count']);
  const vector = explainSpatialPlan({
    kind: 'vector', operator: 'Intersect_analysis', input: { featureCount: 100000 }, otherInputs: [{ featureCount: 2000 }],
    candidatePairSample: { tested: 1000, matched: 30 }, drawingLayers: layers,
  });
  assert.equal(vector.blocked, true);
  assert.equal(vector.basis.candidateCount, 200000000);
  assert.ok(vector.sampleEstimate.minMatchingPairs < 6000000 && vector.sampleEstimate.maxMatchingPairs > 6000000);
  assert.deepEqual(vector.drawingDiagnostics, drawing);
  const raster = explainSpatialPlan({
    kind: 'raster', input: { rows: 100, columns: 200, dataType: 'float32', bands: 2 },
    storageSamples: [{ uncompressedBytes: 1000, storedBytes: 200 }, { uncompressedBytes: 1000, storedBytes: 400 }],
  });
  assert.equal(raster.minBytes, 160000);
  assert.deepEqual(raster.sampleEstimate, { kind: 'stored_raster', method: 'observed_tile_ratio_range',
    tiles: 2, minBytes: 32000, maxBytes: 64000 });
});

const layout = { projectPath: 'template.aprx', outputPath: 'recipe-output', layoutName: 'Template',
  mapFrameName: 'Frame', titleElement: 'Title', coordinateElement: 'CRS' };
const drillhole = { ...layout, intake: { paths: { collar: 'c.csv', survey: 's.csv' }, wkid: 32650, units: 'm',
  dipConvention: 'SURPAC_STANDARD', northReference: 'GRID_NORTH', verticalDatum: 'Test datum' },
  pages: [{ id: 'A', title: 'Section A', start: [500000, 5000000], end: [500200, 5000000], halfWidth: 20 }] };
const stac = { ...layout, title: 'Historic imagery', stacItemPath: 'item.json', assetKey: 'red',
  asset: { mode: 'frozen_local', path: 'red.tif' }, rftPath: 'thematic.rft.xml', expectedWkid: 32650 };
const postgis = { ...layout, title: 'Frozen geology', source: { mode: 'postgis', connectionPath: 'ro.sde',
  readOnlyConnection: true, schema: 'catalog', relation: 'geology', columns: ['id', 'unit', 'shape'], geometryColumn: 'shape',
  idFields: ['id'], wkid: 32650, shapeType: 'POLYGON', filters: [{ column: 'unit', value: 'granite' }] } };

test('drillhole recipe compiles and declares an independently checkable atlas', () => {
  const registry = new RecipeRegistry();
  const plan = registry.plan('drillhole-section-atlas', drillhole);
  assert.deepEqual(plan.steps, ['drillhole_intake', 'drillhole_trace', 'project_sections', 'export_atlas']);
  assert.deepEqual(plan.inputPaths, ['template.aprx', 'c.csv', 's.csv']);
  assert.equal(plan.verifier, 'verify_drillhole_atlas');
  assert.ok(plan.outputs.some(artifact => artifact.type === 'aprx'));
  assert.throws(() => registry.plan('drillhole-section-atlas', { ...drillhole, pages: [...drillhole.pages, ...drillhole.pages] }), /distinct IDs/);
});

test('STAC recipe binds a frozen asset, RFT, raster statistics and editable map', () => {
  const registry = new RecipeRegistry();
  const plan = registry.plan('stac-imagery-thematic', stac);
  assert.deepEqual(plan.inputPaths, ['template.aprx', 'item.json', 'thematic.rft.xml', 'red.tif']);
  assert.deepEqual(plan.steps, ['freeze_stac_asset', 'apply_rft', 'profile_raster', 'export_atlas']);
  assert.equal(plan.verifier, 'verify_stac_imagery');
  assert.throws(() => registry.plan('stac-imagery-thematic', { ...stac, asset: { mode: 'public_https' } }), /maxBytes/);
});

test('PostGIS recipe freezes a typed read-only query and verifies its declared artifacts', () => {
  const registry = new RecipeRegistry();
  const plan = registry.plan('postgis-query-cartography', postgis);
  assert.deepEqual(plan.inputPaths, ['template.aprx']);
  assert.equal(plan.connectionPath, 'ro.sde');
  assert.equal(plan.verifier, 'verify_postgis_cartography');
  assert.ok(plan.outputs.some(item => item.path === 'query.gdb/features'));
  assert.throws(() => registry.plan('postgis-query-cartography', { ...postgis,
    source: { ...postgis.source, readOnlyConnection: false } }), /readOnlyConnection/);
  assert.throws(() => registry.plan('postgis-query-cartography', { ...postgis,
    source: { ...postgis.source, relation: 'arbitrary SQL', query: 'raw text' } }), /relation/);
});

test('Recipe promotion rejects missing, fabricated or inconsistent evidence; bilingual search ranks each recipe', t => {
  const capabilities = new CapabilityRegistry();
  const recipes = capabilities.recipes.capabilities();
  assert.equal(recipes.length, 3);
  for (const { details: { recipe } } of recipes) {
    assert.deepEqual(validateRecipePromotion(recipe), { passed: true, errors: [] });
    for (const alteration of [
      { verification: undefined }, { verification: { verifier: 'verify_anything', independent: true } },
      { licenses: undefined }, { rollback: undefined }, { version: '0.0.0' },
      { deterministicTests: [{ file: 'tests/project-diff-recipes-domain.test.mjs', case: 'made up' }] },
      { outputs: [...recipe.outputs.slice(0, -1), { path: '../unrelated.pdf', type: 'pdf' }] },
    ]) assert.equal(validateRecipePromotion({ ...recipe, ...alteration }).passed, false);
    assert.equal(capabilities.describe('recipe.' + recipe.id).recipe.id, recipe.id);
  }
  const fts = new SemanticSearch();
  t.after(() => fts.close());
  fts.index(capabilities.searchEntries(), null);
  for (const [id, ...queries] of [
    ['drillhole-section-atlas', '钻孔剖面图册', 'borehole cross section atlas'],
    ['stac-imagery-thematic', 'STAC 影像专题图', 'STAC raster function thematic cartography'],
    ['postgis-query-cartography', 'PostGIS 出图', 'PostGIS query layer publication map'],
  ]) for (const query of queries) {
    assert.ok(fts.search(query).slice(0, 5).some(item => item.kind === 'recipe' && item.id === 'recipe.' + id), query);
  }
});

test('LOO isolates an erroneous ground control point and blocks an affine overfit', () => {
  const locations = [[0, 0], [10, 0], [0, 10], [10, 10], [5, 4], [2, 8], [9, 3]];
  const good = locations.map(([x, y], index) => ({ id: 'control-' + index, source: [x, y],
    target: [500000 + 2 * x - 0.3 * y, 4000000 + 0.12 * x + 3 * y] }));
  const bad = structuredClone(good);
  bad[3].target[0] += 100;
  bad[3].target[1] -= 70;
  const report = auditGeoreferencing({ points: bad, maxResidual: 0.2, targetUnits: 'm' });
  assert.deepEqual(report.outlierIds, ['control-3']);
  assert.ok(report.looRmse > 1.5 * report.fitRmse, JSON.stringify(report));
  assert.equal(report.blocked, true);
  assert.equal(auditGeoreferencing({ points: good, maxResidual: 0.2, targetUnits: 'm' }).blocked, false);
  const degenerate = good.map(({ id, target }, index) => ({ id, source: [index, index], target }));
  assert.equal(auditGeoreferencing({ points: degenerate, maxResidual: 0.2, targetUnits: 'm' }).reason, 'degenerate_control_network');
});

test('Data Engineering, CIMChart, LAS classes and BIM levels preserve declared semantics', () => {
  const profile = profileNumericField({ values: [null, 1, 2, 2, 3, 3, 4, 50], quantiles: [0, 0.5, 1] });
  assert.equal(profile.missingRate, 1 / 8);
  assert.deepEqual(profile.quantiles.map(item => item.value), [1, 3, 50]);
  assert.ok(profile.skewness > 2);
  assert.deepEqual(profile.outliers, [{ index: 7, value: 50 }]);
  assert.equal(profileNumericField({ values: [null] }).skewness, null);
  const floor = filterBimElements({ disciplines: ['结构'], floors: ['L2'], buildings: ['A'],
    elements: [{ id: 'one', discipline: '结构', floor: 'Ｌ２', building: 'A' },
      { id: 'two', discipline: '结构', floor: 'L2', building: 'B' },
      { id: 'three', discipline: '机电', floor: 'L2', building: 'A' }] });
  assert.deepEqual(floor.elements.map(row => row.id), ['one']);
  const las = filterLasPoints({ classifications: [2], minElevation: 1, maxElevation: 5, points: [
    { id: 'ground', x: 0, y: 0, z: 1, classification: 2 },
    { id: 'tree', x: 0, y: 0, z: 1, classification: 5 },
    { id: 'withheld', x: 0, y: 0, z: 2, classification: 2, withheld: true },
    { id: 'far', x: 0, y: 0, z: 6, classification: 2 },
  ] });
  assert.deepEqual(las.points.map(row => row.id), ['ground']);
  assert.equal(compileCimChartContract({ layerId: 'samples', fields: { grade: 'number' },
    chart: { name: 'Grade histogram', type: 'histogram', xField: 'grade', bins: 16 } }).nativeStep.type, 'CIMChart');
  assert.throws(() => compileCimChartContract({ layerId: 's', fields: { grade: 'number' },
    chart: { name: 'Date heatmap', type: 'calendar_heatmap', xField: 'grade' } }), /compatible x field/);
});

const nativeFixture = String.raw`
import json, sys
from pathlib import Path
import arcpy
import numpy as np
from core.mount_acl import MountACL
from core.project_snapshot import project_snapshot

out = Path(sys.argv[1])
wkid = 32650
sr = arcpy.SpatialReference(wkid)
gdb = out / "source.gdb"
arcpy.management.CreateFileGDB(str(out), gdb.name)
features = str(gdb / "features")
arcpy.management.CreateFeatureclass(str(gdb), "features", "POINT", spatial_reference=sr)
arcpy.management.AddField(features, "station_id", "LONG")
with arcpy.da.InsertCursor(features, ("SHAPE@XY", "station_id")) as rows:
    rows.insertRow(((500030, 5000010), 1))
    rows.insertRow(((500060, 5000020), 2))
web = {"mapOptions": {"extent": {"xmin": 499990, "ymin": 4999990, "xmax": 500200, "ymax": 5000100,
       "spatialReference": {"wkid": wkid}}, "spatialReference": {"wkid": wkid}},
       "baseMap": {"baseMapLayers": []}, "operationalLayers": []}
project = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
map_obj = project.listMaps()[0]
map_obj.name = "Observed geology"
map_obj.addDataFromPath(features)
layout = project.createLayout(11, 8.5, "INCH", "Template")
ring = arcpy.Array([arcpy.Point(x, y) for x, y in [(1, 1), (1, 7), (10, 7), (10, 1), (1, 1)]])
layout.createMapFrame(arcpy.Polygon(ring), map_obj, "Frame")
project.createTextElement(layout, arcpy.Point(1, 7.5), "POINT", "Title", 20, "Arial", name="Title")
project.createTextElement(layout, arcpy.Point(1, 0.45), "POINT", "CRS", 10, "Arial", name="CRS")
project.saveACopy(str(out / "template.aprx"))

(out / "collar.csv").write_text("hole_id,easting,northing,elevation,total_depth\nA,500050,5000000,320,60\n")
(out / "survey.csv").write_text("hole_id,depth,azimuth,dip\nA,0,90,-45\nA,60,90,-45\n")
raster = str(out / "red.tif")
arcpy.NumPyArrayToRaster(np.arange(25, dtype=np.float32).reshape(5, 5), arcpy.Point(500020, 5000010), 10, 10).save(raster)
arcpy.management.DefineProjection(raster, sr)
install = arcpy.GetInstallInfo()
assert arcpy.CheckExtension("ImageAnalyst") == "Available"
concurrent_use = install.get("LicenseType") == "Concurrent Use"
if concurrent_use:
    assert arcpy.CheckOutExtension("ImageAnalyst") == "CheckedOut"
virtual = arcpy.ia.RasterCalculator([arcpy.Raster(raster)], ["x"], "x*2+5")
arcpy.ia.ExportRasterFunctionTemplate(virtual.functions[0], str(out / "linear.rft.json"), "JSON")
del virtual
if concurrent_use:
    arcpy.CheckInExtension("ImageAnalyst")
(out / "item.json").write_text(json.dumps({"type": "Feature", "stac_version": "1.1.0", "id": "fixture-001",
    "assets": {"red": {"href": "red.tif"}}}))
snapshot = project_snapshot(arcpy, {"inputPath": str(out / "template.aprx"), "includeDrawingCosts": True},
    MountACL(Path.cwd()), out)["snapshot"]
print(json.dumps({"features": features, "wkid": wkid, "version": install["Version"], "licenseType": install.get("LicenseType"),
    "product": arcpy.ProductInfo(), "snapshot": snapshot}, ensure_ascii=False))
`;

const nativeJobs = String.raw`
import json, sys
from pathlib import Path
import arcpy
from arcpy_worker import run_request
from core.mount_acl import MountACL

root, scratch = Path.cwd(), Path(sys.argv[1])
batch = json.loads((scratch / "jobs.json").read_text(encoding="utf-8"))
results = []
for index, request in enumerate(batch):
    workspace = scratch / f"native-{index}"
    workspace.mkdir()
    with arcpy.EnvManager(scratchWorkspace=str(workspace), overwriteOutput=False):
        result = run_request(arcpy, root, workspace / "request.json", request, workspace, acl=MountACL(root))
    results.append(result)
    if result["execution_status"] != "succeeded":
        break
print(json.dumps(results, ensure_ascii=False))
`;

test('native APRX compared apply and flagship recipe execution reopen the staged results', { timeout: 235000 }, async t => {
  const scratch = await fs.mkdtemp(path.join(root, 'recipes', '.wave5-native-'));
  assert.equal(path.dirname(await fs.realpath(scratch)), await fs.realpath(path.join(root, 'recipes')));
  let engine;
  t.after(async () => {
    await engine?.close();
    await fs.rm(scratch, { recursive: true, force: true, maxRetries: 3 });
  });
  const { proPython } = JSON.parse(await fs.readFile(path.join(root, 'config.local.json'), 'utf8'));
  const pro = async (phase, code) => {
    const { stdout } = await exec(proPython, ['-B', '-c', code, scratch], {
      cwd: root, windowsHide: true, timeout: 120000, encoding: 'utf8',
      env: { ...process.env, PYTHONPATH: path.join(root, 'src'), PYTHONIOENCODING: 'utf-8', TMP: scratch, TEMP: scratch },
    }).catch(error => {
      throw Error(`${phase} Pro Python exit ${error.code ?? error.signal}\n${(error.stderr || error.message).slice(-5000)}`);
    });
    return JSON.parse(stdout.trim().split(/\r?\n/).at(-1));
  };
  const fixture = await pro('Fixture', nativeFixture);
  engine = new Engine(root, { stateDir: path.join(scratch, 'state'), workerPool: { mode: 'isolated' } });
  const authorizationScope = 'synthetic native Wave 5 acceptance fixture';
  const projectPath = path.join(scratch, 'template.aprx');
  const templateHash = await engine.fileDigest(projectPath);
  const current = fixture.snapshot;
  assert.equal(current.maps[0].layers[0].drawing.featureCount, 2);
  assert.match(current.maps[0].layers[0].symbolSummary.sha256, /^[a-f0-9]{64}$/);
  assert.equal(current.layouts[0].elements.find(element => element.name === 'Title').properties.text, 'Title');
  const desired = structuredClone(current);
  desired.maps[0].layers[0].definitionQuery = 'station_id = 2';
  desired.maps[0].layers[0].transparency = 40;
  const plan = buildApplyPlan(planProjectDiff(desired, current));
  const aprx = await engine.prepare({ capabilityId: 'worker.project_apply', authorizationScope,
    arguments: { inputPath: projectPath, outputPath: path.join(scratch, 'applied.aprx'),
      current, plan, confirmationToken: plan.confirmationToken } });
  const jobs = [{ ...aprx.args, mode: 'project_apply' }];
  const cases = [
    ['drillhole-section-atlas', { ...drillhole, projectPath, outputPath: path.join(scratch, 'drillhole'),
      intake: { ...drillhole.intake, paths: { collar: path.join(scratch, 'collar.csv'), survey: path.join(scratch, 'survey.csv') } } }],
    ['stac-imagery-thematic', { ...stac, projectPath, outputPath: path.join(scratch, 'thematic'),
      stacItemPath: path.join(scratch, 'item.json'), asset: { mode: 'frozen_local', path: path.join(scratch, 'red.tif') },
      rftPath: path.join(scratch, 'linear.rft.json') }],
    ['postgis-query-cartography', { ...postgis, projectPath, outputPath: path.join(scratch, 'postgis'), source: {
      mode: 'frozen_features', path: fixture.features, sourceDescription: 'Generated control dataset',
      idFields: ['station_id'], wkid: fixture.wkid, expectedCount: 2 } }],
  ];
  for (const [recipeId, parameters] of cases) {
    const prepared = await engine.prepare({ capabilityId: 'recipe.' + recipeId, arguments: parameters, authorizationScope });
    const { inputDigests, ...args } = prepared.args;
    jobs.push({ mode: 'recipe', outputPath: args.outputPath, inputDigests,
      recipe: engine.capabilities.recipes.plan(recipeId, args) });
  }
  await fs.writeFile(path.join(scratch, 'jobs.json'), JSON.stringify(jobs), { flag: 'wx' });
  const completed = await pro('Native jobs', nativeJobs);
  assert.equal(completed.length, jobs.length, JSON.stringify(completed.at(-1)));
  for (const result of completed) assert.equal(result.execution_status, 'succeeded', JSON.stringify(result));
  const [applied, section, thematic, query] = completed;
  assert.equal(applied.snapshot.maps[0].layers[0].transparency, 40);
  assert.equal(applied.snapshot.maps[0].layers[0].definitionQuery, 'station_id = 2');
  assert.ok(section.verification.data.sections.A.world_segments > 0);
  const sectionAtlas = JSON.parse(await fs.readFile(path.join(scratch, 'drillhole', 'atlas.json'), 'utf8'));
  assert.equal(sectionAtlas.pages[0].coordinateStatement,
    `Station / elevation (m) | Source EPSG:${fixture.wkid} | ${drillhole.intake.verticalDatum} | VE 1`);
  assert.equal(thematic.verification.data.cellsPerBand, 25);
  const stats = JSON.parse(await fs.readFile(path.join(scratch, 'thematic', 'raster-statistics.json'), 'utf8'));
  assert.deepEqual([stats.bands[0].minimum, stats.bands[0].maximum, stats.bands[0].mean], [5, 53, 29]);
  assert.equal(query.verification.data.count, 2);
  assert.equal(await engine.fileDigest(projectPath), templateHash);
  t.diagnostic(JSON.stringify({ proVersion: fixture.version, proLicense: fixture.licenseType,
    proProduct: fixture.product, projectEdits: plan.changes.length,
    drillhole: section.verification, thematic: thematic.verification, frozenQuery: query.verification }));
});

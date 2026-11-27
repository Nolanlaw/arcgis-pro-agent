import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { BranchVersioningSession, branchLockRules } from '../src/core/branch_versioning.mjs';
import { Engine } from '../src/engine.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const exec = promisify(execFile);
const versionName = 'geology.Interpretation';
const sessionId = '{AAAA0000-1111-2222-3333-555555555555}';
const otherId = '{AAAA0000-1111-2222-3333-666666666666}';
const globalId = '{AAAA0000-1111-2222-3333-777777777777}';

function fixture(enterpriseVersion) {
  const calls = [];
  const service = {
    locks: [], outcome: null, response: null, calls,
    async getVersionStatus(request) {
      calls.push(['status', request]);
      return { versionName, enterpriseVersion, locks: service.locks, operationOutcome: service.outcome, identity: 'editor' };
    },
    async command(action, request) {
      calls.push([action, request]);
      if (service.response) return service.response(action, request);
      return { success: true, ...(action === 'reconcile' && { hasConflicts: false, didPost: false }) };
    },
  };
  return { service, session: new BranchVersioningSession(service, { versionName, sessionId }) };
}

test('Branch 11.5 and 12.0+ protect distinct lock transitions', async () => {
  assert.equal(branchLockRules('11.5').applyEditsRequiresWriteLock, true);
  assert.equal(branchLockRules('12.1').applyEditsRequiresWriteLock, false);
  const earlier = fixture('11.5'), modern = fixture('12.0');
  earlier.service.locks = modern.service.locks = [{ sessionId: otherId, type: 'write', identity: 'reviewer' }];
  await assert.rejects(earlier.session.startReading('r'), /exclusive write lock/);
  assert.equal((await modern.session.startReading('r')).lock, 'read');
  await assert.rejects(modern.session.startEditing('w'), /prevent the write lock/);
  earlier.service.locks = [];
  assert.equal((await earlier.session.startReading('r')).state, 'reading');
  earlier.service.locks = modern.service.locks = [{ sessionId: otherId, type: 'read', identity: 'reviewer' }];
  await assert.rejects(earlier.session.startEditing('w'), /prevent the write lock/);
  assert.equal((await modern.session.startEditing('w')).state, 'edit_session_open');
  await assert.rejects(modern.session.reconcile('rc'), /exclusive access/);
  modern.service.locks = [];
  assert.equal((await modern.session.reconcile('rc')).reconcileSavedVersionEdits, true);
  const closed = await modern.session.close('close');
  assert.equal(closed.state, 'aborted');
  assert.equal(closed.lock, 'none');
  assert.equal(modern.service.calls.find(([action]) => action === 'stopEditing')[1].saveEdits, false);
});

test('Branch reconcile presents GlobalID field evidence and rejects blanket conflict resolution', async () => {
  const { service, session } = fixture('11.5');
  await session.startReading('read');
  await session.startEditing('edit');
  const rows = [{ globalId: globalId.toLowerCase(), featureClass: 'Lithology',
    fields: [{ field: 'unit', base: 'A', edit: 'B', target: 'C' }, { field: 'grade', base: 1, edit: 2, target: 4 }] }];
  service.response = async action => action === 'reconcile'
    ? { success: false, hasConflicts: true, didPost: false } : { success: true };
  service.readConflicts = async identity => {
    assert.equal(identity.sessionId, sessionId);
    return rows;
  };
  assert.equal((await session.reconcile('first-reconcile')).state, 'conflicts_detected');
  assert.deepEqual(service.calls.find(([action]) => action === 'reconcile')[1],
    { sessionId, versionName, operationKey: 'first-reconcile', abortIfConflicts: true, withPost: false, conflictDetection: 'byAttribute' });
  const { conflicts } = await session.inspectConflicts();
  assert.equal(conflicts.rows[0].globalId, globalId);
  assert.equal(conflicts.rows[0].featureClass, 'Lithology');
  assert.deepEqual(conflicts.rows[0].fields[0], { field: 'grade', base: 1, edit: 2, target: 4 });
  await assert.rejects(session.post('post'), /invalid in state/);
  await assert.rejects(session.approveConflicts({ strategy: 'keep_edit' }, 'resolve'), /Explicit approval/);
  const grade = { globalId, featureClass: 'Lithology', field: 'grade', take: 'target' };
  const approval = { conflictSetId: conflicts.id, approvedBy: 'reviewer', decisions: [grade] };
  await assert.rejects(session.approveConflicts(approval, 'resolve'), /per conflicting field/);
  assert.equal(service.calls.filter(([action]) => action === 'resolveConflicts').length, 0);
  approval.decisions.push({ ...grade, field: 'unit', take: 'edit' });
  await session.approveConflicts(approval, 'resolve');
  await assert.rejects(session.post('post'), /conflict-free reconcile/);
  service.response = null;
  await session.reconcile('second-reconcile');
  assert.deepEqual([(await session.post('post')).state, session.snapshot().lock], ['committed', 'write']);
  assert.equal((await session.close('close')).lock, 'none');
  assert.ok(service.calls.every(([, request]) => request.sessionId === sessionId && request.versionName === versionName));
});

test('Branch uncertain post requires observed attribution before same-key recovery', async () => {
  const { service, session } = fixture('12.0');
  await session.startReading('read');
  await session.startEditing('edit');
  await session.reconcile('rc');
  service.response = async () => { throw Error('transport timed out'); };
  const lost = await session.post('post-stable');
  assert.equal(lost.state, 'outcome_unknown');
  assert.equal(lost.lock, 'unknown');
  await assert.rejects(session.post('post-fresh'), /query the server version status/);
  await assert.rejects(session.close('cleanup'), /query the server version status/);
  service.outcome = { action: 'post', operationKey: 'other-key', sessionId, status: 'applied', response: { success: true } };
  assert.equal((await session.reconcileOutcome()).state, 'outcome_unknown');
  service.outcome = { action: 'post', operationKey: 'post-stable', sessionId, status: 'not_applied' };
  assert.equal((await session.reconcileOutcome()).retryOperationKey, 'post-stable');
  await assert.rejects(session.post('post-fresh'), /original key/);
  service.response = null;
  assert.equal((await session.post('post-stable')).state, 'committed');
  assert.deepEqual(service.calls.filter(([action]) => action === 'post').map(([, request]) => request.operationKey),
    ['post-stable', 'post-stable']);
  await session.close('close');
});

const proChecks = String.raw`
import json, struct, sys
from pathlib import Path
from types import SimpleNamespace
import arcpy
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from core.mount_acl import MountACL
from open_geo_coprocessor import run_open_geo
from portal_bridge import portal_search_readonly, portal_stage_service_draft, portal_whoami_status

root, scratch = Path.cwd(), Path(sys.argv[1])
acl = MountACL(root)
n = 60023
source = scratch / "input.parquet"
xs, ys = [(i % 600 - 300) / 100 for i in range(n)], [(i // 600) / 100 for i in range(n)]
ids = list(range(n))
cats = ["ABC"[i % 3] for i in ids]
quota = [(1 << 53) + i + 1 for i in ids]
geometry = [struct.pack("<BIddd", 1, 1001, x, y, 100.5) for x, y in zip(xs, ys)]
bbox = pa.StructArray.from_arrays([pa.array(xs), pa.array(ys), pa.array(xs), pa.array(ys)],
                                 ["xmin", "ymin", "xmax", "ymax"])
crs = {
    "type": "GeographicCRS", "name": "WGS 84",
    "datum": {"type": "GeodeticReferenceFrame", "name": "World Geodetic System 1984",
              "ellipsoid": {"name": "WGS 84", "semi_major_axis": 6378137, "inverse_flattening": 298.257223563}},
    "coordinate_system": {"subtype": "ellipsoidal", "axis": [
        {"name": "Geodetic latitude", "abbreviation": "Lat", "direction": "north", "unit": "degree"},
        {"name": "Geodetic longitude", "abbreviation": "Lon", "direction": "east", "unit": "degree"}]},
    "id": {"authority": "EPSG", "code": 4326}
}
geo = {"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {
    "encoding": "WKB", "geometry_types": ["Point Z"], "crs": crs,
    "covering": {"bbox": {key: ["bbox", key] for key in ("xmin", "ymin", "xmax", "ymax")}}
}}}
table = pa.table({"station_id": pa.array(ids, type=pa.int32()), "category": cats, "quota": quota,
                  "geometry": geometry, "bbox": bbox, "unused_payload": ["unused"] * n})
table = table.replace_schema_metadata({b"geo": json.dumps(geo).encode()})
pq.write_table(table, source, row_group_size=4096)
bbox_filter = [-0.02, 0.49, 0.02, 0.51]
expected = [i for i in ids if bbox_filter[0] <= xs[i] <= bbox_filter[2] and
            bbox_filter[1] <= ys[i] <= bbox_filter[3] and cats[i] in ("A", "C")]
req = {"inputPath": str(source), "bbox": bbox_filter, "filters": [{"column": "category", "op": "in", "value": ["A", "C"]}]}
aggregate = run_open_geo({**req, "groupBy": ["category"],
    "aggregates": [{"op": "count", "as": "n"}, {"op": "sum", "column": "quota", "as": "total"}]}, acl)["openGeo"]
assert aggregate["columns"] == ["category", "n", "total"] and aggregate["fidelity"]["rowCountIn"] == n, aggregate
for row in aggregate["rows"]:
    keys = [i for i in expected if cats[i] == row["category"]]
    assert row["n"] == len(keys) and int(row["total"]) == sum(quota[i] for i in keys), row
assert aggregate["executionPath"] == "parquet_bbox_covering", aggregate
with duckdb.connect(config={"autoload_known_extensions": "false", "autoinstall_known_extensions": "false"}) as db:
    installed = db.execute("SELECT installed FROM duckdb_extensions() WHERE extension_name='spatial'").fetchone()[0]
if not installed:
    assert aggregate["spatialExtensionAvailable"] is False

output = scratch / "partitions"
export = run_open_geo({**req, "format": "geoparquet", "partitionBy": ["category"], "outputPath": str(output),
    "columns": ["category", "station_id", "quota", "geometry"]}, acl)["openGeo"]
all_ids = []
for group in export["partitions"]:
    part = pq.read_table(output / group["file"])
    assert part.column_names == ["category", "station_id", "quota", "geometry"], part.schema
    assert set(part["category"].to_pylist()) == {group["values"]["category"]}
    meta = json.loads(part.schema.metadata[b"geo"])
    assert meta["columns"]["geometry"]["crs"] == crs
    assert "covering" not in meta["columns"]["geometry"]
    for row in part.to_pylist():
        i = row["station_id"]
        assert row["geometry"] == geometry[i] and row["quota"] == quota[i]
        all_ids.append(i)
assert sorted(all_ids) == expected
fidelity = export["fidelity"]
assert fidelity["crsPreserved"] is True and fidelity["zDimension"] is True and fidelity["mDimension"] is False
assert fidelity["fieldTypeChanges"] == [] and fidelity["rowCountOut"] == len(expected)
assert set(export["timings"]) == {"scanMs", "filterExportMs", "proConvertMs"}
assert export["timings"]["filterExportMs"] > 0 and all(value >= 0 for value in export["timings"].values())

csv_path = scratch / "export.csv"
csv_result = run_open_geo({**req, "format": "csv", "outputPath": str(csv_path), "columns": ["station_id", "category"]}, acl)
assert csv_path.read_text().splitlines()[0] == "station_id,category"
assert csv_result["openGeo"]["fidelity"]["fieldTypeChanges"][0]["to"] == "CSV text"
json_path = scratch / "summary.json"
summary = run_open_geo({**req, "format": "json", "outputPath": str(json_path),
    "aggregates": [{"op": "count", "as": "n"}]}, acl)["openGeo"]
assert json.loads(json_path.read_text())["rows"] == summary["rows"] == [{"n": len(expected)}]

gdb = scratch / "native.gdb"
native = run_open_geo({**req, "format": "filegdb", "outputPath": str(gdb),
    "columns": ["station_id", "category", "geometry"]}, acl, arcpy=arcpy, scratch=scratch)["openGeo"]
features = str(gdb / "features")
saved_points = list(arcpy.da.SearchCursor(features, ["station_id", "SHAPE@XYZ"]))
assert sorted(row[0] for row in saved_points) == expected
assert all(abs(x - xs[i]) < 1e-7 and abs(y - ys[i]) < 1e-7 and abs(z - 100.5) < 1e-7
           for i, (x, y, z) in saved_points)
assert native["fidelity"]["crsPreserved"] and native["fidelity"]["zDimension"] and native["timings"]["proConvertMs"] > 0

def make_gis(target, *, set_active):
    assert target == "https://portal.example.invalid/enterprise" and not set_active
    def search(query, **params):
        assert query == '"Geology" AND type:"Feature Layer"' and params["max_items"] == 2
        return [SimpleNamespace(id="unit-map", title="Geology", type="Feature Layer", owner="fixture", modified=1)]
    return SimpleNamespace(url=target, content=SimpleNamespace(search=search))

status = portal_whoami_status(arcpy)
assert isinstance(status["signedIn"], bool) and status["arcgisVersion"] == "2.4.3", status
assert status["projectContext"] == "standalone"
if not status["signedIn"]:
    assert status["reason"] in ("no_active_portal", "portal_unavailable", "not_signed_in")
def unavailable():
    raise OSError("network offline")
offline = portal_whoami_status(SimpleNamespace(GetActivePortalURL=lambda: "https://portal.example.invalid",
                                               GetPortalDescription=unavailable))
assert not offline["signedIn"] and offline["reason"] == "portal_unavailable"
result = portal_search_readonly({"authentication": "anonymous", "portalUrl": "https://portal.example.invalid/enterprise",
    "text": "Geology", "itemType": "Feature Layer", "limit": 2}, gis_factory=make_gis)
assert result["status"] == "ok" and result["items"][0]["id"] == "unit-map"

web = {"mapOptions": {"spatialReference": {"wkid": 4326},
       "extent": {"xmin": -1, "ymin": -1, "xmax": 1, "ymax": 1, "spatialReference": {"wkid": 4326}}},
       "baseMap": {"baseMapLayers": []}, "operationalLayers": []}
project = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
map_obj = project.listMaps()[0]
map_obj.name = "Portal fixture"
layer = map_obj.addDataFromPath(features)
layer.name = "Fixture points"
project_file = scratch / "portal.aprx"
project.saveACopy(str(project_file))
staged = portal_stage_service_draft(arcpy, {"projectPath": str(project_file), "mapName": "Portal fixture",
    "layerNames": ["Fixture points"], "serviceName": "Wave5Fixture", "outputPath": str(scratch / "portal-stage")}, acl, scratch)
report = staged["staging"]
assert report["status"] == "staged" and report["published"] is False and not report["errors"], report
assert (scratch / "portal-stage" / "Wave5Fixture.sddraft").is_file()
assert (scratch / "portal-stage" / "Wave5Fixture.sd").stat().st_size > 1024
assert json.loads((scratch / "portal-stage" / "analysis.json").read_text(encoding="utf-8")) == report
print(json.dumps({"rowsIn": n, "rowCountMatched": len(expected), "partitions": len(export["partitions"]),
    "spatialExtensionAvailable": aggregate["spatialExtensionAvailable"], "timings": export["timings"],
    "filegdbTimings": native["timings"], "portalStatus": {"signedIn": status["signedIn"], "reason": status["reason"]},
    "offlineStage": report["status"], "stageWarnings": len(report["warnings"]),
    "runtime": [arcpy.GetInstallInfo()["Version"], status["arcgisVersion"], duckdb.__version__, pa.__version__]}))
`;

test('configured Pro Python runs 60,023-row Open Geo, native FileGDB and offline Portal preflight', { timeout: 200000 }, async t => {
  const scratch = await fs.mkdtemp(path.join(root, 'recipes', '.wave5-geo-'));
  assert.equal(path.dirname(await fs.realpath(scratch)), await fs.realpath(path.join(root, 'recipes')));
  t.after(async () => fs.rm(scratch, { recursive: true, force: true, maxRetries: 3 }));
  const { proPython } = JSON.parse(await fs.readFile(path.join(root, 'config.local.json'), 'utf8'));
  assert.ok(path.isAbsolute(proPython));
  const { stdout } = await exec(proPython, ['-B', '-c', proChecks, scratch], {
    cwd: root, windowsHide: true, timeout: 120000, encoding: 'utf8',
    env: { ...process.env, PYTHONPATH: path.join(root, 'src'), PYTHONIOENCODING: 'utf-8', TMP: scratch, TEMP: scratch },
  }).catch(error => {
    throw Error('Pro Python exit ' + (error.code ?? error.signal) + '\n' + (error.stderr ?? error.message).slice(-5000));
  });
  const receipt = JSON.parse(stdout.trim().split(/\r?\n/).at(-1));
  t.diagnostic(JSON.stringify(receipt));
  assert.equal(receipt.rowsIn, 60023);
  assert.ok(receipt.rowCountMatched > 0);
  assert.equal(receipt.offlineStage, 'staged');

  const engine = new Engine(root, { stateDir: path.join(scratch, 'state'), workerPool: { mode: 'isolated' } });
  try {
    const result = await engine.readCapability({ capabilityId: 'worker.open_geo_query', authorizationScope: 'offline synthetic 60,023-row fixture',
      arguments: { inputPath: path.join(scratch, 'input.parquet'), columns: ['station_id'], limit: 2 } });
    assert.equal(result.state, 'completed', JSON.stringify(result));
    assert.deepEqual(result.result.outputs.openGeo.columns, ['station_id']);
    assert.equal(result.result.outputs.openGeo.rowsTruncated, true);
  } finally {
    await engine.close();
  }
});

import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import test from 'node:test';
import { promisify } from 'node:util';

const configuredPython = process.env.ARCGIS_AGENT_BENCH_PYTHON;
const windowsLauncher = !configuredPython && process.platform === 'win32';
const python = configuredPython ?? (windowsLauncher ? 'py' : 'python3');
const geometry = String.raw`
import json
import numpy as np
from pyproj import CRS, Geod, Transformer
from pyproj.enums import TransformDirection
from shapely import Polygon, Point, STRtree, box, union_all
from shapely.affinity import rotate, translate

def parts(poly):
    polygons = poly.geoms if poly.geom_type == 'MultiPolygon' else [poly]
    return sorted(len(part.interiors) for part in polygons)

# MR1 and MR3 use planar metres in EPSG:32650. Shape metrics are in
# the projected grid. UTM is conformal locally and these are not geodesic metrics.
x, y = 500000, 4200000
poly = translate(Polygon([(0,0),(70,0),(70,55),(45,55),(45,46),(0,46)],
    holes=[[(12,10),(31,10),(31,32),(12,32)]]), x, y)
companion = translate(box(74, 9, 98, 40), x, y)
source = union_all([poly, companion])
assert source.is_valid and parts(source) == [0,1]

def rigid(geom):
    return translate(rotate(geom, 31, origin=(x,y)), 1300, -2900)

changed = rigid(source)
buffered = source.buffer(3, quad_segs=256)
changed_buffer = changed.buffer(3, quad_segs=256)
expected_buffer = rigid(buffered)
mr1 = dict(areaError=abs(changed.area-source.area), perimeterError=abs(changed.length-source.length),
    valid=changed.is_valid and changed_buffer.is_valid, shape=parts(changed), before=parts(buffered), after=parts(changed_buffer),
    bufferDelta=changed_buffer.symmetric_difference(expected_buffer).area)

# MR2 uses commutative integer aggregation and a many-to-many intersects join.
# Stable target identities and multiplicities matter. Result row order does not.
zones = [box(0,0,20,20),box(10,10,35,35),box(30,30,40,40)]
records = [(Point(1,1),2),(Point(11,11),3),(Point(30,30),5),(Point(11,11),7),(Point(99,99),11)]
tree = STRtree(zones)
def aggregate(rows):
    points, values = zip(*rows)
    _, target_ids = tree.query(points, predicate='intersects')
    return dict(sum=sum(values), count=len(rows), extent=union_all(points).bounds,
        matches=np.bincount(target_ids,minlength=len(zones)).tolist())
mr2 = [aggregate(records), aggregate([records[i] for i in [3,0,4,2,1]])]

# MR3 uses the same valid input, identical round join/cap discretization and
# two positive planar distances. covers() admits shared boundary points.
small, large = source.buffer(2, quad_segs=64), source.buffer(8, quad_segs=64)
mr3 = dict(small=small.area, large=large.area, covered=large.covers(small),
    difference=small.difference(large).area, valid=small.is_valid and large.is_valid)

# MR4 treats only positive-area polygons as clip features (dimension 2 output).
mask = translate(box(19,-5,86,24),x,y)
disjoint = translate(box(500,500,700,710),x,y)
def polygon_clip(a, b):
    geom = a.intersection(b)
    return [feature for feature in getattr(geom,'geoms',[geom]) if feature.geom_type == 'Polygon' and not feature.is_empty]
clipped = polygon_clip(source, mask)
mr4 = dict(area=sum(feature.area for feature in clipped), counts=[len(clipped),len(polygon_clip(source,disjoint))],
    maximum=min(source.area,mask.area), subset=all(source.covers(p) and mask.covers(p) for p in clipped))

# MR5 stays in the overlap of each EPSG area of use and uses lon,lat order.
# UTM keeps the WGS 84 datum. For the synthetic CGCS2000 Cartesian datum step
# zero translation is explicitly selected, with GRS80 for the target ellipsoid.
# This tests numerical closure under a fixed operation, not geodetic accuracy.
workflows = [
    (32650,Transformer.from_crs(4326,32650,always_xy=True,allow_ballpark=False)),
    (4548,Transformer.from_pipeline('+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad '
        '+step +proj=cart +ellps=WGS84 +step +proj=helmert +x=0 +y=0 +z=0 '
        '+step +inv +proj=cart +ellps=GRS80 +step +proj=tmerc +lat_0=0 +lon_0=117 +k=1 +x_0=500000 +y_0=0 +ellps=GRS80')),
]
geod = Geod(ellps='WGS84')
mr5 = {}
for epsg, operation in workflows:
    west,south,east,north = CRS.from_epsg(epsg).area_of_use.bounds
    errors = []
    for lon,lat in [(117.0,39.5),(115.6,23.1),(118.31,48.8),(116.28,34.13)]:
        assert west < lon < east and south < lat < north
        projected = operation.transform(lon,lat,0,errcheck=True)
        again = operation.transform(*projected,direction=TransformDirection.INVERSE,errcheck=True)
        errors.append(abs(geod.inv(lon,lat,*again[:2])[2]))
    mr5[epsg] = dict(errors=errors, centralEasting=operation.transform(117.0,39.5,0,errcheck=True)[0])

# MR6 uses exactly represented binary64 operands, an explicit NoData mask,
# and aligned integer-factor nearest-neighbour replication (equal weights).
raster = np.ma.array([[-12,0,16],[9000,4,8]], mask=[[0,0,0],[1,0,0]], dtype=np.float64)
a,b = 2.5,7.0
stats = lambda grid: [float(grid.mean()),float(grid.min()),float(grid.max())]
scaled = a*raster+b
nearest = lambda grid: np.repeat(np.repeat(grid,2,axis=0),2,axis=1)
resampled = nearest(scaled)
reference = a*nearest(raster)+b
mr6 = dict(original=stats(raster), scaled=stats(scaled), resampled=stats(resampled), coefficients=[a,b],
    sameMask=bool(np.array_equal(scaled.mask,raster.mask)), commute=bool(np.ma.allequal(reference,resampled) and np.array_equal(reference.mask,resampled.mask)),
    missing=[int(grid.mask.sum()) for grid in [raster,scaled,resampled]])
print(json.dumps(dict(mr1=mr1,mr2=mr2,mr3=mr3,mr4=mr4,mr5=mr5,mr6=mr6)))
`;

const { stdout } = await promisify(execFile)(python, [...(windowsLauncher ? ['-3'] : []), '-B', '-c', geometry], {
  timeout: 30000, windowsHide: true, encoding: 'utf8',
});
const { mr1, mr2, mr3, mr4, mr5, mr6 } = JSON.parse(stdout);

test('MR1 projected planar rigid motion preserves area, perimeter and buffer topology', () => {
  assert.ok(mr1.valid);
  assert.ok(mr1.areaError < 1e-6 && mr1.perimeterError < 1e-7, JSON.stringify(mr1));
  assert.deepEqual(mr1.shape, [0, 1]);
  assert.deepEqual(mr1.before, [1]); // The 4 m gap closes under a 3 m buffer on each side.
  assert.deepEqual(mr1.after, mr1.before);
  assert.ok(mr1.bufferDelta < 0.01, JSON.stringify(mr1)); // Round arcs are polygonal approximations.
});

test('MR2 permutation preserves integer aggregates, many-to-many join counts and extent', () => {
  const expected = { sum: 28, count: 5, extent: [1, 1, 99, 99], matches: [3, 3, 1] };
  assert.deepEqual(mr2, [expected, expected]);
});

test('MR3 positive planar buffers are nested with monotone area', () => {
  assert.ok(mr3.valid && mr3.large > mr3.small && mr3.small > 0);
  assert.equal(mr3.covered, true);
  assert.equal(mr3.difference, 0);
});

test('MR4 polygon clip has at most either operand area and yields no disjoint features', () => {
  assert.ok(mr4.area > 0 && mr4.area <= mr4.maximum);
  assert.equal(mr4.subset, true);
  assert.deepEqual(mr4.counts, [2, 0]);
});

test('MR5 WGS84, UTM 50N and CGCS2000 GK round trips stay under 1 mm in-domain', () => {
  for (const { errors, centralEasting } of Object.values(mr5)) {
    assert.ok(Math.abs(centralEasting - 500000) < 0.001);
    assert.equal(errors.length, 4);
    for (const erroredMetres of errors) assert.ok(erroredMetres >= 0 && erroredMetres < 0.001, String(erroredMetres));
  }
});

test('MR6 positive affine scaling and aligned nearest replication preserve masked statistics', () => {
  const [a, b] = mr6.coefficients;
  assert.ok(a > 0 && mr6.sameMask && mr6.commute);
  assert.deepEqual(mr6.original, [3.2, -12, 16]);
  assert.deepEqual(mr6.scaled, mr6.original.map(value => a * value + b));
  assert.deepEqual(mr6.resampled, mr6.scaled);
  assert.deepEqual(mr6.missing, [1, 1, 4]);
});

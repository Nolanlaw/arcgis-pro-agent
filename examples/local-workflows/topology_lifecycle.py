"""Detect and repair three seeded topology errors on copies of synthetic data."""
from pathlib import Path
from tool_workflows import topology_audit

out = Path(TASK['outputPath']).resolve()
out.mkdir(parents=True, exist_ok=False)
project = Path(__file__).resolve().parents[2]
sr = arcpy.SpatialReference(26909)
source = str(out / 'source.gdb')
arcpy.management.CreateFileGDB(str(out), 'source.gdb')

def rectangle(x1, y1, x2, y2):
    return arcpy.Polygon(arcpy.Array([arcpy.Point(500000+x, 4000000+y) for x, y in [(x1,y1),(x1,y2),(x2,y2),(x2,y1),(x1,y1)]]), sr)

polygons = str(Path(source) / 'tiles')
arcpy.management.CreateFeatureclass(source, 'tiles', 'POLYGON', spatial_reference=sr)
arcpy.management.AddField(polygons, 'TileID', 'TEXT', field_length=12)
with arcpy.da.InsertCursor(polygons, ['TileID', 'SHAPE@']) as cursor:
    for x in range(3):
        for y in range(3):
            if (x, y) != (1, 1):
                cursor.insertRow([f'T{x}{y}', rectangle(x*10, y*10, x*10+(11 if (x,y)==(0,0) else 10), y*10+10)])
lines = str(Path(source) / 'lines')
arcpy.management.CreateFeatureclass(source, 'lines', 'POLYLINE', spatial_reference=sr)
arcpy.management.AddField(lines, 'LineID', 'TEXT', field_length=12)
with arcpy.da.InsertCursor(lines, ['LineID', 'SHAPE@']) as cursor:
    for name, points in [('bottom',[(0,0),(30,0)]),('right',[(30,0),(30,30)]),('top',[(30,30),(0,30)]),('left',[(0,30),(0,0)]),('spur',[(15,0),(15,5)])]:
        cursor.insertRow([name, arcpy.Polyline(arcpy.Array([arcpy.Point(500000+x,4000000+y) for x,y in points]), sr)])

# Reuse the accepted copy-first audit; add a second participating class.
audit = topology_audit(arcpy, project, {'inputPath': polygons, 'outputPath': str(out/'audit.gdb'), 'rules': ['Must Not Overlap (Area)', 'Must Not Have Gaps (Area)']})
topology = audit['topology']
target_gdb = str(out / 'audit.gdb')
target_tiles = str(Path(target_gdb) / 'audit' / 'features')
target_lines = str(Path(target_gdb) / 'audit' / 'lines')
arcpy.management.CopyFeatures(lines, target_lines)
arcpy.management.AddFeatureClassToTopology(topology, target_lines, 1, 1)
arcpy.management.AddRuleToTopology(topology, 'Must Not Have Dangles (Line)', target_lines)
arcpy.management.ValidateTopology(topology, 'Full_Extent')
before = arcpy.management.ExportTopologyErrors(topology, target_gdb, 'before')
before_paths = [before.getOutput(i) for i in range(3)]
with arcpy.da.Editor(target_gdb):
    with arcpy.da.UpdateCursor(target_tiles, ['TileID', 'SHAPE@']) as cursor:
        for row in cursor:
            if row[0] == 'T00':
                row[1] = rectangle(0, 0, 10, 10)
                cursor.updateRow(row)
    with arcpy.da.InsertCursor(target_tiles, ['TileID', 'SHAPE@']) as cursor:
        cursor.insertRow(['T11', rectangle(10, 10, 20, 20)])
    with arcpy.da.UpdateCursor(target_lines, ['LineID']) as cursor:
        for row in cursor:
            if row[0] == 'spur':
                cursor.deleteRow()
arcpy.management.ValidateTopology(topology, 'Full_Extent')
after = arcpy.management.ExportTopologyErrors(topology, target_gdb, 'after')
RESULT = {'before': before_paths, 'after': [after.getOutput(i) for i in range(3)], 'topology': topology, 'source': source, 'note': 'The exterior NoGaps boundary is retained explicitly; it is not silently marked as an exception or asserted to be zero errors.'}
OUTPUTS = [source, target_gdb]

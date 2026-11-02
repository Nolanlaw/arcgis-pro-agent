"""Native multidimension isosurface exporter, preserving the source CF cube."""
from pathlib import Path
import json,hashlib
source=Path(TASK['inputRoot']).resolve();out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
original=sha(source/'controls.nc');arcpy.management.CreateFileGDB(str(out),'surfaces.gdb')
arcpy.md.ExportVoxelIsosurface(str(source/'voxels.lyrx'),[['scalar',90]],'TIME_DISABLED',str(out/'surfaces.gdb/scalar90'))
assert sha(source/'controls.nc')==original
(out/'manifest.json').write_text(json.dumps({'source':str(source/'controls.nc'),'sourceSHA256':original,'isoValue':90,'native':'ExportVoxelIsosurface_md','inputLayer':str(source/'voxels.lyrx'),'voxelPosition':'CENTER from the explicit native layer; bare NetCDF export has a different half-cell placement','columns':['variable','isovalue']},indent=2),encoding='utf8')
RESULT={'status':'created','featureCount':int(arcpy.management.GetCount(str(out/'surfaces.gdb/scalar90'))[0])};OUTPUTS=[str(out)]

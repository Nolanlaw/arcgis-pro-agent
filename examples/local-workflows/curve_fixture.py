"""Create one true circular arc, not a densified line, in a new task GDB."""
from pathlib import Path
import math,json
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
arcpy.management.CreateFileGDB(str(out),'curves.gdb');p=str(out/'curves.gdb'/'arcs')
sr=arcpy.SpatialReference(26909);arcpy.management.CreateFeatureclass(str(out/'curves.gdb'),'arcs','POLYLINE',spatial_reference=sr)
value={'curvePaths':[[[500000,4000000],{'c':[[500010,4000000],[500005,4000005]]}]],'spatialReference':{'wkid':26909}}
curve=arcpy.AsShape(value,True);assert curve.hasCurves and math.isclose(curve.length,5*math.pi,abs_tol=1e-6)
with arcpy.da.InsertCursor(p,['SHAPE@']) as c:oid=c.insertRow([curve])
RESULT={'featureClass':p,'objectId':str(oid),'radius':5,'length':curve.length,'hasCurves':True}
OUTPUTS=[str(out)]

from pathlib import Path
import math,json
p=str(Path(TASK['inputRoot']).resolve()/'curves.gdb'/'arcs');rows=list(arcpy.da.SearchCursor(p,['SHAPE@']))
assert len(rows)==1
shape=rows[0][0];assert shape.hasCurves and math.isclose(shape.length,10*math.pi,abs_tol=1e-6)
value=json.loads(shape.JSON);assert 'curvePaths' in value and len(value['curvePaths'][0])==2
assert isinstance(value['curvePaths'][0][1],dict)
mid=shape.positionAlongLine(0.5,True).firstPoint
assert math.dist([mid.X,mid.Y],[500010,4000010])<1e-6
RESULT={'hasCurves':True,'radius':10,'length':shape.length,'expectedLength':10*math.pi,'singleCurveSegment':True,'midpoint':[mid.X,mid.Y],'wkid':arcpy.Describe(p).spatialReference.factoryCode}
OUTPUTS=[]

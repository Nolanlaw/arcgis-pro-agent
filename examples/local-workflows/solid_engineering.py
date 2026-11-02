"""Native closed/open solid, excavation, control-line and resource arithmetic case.

OBJ import is the existing model_products export route. Inputs are explicitly
synthetic projected metres, density t/m3 and grade g/t. The classification is a
declared demonstration rule, never a statutory mineral resource classification.
"""
from pathlib import Path
import json,math,hashlib
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
arcpy.CheckOutExtension('3D');arcpy.env.parallelProcessingFactor='1'
gdb=str(out/'solid.gdb');arcpy.management.CreateFileGDB(str(out),'solid.gdb');sr=arcpy.SpatialReference(26909)
faces=[(1,3,2),(1,4,3),(5,6,7),(5,7,8),(1,2,6),(1,6,5),(2,3,7),(2,7,6),(3,4,8),(3,8,7),(4,1,5),(4,5,8)]
def box(name,bounds,closed=True):
 x0,y0,z0,x1,y1,z1=bounds
 vertices=[(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),(x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]
 p=out/(name+'.obj')
 p.write_text('# Explicit world XYZ metres; Z up\n'+''.join('v %.9f %.9f %.9f\n'%p for p in vertices)+''.join('f %d %d %d\n'%f for f in (faces if closed else faces[2:])),encoding='ascii')
 fc=str(Path(gdb)/name);arcpy.ddd.Import3DFiles(str(p),fc,'ONE_FILE_ONE_FEATURE',sr,'Z_IS_UP','OBJ');arcpy.ddd.IsClosed3D(fc)
 return fc
a=box('host',[500000,4000000,90,500010,4000010,100])
b=box('excavation',[500005,4000002,92,500015,4000008,98])
opened=box('open_host',[500000,4000000,90,500010,4000010,100],False)
inter=str(Path(gdb)/'intersection');arcpy.ddd.Intersect3D(a,inter,b,'SOLID')
diff=str(Path(gdb)/'difference');arcpy.ddd.Difference3D(a,b,diff)
for fc in [a,b,inter,diff,opened]:arcpy.ddd.AddZInformation(fc,'VOLUME;SURFACE_AREA;Z_MIN;Z_MAX')
closed_field=next(f.name for f in arcpy.ListFields(opened) if f.name.lower()=='isclosed')
is_closed=next(arcpy.da.SearchCursor(opened,[closed_field]))[0]
if str(is_closed).lower() not in ('no','0','false'):raise ValueError('Open fixture unexpectedly closed')
# Native AddZInformation reports zero for open shells. The business workflow
# explicitly rejects that value as a physical volume instead of estimating it.
rejection={'status':'rejected','reason':'OPEN_MULTIPATCH','nativeFlag':is_closed,'acceptedPhysicalVolumeM3':None}
(out/'open-volume-rejection.json').write_text(json.dumps(rejection),encoding='utf8')
line=str(Path(gdb)/'control_line');arcpy.management.CreateFeatureclass(gdb,'control_line','POLYLINE',has_z='ENABLED',spatial_reference=sr)
with arcpy.da.InsertCursor(line,['SHAPE@']) as c:c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(499995,4000005,95),arcpy.Point(500020,4000005,95)]),sr,True)])
arcpy.ddd.Intersect3DLineWithMultiPatch(line,a,'IDS_ONLY',str(Path(gdb)/'crossings'),str(Path(gdb)/'segments'))
# Two independent hand-solvable ore blocks; grade estimate from explicit samples.
blocks=str(Path(gdb)/'blocks');arcpy.management.CreateFeatureclass(gdb,'blocks','POLYGON',has_z='ENABLED',spatial_reference=sr)
cols=[('BlockID','TEXT'),('VolumeM3','DOUBLE'),('DensityT','DOUBLE'),('GradeGPT','DOUBLE'),('Tonnes','DOUBLE'),('MetalG','DOUBLE'),('EstimateError','DOUBLE'),('ClassBasis','TEXT')]
for name,kind in cols:arcpy.management.AddField(blocks,name,kind)
with arcpy.da.InsertCursor(blocks,['SHAPE@']+[n for n,t in cols]) as c:
 for i,(density,samples,truth) in enumerate([(2.5,[1,2,3],2),(2.0,[2,4],2.5)]):
  grade=sum(samples)/len(samples)
  klass='demonstration: '+('>=3 supplied controls' if len(samples)>=3 else 'fewer than3 supplied controls')
  x=500000+10*i;poly=arcpy.Polygon(arcpy.Array([arcpy.Point(x,4000020,90),arcpy.Point(x+10,4000020,90),arcpy.Point(x+10,4000030,90),arcpy.Point(x,4000030,90),arcpy.Point(x,4000020,90)]),sr,True)
  c.insertRow([poly,'B'+str(i+1),1000,density,grade,1000*density,1000*density*grade,grade-truth,klass])
manifest={'crs':26909,'coordinateUnits':'metres; Z up','hostBounds':[500000,4000000,90,500010,4000010,100],'excavationBounds':[500005,4000002,92,500015,4000008,98],
 'oreSamples':{'B1':[1,2,3],'B2':[2,4]},'blockDimensionsM':[10,10,10],'densityUnit':'t/m3','gradeUnit':'g/t','metalUnit':'g',
 'classification':'Explicit synthetic distance/control-count demonstration; not a formal resource/reserve statement','openVolume':rejection,
 'sourceHashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*.obj')},
 'sources':['https://doc.esri.com/en/arcgis-pro/latest/tool-reference/3d-analyst/intersect-3d-3d-analyst-.html','https://doc.esri.com/en/arcgis-pro/latest/tool-reference/3d-analyst/intersect-3d-line-with-multipatch.html']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','gdb':gdb,'closedSolidOps':['intersection','difference'],'openShellVolumeRejected':True,'syntheticBlocks':2}
OUTPUTS=[str(out)]

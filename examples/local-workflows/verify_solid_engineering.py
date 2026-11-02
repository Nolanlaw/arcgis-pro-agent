"""Independent native persistence and analytic box/block readback."""
from pathlib import Path
import json,math,hashlib
p=Path(TASK['inputRoot']);g=p/'solid.gdb';m=json.loads((p/'manifest.json').read_text())
def near(a,b,tol=1e-5):assert abs(a-b)<=tol,(a,b)
volumes={}
for name,volume,area in [('host',1000,600),('excavation',360,312),('intersection',180,192),('difference',820,None)]:
 fields={f.name.lower():f.name for f in arcpy.ListFields(str(g/name))}
 area_field=next((v for k,v in fields.items() if k.replace('_','') in ('sarea','surfacearea')),None)
 assert area_field,fields
 rows=list(arcpy.da.SearchCursor(str(g/name),[fields['volume'],area_field]))
 near(sum(abs(r[0]) for r in rows),volume);volumes[name]=sum(abs(r[0]) for r in rows)
 if area is not None:near(sum(r[1] for r in rows),area)
 assert arcpy.Describe(str(g/name)).spatialReference.factoryCode==26909
rejection=json.loads((p/'open-volume-rejection.json').read_text());assert rejection['acceptedPhysicalVolumeM3'] is None and rejection['reason']=='OPEN_MULTIPATCH'
xyz=sorted(list(arcpy.da.SearchCursor(str(g/'crossings'),['SHAPE@XYZ','DIST_3D'])),key=lambda r:r[1]);assert len(xyz)==2,xyz
for row,expected in zip(xyz,[((500000,4000005,95),5),((500010,4000005,95),15)]):
 for a,b in zip(row[0],expected[0]):near(a,b)
 near(row[1],expected[1])
segments=list(arcpy.da.SearchCursor(str(g/'segments'),['LENGTH_3D']));near(sum(r[0] for r in segments),25)
blocks={r[0]:r[1:] for r in arcpy.da.SearchCursor(str(g/'blocks'),['BlockID','VolumeM3','DensityT','GradeGPT','Tonnes','MetalG','EstimateError','ClassBasis'])}
assert len(blocks)==2
for bid,expected in [('B1',[1000,2.5,2,2500,5000,0]),('B2',[1000,2,3,2000,6000,.5])]:
 for a,b in zip(blocks[bid][:6],expected):near(a,b)
 assert blocks[bid][-1].startswith('demonstration:')
for name,h in m['sourceHashes'].items():assert hashlib.sha256((p/name).read_bytes()).hexdigest()==h
RESULT={'status':'passed','nativeVolumesM3':volumes,'crossingDistanceM':[r[1] for r in xyz],'originalLineLengthM':25,'tonnes':4500,'containedMetalG':11000,'gradeEstimationErrorsGPT':[0,.5],'classificationBasisExplicit':True,'openVolumeRejected':True}
OUTPUTS=[]

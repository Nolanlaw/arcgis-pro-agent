"""Native EBK3D analytic field with withheld XYZ observations and NetCDF export."""
from pathlib import Path
import json,math
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
arcpy.CheckOutExtension('GeoStats');arcpy.env.parallelProcessingFactor='1';arcpy.env.randomGenerator='20261031 MERSENNE_TWISTER'
gdb=str(out/'geostat.gdb');arcpy.management.CreateFileGDB(str(out),'geostat.gdb');sr=arcpy.SpatialReference(26909)
def points(name):
 p=str(Path(gdb)/name);arcpy.management.CreateFeatureclass(gdb,name,'POINT',has_z='ENABLED',spatial_reference=sr)
 for n,t in [('SampleID','LONG'),('Elevation','DOUBLE'),('Signal','DOUBLE')]:arcpy.management.AddField(p,n,t)
 return p
train=points('training');hold=points('holdout');ids={'training':[],'holdout':[]}
samples={'training':[],'holdout':[]}
for i in range(5):
 for j in range(5):
  for k in range(4):
   sid=i*100+j*10+k;x,y,z=500000+10*i,4000000+10*j,100+10*k;value=10+.02*(x-500000)+.03*(y-4000000)+.05*(z-100)
   is_hold=i in [1,3] and j in [1,3] and k in [1,2];name='holdout' if is_hold else 'training';ids[name].append(sid)
   samples[name].append([(x,y,z),sid,z,value])
for target,name in [(train,'training'),(hold,'holdout')]:
 with arcpy.da.InsertCursor(target,['SHAPE@XYZ','SampleID','Elevation','Signal']) as cursor:
  for row in samples[name]:cursor.insertRow(row)
layer='Analytic_EBK3D'
arcpy.ga.EmpiricalBayesianKriging3D(train,'Elevation','Signal',layer,elevation_units='METER',semivariogram_model_type='EXPONENTIAL',transformation_type='NONE',subset_size=50,number_simulations=30,trend_removal='FIRST',elev_inflation_factor=1)
arcpy.management.SaveToLayerFile(layer,str(out/'ebk3d.lyrx'),'ABSOLUTE')
validation=str(Path(gdb)/'validation');arcpy.ga.GALayerToPoints(layer,hold,'Signal',validation,'ALL','Elevation','METER')
cv=str(Path(gdb)/'cross_validation');arcpy.ga.CrossValidation(layer,cv)
with arcpy.EnvManager(extent=arcpy.Extent(500000,4000000,500040,4000040)):
 arcpy.ga.GALayer3DToNetCDF(layer,str(out/'field.nc'),'3D_GRIDDED_POINTS','10 Meters','10 Meters','10 Meters','',"<ALL> PREDICTION #")
from netCDF4 import Dataset
with Dataset(out/'field.nc','a') as ds:
 for variable in ds.variables.values():
  if len(variable.dimensions)==3:variable.units='ppm';variable.source_units_note='Declared units of the synthetic input Signal field; native exporter leaves this attribute empty'
manifest={'analytic':'Signal=10+0.02*(X-500000)+0.03*(Y-4000000)+0.05*(Z-100)','signalUnits':'synthetic ppm','crs':26909,'xyzUnits':'m, Z up','trainIds':ids['training'],'holdoutIds':ids['holdout'],'spatialHoldout':'Eight interior XYZ points withheld before fitting; other elevations at these XY columns remain training observations','seed':'20261031 MERSENNE_TWISTER','nativeModel':'EBK3D EXPONENTIAL; NONE transform; FIRST vertical trend; elevation inflation1; subset50; simulations30','holdoutMaxAbsTolerance':.5,'fields':{n:[{'name':f.name,'alias':f.aliasName,'type':f.type} for f in arcpy.ListFields(str(Path(gdb)/n))] for n in ['validation','cross_validation']},'sources':['https://doc.esri.com/en/arcgis-pro/latest/tool-reference/geostatistical-analyst/empirical-bayesian-kriging-3d.html','https://doc.esri.com/en/arcgis-pro/latest/help/analysis/geostatistical-analyst/performing-cross-validation-and-validation.html']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','training':len(ids['training']),'withheld':len(ids['holdout']),'gdb':gdb,'nativeFields':manifest['fields']};OUTPUTS=[str(out)]

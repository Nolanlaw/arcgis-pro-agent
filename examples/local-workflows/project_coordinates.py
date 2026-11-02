"""Native project identity, XY/vertical units and explicit planetary CRS case."""
from pathlib import Path
import json,math
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
original=arcpy.mp.ArcGISProject(str(Path(TASK['projectTemplate']).resolve()));aprx_path=out/'coordinates.aprx';original.saveACopy(str(aprx_path));del original
project=arcpy.mp.ArcGISProject(str(aprx_path));gdb=str(out/'coordinates.gdb');arcpy.management.CreateFileGDB(str(out),'coordinates.gdb')
def fc(name,sr,rows):
 p=str(Path(gdb)/name);arcpy.management.CreateFeatureclass(gdb,name,'POINT',has_z='ENABLED',spatial_reference=sr);arcpy.management.AddField(p,'ControlID','TEXT')
 with arcpy.da.InsertCursor(p,['SHAPE@XYZ','ControlID']) as c:
  for xyz,key in rows:c.insertRow([xyz,key])
 return p
wgs=fc('geographic',arcpy.SpatialReference(4326),[[(0,0,100),'origin'],[(1,1,200),'one_degree']])
arcpy.management.Project(wgs,str(Path(gdb)/'web_mercator'),arcpy.SpatialReference(3857))
foot=arcpy.SpatialReference(26909,6360);metric=arcpy.SpatialReference(26909,5703)
ft=fc('navd88_foot',foot,[[[500000,4000000,100],'100_US_survey_feet']])
arcpy.management.Project(ft,str(Path(gdb)/'navd88_metre'),metric,vertical='VERTICAL')
# Explicit required-grid preflight: do not select a substitute transformation.
required_grid=out/'missing-grid-control/required_grid.gtx'
def project_with_required_grid(source,target,crs,grid):
 if not grid.is_file():raise FileNotFoundError('REQUIRED_GRID_NOT_FOUND: '+str(grid))
 return arcpy.management.Project(source,target,crs,vertical='VERTICAL')
try:
 project_with_required_grid(ft,str(Path(gdb)/'must_not_fallback'),metric,required_grid)
 raise AssertionError('Missing grid was silently ignored')
except FileNotFoundError as error:
 missing_grid={'required':str(required_grid),'status':'rejected_before_execution','reason':str(error),'fallbackUsed':False}
assert not arcpy.Exists(str(Path(gdb)/'must_not_fallback'))
first=project.createMap('Same name','MAP');second=project.createMap('Same name','MAP');second.name='Same name'
first.addDataFromPath(wgs).name='sites';second.addDataFromPath(str(Path(gdb)/'web_mercator')).name='sites'
folder1=out/'one';folder2=out/'two';folder1.mkdir();folder2.mkdir();(folder1/'sample.csv').write_text('id,value\n1,10\n',encoding='utf8');(folder2/'sample.csv').write_text('id,value\n2,20\n',encoding='utf8')
connections=[{'connectionString':str(out),'isHomeFolder':True},{'connectionString':str(folder1),'isHomeFolder':False},{'connectionString':str(folder2),'isHomeFolder':False}]
project.updateFolderConnections(connections,validate=True)
missing_folder=out/'does-not-exist';invalid=project.updateFolderConnections(connections+[{'connectionString':str(missing_folder),'isHomeFolder':False}],validate=True)
assert invalid and any(Path(item['connectionString']).resolve()==missing_folder.resolve() for item in invalid),invalid
mars_geo='GEOGCS["GCS_Mars_Sphere_3396190",DATUM["D_Mars_Sphere_3396190",SPHEROID["Mars_Sphere_3396190",3396190,0]],PRIMEM["Reference_Meridian",0],UNIT["Degree",0.0174532925199433]]'
mars_proj='PROJCS["Mars_Equirectangular_180",'+mars_geo+',PROJECTION["Equidistant_Cylindrical"],PARAMETER["False_Easting",0],PARAMETER["False_Northing",0],PARAMETER["Central_Meridian",180],PARAMETER["Standard_Parallel_1",0],UNIT["Meter",1]]'
geo=arcpy.SpatialReference();geo.loadFromString(mars_geo);projected=arcpy.SpatialReference();projected.loadFromString(mars_proj)
mars=fc('mars_landmarks',geo,[[[226.2,18.65,0],'Olympus_Mons_MOLA_reference'],[[180,0,0],'central_origin'],[[240,30,0],'analytic_60E_30N']])
arcpy.management.Project(mars,str(Path(gdb)/'mars_projected'),projected)
map_mars=project.createMap('Mars sphere; planetocentric east longitudes','MAP')
for layer in list(map_mars.listLayers()):map_mars.removeLayer(layer)
map_mars.spatialReference=projected;map_mars.addDataFromPath(str(Path(gdb)/'mars_projected'));map_mars.exportToMAPX(str(out/'mars.mapx'))
manifest={'project':str(aprx_path),'sameNameMaps':[{'name':m.name,'uri':m.URI,'layers':[{'name':l.name,'uri':l.URI,'source':l.dataSource} for l in m.listLayers()]} for m in [first,second]],'sameNameFiles':[str(folder1/'sample.csv'),str(folder2/'sample.csv')],'invalidConnection':str(invalid),'sourceVerticalWKT':foot.exportToString(),'targetVerticalWKT':metric.exportToString(),'missingGridControl':missing_grid,'planet':{'radiusM':3396190,'shape':'explicit sphere','latitudes':'planetocentric','longitudes':'positive east0..360','centralMeridian':180,'OlympusSource':'https://planetarynames.wr.usgs.gov/Feature/4453','controlNetwork':'MOLA reference entry18.65N226.20E, distinct from historical18.40N226.00E entry','landmark':[226.2,18.65]},'xyControl':'EPSG4326 to3857, no datum change'}
project.save();del project
(out/'manifest.json').write_text(json.dumps(manifest,indent=2,default=str),encoding='utf8')
RESULT={'status':'created','project':str(aprx_path),'sameNameObjects':2,'invalidFolderRejected':True,'verticalUnits':['US survey foot','metre'],'MarsRadiusM':3396190};OUTPUTS=[str(out)]

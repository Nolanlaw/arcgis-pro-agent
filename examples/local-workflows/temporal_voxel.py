"""Native time/range controls and asymmetric CF voxel with a reusable contour export."""
from pathlib import Path
from netCDF4 import Dataset
import numpy as np,datetime,json,hashlib,sys
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
sr=arcpy.SpatialReference(26909);db=str(out/'controls.gdb');arcpy.management.CreateFileGDB(str(out),'controls.gdb')
points=str(Path(db)/'events');arcpy.management.CreateFeatureclass(db,'events','POINT',spatial_reference=sr)
arcpy.management.AddFields(points,[['ControlID','LONG'],['WhenUTC','DATE'],['DepthM','DOUBLE']])
with arcpy.da.InsertCursor(points,['SHAPE@XY','ControlID','WhenUTC','DepthM']) as cursor:
 for i in range(4):cursor.insertRow([(500010+20*i,4000010),i+1,datetime.datetime(2024,2,29,12)+datetime.timedelta(seconds=10*i),float(i*10)])
p=arcpy.mp.ArcGISProject(TASK['projectTemplate']);p.homeFolder=str(out);p.defaultGeodatabase=db;p.updateFolderConnections([{'connectionString':str(out),'alias':'Temporal controls','isHomeFolder':True}])
m=p.createMap('Temporal controls','MAP')
for layer in list(m.listLayers()):m.removeLayer(layer)
m.spatialReference=sr;layer=m.addDataFromPath(points);layer.enableTime('WhenUTC')
cim=layer.getDefinition('V3');r=arcpy.cim.CreateCIMObjectFromClassName('CIMRangeDefinition','V3');r.name='Depth';r.fieldName='DepthM'
cr=arcpy.cim.CreateCIMObjectFromClassName('CIMRange','V3');cr.min=0;cr.max=30;r.currentRange=cr
r.customFullExtent=cr
cim.featureTable.rangeDefinitions=[r];cim.featureTable.activeRangeName='Depth';layer.setDefinition(cim)
layer.saveACopy(str(out/'events.lyrx'));p.saveACopy(str(out/'temporal.aprx'));del p
x=500005+np.arange(5)*10.;y=4000005+np.arange(4)*20.;z=np.arange(4)*5.
zz,yy,xx=np.meshgrid(z,y,x,indexing='ij');scalar=(xx-500005)+2*(yy-4000005)+3*zz
masked=scalar.copy();masked[2,1,3]=-9999;unit=np.where(scalar<90,1,2).astype('u1');unit[2,1,3]=0
with Dataset(str(out/'controls.nc'),'w',format='NETCDF4') as ds:
 ds.Conventions='CF-1.8';ds.title='Analytic asymmetric voxel controls';ds.esri_pe_string=sr.exportToString();ds.wkid=26909;ds.vertical_datum='SYNTHETIC'
 for n,v,axis,standard in [('x',x,'X','projection_x_coordinate'),('y',y,'Y','projection_y_coordinate'),('z',z,'Z','height')]:
  ds.createDimension(n,len(v));a=ds.createVariable(n,'f8',(n,));a[:]=v;a.units='m';a.axis=axis;a.standard_name=standard
  if n=='z':a.positive='up'
 v=ds.createVariable('scalar','f4',('z','y','x'),fill_value=-9999.);v[:]=np.ma.masked_equal(masked,-9999);v.units='m';v.long_name='xLocal +2yLocal +3z'
 u=ds.createVariable('unit','u1',('z','y','x'),fill_value=0);u[:]=np.ma.masked_equal(unit,0);u.esri_unique_values=np.array([1,2],dtype='int32');u.setncattr('esri_unique_labels',['Lower','Upper'])
(out/'controls.prj').write_text(sr.exportToString(),encoding='utf8')
vl=arcpy.md.MakeMultidimensionalVoxelLayer(str(out/'controls.nc'),'Analytic voxels',variables=[[True,'scalar','CONTINUOUS'],[True,'unit','DISCRETE']],voxel_position='CENTER',exaggeration=1,offset=0,optimize_performance='NOT_OPTIMIZED').getOutput(0)
arcpy.management.SaveToLayerFile(vl,str(out/'voxels.lyrx'),'RELATIVE')
# PyVista/VTK contour is reused for an editable geometry export. It is distinct
# from the native GPU display mesh; both refer to the same declared scalar.
if TASK.get('libraryRoot'):sys.path.insert(0,TASK['libraryRoot'])
import pyvista as pv
grid=pv.ImageData(dimensions=(5,4,4),spacing=(10,20,5),origin=(500005,4000005,0))
grid.point_data['scalar']=scalar.ravel(order='C')
valid=np.ones(scalar.shape,dtype='uint8');valid[2,1,3]=0;grid.point_data['valid']=valid.ravel(order='C')
grid.save(str(out/'analytic.vti'))
# Exclude every cell touching missing data before contouring; no fill/interpolate
# across the declared missing voxel.
cells=grid.point_data_to_cell_data(pass_point_data=True);cells=cells.threshold(value=(.999,1.001),scalars='valid',preference='cell')
surface=cells.contour([90],scalars='scalar',preference='point');assert surface.n_points>0
surface.save(str(out/'scalar90.vtp'));surface.save(str(out/'scalar90.ply'))
nc_hash=hashlib.sha256((out/'controls.nc').read_bytes()).hexdigest()
(out/'manifest.json').write_text(json.dumps({'sourceSHA256':nc_hash,'dimensionsXYZ':[5,4,4],'spacingXYZM':[10,20,5],'originXYZ':[500005,4000005,0],'formula':'xLocal +2*yLocal +3*z','isoValue':90,'noDataZYX':[2,1,3],'meshMethod':'PyVista/VTK contour after excluding all cells touching missing point; not a readback of the native GPU mesh','eventsUTC':'2024-02-29T12:00:00Z plus10s per row','DepthM':[0,10,20,30]},indent=2),encoding='utf8')
RESULT={'status':'created','events':4,'voxelDimensionsXYZ':[5,4,4],'exportedContourVertices':surface.n_points,'sourceSHA256':nc_hash};OUTPUTS=[str(out)]

"""Native 4D slices, raster-function reuse, mosaic and affine holdout case."""
from pathlib import Path
import json,hashlib,numpy as np
from netCDF4 import Dataset,num2date
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
sr=arcpy.SpatialReference(32614);arcpy.env.parallelProcessingFactor='1'
nc=out/'analytic.nc'
with Dataset(nc,'w',format='NETCDF4_CLASSIC') as d:
 for name,size in [('time',3),('depth',2),('y',3),('x',4)]:d.createDimension(name,size)
 x=d.createVariable('x','f8',('x',));x[:]=500005+10*np.arange(4);x.units='m';x.standard_name='projection_x_coordinate';x.axis='X'
 y=d.createVariable('y','f8',('y',));y[:]=4000005+10*np.arange(3);y.units='m';y.standard_name='projection_y_coordinate';y.axis='Y'
 z=d.createVariable('depth','f8',('depth',));z[:]=[10,20];z.units='m';z.positive='down';z.axis='Z'
 t=d.createVariable('time','f8',('time',));t[:]=[0,1,2];t.units='days since 2024-02-28 00:00:00';t.calendar='standard';t.standard_name='time';t.axis='T'
 crs=d.createVariable('crs','i4');crs.spatial_ref=sr.exportToString();crs.crs_wkt=sr.exportToString();crs.grid_mapping_name='transverse_mercator';crs.longitude_of_central_meridian=-99.;crs.latitude_of_projection_origin=0.;crs.scale_factor_at_central_meridian=.9996;crs.false_easting=500000.;crs.false_northing=0.;crs.semi_major_axis=6378137.;crs.inverse_flattening=298.257223563
 v=d.createVariable('signal','f4',('time','depth','y','x'),fill_value=-9999);v.units='nT';v.grid_mapping='crs';v.long_name='Synthetic magnetic control field; not observed survey'
 values=np.fromfunction(lambda t,z,y,x:1000*t+100*z+10*y+x,(3,2,3,4),dtype=float).astype('float32');values[1,1,1,2]=-9999;v[:]=values
 d.Conventions='CF-1.8'
for ti,zi in [(0,0),(1,1),(2,0)]:
 layer=arcpy.md.MakeNetCDFRasterLayer(str(nc),'signal','x','y','slice_%d_%d'%(ti,zi),'',[['time',ti],['depth',zi]],'BY_INDEX','CENTER').getOutput(0)
 arcpy.management.CopyRaster(layer,str(out/('slice_%d_%d.tif'%(ti,zi))))
 arcpy.management.SaveToLayerFile(layer,str(out/('slice_%d_%d.lyrx'%(ti,zi))),'ABSOLUTE')
# Native raster function, its serialized reusable chain, and independent durable copy.
arcpy.CheckOutExtension('ImageAnalyst')
first=str(out/'slice_0_0.tif');virtual=arcpy.ia.RasterCalculator([arcpy.Raster(first)],['x'],'x*2+5')
virtual_values=arcpy.RasterToNumPyArray(virtual,nodata_to_value=-9999)
np.save(out/'virtual_samples.npy',virtual_values)
arcpy.ia.ExportRasterFunctionTemplate(virtual.functions[0],str(out/'linear.rft.json'),'JSON')
virtual.save(str(out/'function_saved.tif'))
reapplied=arcpy.ia.Apply(arcpy.Raster(first),str(out/'linear.rft.json'))
reapplied.save(str(out/'function_reapplied.tif'))
gdb=str(out/'raster.gdb');arcpy.management.CreateFileGDB(str(out),'raster.gdb')
mosaic=str(Path(gdb)/'mosaic');arcpy.management.CreateMosaicDataset(gdb,'mosaic',sr,1,'32_BIT_FLOAT')
arcpy.management.AddRastersToMosaicDataset(mosaic,'Raster Dataset',first)
arcpy.management.BuildOverviews(mosaic)
arcpy.management.CopyRaster(mosaic,str(out/'mosaic_saved.tif'))
# Georeference a synthetic categorical scanned control sheet, 20m translation.
scan=str(out/'scan_source.tif');grid=np.arange(100,dtype='int16').reshape(10,10)
r=arcpy.NumPyArrayToRaster(grid,arcpy.Point(0,0),1,1,-9999);r.save(scan);arcpy.management.DefineProjection(scan,sr)
links=[(0,0,500000,4000000),(10,0,500010,4000000),(0,10,500000,4000010),(10,10,500010,4000010)]
link=out/'control_links.txt';link.write_text(''.join('\t'.join(map(str,row))+'\n' for row in links),encoding='ascii')
with arcpy.EnvManager(cellSize=1,outputCoordinateSystem=sr,snapRaster=None,extent=None):arcpy.management.WarpFromFile(scan,str(out/'registered.tif'),str(link),'POLYORDER1','NEAREST')
manifest={'netCDF':{'dimensions':['time','depth','y','x'],'shape':[3,2,3,4],'units':'nT','depthUnits':'m','depthPositive':'down','calendar':'standard','timeOrigin':'2024-02-28','selectedIndexPairs':[[0,0],[1,1],[2,0]],'missingIndex':[1,1,1,2]},
 'function':'x*2+5','scanGCPs':links,'independentCheckPoints':[[2.5,3.5,500002.5,4000003.5],[7.5,8.5,500007.5,4000008.5]],'checkToleranceM':.01,
 'geophysics':'Native magnetic grid in nT, axes east/north, profile uses selected pixel centres. No inversion is claimed or substituted.',
 'rawHashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [nc,Path(scan)]},
 'sources':['https://doc.esri.com/en/arcgis-pro/latest/tool-reference/multidimension/make-netcdf-raster-layer.html','https://doc.esri.com/en/arcgis-pro/latest/arcpy/image-analyst/exportrasterfunctiontemplate.html','https://doc.esri.com/en/arcgis-pro/latest/tool-reference/data-management/warp-from-file.html']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','slices':3,'functionTemplate':str(out/'linear.rft.json'),'mosaic':mosaic,'independentGeorefCheckPoints':2};OUTPUTS=[str(out)]

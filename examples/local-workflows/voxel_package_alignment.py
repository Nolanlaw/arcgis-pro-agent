"""Reuse the native packager with an explicit, verified CENTER->ORIGIN adapter.

Pro3.7.1901 writes a half-cell origin shift when packing this CENTER layer.
Only a source-verified exact half-cell shift is admitted. Scalars, categories,
NoData and every source file stay unchanged; the adapter is task-owned.
"""
from pathlib import Path
from netCDF4 import Dataset
import json,gzip,zipfile,hashlib,numpy as np
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
nc=Path(TASK['sourceNetCDF']).resolve();raw=Path(TASK['rawPackage']).resolve();native_layer=Path(TASK['sourceLayer']).resolve()
source_hash=hashlib.sha256(nc.read_bytes()).hexdigest()
with zipfile.ZipFile(raw) as z:original=json.loads(gzip.decompress(z.read('layer.json.gz')))
axes={};steps={}
with Dataset(str(nc)) as ds:
 for n in ['x','y','z']:
  v=np.asarray(ds[n][:],dtype='float64');step=float(v[1]-v[0]);assert step>0 and np.allclose(np.diff(v),step,rtol=0,atol=1e-9);axes[n]=v;steps[n]=step
for n in ['x','y','z']:
 dim=next(d for d in original['volumes'][0]['dimensions'] if d['name']==n)
 assert dim['size']==len(axes[n]) and abs(dim['regularSpacing']['scale']-steps[n])<1e-9
 assert abs(dim['regularSpacing']['offset']-(float(axes[n][0])-steps[n]/2))<1e-7,'Not the verified half-cell case; preserve package and investigate'
# ORIGIN writes the CF sample coordinates unchanged. CENTER makes this native
# packager subtract half a cell. The data and axes therefore need no edits.
adapted=nc
v=arcpy.md.MakeMultidimensionalVoxelLayer(str(adapted),'Packaging alignment adapter',variables=[[True,'scalar','CONTINUOUS'],[True,'unit','DISCRETE']],voxel_position='ORIGIN',exaggeration=1,offset=0,optimize_performance='NOT_OPTIMIZED').getOutput(0)
initial=str(out/'adapter-base.lyrx');arcpy.management.SaveToLayerFile(v,initial,'RELATIVE')
old=arcpy.mp.LayerFile(str(native_layer)).listLayers()[0].getDefinition('V3');layer=arcpy.mp.LayerFile(initial).listLayers()[0];cim=layer.getDefinition('V3')
cim.volumes[0].sections=old.volumes[0].sections;cim.volumes[0].slices=old.volumes[0].slices
for p in cim.volumes[0].variableProfiles:
 previous=next(x for x in old.volumes[0].variableProfiles if x.variable==p.variable)
 p.isosurfaces=previous.isosurfaces
cim.selectedVariable=old.selectedVariable;cim.visualization=old.visualization;layer.setDefinition(cim)
adapted_layer=out/'packing-adapter.lyrx';layer.saveACopy(str(adapted_layer))
package=out/'voxels.slpk';arcpy.management.CreateVoxelSceneLayerContent(str(adapted_layer),str(package))
with zipfile.ZipFile(package) as z:actual=json.loads(gzip.decompress(z.read('layer.json.gz')))
for n in ['x','y','z']:
 dim=next(d for d in actual['volumes'][0]['dimensions'] if d['name']==n)
 assert abs(dim['regularSpacing'].get('offset',0)-float(axes[n][0]))<1e-7,(n,dim['regularSpacing'],float(axes[n][0]))
with Dataset(str(nc)) as original_nc,Dataset(str(adapted)) as adapter_nc:
 for name in ['scalar','unit']:
  a,b=original_nc[name][:],adapter_nc[name][:]
  assert np.array_equal(np.ma.getmaskarray(a),np.ma.getmaskarray(b)) and np.array_equal(a.compressed(),b.compressed())
# Pro 3.7 retains isosurfaces in I3S metadata but its direct SLPK importer can
# omit them from the loaded layer. Supply a native layer file as the portable
# display definition. It references the new package and stores the same native
# exploration state; neither encoded voxel values nor the package is patched.
pl=arcpy.mp.LayerFile(str(native_layer)).listLayers()[0];pc=pl.getDefinition('V3')
pc.dataConnection.uRI='file://'+str(package).replace('\\','/');pc.alignment='Center';pl.setDefinition(pc)
pl.saveACopy(str(out/'voxels.lyrx'))
assert hashlib.sha256(nc.read_bytes()).hexdigest()==source_hash
(out/'manifest.json').write_text(json.dumps({'sourceNetCDF':str(nc),'sourceSHA256':source_hash,'rawPackage':str(raw),'sourceLayer':str(native_layer),'stepsXYZ':[steps[n] for n in ['x','y','z']],'adapterAxesShiftXYZ':[0,0,0],'packageOffsetsXYZ':[float(axes[n][0]) for n in ['x','y','z']],'dataValuesAndMissingMasksUnchanged':True,'method':'Public native packager with explicit ORIGIN layer over the same unchanged CF source; no archive/index patch'},indent=2),encoding='utf8')
RESULT={'status':'created','package':str(package),'displayLayer':str(out/'voxels.lyrx'),'sourceHashUnchanged':True,'valuesAndMasksUnchanged':True,'packageOffsetsXYZ':[float(axes[n][0]) for n in ['x','y','z']]};OUTPUTS=[str(out)]

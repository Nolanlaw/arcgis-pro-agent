"""USGS MODFLOW 6 / FloPy two-layer linear-head benchmark linked to native GIS."""
from pathlib import Path
import json,hashlib,sys
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import flopy,numpy as np
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
exe=Path(TASK['modflowExecutable']).resolve();assert exe.is_file()
model=out/'model';sim=flopy.mf6.MFSimulation(sim_name='linear',exe_name=str(exe),sim_ws=str(model))
flopy.mf6.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(1,1,1)])
flopy.mf6.ModflowIms(sim,complexity='SIMPLE',outer_dvclose=1e-10,inner_dvclose=1e-10,rcloserecord=1e-10,outer_maximum=200,inner_maximum=500,linear_acceleration='BICGSTAB',relaxation_factor=.97)
gwf=flopy.mf6.ModflowGwf(sim,modelname='linear',save_flows=True)
flopy.mf6.ModflowGwfdis(gwf,length_units='METERS',nlay=2,nrow=3,ncol=11,delr=10,delc=20,top=20,botm=[10,0],xorigin=500000,yorigin=4000000)
flopy.mf6.ModflowGwfic(gwf,strt=14.5)
flopy.mf6.ModflowGwfnpf(gwf,icelltype=0,k=[1,2],k33=[1,2],save_specific_discharge=True)
boundaries=[((k,r,c),h) for k in range(2) for r in range(3) for c,h in [(0,15),(10,14)]]
flopy.mf6.ModflowGwfchd(gwf,stress_period_data=boundaries,save_flows=True)
flopy.mf6.ModflowGwfoc(gwf,head_filerecord='linear.hds',budget_filerecord='linear.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')],printrecord=[('BUDGET','ALL')])
sim.write_simulation(silent=True);success,lines=sim.run_simulation(silent=True,report=True)
(out/'solver.log').write_text('\n'.join(lines),encoding='utf8');assert success,lines[-30:]
head=gwf.output.head().get_data();np.save(out/'heads.npy',head)
gdb=str(out/'groundwater.gdb');arcpy.management.CreateFileGDB(str(out),'groundwater.gdb');sr=arcpy.SpatialReference(26909)
cells=str(Path(gdb)/'cells');arcpy.management.CreateFeatureclass(gdb,'cells','POLYGON',has_z='ENABLED',spatial_reference=sr)
arcpy.management.AddFields(cells,[[n,t] for n,t in [('Layer1','LONG'),('Row1','LONG'),('Column1','LONG'),('HeadM','DOUBLE'),('K_M_Day','DOUBLE')]])
with arcpy.da.InsertCursor(cells,['SHAPE@','Layer1','Row1','Column1','HeadM','K_M_Day']) as c:
 for k in range(2):
  for r in range(3):
   for col in range(11):
    x=500000+10*col;y=4000000+20*(2-r);z=15-10*k
    xy=[(x,y),(x+10,y),(x+10,y+20),(x,y+20),(x,y)]
    p=arcpy.Polygon(arcpy.Array([arcpy.Point(a,b,z) for a,b in xy]),sr,True)
    c.insertRow([p,k+1,r+1,col+1,float(head[k,r,col]),k+1])
for k in range(2):
 ras=arcpy.NumPyArrayToRaster(head[k],arcpy.Point(500000,4000000),10,20);p=str(out/('head_layer%d.tif'%(k+1)));ras.save(p);arcpy.management.DefineProjection(p,sr)
manifest={'flopy':flopy.__version__,'MODFLOWExecutableSHA256':hashlib.sha256(exe.read_bytes()).hexdigest(),'shapeKRC':[2,3,11],'indexConvention':'MF6 zero-based k,r,c; GIS Layer1/Row1/Column1 are one-based, row0 northmost','crs':26909,'horizontalUnits':'metres','headUnits':'metres','KUnits':'metres/day','bounds':[500000,4000000,500110,4000060],'reference':'Two confined layers, no recharge, no-flow north/south/top/bottom; identical prescribed head15 at west cell centres and14 at east cell centres, centre distance100m','expectedTotalCHDFlowM3Day':18}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','normalTermination':True,'cells':66,'headShape':list(head.shape)};OUTPUTS=[str(out)]

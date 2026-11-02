"""Native Moran/Gi*/OLS and dated event clustering with analytic controls."""
from pathlib import Path
import json,datetime,math
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'statistics.gdb');arcpy.management.CreateFileGDB(str(out),'statistics.gdb');sr=arcpy.SpatialReference(26909)
def fc(name,cols,z=False):
 p=str(Path(gdb)/name);arcpy.management.CreateFeatureclass(gdb,name,'POINT',has_z='ENABLED' if z else 'DISABLED',spatial_reference=sr)
 for n,t in cols:arcpy.management.AddField(p,n,t)
 return p
grid=fc('controls',[('ObsID','LONG'),('X1','DOUBLE'),('X2','DOUBLE'),('Response','DOUBLE'),('Magnitude','DOUBLE')])
with arcpy.da.InsertCursor(grid,['SHAPE@XY','ObsID','X1','X2','Response','Magnitude']) as c:
 for i in range(8):
  for j in range(6):c.insertRow([(500000+100*i,4000000+100*j),i*6+j,i,j,10+2*i-3*j+.1*((i%2)*2-1)*((j%2)*2-1),float(i>=4)])
moran=arcpy.stats.SpatialAutocorrelation(grid,'Magnitude','NO_REPORT','FIXED_DISTANCE_BAND','EUCLIDEAN_DISTANCE','ROW',101)
arcpy.stats.HotSpots(grid,'Magnitude',str(Path(gdb)/'hotspots'),'FIXED_DISTANCE_BAND','EUCLIDEAN_DISTANCE','ROW',101,Apply_False_Discovery_Rate__FDR__Correction='NO_FDR')
arcpy.stats.OrdinaryLeastSquares(grid,'ObsID',str(Path(gdb)/'ols'),'Response',['X1','X2'],str(Path(gdb)/'coefficients'),str(Path(gdb)/'diagnostics'))
events=fc('events',[('EventID','LONG'),('KnownGroup','LONG'),('WhenUTC','DATE'),('DayUTC','TEXT'),('DepthKM','DOUBLE')],True)
base=datetime.datetime(2024,2,28,23,59)
with arcpy.da.InsertCursor(events,['SHAPE@XYZ','EventID','KnownGroup','WhenUTC','DayUTC','DepthKM']) as c:
 for group in range(3):
  for i in range(8):
   date=base+datetime.timedelta(days=group,minutes=i);depth=5+.1*i;x=500000+group*2000+10*(i%4);y=4000000+10*(i//4)
   c.insertRow([(x,y,-1000*depth),group*100+i,group,date,date.date().isoformat(),depth])
 date=datetime.datetime(2024,3,2,12);c.insertRow([(510000,4010000,-10000),999,-1,date,date.date().isoformat(),10])
with arcpy.EnvManager(outputZFlag='Disabled'):arcpy.management.CopyFeatures(events,str(Path(gdb)/'events_xy'))
arcpy.stats.DensityBasedClustering(str(Path(gdb)/'events_xy'),str(Path(gdb)/'clusters'),'DBSCAN',3,'100 Meters')
arcpy.analysis.Statistics(events,str(Path(gdb)/'daily_counts'),[['EventID','COUNT']],'DayUTC')
manifest={'crs':26909,'distanceM':101,'Moran':'fixed distance, row-standardized, no self links','GiStar':'fixed distance, native Gi*, no FDR','OLS':'Response10+2X1-3X2+orthogonal parity noise±0.1; analytic coefficients10,2,-3','MoranOutputs':[str(moran.getOutput(i)) for i in range(moran.outputCount)],'eventTimeZone':'UTC; fileGDB Date stores declared UTC instants without a zone conversion','eventDepth':'positive down km; geometry elevation=-1000*DepthKM metres','clusters':'DBSCAN horizontal100m, min3; three8-point clusters and one isolated noise point','fields':{n:[f.name for f in arcpy.ListFields(str(Path(gdb)/n))] for n in ['hotspots','ols','coefficients','diagnostics','clusters','daily_counts']}}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','latticeControls':48,'events':25,'nativeMoranOutputs':manifest['MoranOutputs'],'outputFields':manifest['fields']};OUTPUTS=[str(out)]

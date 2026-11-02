"""Native sample QC/IDW/fuzzy rasters plus reused sklearn spatial holdout models.

Synthetic controls demonstrate transport, QC and reproducibility. Probability
is labelled susceptibility, never a mechanical factor of safety or ore reserve.
"""
from pathlib import Path
import sys,json,csv,math,hashlib
sys.path.insert(0,str(Path(TASK['libraryRoot']).resolve()))
import numpy as np,sklearn,joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LinearRegression
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
gdb=str(out/'prediction.gdb');arcpy.management.CreateFileGDB(str(out),'prediction.gdb');sr=arcpy.SpatialReference(26909)
data=[]
for i in range(8):
 for j in range(16):
  sid=f'S{i:02d}{j:02d}';x,y=500050+i*100,4000050+j*100;slope=10+5*(j%4);distance=50*(j//4);rock=(i+j)%2
  raw_cu='<0.5' if i==j==0 else str(1+.5*i+.25*j);censored=raw_cu.startswith('<');dl=.5 if censored else None;cu=dl/math.sqrt(2) if censored else float(raw_cu);pb=2+.2*i+.5*j
  grade=None if censored else .2*cu+.3*pb+1;label=int(slope>=25 and (distance<60 or rock==1));part='holdout' if i>=6 else 'training'
  data.append({'ID':sid,'X':x,'Y':y,'CuRaw':raw_cu,'CuPPM':cu,'Censored':censored,'DL':dl,'PbPPM':pb,'Grade':grade,'Slope':slope,'FaultDistance':distance,'Rock':rock,'Label':label,'Partition':part})
csv_path=out/'source_samples.csv'
with csv_path.open('w',newline='',encoding='utf8') as f:
 writer=csv.DictWriter(f,fieldnames=list(data[0]));writer.writeheader();writer.writerows(data)
train=[r for r in data if r['Partition']=='training'];test=[r for r in data if r['Partition']=='holdout']
features=['Slope','FaultDistance','Rock'];model=RandomForestClassifier(n_estimators=80,max_depth=6,min_samples_leaf=1,class_weight='balanced',random_state=20261031,n_jobs=1)
model.fit([[r[k] for k in features] for r in train],[r['Label'] for r in train]);prob=model.predict_proba([[r[k] for k in features] for r in data])[:,list(model.classes_).index(1)]
reg_train=[r for r in train if not r['Censored']];reg=LinearRegression().fit([[r['CuPPM'],r['PbPPM']] for r in reg_train],[r['Grade'] for r in reg_train]);est=reg.predict([[r['CuPPM'],r['PbPPM']] for r in data])
joblib.dump(model,out/'forest.joblib');joblib.dump(reg,out/'grade.joblib')
points=str(Path(gdb)/'samples');arcpy.management.CreateFeatureclass(gdb,'samples','POINT',spatial_reference=sr)
cols=[('SampleID','TEXT'),('CuRaw','TEXT'),('CuPPM','DOUBLE'),('Censored','SHORT'),('DetectionLimit','DOUBLE'),('PbPPM','DOUBLE'),('Grade','DOUBLE'),('GradeEstimate','DOUBLE'),('SlopeDeg','DOUBLE'),('FaultDistM','DOUBLE'),('RockCode','SHORT'),('KnownClass','SHORT'),('Partition','TEXT'),('SusceptibilityProbability','DOUBLE'),('TargetClass','SHORT'),('CuAnomaly','SHORT')]
for n,t in cols:arcpy.management.AddField(points,n,t)
with arcpy.da.InsertCursor(points,['SHAPE@XY']+[n for n,t in cols]) as c:
 for r,pred,grade in zip(data,prob,est):c.insertRow([(r['X'],r['Y']),r['ID'],r['CuRaw'],r['CuPPM'],int(r['Censored']),r['DL'],r['PbPPM'],r['Grade'],float(grade),r['Slope'],r['FaultDistance'],r['Rock'],r['Label'],r['Partition'],float(pred),int(pred>=.5),int(not r['Censored'] and r['CuPPM']>7)])
arcpy.CheckOutExtension('Spatial')
rasters={}
for name,key in [('slope','Slope'),('fault_distance','FaultDistance')]:
 values=np.array([[next(r[key] for r in data if r['X']==500050+i*100 and r['Y']==4000050+j*100) for i in range(8)] for j in range(15,-1,-1)],dtype='float32')
 target=str(out/(name+'.tif'));r=arcpy.NumPyArrayToRaster(values,arcpy.Point(500000,4000000),100,100);r.save(target);arcpy.management.DefineProjection(target,sr);rasters[name]=target
with arcpy.EnvManager(snapRaster=rasters['slope'],extent=rasters['slope'],cellSize=100,outputCoordinateSystem=sr):
 fs=arcpy.sa.FuzzyMembership(rasters['slope'],arcpy.sa.FuzzyLinear(10,25));fd=arcpy.sa.FuzzyMembership(rasters['fault_distance'],arcpy.sa.FuzzyLinear(150,0));fs.save(str(out/'membership_slope.tif'));fd.save(str(out/'membership_fault.tif'))
 arcpy.sa.FuzzyOverlay([fs,fd],'GAMMA',.9).save(str(out/'fuzzy_gamma.tif'));(.6*fs+.4*fd).save(str(out/'weighted_fuzzy.tif'))
 train_layer=arcpy.management.MakeFeatureLayer(points,'training_samples',"Partition='training'").getOutput(0)
 arcpy.sa.Idw(train_layer,'CuPPM',100,2,arcpy.sa.RadiusFixed(10000,1)).save(str(out/'cu_idw.tif'))
manifest={'crs':26909,'sampleCount':128,'trainIds':[r['ID'] for r in train],'holdoutIds':[r['ID'] for r in test],'spatialSplit':'whole east two100m columns withheld; features exclude XY/ID/target','features':features,'trainingClassCounts':{str(k):sum(r['Label']==k for r in train) for k in [0,1]},'classWeight':'balanced','seed':20261031,'susceptibilityThreshold':.5,'fuzzyWeights':[.6,.4],'fuzzyGamma':.9,'censoring':'Explicit DL/sqrt(2) illustrative imputation; raw token and censor flag retained; censored row excluded from linear-grade fit','CuAnomaly':'Demonstration explicit threshold >7ppm, independent of holdout labels; not a fitted regional background','IDW':'all training samples within10km; power2; native output at100m cell centres','versions':{'sklearn':sklearn.__version__},'regressionCoefficients':reg.coef_.tolist(),'regressionIntercept':float(reg.intercept_),'sourceHash':hashlib.sha256(csv_path.read_bytes()).hexdigest(),'models':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*.joblib')},'limits':['Synthetic validation measures this control case only.','Susceptibility probability is not factor of safety.','No training selection, target threshold or class weight is tuned against holdout outcomes.']}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','samples':128,'training':len(train),'holdout':len(test),'classCounts':manifest['trainingClassCounts'],'censored':1,'output':str(out)};OUTPUTS=[str(out)]

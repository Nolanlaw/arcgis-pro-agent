"""Reuse original ArcSDM binary weights functions on a hand-solvable GIS case.

ArcSDM source is a separate reviewed input; this recipe does not redistribute it
or infer a license. Only its two pure named weight functions are compiled.
"""
from pathlib import Path
import ast,json,math,hashlib
from scipy.stats import chi2_contingency
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
source=Path(TASK['arcSDMSourcePath']).resolve();blob=source.read_bytes();text=blob.decode('utf-8-sig')
tree=ast.parse(text);names={'calculate_weights','calculate_weights_bonham_carter'};functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
assert len(functions)==2
scope={'math':math,'arcpy':arcpy};exec(compile(ast.Module(body=functions,type_ignores=[]),str(source),'exec'),scope)
weights=scope['calculate_weights'](60,200,100,1000,'A')
gdb=str(out/'woe.gdb');arcpy.management.CreateFileGDB(str(out),'woe.gdb');sr=arcpy.SpatialReference(26909)
table=str(Path(gdb)/'weights');arcpy.management.CreateTable(gdb,'weights');cols=['WPlus','StdWPlus','WMinus','StdWMinus','Contrast','StdContrast','Studentized']
for col in cols:arcpy.management.AddField(table,col,'DOUBLE')
with arcpy.da.InsertCursor(table,cols) as c:c.insertRow(list(weights))
ci={}
for status,contingency in [('deposit',[[60,0],[0,40]]),('background',[[140,0],[0,760]])]:
 stat,pval,dof,expected=chi2_contingency(contingency,correction=False);ci[status]={'table':contingency,'chiSquare':float(stat),'p':float(pval),'dependent':bool(pval<.05)}
assert all(v['dependent'] for v in ci.values())
points=str(Path(gdb)/'posterior');arcpy.management.CreateFeatureclass(gdb,'posterior','POINT',spatial_reference=sr)
cols2=[('CellID','LONG'),('Partition','TEXT'),('A','SHORT'),('BDuplicate','SHORT'),('Deposit','SHORT'),('Posterior','DOUBLE'),('NaiveDoubleCount','DOUBLE')]
for n,t in cols2:arcpy.management.AddField(points,n,t)
prior_odds=.1/.9
with arcpy.da.InsertCursor(points,['SHAPE@XY']+[n for n,t in cols2]) as c:
 for partition,offset in [('training',0),('holdout',20000)]:
  for i in range(100):
   for j in range(10):
    a=int(i<20);deposit=int((a and j<3) or (not a and i<60 and j==0));weight=weights[0] if a else weights[2]
    odds=prior_odds*math.exp(weight);posterior=odds/(1+odds);naive=prior_odds*math.exp(2*weight);naive/=1+naive
    c.insertRow([(500000+offset+i*10,4000000+j*10),i*10+j,partition,a,a,deposit,posterior,naive])
manifest={'upstream':'https://github.com/gtkfi/ArcSDM/blob/master/Toolbox/arcsdm/calculateweights.py','sourceSha256':hashlib.sha256(blob).hexdigest(),'selectedOriginalFunctions':sorted(names),'counts':{'total':1000,'deposits':100,'patternCells':200,'patternDeposits':60},'CI':ci,'selectedFactors':['A'],'rejectedDuplicateFactor':'B equals A; both conditional independence tests fail. Do not add its weight twice.','spatialHoldout':'Independent second spatial region translated20km; no held-out label used to fit weights','prior':.1,'sourceDistribution':'Separate user-reviewed public source, not included as a share-package component'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','weights':list(weights),'conditionalIndependenceFailed':True,'selectedFactors':['A'],'spatialHoldoutCells':1000};OUTPUTS=[str(out)]

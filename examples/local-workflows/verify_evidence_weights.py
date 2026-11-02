from pathlib import Path
import json,math
p=Path(TASK['inputRoot']);g=p/'woe.gdb';m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
wp=math.log((60/100)/(140/900));wm=math.log((40/100)/(760/900));vp=1/60+1/140;vm=1/40+1/760;c=wp-wm
expected=[wp,math.sqrt(vp),wm,math.sqrt(vm),c,math.sqrt(vp+vm),c/math.sqrt(vp+vm)]
native=next(arcpy.da.SearchCursor(str(g/'weights'),['WPlus','StdWPlus','WMinus','StdWMinus','Contrast','StdContrast','Studentized']))
assert all(abs(a-b)<1e-12 for a,b in zip(native,expected))
rows=list(arcpy.da.SearchCursor(str(g/'posterior'),['CellID','Partition','A','BDuplicate','Deposit','Posterior','NaiveDoubleCount','SHAPE@XY']));assert len(rows)==2000
groups={};brier=0
for cid,part,a,b,target,post,naive,xy in rows:
 assert a==b and abs(post-(.3 if a else .05))<1e-12;assert abs(naive-post)>.01
 if part=='holdout':
  assert xy[0]>=520000;brier+=(post-target)**2;groups.setdefault(a,[]).append(target)
 else:assert xy[0]<501000
assert len(groups[1])==200 and sum(groups[1])==60 and len(groups[0])==800 and sum(groups[0])==40
assert all(v['dependent'] and v['p']<.05 for v in m['CI'].values()) and m['selectedFactors']==['A']
RESULT={'status':'passed','originalArcSDMWeights':list(native),'posteriorPresent':.3,'posteriorAbsent':.05,'spatialHoldoutCells':1000,'holdoutBrier':brier/1000,'calibratedBins':{'A':60/200,'notA':40/800},'conditionalDependenceReportedAndDuplicateRemoved':True};OUTPUTS=[]

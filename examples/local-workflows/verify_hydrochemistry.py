"""Independent literal endmembers, native GIS/QC and actual plot-artist readback."""
from pathlib import Path
import csv
import math
import json

out=Path(TASK['inputRoot']).resolve();fc=str(out/'water.gdb/samples')
assert arcpy.Describe(fc).spatialReference.factoryCode==26909
ions=['Ca','Mg','Na','K','HCO3','CO3','Cl','SO4']
fields=['SampleID','CBE_pct','QC_fail','GibbsNaCa','GibbsClHCO3']+[i+'_meq' for i in ions]+['PiperCa','PiperMg','PiperNaK','PiperHCO3CO3','PiperSO4','PiperCl','SHAPE@XY']
rows={r[0]:r for r in arcpy.da.SearchCursor(fc,fields)}
assert set(rows)=={'CH','NC','CS','MIX','BAD'}
expected={'CH':[2,0,0,0,2,0,0,0],'NC':[0,0,2,0,0,0,2,0],
 'CS':[2,0,0,0,0,0,0,2],'MIX':[1,1,1,0,1,0,1,1],'BAD':[2,0,0,0,1,0,0,0]}
for index,sid in enumerate(['CH','NC','CS','MIX','BAD']):
    row=rows[sid]
    assert all(abs(a-b)<1e-10 for a,b in zip(row[5:13],expected[sid]))
    assert row[-1]==(500000+index*100,4000000)
    assert row[2]==(1 if sid=='BAD' else 0)
assert abs(rows['BAD'][1]-100/3)<1e-10
assert rows['CS'][4] is None
assert abs(rows['MIX'][3]-2/3)<1e-12 and abs(rows['MIX'][4]-.5)<1e-12
for sid in ['CH','NC','CS','MIX']:
    assert abs(rows[sid][1])<1e-10
assert rows['CH'][13:19]==(1.,0.,0.,1.,0.,0.)
assert rows['NC'][13:19]==(0.,0.,1.,0.,0.,1.)
assert rows['CS'][13:19]==(1.,0.,0.,0.,1.,0.)
assert all(abs(v-1/3)<1e-12 for v in rows['MIX'][13:19])
raw=list(csv.DictReader((out/'source_mg_l.csv').open(encoding='utf-8',newline='')))
assert len(raw)==5 and [r['Sample'] for r in raw]==['CH','NC','CS','MIX','BAD']
assert float(raw[0]['Ca'])==40.078 and float(raw[0]['HCO3'])==122.0342
manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
assert manifest['diagramSamples']==['CH','NC','CS','MIX'] and manifest['gibbsSamples']==['CH','NC','MIX']
assert set(manifest['exclusions'])=={'BAD','CS_from_Gibbs'}
# Actual upstream scatter artists: each water is drawn on two triangles and
# the diamond. These are literal analytically known normalized coordinates.
s3=math.sqrt(3)
expected_xy=[(0,0),(1.2,0),(.6,.6*s3),
 (1,0),(2.2,0),(1.6,.6*s3),
 (0,0),(1.7,s3/2),(1.1,1.1*s3),
 (.5,s3/6),(1.7,s3/6),(1.1,23*s3/30)]
actual=[tuple(xy) for group in manifest['piperArtistOffsets'] for xy in group]
assert len(actual)==12,actual
assert all(any(abs(x-a)<1e-8 and abs(y-b)<1e-8 for x,y in actual) for a,b in expected_xy),actual
for file in ['piper.png','gibbs.png','stiff_CH.png','stiff_NC.png','stiff_CS.png','stiff_MIX.png','piper.pdf','gibbs.pdf']:
    assert (out/file).stat().st_size>1000,file
RESULT={'status':'passed','nativeSamples':5,'chargeFlagged':['BAD'],'badChargeErrorPercent':rows['BAD'][1],
 'milliequivalents':expected,'piperArtists':12,'gibbsMolarRatioMixed':rows['MIX'][3],
 'undefinedRatioPreservedAsNull':True,'explicitQCExclusions':manifest['exclusions']}
OUTPUTS=[]

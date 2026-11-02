# SPDX-License-Identifier: GPL-3.0-only
"""Standalone native GIS/water-chemistry recipe using unmodified WQChartPy.

Synthetic analytical endmembers, explicit charge-balance QC and sample IDs.
WQChartPy source and its license remain in vendor/wqchartpy-component.
"""
from pathlib import Path
import csv
import json
import math
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

component=Path(TASK.get('componentRoot',Path(__file__).resolve().parents[2]/'vendor/wqchartpy-component')).resolve()
sys.path.insert(0,str(component))
from wqchartpy import triangle_piper,stiff,gibbs
from wqchartpy.ions import ions_WEIGHT,ions_CHARGE

out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
ions=['Ca','Mg','Na','K','HCO3','CO3','Cl','SO4']
raw=[('CH',40.078,0,0,0,122.0342,0,0,0),
 ('NC',0,0,45.9796,0,0,0,70.9054,0),
 ('CS',40.078,0,0,0,0,0,0,96.0636),
 ('MIX',20.039,12.1525,22.9898,0,61.0171,0,35.4527,48.0318),
 ('BAD',40.078,0,0,0,61.0171,0,0,0)]
df=pd.DataFrame(raw,columns=['Sample']+ions)
df.to_csv(out/'source_mg_l.csv',index=False)
eq=df[ions].to_numpy(dtype=float)/np.array([ions_WEIGHT[i] for i in ions])*np.array([abs(ions_CHARGE[i]) for i in ions])
cation=eq[:,:4].sum(axis=1);anion=eq[:,4:].sum(axis=1)
cbe=100*(cation-anion)/(cation+anion)
fractions_cat=np.column_stack([eq[:,0],eq[:,1],eq[:,2]+eq[:,3]])/cation[:,None]
fractions_an=np.column_stack([eq[:,4]+eq[:,5],eq[:,7],eq[:,6]])/anion[:,None]
gibbs_na=(df.Na/ions_WEIGHT['Na'])/(df.Na/ions_WEIGHT['Na']+df.Ca/ions_WEIGHT['Ca'])
gibbs_den=df.Cl/ions_WEIGHT['Cl']+df.HCO3/ions_WEIGHT['HCO3']
gibbs_cl=(df.Cl/ions_WEIGHT['Cl'])/gibbs_den.replace(0,np.nan)
gdb=str(out/'water.gdb');arcpy.management.CreateFileGDB(str(out),'water.gdb')
fc=str(Path(gdb)/'samples')
arcpy.management.CreateFeatureclass(gdb,'samples','POINT',spatial_reference=arcpy.SpatialReference(26909))
fields=[('SampleID','TEXT'),('CBE_pct','DOUBLE'),('QC_fail','SHORT'),('GibbsNaCa','DOUBLE'),('GibbsClHCO3','DOUBLE')]
fields +=[(ion+'_mgL','DOUBLE') for ion in ions]+[(ion+'_meq','DOUBLE') for ion in ions]
fields +=[(name,'DOUBLE') for name in ['PiperCa','PiperMg','PiperNaK','PiperHCO3CO3','PiperSO4','PiperCl']]
for name,kind in fields:arcpy.management.AddField(fc,name,kind,field_length=30 if kind=='TEXT' else None)
with arcpy.da.InsertCursor(fc,['SHAPE@XY']+[f[0] for f in fields]) as cur:
    for i,row in enumerate(raw):
        cl=None if not np.isfinite(gibbs_cl.iloc[i]) else float(gibbs_cl.iloc[i])
        cur.insertRow([(500000+i*100,4000000),row[0],float(cbe[i]),int(abs(cbe[i])>5),float(gibbs_na.iloc[i]),cl]
            +list(row[1:])+eq[i].tolist()+fractions_cat[i].tolist()+fractions_an[i].tolist())
good=df.loc[np.abs(cbe)<=5].copy().reset_index(drop=True)
good['Label']=['Ca-HCO3','Na-Cl','Ca-SO4','Mixed']
good['Color']=['#0072B2','#D55E00','#009E73','#000000']
good['Marker']=['o','s','^','D'];good['Size']=50;good['Alpha']=1.0
# Explicit estimate, not a measured TDS observation.
good['TDS']=good[ions].sum(axis=1)
gibbs_good=good.loc[(good.Cl+good.HCO3)>0].copy().reset_index(drop=True)
with plt.rc_context({'pdf.fonttype':42,'ps.fonttype':42,'svg.fonttype':'none','savefig.facecolor':'white'}):
    triangle_piper.plot(good,unit='mg/L',figname=str(out/'piper'),figformat='png')
    piper_offsets=[np.asarray(c.get_offsets()).tolist() for c in plt.gcf().axes[0].collections]
    plt.gcf().savefig(out/'piper.pdf',facecolor='white')
    plt.close('all')
    stiff.plot(good,unit='mg/L',figname=str(out/'stiff'),figformat='png');plt.close('all')
    gibbs.plot(gibbs_good,unit='mg/L',figname=str(out/'gibbs'),figformat='png')
    plt.gcf().savefig(out/'gibbs.pdf',facecolor='white');plt.close('all')
manifest={'units':'mg/L source, meq/L charge balance, molar Gibbs ratios',
 'rawSamples':[r[0] for r in raw],'diagramSamples':good.Sample.tolist(),'gibbsSamples':gibbs_good.Sample.tolist(),
 'exclusions':{'BAD':'CBE=33.3333333333%, exceeds predeclared5% QC threshold; retained in native GIS/source table',
               'CS_from_Gibbs':'Cl and HCO3 both zero; anion ratio undefined, preserved as null, not zero'},
 'chargeBalanceErrorPercent':dict(zip(df.Sample,cbe.tolist())),'thresholdPercent':5,
 'TDS':'sum of listed major ions, explicitly estimated; no measured TDS claim',
 'piperArtistOffsets':piper_offsets,'upstream':json.loads((component/'UPSTREAM.json').read_text(encoding='utf-8')),
 'nativeFeatures':fc,'nativeCoordinateUnit':'m','scope':'analytical synthetic endmembers, not field sampling or chemical speciation',
 'figureDescription':'Piper and Stiff diagrams show four QC-passing analytical waters with distinct shapes/labels. Gibbs uses three waters with defined cation and anion ratios. The imbalanced fifth sample remains in the GIS QC table.'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
RESULT={'status':'created','samples':5,'plotSamples':4,'flagged':['BAD'],'component':'WQChartPy pinned source','output':str(out)}
OUTPUTS=[fc,str(out/'source_mg_l.csv'),str(out/'manifest.json')]+[str(p) for p in out.glob('*.png')]+[str(p) for p in out.glob('*.pdf')]

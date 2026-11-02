"""Evidence figure for the measured model; no source values are modified."""
from pathlib import Path
import json, sys
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root=Path(sys.argv[1]);target=Path(sys.argv[2]);target.mkdir(parents=True,exist_ok=False)
m=json.loads((root/'model.json').read_text(encoding='utf8'));s=json.loads((root/'spec.json').read_text(encoding='utf8'))
origin=np.array(s['bounds'][:2]);distance=np.asarray(m['section']['distanceM']);section=np.asarray(m['section']['xy'])
with plt.rc_context({'font.family':'DejaVu Sans','font.size':9,'axes.labelsize':10,'axes.titlesize':11,'pdf.fonttype':42,'figure.facecolor':'white','savefig.facecolor':'white'}):
 fig,axes=plt.subplots(1,2,figsize=(10.4,5.3),gridspec_kw={'width_ratios':[1,1.9]},layout='constrained')
 ax=axes[0]
 for held,marker,color,label in [(False,'o','#0072B2','Training sites A/B'),(True,'s','#D55E00','Withheld site C')]:
  rows=[r for r in m['observations'] if r['horizon']==s['bottomHorizon'] and (r['hole'] in s['holdoutHoles'])==held]
  xy=np.array([[r['x'],r['y']] for r in rows])-origin
  ax.scatter(xy[:,0],xy[:,1],c=color,marker=marker,s=36,label=label,zorder=3)
 for site in ['A','B','C']:
  rows=[r for r in m['observations'] if r['site']==site and r['horizon']==s['bottomHorizon']]
  xy=np.mean([[r['x'],r['y']] for r in rows],axis=0)-origin
  ax.annotate('Site '+site,xy,xytext=(5,6),textcoords='offset points')
 ax.plot(section[:,0]-origin[0],section[:,1]-origin[1],c='#333333',ls='--',lw=1,label='Comparison section')
 ax.set(xlabel='Easting offset (m)',ylabel='Northing offset (m)',title='Six measured boreholes')
 ax.set_aspect('equal');ax.legend(loc='upper left',bbox_to_anchor=(0,-.17),fontsize=8,frameon=False)
 ax=axes[1]
 for name,color,style,label in [('v1_training','#333333','--','A/B only; smoothing0.01'),('v2_regularisation','#777777',':','A/B only; smoothing10'),('v3_new_site','#0072B2','-','Update with site C')]:
  ax.plot(distance,m['versions'][name]['profile'][s['bottomHorizon']],c=color,ls=style,lw=1.7,label=label)
 band=np.asarray(m['conditionalSensitivity']['quantiles'])
 ax.fill_between(distance,band[0],band[2],facecolor='#0072B2',alpha=.13,label='Conditional input sensitivity')
 ax.plot(distance,m['publishedComparison']['profileElevationM'],c='#D55E00',ls='-.',lw=1.6,label='Published BGS model')
 ax.set(xlabel='Distance along comparison section (m)',ylabel='Coal-base elevation (mOD)',title='Measured constraints change the model')
 ax.grid(axis='y',color='#dddddd',lw=.6);ax.legend(loc='upper left',bbox_to_anchor=(0,-.17),fontsize=8,frameon=False,ncol=2)
 fig.suptitle('Glasgow coal-mining district | independent workflow acceptance',fontsize=12)
 fig.get_layout_engine().set(rect=(0,.27,1,.61))
 fig.text(.02,.015,'Site C comprises two holes in one independent held-out site. Initial coal-base error ≈7.4m is retained.\n'
          'Shading:2.5–97.5% input-perturbation scenarios (64 draws); no calibrated predictive CI. Published BGS model uses shared regional observations.\n'
          'Section uses a vertical plotting scale distinct from the horizontal scale. Fine quadrature/export cells do not improve geological resolution.\n'
          'Map origin:E262230/N662670, OSGB36 / British National Grid(EPSG27700).\n'
          'Contains NERC materials ©NERC2020/2021; contains data supplied by UKRI. Original data:OGLv3.',fontsize=7)
 for extension in ['png','pdf']:fig.savefig(target/('mine-model-comparison.'+extension),dpi=250)
 plt.close(fig)
metadata={'sourceModel':str(root/'model.json'),'sourceSpecSha256':m['specSha256'],'figureSizeInches':[10.4,5.3],'dpi':250,'font':'DejaVu Sans; PDF Type42',
 'colors':{'trainingAndUpdate':'#0072B2','withheldAndPublished':'#D55E00','baseline':'#333333'},'sourceValuesUnchanged':True,'uncertainty':m['conditionalSensitivity']['interpretation'],
 'altText':'Map of six boreholes at three sites and a coal-base section. A/B-only models extrapolate a higher coal base at site C. Adding site C lowers the modeled horizon; the published BGS model differs by about2m. Shading is conditional sensitivity rather than a predictive confidence interval.'}
(target/'figure-manifest.json').write_text(json.dumps(metadata,indent=2),encoding='utf8')
print(json.dumps({'figure':str(target/'mine-model-comparison.png'),'pdf':str(target/'mine-model-comparison.pdf')}))

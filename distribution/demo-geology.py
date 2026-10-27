"""An analytic demonstration, not field geology. Reuse the existing map template."""
import csv,json,runpy,sys
from pathlib import Path
import numpy as np
import arcpy
root,output=map(lambda p:Path(p).resolve(),sys.argv[1:3])
runpy.run_path(str(Path(__file__).with_name('demo-template.py')),run_name='__main__')
inputs=output/'inputs'
tables={'collar':[['hole_id','x','y','z','max_depth'],['A',500020,7000050,85,85],['B',500080,7000050,85,85]],
        'survey':[['hole_id','depth','dip','azimuth'],['A',0,-90,0],['A',85,-90,0],['B',0,-90,0],['B',85,-90,0]],
        'lithology':[['hole_id','from','to','lithology'],['A',0,25,'young'],['A',25,40,'upper'],['A',40,85,'lower'],['B',0,25,'young'],['B',25,65,'upper'],['B',65,85,'lower']]}
for name,rows in tables.items():
    with (inputs/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as stream:csv.writer(stream).writerows(rows)
old={'name':'old','scalarUnit':'m','faults':['F'],'contacts':[{'x':500000+x,'y':7000000+y,'z':z,'value':z+.25*x+(10 if x>50 else 0)} for x in (20,35,65,80) for y in (20,50,80) for z in (20,80)],
     'classes':[{'id':1,'name':'lower','min':0,'max':50},{'id':2,'name':'upper','min':50,'max':200}],
     'validationPoints':[{'x':500025,'y':7000045,'z':35,'value':41.25,'tolerance':.2},{'x':500075,'y':7000045,'z':35,'value':63.75,'tolerance':.2}]}
young={'name':'young','scalarUnit':'1','faults':[],'contacts':[{'x':500000+x,'y':7000000+y,'z':z,'value':z/100} for x in (20,80) for y in (20,80) for z in (20,80)],'classes':[{'id':3,'name':'young cover','min':.6,'max':1.01}],'unconformity':{'kind':'erosional','value':.6}}
terrain=inputs/'terrain.tif';arcpy.NumPyArrayToRaster(np.full((10,10),85,dtype=np.float32),arcpy.Point(500000,7000000),10,10).save(str(terrain));arcpy.management.DefineProjection(str(terrain),arcpy.SpatialReference(26909))
fault={'name':'F','displacement':10,'center':[500050,7000050,50],'normal':[1,0,0],'slip':[0,0,1],'axes':[200,200,200],'profile':'constant_hanging_wall','surfacePoints':[{'x':500050,'y':7000000+y,'z':z} for y in (20,50,80) for z in (20,50,80)],'affectedBy':[]}
model={'wkid':26909,'units':'m','verticalDatum':'SYNTHETIC','bounds':[[500000,7000000,0],[500100,7000100,100]],'grid':[10,10,10],'nelements':10000,'faults':[fault],'series':[old,young],'contactSeries':'old','meshes':True,'terrain':{'path':str(terrain),'units':'m','verticalDatum':'SYNTHETIC','nodataPolicy':'exclude'}}
model_path=inputs/'structural-model.json';model_path.write_text(json.dumps(model,indent=2),encoding='utf-8')
source=output/'synthetic-template.aprx'
pages=[{'id':label,'start':start,'end':end,'samples':10,'texts':{'Title':'Structural geology — '+label+' section','Subtitle':'Explicit fault and unconformity; synthetic observations','Evidence notes':'Synthetic analytic model','Limit notes':'Voxel approximation.\nNo resource estimate.','Revision':'Synthetic acceptance; metre coordinates'}} for label,start,end in [('EW',[500000,7000050],[500100,7000050]),('NS',[500050,7000000],[500050,7000100])]]
recipe={'id':output.name,'intake':{'paths':{name:str(inputs/(name+'.csv')) for name in tables},'wkid':26909,'units':'m','dipConvention':'SURPAC_STANDARD','northReference':'GRID_NORTH','verticalDatum':'SYNTHETIC','sourceLabel':'Synthetic geology demonstration','outputPath':str(output/'intake')},
        'trace':{'outputPath':str(output/'geometry'),'step':5,'endPolicy':'reject'},'contacts':{'outputPath':str(output/'contacts'),'rules':[{'above':'upper','below':'lower','value':50}]},
        'geology':{'modelPath':str(model_path),'outputPath':str(output/'model')},'sectionBook':{'projectPath':str(source),'layoutName':'DRILLHOLE_TEMPLATE','mapFrameName':'Evidence map','outputPath':str(output/'atlas'),'pages':pages}}
(output/'recipe.json').write_text(json.dumps(recipe,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'syntheticOnly':True,'recipe':str(output/'recipe.json'),'model':str(model_path)}))

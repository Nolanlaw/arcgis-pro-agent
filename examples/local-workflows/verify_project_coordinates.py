from pathlib import Path
import json,math
p=Path(TASK['inputRoot']);g=p/'coordinates.gdb';m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
xy={r[0]:r[1] for r in arcpy.da.SearchCursor(str(g/'web_mercator'),['ControlID','SHAPE@XYZ'])};R=6378137
expected={'origin':(0,0,100),'one_degree':(R*math.pi/180,R*math.log(math.tan(math.pi/4+math.pi/360)),200)}
for key,row in xy.items():assert math.dist(row,expected[key])<.001,(key,row,expected[key])
ft=next(arcpy.da.SearchCursor(str(g/'navd88_foot'),['SHAPE@XYZ']))[0];metre=next(arcpy.da.SearchCursor(str(g/'navd88_metre'),['SHAPE@XYZ']))[0]
assert ft==(500000,4000000,100);assert abs(metre[2]-100*1200/3937)<.0001,(ft,metre)
sr=arcpy.Describe(str(g/'navd88_metre')).spatialReference;assert sr.VCS.factoryCode==5703
project=arcpy.mp.ArcGISProject(str(p/'coordinates.aprx'));saved=project.listMaps('Same name');assert len(saved)==2 and len({v.URI for v in saved})==2
assert sorted(v.URI for v in saved)==sorted(v['uri'] for v in m['sameNameMaps'])
sources=[v.listLayers('sites')[0].dataSource for v in saved];assert len(set(sources))==2
assert len(m['sameNameFiles'])==2 and all(Path(f).exists() for f in m['sameNameFiles'])
assert 'does-not-exist' in m['invalidConnection'];assert all('does-not-exist' not in c['connectionString'] for c in project.folderConnections)
mars={r[0]:r[1] for r in arcpy.da.SearchCursor(str(g/'mars_projected'),['ControlID','SHAPE@XYZ'])};radius=3396190
for key,lon,lat in [('Olympus_Mons_MOLA_reference',226.2,18.65),('central_origin',180,0),('analytic_60E_30N',240,30)]:
 expected=(radius*math.radians(lon-180),radius*math.radians(lat),0);assert math.dist(mars[key],expected)<.001,(key,mars[key],expected)
mars_map=next(v for v in project.listMaps() if v.name.startswith('Mars sphere'));assert 'Mars' in mars_map.spatialReference.name and abs(mars_map.spatialReference.GCS.semiMajorAxis-radius)<1e-6
assert all(not layer.isBasemapLayer and not layer.isWebLayer for layer in mars_map.listLayers())
assert m['missingGridControl']['status']=='rejected_before_execution' and not m['missingGridControl']['fallbackUsed']
RESULT={'status':'passed','projectReopened':True,'sameNamedMapURIsUnique':True,'sameNamedLayerSourcesDistinct':True,'missingFolderRejected':True,'webMercatorControlM':xy['one_degree'],'NAVD88metres':metre[2],'USSurveyFootFactor':1200/3937,'missingRequiredGridRejected':True,'planetRadiusM':radius,'OlympusProjectedM':mars['Olympus_Mons_MOLA_reference'],'EarthCRSNotUsedForMars':True};OUTPUTS=[]

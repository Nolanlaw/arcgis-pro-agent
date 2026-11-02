"""Small independent Oskin-style geological sheet, with native vector symbols.

All geology is declared synthetic. Coordinates use meters; geological surfaces
are horizontal controls, not an interpretation of a real field locality.
"""
from pathlib import Path
import json,math,numpy as np
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
db=str(out/'geology.gdb');arcpy.management.CreateFileGDB(str(out),'geology.gdb');sr=arcpy.SpatialReference(26909)
arcpy.management.CreateFeatureDataset(db,'Map',sr);fd=str(Path(db)/'Map')
def fc(n,t,fields=(),workspace=fd):
 p=str(Path(workspace)/n);arcpy.management.CreateFeatureclass(workspace,n,t,spatial_reference=sr)
 if fields:arcpy.management.AddFields(p,fields)
 return p
def line(v):return arcpy.Polyline(arcpy.Array([arcpy.Point(*p) for p in v]),sr)
def poly(x,y,w,h):return arcpy.Polygon(arcpy.Array([arcpy.Point(*p) for p in [(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]]),sr)
contacts=fc('Contacts','POLYLINE',[['LTYPE','SHORT'],['Kind','TEXT','',30]])
X,Y=500000,4000000
# Closed boundary segmented at every contact/fault endpoint. One vertical
# thrust divides each horizontal unit, making topology checks meaningful.
segments=[]
for x in [0,400]:
 for y in [0,100,200]:segments.append(([(X+x,Y+y),(X+x,Y+y+100)],0,'boundary'))
for y in [0,300]:
 for x in [0,200]:segments.append(([(X+x,Y+y),(X+x+200,Y+y)],0,'boundary'))
for y in [100,200]:
 for x in [0,200]:segments.append(([(X+x,Y+y),(X+x+200,Y+y)],1,'contact'))
for y in [0,100,200]:segments.append(([(X+200,Y+y),(X+200,Y+y+100)],7,'thrust'))
with arcpy.da.InsertCursor(contacts,['SHAPE@','LTYPE','Kind']) as c:
 for pts,typ,kind in segments:c.insertRow([line(pts),typ,kind])
top=str(Path(fd)/'GeologicTopology');arcpy.management.CreateTopology(fd,'GeologicTopology',.001)
arcpy.management.AddFeatureClassToTopology(top,contacts,1,1)
for rule in ['Must Not Self-Overlap (Line)','Must Not Self-Intersect (Line)','Must Not Have Dangles (Line)']:arcpy.management.AddRuleToTopology(top,rule,contacts)
arcpy.management.ValidateTopology(top);arcpy.management.ExportTopologyErrors(top,db,'TopologyErrors')
units=str(Path(fd)/'MapUnits');arcpy.management.FeatureToPolygon(contacts,units,attributes='NO_ATTRIBUTES')
arcpy.management.AddFields(units,[['Unit','TEXT','',10],['Lithology','TEXT','',50],['BaseM','DOUBLE'],['TopM','DOUBLE']])
names=['K1','J2','T3'];lith=['Sandstone','Limestone','Basalt'];colors=[[246,216,140,100],[167,211,202,100],[200,174,208,100]]
with arcpy.da.UpdateCursor(units,['SHAPE@TRUECENTROID','Unit','Lithology','BaseM','TopM']) as c:
 for row in c:
  i=min(2,int((row[0][1]-Y)/100));row[1:]=[names[i],lith[i],i*100,(i+1)*100];c.updateRow(row)
bed=fc('Bedding','POINT',[['CaseID','LONG'],['DipDir','DOUBLE'],['Dip','SHORT'],['RotationCCW','DOUBLE']])
observations=[(60,50,0,30),(140,150,90,40),(260,50,180,50),(340,150,270,60),(100,250,45,70)]
with arcpy.da.InsertCursor(bed,['SHAPE@XY','CaseID','DipDir','Dip','RotationCCW']) as c:
 for i,(x,y,dipdir,dip) in enumerate(observations):c.insertRow([(X+x,Y+y),i+1,dipdir,dip,(180-dipdir)%360])
teeth=fc('ThrustTeeth','POLYGON',[['HangingWall','TEXT','',20]])
with arcpy.da.InsertCursor(teeth,['SHAPE@','HangingWall']) as c:
 for y in range(25,300,50):c.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(X+200,Y+y-4.5),arcpy.Point(X+194,Y+y),arcpy.Point(X+200,Y+y+4.5),arcpy.Point(X+200,Y+y-4.5)]),sr),'west'])
section=fc('SectionUnits','POLYGON',[['Unit','TEXT','',10],['BaseM','DOUBLE'],['TopM','DOUBLE']],workspace=db)
column=fc('ColumnUnits','POLYGON',[['Unit','TEXT','',10],['ThicknessM','DOUBLE']],workspace=db)
with arcpy.da.InsertCursor(section,['SHAPE@','Unit','BaseM','TopM']) as c:
 for i,n in enumerate(names):
  lo,hi=i*100,(i+1)*100
  vertices=[(lo,lo),(300,lo),(300,hi),(hi,hi),(lo,lo)]
  c.insertRow([arcpy.Polygon(arcpy.Array([arcpy.Point(*v) for v in vertices]),sr),n,lo,hi])
with arcpy.da.InsertCursor(column,['SHAPE@','Unit','ThicknessM']) as c:
 for i,n in enumerate(names):c.insertRow([poly(0,i*100,40,100),n,100])
# A known planar DEM. Hillshade is an actual native raster, not a placeholder.
dem=np.broadcast_to((295-10*np.arange(30))[:,None],(30,40)).astype('float32').copy()
r=arcpy.NumPyArrayToRaster(dem,arcpy.Point(X,Y),10,10);r.save(str(out/'dem.tif'));arcpy.management.DefineProjection(str(out/'dem.tif'),sr)
arcpy.sa.Hillshade(str(out/'dem.tif'),315,45).save(str(out/'hillshade.tif'))
p=arcpy.mp.ArcGISProject(TASK['projectTemplate'])
for item in [*p.listMaps(),*p.listLayouts(),*p.listReports()]:p.deleteItem(item)
p.homeFolder=str(out);p.defaultGeodatabase=db;p.updateFolderConnections([{'connectionString':str(out),'alias':'Geology','isHomeFolder':True}])
def mp(name):
 m=p.createMap(name,'MAP')
 for l in list(m.listLayers()):m.removeLayer(l)
 m.spatialReference=sr;return m
def unique(m,path):
 l=m.addDataFromPath(path);s=l.symbology;s.updateRenderer('UniqueValueRenderer');s.renderer.fields=['Unit']
 for g in s.renderer.groups:
  for it in g.items:it.symbol.color={'RGB':colors[names.index(it.values[0][0])]};it.symbol.outlineWidth=.4
 l.symbology=s;return l
m=mp('Geologic sheet');m.referenceScale=3000;hm=m.addDataFromPath(str(out/'hillshade.tif'));ul=unique(m,units);ul.transparency=12
cl=m.addDataFromPath(contacts);cc=cl.getDefinition('V3')
for stroke_layer in cc.renderer.symbol.symbol.symbolLayers:stroke_layer.width=.6;stroke_layer.color.values=[0,0,0,100]
cl.setDefinition(cc)
tl=m.addDataFromPath(teeth);s=tl.symbology;s.renderer.symbol.color={'RGB':[0,0,0,100]};s.renderer.symbol.outlineWidth=0;tl.symbology=s
bl=m.addDataFromPath(bed);bl.name='Bedding';s=bl.symbology;s.updateRenderer('UniqueValueRenderer');s.renderer.fields=['CaseID'];bl.symbology=s
base=out/'bedding-base.lyrx';bl.saveACopy(str(base));j=json.loads(base.read_text(encoding='utf-8-sig'))
stroke={'type':'CIMLineSymbol','symbolLayers':[{'type':'CIMSolidStroke','enable':True,'width':.2*72/25.4,'color':{'type':'CIMRGBColor','values':[0,0,0,100]},'capStyle':'Butt','joinStyle':'Miter'}]}
for g in j['layerDefinitions'][0]['renderer']['groups']:
 for entry in g['classes']:
  i=int(entry['values'][0]['fieldValues'][0])-1;d=observations[i][2]
  marker={'type':'CIMVectorMarker','enable':True,'size':5*72/25.4,'rotation':(180-d)%360,'frame':{'xmin':-2.5,'ymin':-2.5,'xmax':2.5,'ymax':2.5},'markerGraphics':[{'type':'CIMMarkerGraphic','geometry':{'paths':[[[-2.5,0],[2.5,0]],[[0,0],[0,-1]]]},'symbol':stroke}], 'scaleSymbolsProportionally':True,'respectFrame':True}
  entry['symbol']['symbol']['symbolLayers']=[marker]
vector=out/'bedding-vector.lyrx';vector.write_text(json.dumps(j),encoding='utf8');m.removeLayer(bl);bl=m.addLayer(arcpy.mp.LayerFile(str(vector)))[0]
bl.showLabels=True;lc=bl.listLabelClasses()[0];lc.expressionEngine='Arcade';lc.expression='$feature.Dip';lc.visible=True
bc=bl.getDefinition('V3');bc.labelClasses[0].textSymbol.symbol.height=8;bc.labelClasses[0].textSymbol.symbol.fontFamilyName='Arial';bl.setDefinition(bc)
mc=m.getDefinition('V3');mc.generalPlacementProperties=arcpy.cim.CreateCIMObjectFromClassName('CIMMaplexGeneralPlacementProperties','V3');m.setDefinition(mc)
m.defaultCamera.setExtent(arcpy.Extent(X-20,Y-20,X+420,Y+320))
anno=arcpy.cartography.ConvertLabelsToAnnotation(m,3000,db,'Anno',generate_unplaced='GENERATE_UNPLACED',feature_linked='STANDARD',which_layers='SINGLE_LAYER',single_layer=bl).getOutput(0)
if hasattr(anno,'isGroupLayer'):m.addLayer(anno)
bl.showLabels=False
route=fc('SectionTrace','POLYLINE',[['Name','TEXT','',20]])
with arcpy.da.InsertCursor(route,['SHAPE@','Name']) as c:c.insertRow([line([(X+100,Y),(X+100,Y+300)]),'A-A'])
rl=m.addDataFromPath(route);rl.showLabels=True;rl.listLabelClasses()[0].expression='$feature.Name'
sm=mp('A-A section — meters');sl=unique(sm,section);cm=mp('Stratigraphic column — meters');col=unique(cm,column)
layout=p.createLayout(11,8.5,'INCH','Geologic map, section and column')
def rect(x,y,w,h):return arcpy.Polygon(arcpy.Array([arcpy.Point(*q) for q in [(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]]))
mf=layout.createMapFrame(rect(.5,3.3,7,4.6),m,'Geologic map');mf.camera.setExtent(arcpy.Extent(X-20,Y-20,X+420,Y+320));mf.camera.scale=3000
sf=layout.createMapFrame(rect(.5,.6,6.5,2),sm,'Section A-A');sf.camera.setExtent(arcpy.Extent(-10,-10,310,310))
cf=layout.createMapFrame(rect(8.2,2,1,4.5),cm,'Column');cf.camera.setExtent(arcpy.Extent(-5,-10,45,310))
for x,y,text,size in [(.5,8,'SYNTHETIC GEOLOGIC SHEET',18),(.5,3,'A–A  |  distance / elevation (m)',12),(8,7,'STRATIGRAPHY',12),(9.3,6.2,'T3  Basalt\n200–300 m',10),(9.3,4.7,'J2  Limestone\n100–200 m',10),(9.3,3.2,'K1  Sandstone\n0–100 m',10),(.5,.25,'Oskin-style tutorial control | FGDC vector geometry | not a field interpretation',9)]:p.createTextElement(layout,arcpy.Point(x,y),'POINT',text,size,'Arial','Regular')
for x,y,text,size in [(.55,7.65,'N ↑',11),(.55,3.4,'1:3,000 | NAD83 / UTM 9N | m',9),(.5,2.75,'Attitude marks are independent direction controls (0°,90°,180°,270°,45°).',8)]:p.createTextElement(layout,arcpy.Point(x,y),'POINT',text,size,'Arial','Regular')
for i,n in enumerate(names):p.createTextElement(layout,arcpy.Point(7.9,1.4-.3*i),'POINT',n+'  '+lith[i],10,'Arial','Regular')
p.updateStyles(list(dict.fromkeys([*p.styles,'ArcGIS 2D'])))
# Coordinates are explicit text at known map positions. Avoid silently falling
# back to a different grid system when a localized style name does not match.
ex=mf.camera.getExtent()
for xg in [X,X+200,X+400]:
 xp=mf.elementPositionX+(xg-ex.XMin)/(ex.XMax-ex.XMin)*mf.elementWidth
 p.createTextElement(layout,arcpy.Point(xp-.12,3.12),'POINT',str(xg),7,'Arial','Regular')
for yg in [Y,Y+100,Y+200,Y+300]:
 yp=mf.elementPositionY+(yg-ex.YMin)/(ex.YMax-ex.YMin)*mf.elementHeight
 p.createTextElement(layout,arcpy.Point(.55,yp),'POINT',str(yg),7,'Arial','Regular')
export=arcpy.mp.CreateExportFormat('PDF',str(out/'geologic-overview.pdf'));export.resolution=180;export.embedFonts=True;export.georefInfo=True;layout.export(export)
doc=arcpy.mp.PDFDocumentCreate(str(out/'geologic-atlas.pdf'));doc.appendPages(str(out/'geologic-overview.pdf'))
sheet_extents=[]
for label,left,right in [('West',X,X+200),('East',X+200,X+400)]:
 page=p.copyItem(layout,label+' adjoining sheet');mapframe=page.listElements('MAPFRAME_ELEMENT','Geologic map')[0];mapframe.elementWidth=mapframe.elementHeight*2/3;mapframe.camera.setExtent(arcpy.Extent(left,Y,right,Y+300))
 for element in page.listElements('TEXT_ELEMENT'):
  if element.text=='1:3,000 | NAD83 / UTM 9N | m':element.text=label+' detail | shared edge E500200 m'
  if element.text in [str(X),str(X+200),str(X+400),str(Y),str(Y+100),str(Y+200),str(Y+300)]:element.visible=False
 pg=arcpy.mp.CreateExportFormat('PDF',str(out/(label.lower()+'.pdf')));pg.resolution=180;pg.embedFonts=True;page.export(pg);doc.appendPages(str(out/(label.lower()+'.pdf')))
 sheet_extents.append({'name':label,'requestedX':[left,right],'sharedBoundaryX':X+200})
doc.saveAndClose()
p.saveACopy(str(out/'geologic-atlas.aprx'))
(out/'manifest.json').write_text(json.dumps({'scope':'Synthetic independent tutorial reconstruction, not site geology; bedding points are independent symbol direction controls','crs':26909,'units':names,'expectedAreasM2':[40000,40000,40000],'bedding':[{'id':i+1,'dipDirection':v[2],'dip':v[3],'rotationCCW':(180-v[2])%360} for i,v in enumerate(observations)],'beddingGeometry':'5mm strike line; 1mm dip tick; .2mm stroke; downward base rotated CCW180-DipDir','faultTeethHangingWall':'west','sectionElevationM':[0,100,200,300],'sectionAreasM2':[25000,15000,5000],'sectionTerrainFormula':'height=distance=yLocal; horizontal contacts z100,z200','columnThicknessM':[100,100,100],'mapReferenceScale':m.referenceScale,'adjoiningSheets':sheet_extents,'methods':['Oskin2009 OpenTopography ArcGIS geological mapping tutorial','FGDC2006 bedding geometry; pure vectors avoid missing glyph fonts','ArcGIS native FeatureToPolygon, topology, Maplex, annotation, layout export']},indent=2),encoding='utf8')
RESULT={'status':'created','units':int(arcpy.management.GetCount(units)[0]),'bedding':5,'teeth':6,'pdf':str(out/'geologic-atlas.pdf')};OUTPUTS=[str(out)]

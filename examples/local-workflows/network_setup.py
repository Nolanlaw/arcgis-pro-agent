"""Task-only hand-solvable network, templates and actual NAX schema."""
from pathlib import Path
import json
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
arcpy.CheckOutExtension('Network');gdb=str(out/'network.gdb');arcpy.management.CreateFileGDB(str(out),'network.gdb');sr=arcpy.SpatialReference(26909)
fd=str(Path(gdb)/'transport');arcpy.management.CreateFeatureDataset(gdb,'transport',sr)
roads=str(Path(fd)/'roads');arcpy.management.CreateFeatureclass(fd,'roads','POLYLINE',spatial_reference=sr)
arcpy.management.AddField(roads,'EdgeName','TEXT');arcpy.management.AddField(roads,'OneWay','TEXT')
nodes={'A':[500000,4000000],'B':[500100,4000000],'C':[500200,4000000],'D':[500100,4000100],'E':[500200,4000100]}
with arcpy.da.InsertCursor(roads,['SHAPE@','EdgeName','OneWay']) as c:
 for a,b in [('A','B'),('B','C'),('B','D'),('D','E'),('E','C')]:c.insertRow([arcpy.Polyline(arcpy.Array([arcpy.Point(*nodes[a]),arcpy.Point(*nodes[b])]),sr),a+b,'FT' if a+b=='EC' else 'B'])
nd=str(Path(fd)/'hand_network');arcpy.na.CreateNetworkDataset(fd,'hand_network',['roads'],'NO_ELEVATION');arcpy.na.BuildNetwork(nd)
arcpy.na.CreateTemplateFromNetworkDataset(nd,str(out/'network_template.xml'))
info={'note':'A newly created network has no configured travel modes; network_solvers adds explicit distance/time modes before constructing NAX solvers.'}
RESULT={'network':nd,'nodes':nodes,'attributes':[{'name':a.name,'usage':a.usageType,'units':a.units} for a in arcpy.Describe(nd).attributes],'travelModes':{k:str(v) for k,v in arcpy.nax.GetTravelModes(nd).items()},'solvers':info,'toolNames':{pattern:arcpy.ListTools(pattern) for pattern in ['*ExtractLocation*','*OrientedImagery*','*Parcel*','*GRG*','*Graph*','*CoTravel*']}};OUTPUTS=[str(out)]
(out/'manifest.json').write_text(json.dumps(RESULT,indent=2),encoding='utf8')

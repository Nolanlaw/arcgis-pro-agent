"""Create, lay out, store and export a diagram from a COPY of the synthetic network.
TASK.inputRoot is the output of trace_network.py; TASK.outputPath must be new.
"""
from pathlib import Path
import json,shutil,hashlib
source=Path(TASK['inputRoot']).resolve()/'network.gdb'
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
def digest(root):return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file() and p.suffix!='.lock'}
before=digest(source)
gdb=out/'network.gdb';shutil.copytree(source,gdb,ignore=shutil.ignore_patterns('*.lock'))
network=str(gdb/'Hydro'/'HydroNetwork');edges=str(gdb/'Hydro'/'Streams')
layer=arcpy.management.MakeFeatureLayer(edges,'diagram_source').getOutput(0)
templates=arcpy.GetParameterInfo('CreateDiagram_nd')[1].filter.list
# The stock template name is localized in the installed geodatabase.
template=TASK.get('templateName')
if not template:raise ValueError('Provide an actual local diagram templateName; do not assume the English Basic name')
created=arcpy.nd.CreateDiagram(network,template,[layer])
temporary=created.getOutput(1)
diagram=arcpy.nd.MakeDiagramLayer(network,temporary,'synthetic_diagram').getOutput(0)
arcpy.nd.ApplySmartTreeLayout(diagram,tree_direction='FROM_LEFT_TO_RIGHT',is_unit_absolute='ABSOLUTE_UNIT',subtree_absolute='5 Meters',perpendicular_absolute='5 Meters',along_absolute='10 Meters',disjoined_graph_absolute='5 Meters')
stored=arcpy.nd.StoreDiagram(diagram,'SyntheticY')
target=str(out/'diagram.json')
arcpy.nd.ExportDiagramContent(network,'SyntheticY',target,include_diagram_properties='INCLUDE_DIAGRAM_PROPERTIES',include_geometries='INCLUDE_GEOMETRIES',include_attributes='INCLUDE_ATTRIBUTES')
assert before==digest(source),'Synthetic source network changed'
RESULT={'network':network,'name':'SyntheticY','json':target,'sourceUnchanged':True,'nativeTemporaryName':temporary}
(out/'recipe-result.json').write_text(json.dumps(RESULT,ensure_ascii=False,indent=2),encoding='utf-8')
OUTPUTS=[str(gdb),target,str(out/'recipe-result.json')]

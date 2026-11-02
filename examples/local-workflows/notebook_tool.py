"""Execute unchanged project-local PYT and editable ArcPy notebook in Pro Python."""
from pathlib import Path
import json,hashlib,sys
out=Path(TASK['outputPath']).resolve();out.mkdir(parents=True,exist_ok=False)
source='''import arcpy
class Toolbox:
 def __init__(self):self.label='Arithmetic controls';self.alias='controls';self.tools=[SumTable]
class SumTable:
 def __init__(self):self.label='Sum table';self.description='Explicit two-number native table';self.canRunInBackground=True
 def getParameterInfo(self):
  return [arcpy.Parameter(displayName='A',name='a',datatype='GPDouble',parameterType='Required',direction='Input'),arcpy.Parameter(displayName='B',name='b',datatype='GPDouble',parameterType='Required',direction='Input'),arcpy.Parameter(displayName='Output',name='output',datatype='DETable',parameterType='Required',direction='Output')]
 def execute(self,parameters,messages):
  a,b=float(parameters[0].valueAsText),float(parameters[1].valueAsText)
  if a<0:arcpy.AddError('CONTROL_NEGATIVE_A: explicit rejected parameter a='+str(a));raise arcpy.ExecuteError
  path=parameters[2].valueAsText
  import os
  arcpy.management.CreateTable(os.path.dirname(path),os.path.basename(path));arcpy.management.AddField(path,'SumValue','DOUBLE')
  with arcpy.da.InsertCursor(path,['SumValue']) as cursor:cursor.insertRow([a+b])
'''
pyt=out/'arithmetic.pyt';pyt.write_text(source,encoding='utf8');original=hashlib.sha256(pyt.read_bytes()).hexdigest()
gdb=str(out/'notebook.gdb');arcpy.management.CreateFileGDB(str(out),'notebook.gdb');target=str(Path(gdb)/'sum_values')
arcpy.ImportToolbox(str(pyt),'controls');arcpy.SumTable_controls(12.5,7.5,target)
error=None
try:arcpy.SumTable_controls(-1,7.5,str(Path(gdb)/'must_not_exist'))
except arcpy.ExecuteError:error=arcpy.GetMessages(2)
assert error and 'CONTROL_NEGATIVE_A' in error
import nbformat
from nbclient import NotebookClient
from jupyter_client.kernelspec import KernelSpecManager
kernel_root=out/'kernels';kernel_dir=kernel_root/'arcgis-acceptance';kernel_dir.mkdir(parents=True)
(kernel_dir/'kernel.json').write_text(json.dumps({'argv':[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],'display_name':'Task ArcGIS Python','language':'python'}),encoding='utf8')
notebook=nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell('# ArcPy execution control\nEditable task-only notebook.'),nbformat.v4.new_code_cell('import arcpy,sys,json\nfrom pathlib import Path\nrows=list(arcpy.da.SearchCursor('+repr(target)+', ["SumValue"]))\nassert rows==[(20.0,)]\nresult={"sum":rows[0][0],"executable":sys.executable,"proVersion":arcpy.GetInstallInfo()["Version"]}\nPath('+repr(str(out/'notebook-result.json'))+').write_text(json.dumps(result),encoding="utf8")\nprint(json.dumps(result))'),nbformat.v4.new_code_cell('raise RuntimeError("CONTROL_NOTEBOOK_ERROR: retained original traceback")')])
source_nb=out/'source.ipynb';nbformat.write(notebook,source_nb)
nb_hash=hashlib.sha256(source_nb.read_bytes()).hexdigest()
client=NotebookClient(notebook,timeout=180,kernel_name='arcgis-acceptance',allow_errors=True,resources={'metadata':{'path':str(out)}},kernel_manager_class=__import__('jupyter_client').KernelManager)
client.km=client.create_kernel_manager();client.km.kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(kernel_root)])
executed=client.execute();nbformat.write(executed,out/'executed.ipynb')
assert hashlib.sha256(pyt.read_bytes()).hexdigest()==original and hashlib.sha256(source_nb.read_bytes()).hexdigest()==nb_hash
manifest={'toolSourceHash':original,'notebookSourceHash':nb_hash,'parameters':{'a':12.5,'b':7.5},'rejectedParameters':{'a':-1,'b':7.5},'originalGPError':error,'nativePython':sys.executable,'notebookKernelTaskLocal':True,'kernelShutdown':'NotebookClient execution context owns and shuts down its child kernel','scope':'Python/PYT/Notebook case; R bridge is a separately provided runtime'}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
RESULT={'status':'created','toolOutput':target,'notebook':str(out/'executed.ipynb'),'GPErrorRetained':True};OUTPUTS=[str(out)]

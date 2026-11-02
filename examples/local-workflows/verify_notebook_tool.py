from pathlib import Path
import json,hashlib,sys
p=Path(TASK['inputRoot']);m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
assert hashlib.sha256((p/'arithmetic.pyt').read_bytes()).hexdigest()==m['toolSourceHash']
assert hashlib.sha256((p/'source.ipynb').read_bytes()).hexdigest()==m['notebookSourceHash']
assert list(arcpy.da.SearchCursor(str(p/'notebook.gdb/sum_values'),['SumValue']))==[(12.5+7.5,)]
assert not arcpy.Exists(str(p/'notebook.gdb/must_not_exist'))
result=json.loads((p/'notebook-result.json').read_text(encoding='utf8'));assert result['sum']==20 and Path(result['executable']).resolve()==Path(sys.executable).resolve()
nb=json.loads((p/'executed.ipynb').read_text(encoding='utf8'));code=[c for c in nb['cells'] if c['cell_type']=='code']
assert all(c['execution_count'] is not None for c in code)
errors=[o for c in code for o in c['outputs'] if o['output_type']=='error'];assert len(errors)==1 and errors[0]['ename']=='RuntimeError' and 'CONTROL_NOTEBOOK_ERROR' in errors[0]['evalue']
assert 'CONTROL_NEGATIVE_A' in m['originalGPError']
RESULT={'status':'passed','nativeSum':20,'unchangedToolAndNotebookSources':True,'originalParametersAndErrors':True,'notebookExecutedInProPython':result,'retainedNotebookErrors':1};OUTPUTS=[]

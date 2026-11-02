"""Run the same measured mine implementation through a reviewed worker script."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(TASK["componentRoot"])/"src"))
from real_mine_native import build_native_mine
request={**TASK,"projectPath":TASK["templatePath"]}
RESULT=build_native_mine(arcpy,Path(TASK["componentRoot"]),request)
OUTPUTS=RESULT["outputs"]

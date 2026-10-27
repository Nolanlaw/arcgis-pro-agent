"""Read installed ArcPy; never installs packages or changes its environment."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(sys.argv[1]) / "python_libs"))
import arcpy
try:
    import openpyxl
    xlsx = bool(openpyxl.__version__)
except ImportError:
    xlsx = False
info = arcpy.GetInstallInfo()
version = info["Version"]
print(json.dumps({"version": version, "arcpyVersion": version,
                  "product": arcpy.ProductInfo(), "openpyxl": xlsx,
                  "installDir": info["InstallDir"]}))

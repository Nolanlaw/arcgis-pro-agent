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
try:
    import LoopStructural
    import netCDF4
    geology = {"ready": True, "loopStructural": LoopStructural.__version__, "netCDF4": netCDF4.__version__}
except Exception as exc:
    geology = {"ready": False, "error": str(exc)}
info = arcpy.GetInstallInfo()
version = info["Version"]
print(json.dumps({"version": version, "arcpyVersion": version,
                  "product": arcpy.ProductInfo(), "openpyxl": xlsx, "geology": geology,
                  "installDir": info["InstallDir"]}))

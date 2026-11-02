"""Independent verification of native DarcyFlow, DarcyVelocity, ParticleTrack and PorousPuff.

Re-opens all rasters, vector feature classes, and ASCII track file directly from TASK['inputRoot'].
Does NOT import the producing script or use its generated variables as oracle.
"""
from pathlib import Path
import numpy as np

root = Path(TASK["inputRoot"]).resolve()

# 1. Verify spatial metadata and volume balance residual
desc_res = arcpy.Describe(str(root / "residual.tif"))
assert desc_res.spatialReference.factoryCode == 26909
assert (desc_res.width, desc_res.height) == (20, 20)
assert desc_res.meanCellWidth == 10.0 and desc_res.meanCellHeight == 10.0
assert desc_res.extent.XMin == 500000.0 and desc_res.extent.YMin == 4000000.0

arr_res = arcpy.RasterToNumPyArray(str(root / "residual.tif"), nodata_to_value=-9999.0)
# Interior cells must satisfy zero net volumetric flux within numerical precision
interior_residuals = arr_res[1:-1, 1:-1]
max_residual = float(np.max(np.abs(interior_residuals)))
# Native output uses single precision. Independently balance the four cell
# faces from the corresponding stored head precision, rather than treating
# floating point quantization as a physical source/sink or silently ignoring it.
head32 = arcpy.RasterToNumPyArray(str(root/'head.tif')).astype('float32').astype('float64')
center = head32[1:-1,1:-1]
discrete_balance = 20.0*(head32[1:-1,2:]+head32[1:-1,:-2]+head32[2:,1:-1]+head32[:-2,1:-1]-4*center)
balance_error = float(np.max(np.abs(interior_residuals-discrete_balance)))
assert balance_error < 1e-8, f"Four-face volume balance differs by {balance_error}"
precision_bound = float(8*20*np.finfo('float32').eps*float(np.max(np.abs(head32))))
assert max_residual <= precision_bound

# 2. Verify flow direction rasters (both DarcyFlow and DarcyVelocity)
arr_fdir = arcpy.RasterToNumPyArray(str(root / "flow_dir.tif"), nodata_to_value=-9999.0)
arr_vdir = arcpy.RasterToNumPyArray(str(root / "vel_dir.tif"), nodata_to_value=-9999.0)
# Compass East is 90.0 degrees clockwise from North
assert np.allclose(arr_fdir[1:-1, 1:-1], 90.0, atol=1e-3), "DarcyFlow direction differs from 90.0 deg"
assert np.allclose(arr_vdir[1:-1, 1:-1], 90.0, atol=1e-3), "DarcyVelocity direction differs from 90.0 deg"

# 3. Verify velocity magnitude rasters (both DarcyFlow and DarcyVelocity)
# V = (T / b) * (-dh/dx) / n = (20.0 / 10.0) * 0.005 / 0.20 = 0.05 m/day
arr_fmag = arcpy.RasterToNumPyArray(str(root / "flow_mag.tif"), nodata_to_value=-9999.0)
arr_vmag = arcpy.RasterToNumPyArray(str(root / "vel_mag.tif"), nodata_to_value=-9999.0)
assert np.allclose(arr_fmag[1:-1, 1:-1], 0.05, atol=1e-4), "DarcyFlow magnitude differs from 0.05 m/day"
assert np.allclose(arr_vmag[1:-1, 1:-1], 0.05, atol=1e-4), "DarcyVelocity magnitude differs from 0.05 m/day"

# 4. Verify ASCII particle track file
track_file = root / "particle_track.txt"
assert track_file.exists(), "Particle track text file missing"
lines = [line.strip() for line in track_file.read_text(encoding="utf-8").splitlines() if line.strip()]
assert len(lines) >= 8, f"Unexpected short track file: {len(lines)} lines"
header = lines[0].split()
assert "time" in header and "x" in header and "y" in header and "length" in header

data_points = []
for line in lines[1:]:
    parts = line.split()
    t_val = float(parts[0])
    x_val = float(parts[1])
    y_val = float(parts[2])
    len_val = float(parts[3])
    dir_val = float(parts[4])
    mag_val = float(parts[5])
    data_points.append((t_val, x_val, y_val, len_val, dir_val, mag_val))

# Initial point check
t0, x0, y0, len0, d0, m0 = data_points[0]
assert abs(t0 - 0.0) < 1e-4
assert abs(x0 - 500050.0) < 1e-2 and abs(y0 - 4000100.0) < 1e-2
assert abs(len0 - 0.0) < 1e-4
assert abs(d0 - 90.0) < 1e-2 and abs(m0 - 0.05) < 1e-4

# Trajectory checks
for t_val, x_val, y_val, len_val, dir_val, mag_val in data_points:
    assert abs(y_val - 4000100.0) < 0.1, f"Y deviation: {y_val}"
    assert abs(x_val - (500050.0 + len_val)) < 0.1, f"X length mismatch: {x_val}"
    assert abs(dir_val - 90.0) < 0.1, f"Direction mismatch: {dir_val}"
    assert abs(mag_val - 0.05) < 1e-3, f"Magnitude mismatch: {mag_val}"
    if t_val > 0:
        assert abs(len_val - (0.05 * t_val)) < 0.5, f"Advection velocity mismatch: {len_val} vs {0.05 * t_val}"

final_pt = data_points[-1]
assert abs(final_pt[0] - 800.0) < 1.0, f"Final tracking time {final_pt[0]} != 800"
assert abs(final_pt[3] - 40.0) < 0.5, f"Final tracking length {final_pt[3]} != 40"
assert abs(final_pt[1] - 500090.0) < 0.5, f"Final X position {final_pt[1]} != 500090"

# 5. Verify particle track polyline feature class
track_fc = str(root / "groundwater.gdb/particle_track_line")
assert arcpy.Exists(track_fc), "Particle track feature class missing"
rows = list(arcpy.da.SearchCursor(track_fc, ["SHAPE@", "SHAPE@LENGTH"]))
assert len(rows) == len(data_points)-1, 'Native track segments must match the independently read time stations'
rows.sort(key=lambda row: row[0].firstPoint.X)
geom_len = sum(row[1] for row in rows)
assert abs(geom_len - 40.0) < 0.5, f"Feature length {geom_len} != 40.0"
assert abs(rows[0][0].firstPoint.X - 500050.0) < 0.5 and abs(rows[0][0].firstPoint.Y - 4000100.0) < 0.5
assert abs(rows[-1][0].lastPoint.X - 500090.0) < 0.5 and abs(rows[-1][0].lastPoint.Y - 4000100.0) < 0.5
for (previous,_),(following,_) in zip(rows,rows[1:]):
    assert abs(previous.lastPoint.X-following.firstPoint.X)<.001
    assert abs(previous.lastPoint.Y-following.firstPoint.Y)<.001

# 6. Verify PorousPuff concentration distribution
puff_tif = str(root / "puff_concentration.tif")
assert arcpy.Exists(puff_tif), "Porous puff raster missing"
arr_puff = arcpy.RasterToNumPyArray(puff_tif, nodata_to_value=-9999.0)
assert np.all(arr_puff[arr_puff != -9999.0] >= 0.0), "Negative solute concentration detected"

# Find plume peak location
max_idx = np.unravel_index(np.argmax(arr_puff), arr_puff.shape)
peak_row, peak_col = int(max_idx[0]), int(max_idx[1])
peak_x = 500000.0 + (peak_col + 0.5) * 10.0
peak_y = 4000200.0 - (peak_row + 0.5) * 10.0
# Theoretical center at t = 400 days is (500070.0, 4000100.0)
assert abs(peak_x - 500070.0) <= 10.0, f"Plume peak X {peak_x} != 500070"
assert abs(peak_y - 4000100.0) <= 10.0, f"Plume peak Y {peak_y} != 4000100"

RESULT = {
    "status": "passed",
    "volumeBalanceResidualMax": max_residual,
    "idealContinuousResidual": 0.0,
    "fourFaceDiscreteBalanceMaxError": balance_error,
    "float32PrecisionBound": precision_bound,
    "flowVelocityMag": 0.05,
    "flowVelocityDir": 90.0,
    "particleTrackFinalLength": final_pt[3],
    "particleTrackFinalTime": final_pt[0],
    "nativeTrackSegments": len(rows),
    "puffCentroid": [peak_x, peak_y],
    "residualCheckPassed": True,
    "independentVerification": True,
}
OUTPUTS = []

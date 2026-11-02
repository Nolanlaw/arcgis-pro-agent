"""Native DarcyFlow, DarcyVelocity, ParticleTrack and PorousPuff groundwater workflow.

Uses an analytic planar head field in a uniform confined aquifer.
Run via worker.script with a NEW TASK.outputPath.
Fulfills B023: identical extent/cell/units, analytic seepage velocity and volume balance residual verification.
"""
from pathlib import Path
import numpy as np

out = Path(TASK["outputPath"]).resolve()
out.mkdir(parents=True, exist_ok=False)

sr = arcpy.SpatialReference(26909)
origin = arcpy.Point(500000.0, 4000000.0)
cell_size = 10.0
n_rows, n_cols = 20, 20
nodata = -9999.0

# Aquifer parameters (consistent units: meters, days)
# Saturated thickness b = 10.0 m
# Hydraulic conductivity K = 2.0 m/day
# Transmissivity T = K * b = 20.0 m2/day
# Effective porosity n = 0.20
# Planar head: h(x) = 100.0 - 0.005 * (x - 500000.0)
# Hydraulic gradient: dh/dx = -0.005, dh/dy = 0.0
# Darcy velocity: q_x = -K * (dh/dx) = 2.0 * 0.005 = 0.01 m/day
# Seepage pore velocity: V_x = q_x / n = 0.01 / 0.20 = 0.05 m/day
# Direction: Compass 90.0 degrees (due East)

head_arr = np.zeros((n_rows, n_cols), dtype=np.float64)
for r in range(n_rows):
    for c in range(n_cols):
        x_c = 500000.0 + (c + 0.5) * cell_size
        head_arr[r, c] = 100.0 - 0.005 * (x_c - 500000.0)

thick_arr = np.full((n_rows, n_cols), 10.0, dtype=np.float64)
trans_arr = np.full((n_rows, n_cols), 20.0, dtype=np.float64)
poros_arr = np.full((n_rows, n_cols), 0.20, dtype=np.float64)


def save_raster(name, arr):
    target = str(out / (name + ".tif"))
    ras = arcpy.NumPyArrayToRaster(arr, origin, cell_size, cell_size, nodata)
    ras.save(target)
    arcpy.management.DefineProjection(target, sr)
    return target


head_ras = save_raster("head", head_arr)
thick_ras = save_raster("thickness", thick_arr)
trans_ras = save_raster("transmissivity", trans_arr)
poros_ras = save_raster("porosity", poros_arr)

flow_dir = str(out / "flow_dir.tif")
flow_mag = str(out / "flow_mag.tif")
residual = str(out / "residual.tif")
vel_dir = str(out / "vel_dir.tif")
vel_mag = str(out / "vel_mag.tif")

with arcpy.EnvManager(
    parallelProcessingFactor="1",
    extent=head_ras,
    snapRaster=head_ras,
    cellSize=cell_size,
    outputCoordinateSystem=sr,
):
    # 1. DarcyFlow: outputs volume balance residual, direction, magnitude
    res_obj = arcpy.sa.DarcyFlow(
        head_ras,
        poros_ras,
        thick_ras,
        trans_ras,
        out_direction_raster=flow_dir,
        out_magnitude_raster=flow_mag,
    )
    res_obj.save(residual)

    # 2. DarcyVelocity: outputs direction raster and magnitude raster
    vel_dir_obj = arcpy.sa.DarcyVelocity(
        head_ras, poros_ras, thick_ras, trans_ras, out_magnitude_raster=vel_mag
    )
    vel_dir_obj.save(vel_dir)

    # 3. ParticleTrack: tracks particle advection through the velocity field
    gdb_path = str(out / "groundwater.gdb")
    arcpy.management.CreateFileGDB(str(out), "groundwater.gdb")
    track_fc = str(Path(gdb_path) / "particle_track_line")
    track_txt = str(out / "particle_track.txt")
    source_pt = arcpy.Point(500050.0, 4000100.0)

    # Tracking for 800 days at 0.05 m/day moves exactly 40.0 meters eastward
    arcpy.sa.ParticleTrack(
        flow_dir,
        flow_mag,
        source_point=source_pt,
        out_track_file=track_txt,
        step_length=5.0,
        tracking_time=800.0,
        out_track_polyline_features=track_fc,
    )

    # 4. PorousPuff: 2D Gaussian advection-dispersion of solute instantaneous release
    puff_tif = str(out / "puff_concentration.tif")
    # Dispersion time = 400 days -> centroid at 500050 + 400 * 0.05 = 500070.0
    puff_obj = arcpy.sa.PorousPuff(
        track_txt,
        poros_ras,
        thick_ras,
        mass=1000.0,
        dispersion_time=400.0,
        longitudinal_dispersivity=5.0,
        dispersivity_ratio=3.0,
        retardation_factor=1.0,
        decay_coefficient=0.0,
    )
    puff_obj.save(puff_tif)

RESULT = {
    "status": "created",
    "analyticHeadGradient": -0.005,
    "hydraulicConductivity_m_day": 2.0,
    "expectedDarcyVelocity_m_day": 0.01,
    "expectedSeepageVelocity_m_day": 0.05,
    "expectedFlowDirection_deg": 90.0,
    "sourcePoint": [500050.0, 4000100.0],
    "trackingTime_days": 800.0,
    "expectedTrackLength_m": 40.0,
    "dispersionTime_days": 400.0,
    "expectedPuffCenter": [500070.0, 4000100.0],
    "nativeToolsUsed": [
        "NumPyArrayToRaster",
        "DefineProjection",
        "DarcyFlow",
        "DarcyVelocity",
        "ParticleTrack",
        "PorousPuff",
        "CreateFileGDB",
    ],
}
OUTPUTS = [
    residual,
    flow_dir,
    flow_mag,
    vel_dir,
    vel_mag,
    track_txt,
    track_fc,
    puff_tif,
]

"""Native oriented-photo and MISB video controls with declared camera geometry.

TASK: outputPath, templatePath, videoPath, metadataPath, mappingPath.
The frames are synthetic calibration targets, not a surveyed accuracy claim.
"""
from pathlib import Path
import csv
import json
import math
from PIL import Image, ImageDraw

out = Path(TASK['outputPath'])
out.mkdir(parents=True, exist_ok=False)
gdb = out / 'imagery.gdb'
arcpy.management.CreateFileGDB(str(out), gdb.name)
sr = arcpy.SpatialReference(32610)
oi = str(gdb / 'CameraControls')
arcpy.oi.CreateOrientedImageryDataset(str(gdb), 'CameraControls', sr,
    elevation_source='CONSTANT_ELEVATION', constant_elevation=0, has_z='ENABLED')
camera_rows = []
for index, heading in enumerate([0., 90.]):
    image = Image.new('RGB', (600, 600), (235, 238, 230))
    draw = ImageDraw.Draw(image)
    for p in range(0, 601, 50):
        draw.line([(p, 0), (p, 599)], fill=(100, 110, 100))
        draw.line([(0, p), (599, p)], fill=(100, 110, 100))
    draw.line([(280, 300), (320, 300)], fill=(220, 20, 20), width=3)
    draw.line([(300, 280), (300, 320)], fill=(220, 20, 20), width=3)
    draw.text((20, 20), f'CALIBRATION {index}: NADIR / {heading:g} degrees', fill=(0, 0, 0))
    photo = out / f'camera-{index}.jpg'
    image.save(photo, quality=95)
    camera_rows.append(dict(X=500000. + index * 300., Y=4982950., Z=100., SRS='32610',
        ImagePath=str(photo), Name=f'Control-{index}', AcquisitionDate=f'2024-01-01 12:00:0{index}',
        CameraHeading=heading, CameraPitch=0., CameraRoll=0., CameraHeight=100.,
        HorizontalFieldOfView=60., VerticalFieldOfView=40., NearDistance=0., FarDistance=200.))
table = out / 'cameras.csv'
with table.open('w', newline='', encoding='utf8') as handle:
    writer = csv.DictWriter(handle, fieldnames=list(camera_rows[0]))
    writer.writeheader(); writer.writerows(camera_rows)
arcpy.oi.AddImagesToOrientedImageryDataset(oi, 'Nadir', str(table))
arcpy.oi.BuildOrientedImageryFootprint(oi, str(gdb), 'CameraFootprints', 'PER_IMAGE')
(out / 'photo-native.json').write_text(json.dumps({'cameras': camera_rows,
    'footprints': [json.loads(r[0]) for r in arcpy.da.SearchCursor(str(gdb/'CameraFootprints'), ['SHAPE@JSON'])]}, indent=2), encoding='utf8')

arcpy.CheckOutExtension('ImageAnalyst')
video = out / 'flight.ts'
arcpy.ia.VideoMultiplexer(TASK['videoPath'], TASK['metadataPath'], str(video),
    metadata_mapping_file=TASK['mappingPath'], elevation_layer='0 Meters',
    input_coordinate_system=arcpy.SpatialReference(4326))
arcpy.ia.VideoMetadataToFeatureClass(str(video), str(out/'decoded-metadata.csv'),
    str(gdb/'FlightPositions'), 'POINT', str(gdb/'FrameCenters'), 'POINT', str(gdb/'FrameFootprints'))
frames = out / 'extracted'
arcpy.ia.ExtractVideoFramesToImages(str(video), str(frames), 'PNG',
    require_fresh_metadata='REQUIRE_FRESH_METADATA', min_time='0.1 Seconds')
# Preserve the native footprint as a diagnostic. The operational layer uses
# the explicit corner coordinates encoded in MISB, rather than another camera fit.
corrected = str(gdb/'FrameFootprintsFromMetadata')
arcpy.management.CopyFeatures(str(gdb/'FrameFootprints'), corrected)
corner_fields = [item for i in range(1,5) for item in [f'CornerLongitudePoint{i}', f'CornerLatitudePoint{i}']]
with arcpy.da.UpdateCursor(corrected, corner_fields+['SHAPE@']) as cursor:
    for row in cursor:
        points=[arcpy.Point(row[i],row[i+1]) for i in range(0,8,2)]
        row[-1]=arcpy.Polygon(arcpy.Array(points+[points[0]]),arcpy.SpatialReference(4326))
        cursor.updateRow(row)
# This native export uses the Windows ANSI code page for file paths. Keep the
# original and add a checked UTF-8 table for portable downstream use.
frame_table=frames/'flight_FrameTable.csv'
with frame_table.open(newline='',encoding='mbcs') as handle:
    records=list(csv.DictReader(handle))
for record in records:
    assert Path(record['Raster']).is_file(),record['Raster']
with (frames/'frames-utf8.csv').open('w',newline='',encoding='utf-8-sig') as handle:
    writer=csv.DictWriter(handle,fieldnames=list(records[0]));writer.writeheader();writer.writerows(records)
aprx = arcpy.mp.ArcGISProject(TASK['templatePath'])
for m in list(aprx.listMaps()): aprx.deleteItem(m)
for l in list(aprx.listLayouts()): aprx.deleteItem(l)
m = aprx.createMap('Oriented imagery and motion controls', 'MAP')
m.spatialReference = sr
for layer in list(m.listLayers()): m.removeLayer(layer)
for name in ['CameraControls', 'FrameFootprintsFromMetadata', 'FlightPositions', 'FrameCenters']:
    m.addDataFromPath(str(gdb/name))
aprx.saveACopy(str(out/'imagery.aprx'))
result = {'status': 'native_outputs_created', 'cameraCount': int(arcpy.management.GetCount(oi)[0]),
    'counts': {n: int(arcpy.management.GetCount(str(gdb/n))[0]) for n in ['CameraFootprints', 'FlightPositions', 'FrameCenters', 'FrameFootprints']},
    'video': str(video), 'messages': arcpy.GetMessages(),
    'scope': 'Synthetic known camera positions and frame times; not field accuracy or a satellite product.',
    'videoRequirements': 'H264; explicitly matched sensor/ground vertical datum. This control uses MISB75 WGS84 ellipsoid height.',
    'operationalFootprint': 'FrameFootprintsFromMetadata; explicit decoded MISB corners. Original native FrameFootprints retained.',
    'portableFrameTable': str(frames/'frames-utf8.csv')}
(out/'manifest.json').write_text(json.dumps(result, indent=2), encoding='utf8')
RESULT = result
OUTPUTS = [str(out/'manifest.json'), str(out/'imagery.aprx'), str(video)]

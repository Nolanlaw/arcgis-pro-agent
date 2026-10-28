import json, math, zipfile
from pathlib import Path
import arcpy

def gdb(folder):
    output = str(folder / 'synthetic.gdb')
    arcpy.management.CreateFileGDB(str(folder), 'synthetic.gdb')
    return output

def reviewer(folder):
    workspace = gdb(folder)
    points = str(Path(workspace) / 'points')
    arcpy.management.CreateFeatureclass(workspace, 'points', 'POINT', spatial_reference=arcpy.SpatialReference(26909))
    arcpy.management.AddField(points, 'synthetic_id', 'LONG')
    with arcpy.da.InsertCursor(points, ['SHAPE@XY', 'synthetic_id']) as cursor:
        for index in range(100):
            cursor.insertRow([(500000 + index % 10, 7000000 + index // 10), index])
    layer = arcpy.management.MakeFeatureLayer(points, 'reviewer_synthetic')[0]
    selection = str(folder / 'selection.json')
    arcpy.Reviewer.SelectRandomSample(layer, 'FIXED_NUMBER', number_of_records=12, out_file=selection)
    selected = sorted((int(value) for value in arcpy.Describe(layer).FIDSet.split(';') if value.strip()))
    assert len(selected) == 12
    copied = str(Path(workspace) / 'selected_points')
    arcpy.management.CopyFeatures(layer, copied)
    assert int(arcpy.management.GetCount(copied)[0]) == 12
    arcpy.management.SelectLayerByAttribute(layer, 'CLEAR_SELECTION')
    assert int(arcpy.management.GetCount(layer)[0]) == 100
    arcpy.Reviewer.ReselectSample(layer, selection)
    reselected = sorted((int(value) for value in arcpy.Describe(layer).FIDSet.split(';') if value.strip()))
    assert reselected == selected
    arcpy.management.SelectLayerByAttribute(layer, 'CLEAR_SELECTION')
    arcpy.Reviewer.SelectRandomSample(layer, 'PERCENTAGE', percentage_of_records=25, out_file=str(folder / 'percentage.json'))
    assert int(arcpy.management.GetCount(layer)[0]) == 25
    return {'source': points, 'sourceCount': int(arcpy.management.GetCount(points)[0]), 'selectedDataset': copied, 'selectedCount': 12, 'savedSelection': selection, 'selectedOIDs': selected, 'reselectionMatched': True, 'percentageCount': 25}

def locatext(folder):
    workspace = gdb(folder)
    output = str(Path(workspace) / 'extracted_points')
    text = 'Site A: 47.6000 N, 122.3000 W.\nSite B: 34.0500 N, 118.2500 W.'
    (folder / 'synthetic.txt').write_text(text, encoding='utf-8')
    with arcpy.EnvManager(outputCoordinateSystem=arcpy.SpatialReference(4326)):
        arcpy.conversion.ExtractLocationsText(text, output, in_coor_system=arcpy.SpatialReference(4326), max_features_extracted=10)
    points = sorted((xy for xy, in arcpy.da.SearchCursor(output, ['SHAPE@XY'])))
    expected = sorted([(-122.3, 47.6), (-118.25, 34.05)])
    assert len(points) == 2 and arcpy.Describe(output).spatialReference.factoryCode == 4326
    assert max((math.dist(a, b) for a, b in zip(points, expected))) < 1e-07
    return {'output': output, 'count': 2, 'wkid': 4326, 'actual': points, 'expected': expected}

def location_referencing(folder):
    workspace = gdb(folder)
    result = arcpy.locref.CreateLRS(workspace, 'SyntheticLRS', 'Centerline', 'Calibration_Point', 'Redline', 'Centerline_Sequence', arcpy.SpatialReference(26909), '0.001 Meters', '0.001 Meters', '0.0001 Meters', '0.0001 Meters')
    outputs = [str(result.getOutput(index)) for index in range(1, 5)]
    assert len(outputs) == 4 and all((arcpy.Exists(p) for p in outputs))
    types = [arcpy.Describe(p).dataType for p in outputs]
    assert types.count('FeatureClass') == 3 and types.count('Table') == 1
    for p in outputs[:3]:
        assert arcpy.Describe(p).spatialReference.factoryCode == 26909
    return {'workspace': workspace, 'minimumSchema': outputs, 'types': types, 'scope': 'LRS schema creation; not a calibrated production road network'}

def publisher(folder):
    workspace = gdb(folder)
    points = str(Path(workspace) / 'field_points')
    arcpy.management.CreateFeatureclass(workspace, 'field_points', 'POINT', spatial_reference=arcpy.SpatialReference(4326))
    arcpy.management.AddField(points, 'synthetic_id', 'LONG')
    with arcpy.da.InsertCursor(points, ['SHAPE@XY', 'synthetic_id']) as cursor:
        cursor.insertRow([(-122.3, 47.6), 1])
        cursor.insertRow([(-118.25, 34.05), 2])
    web = {'mapOptions': {'extent': {'xmin': -123, 'ymin': 33, 'xmax': -117, 'ymax': 48, 'spatialReference': {'wkid': 4326}}, 'spatialReference': {'wkid': 4326}}, 'operationalLayers': [], 'baseMap': {'baseMapLayers': []}, 'exportOptions': {'outputSize': [800, 600], 'dpi': 96}}
    project = arcpy.mp.ConvertWebMapToArcGISProject(json.dumps(web)).ArcGISProject
    map_object = project.listMaps()[0]
    for layer in list(map_object.listLayers()):
        map_object.removeLayer(layer)
    map_object.addDataFromPath(points)
    project.saveACopy(str(folder / 'synthetic.aprx'))
    package = folder / 'synthetic.mmpk'
    arcpy.management.CreateMobileMapPackage([map_object], str(package), title='Synthetic field points', summary='Two explicitly synthetic locations', anonymous_use='ANONYMOUS_USE', reference_online_content='EXCLUDE_SERVICE_LAYERS')
    assert package.stat().st_size > 0
    with zipfile.ZipFile(package) as archive:
        assert archive.testzip() is None
        members = archive.namelist()
    extracted = folder / 'extracted'
    arcpy.management.ExtractPackage(str(package), str(extracted))
    databases = list(extracted.rglob('*.geodatabase'))
    assert databases
    rows = []
    for database in databases:
        for directory, dirs, names in arcpy.da.Walk(str(database), datatype='FeatureClass'):
            for name in names:
                path = str(Path(directory) / name)
                if any((f.name == 'synthetic_id' for f in arcpy.ListFields(path))):
                    rows.extend(((sid, xy) for sid, xy in arcpy.da.SearchCursor(path, ['synthetic_id', 'SHAPE@XY'])))
    assert len(rows) == 2 and sorted((r[0] for r in rows)) == [1, 2]
    return {'package': str(package), 'bytes': package.stat().st_size, 'archiveMembers': len(members), 'readbackRows': rows, 'anonymousUseRequested': True, 'onlineLayers': False}

"""Archive checks run without Pro. Set ARCGIS_REQUIRE_NATIVE=1 for Pro 3.7 acceptance."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tool_models import create_staged_model, inspect_staged_model


def make_spec(tool, root, *, whole_raster=False):
    vector = tool == 'Intersect'
    datatype = 'feature_class' if vector else 'raster'
    params = [{'name': 'left', 'datatype': datatype}, {'name': 'right', 'datatype': datatype}]
    steps = [
        {'tool': 'management.CopyFeatures' if vector else 'management.CopyRaster', 'label': f'Copy {name}',
         'params': {'in_features' if vector else 'in_raster': '{{' + name + '}}'},
         'output_param': 'out_feature_class' if vector else 'out_rasterdataset', 'output_datatype': datatype}
        for name in ('left', 'right')
    ]
    if vector:
        params.append({'name': 'destination', 'datatype': datatype, 'direction': 'Output'})
        final = {'tool': 'analysis.Intersect', 'params': {'in_features': [['{{step1}}', 1], ['{{step2}}', 2]]},
                 'output_param': 'out_feature_class', 'output': '{{destination}}'}
    else:
        final = {'tool': 'management.MosaicToNewRaster',
                 'params': {'input_rasters': ['{{step1}}', '{{step2}}'], 'output_location': str(root),
                            'raster_dataset_name_with_extension': 'mosaic.tif', 'mosaic_method': 'FIRST',
                            'pixel_type': '8_BIT_UNSIGNED', 'number_of_bands': 1},
                 'extra_outputs': [{'param': 'output_raster_dataset', 'datatype': 'raster'}]}
        if whole_raster:
            params, steps = [{'name': 'rasters', 'datatype': 'raster', 'multi_value': True}], []
            final['params']['input_rasters'] = '{{rasters}}'
    return {'toolboxLabel': tool, 'modelName': 'RunModel', 'alias': tool.lower(), 'parameters': params,
            'steps': [*steps, final]}


def stage(root, spec):
    source = root / 'spec.json'
    source.write_text(json.dumps(spec), encoding='utf-8')
    output = root / 'model.atbx'
    create_staged_model(root, {'specPath': str(source), 'outputPath': str(output)})
    return output, inspect_staged_model(root, {'toolboxPath': str(output)})['tools'][0]


class ArchiveTests(unittest.TestCase):
    def test_intersect_rows_are_flattened_in_cell_order_with_rank_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = make_spec('Intersect', root)
            spec['steps'][-1]['params']['in_features'][1] = '{{step2}}'
            path, model = stage(root, spec)
            first, second, intersect = model['processes']
            left, right = (copy['wired']['out_feature_class'] for copy in (first, second))
            rows = intersect['inputRows']
            self.assertEqual([r['featureVariable'] for r in rows], [left, right])
            self.assertEqual(intersect['wired']['in_features'], [left, rows[0]['rankVariable'], right, ''])
            self.assertIsNone(rows[1]['rankVariable'])
            with zipfile.ZipFile(path) as archive:
                graph = json.loads(archive.read('RunModel.tool/tool.model'))
            rank = next(variable for variable in graph['variables'] if variable['id'] == rows[0]['rankVariable'])
            self.assertEqual((rank['datatype']['type'], rank['value']), ('GPLong', '1'))

    def test_mosaic_keeps_order_and_distinguishes_a_whole_multivalue_variable(self):
        for whole in (False, True):
            with self.subTest(whole=whole), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _, model = stage(root, make_spec('MosaicToNewRaster', root, whole_raster=whole))
                *sources, mosaic = model['processes']
                expected = {'mode': 'multivalue_variable', 'variable': model['variables'][0]['id']} if whole else {
                    'mode': 'variable_list', 'variables': [copy['wired']['out_rasterdataset'] for copy in sources]}
                self.assertEqual(mosaic['inputRasters'], expected)
                self.assertIn('output_raster_dataset', mosaic['connectedParameters'])

    def test_unverified_and_mixed_connections_leave_no_toolbox(self):
        variants = [
            ('analysis.Union', [['{{step1}}', 1], ['{{step2}}', 2]], 'multi-input'),
            ('analysis.Intersect', ['{{step1}}', 'literal'], 'multi-input row'),
            ('analysis.Intersect', [['{{step1}}', False], ['{{step2}}', 1]], 'positive long integer'),
            ('analysis.Intersect', '{{step1}}', 'at least two'),
        ]
        for tool, connection, problem in variants:
            with self.subTest(tool=tool, connection=connection), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                spec = make_spec('Intersect', root)
                spec['steps'][-1].update(tool=tool, params={'in_features': connection})
                with self.assertRaisesRegex(ValueError, problem):
                    stage(root, spec)
                self.assertFalse((root / 'model.atbx').exists())


class ArcPyDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import arcpy
            import numpy
            version = arcpy.GetInstallInfo()['Version']
            license_level = arcpy.ProductInfo()
        except ImportError as error:
            if os.environ.get('ARCGIS_REQUIRE_NATIVE') == '1':
                raise
            raise unittest.SkipTest(str(error)) from error
        if version != '3.7' or license_level != 'ArcInfo':
            reason = f'Pro 3.7 Advanced required, got {version} {license_level}'
            if os.environ.get('ARCGIS_REQUIRE_NATIVE') == '1':
                raise RuntimeError(reason)
            raise unittest.SkipTest(reason)
        cls.arcpy, cls.numpy = arcpy, numpy

    def run_native(self, root, toolbox, tool, alias, arguments):
        arcpy = self.arcpy
        rescanned = root / 'resaved.atbx'
        arcpy.management.SaveToolboxToVersion(str(toolbox), '3.6', str(rescanned))
        original = inspect_staged_model(root, {'toolboxPath': str(toolbox)})['tools'][0]['processes'][-1]
        reloaded = inspect_staged_model(root, {'toolboxPath': str(rescanned)})['tools'][0]['processes'][-1]
        binding = 'inputRows' if tool == 'Intersect' else 'inputRasters'
        self.assertEqual(original[binding], reloaded[binding])
        for filename in (toolbox, rescanned):
            try:
                imported = arcpy.ImportToolbox(str(filename), alias)
                result = imported.RunModel(*arguments)
                self.assertLess(result.maxSeverity, 2, result.getMessages())
                yield
            finally:
                arcpy.RemoveToolbox(str(filename))

    def create_dataset_folder(self):
        bench = Path(__file__).resolve().parents[1] / 'work' / 'bench-p2-5'
        bench.mkdir(parents=True, exist_ok=True)
        return tempfile.TemporaryDirectory(prefix='native-atbx-', dir=bench)

    def test_ranked_intersect_executes_both_branches_and_matches_direct_gp(self):
        arcpy = self.arcpy
        with self.create_dataset_folder() as tmp:
            root = Path(tmp)
            gdb = str(root / 'inputs.gdb')
            arcpy.management.CreateFileGDB(str(root), 'inputs.gdb')
            sr = arcpy.SpatialReference(32650)
            inputs = []
            try:
                with arcpy.EnvManager(scratchWorkspace=gdb, workspace=gdb, overwriteOutput=True):
                    for i, offset in enumerate((0, 2), start=1):
                        fc = str(Path(gdb) / f'polygon{i}')
                        arcpy.management.CreateFeatureclass(gdb, f'polygon{i}', 'POLYGON', spatial_reference=sr)
                        arcpy.management.AddField(fc, f'Seed{i}', 'LONG')
                        ring = arcpy.Array([arcpy.Point(500000 + offset + x, 4000000 + y)
                                            for x, y in ((0,0),(0,4),(4,4),(4,0),(0,0))])
                        with arcpy.da.InsertCursor(fc, ['SHAPE@', f'Seed{i}']) as cursor:
                            cursor.insertRow([arcpy.Polygon(ring, sr), i])
                        inputs.append(fc)
                    control, output = (str(Path(gdb) / name) for name in ('control', 'result'))
                    arcpy.analysis.Intersect(list(zip(inputs, (1, 2))), control)

                    def values(path):
                        with arcpy.da.SearchCursor(path, ['SHAPE@AREA', 'Seed1', 'Seed2']) as cursor:
                            return list(cursor)

                    self.assertEqual(values(control), [(8.0, 1, 2)])
                    toolbox, _ = stage(root, make_spec('Intersect', root))
                    for _ in self.run_native(root, toolbox, 'Intersect', 'intersect', [*inputs, output]):
                        self.assertEqual(values(output), values(control))
                        self.assertEqual(arcpy.Describe(output).spatialReference.factoryCode, 32650)
            finally:
                arcpy.management.ClearWorkspaceCache()

    def test_ordered_mosaic_matches_direct_gp_and_preserves_georeferencing(self):
        arcpy, np = self.arcpy, self.numpy
        with self.create_dataset_folder() as tmp:
            root = Path(tmp)
            inputs = []
            try:
                with arcpy.EnvManager(scratchWorkspace=str(root), workspace=str(root), overwriteOutput=True,
                                      outputCoordinateSystem=arcpy.SpatialReference(32650)):
                    for i, offset in enumerate((0, 1), start=1):
                        raster = str(root / f'input{i}.tif')
                        arcpy.NumPyArrayToRaster(np.full((2, 2), i * 10, dtype=np.uint8),
                                                arcpy.Point(500000 + offset, 4000000), 1, 1).save(raster)
                        inputs.append(raster)
                    arcpy.management.MosaicToNewRaster(inputs, str(root), 'control.tif', pixel_type='8_BIT_UNSIGNED',
                                                       number_of_bands=1, mosaic_method='FIRST')
                    expected = arcpy.RasterToNumPyArray(str(root / 'control.tif'))
                    np.testing.assert_array_equal(expected, [[10, 10, 20], [10, 10, 20]])
                    for whole in (False, True):
                        with self.subTest(whole=whole):
                            target = root / ('whole' if whole else 'branches')
                            target.mkdir()
                            spec = make_spec('MosaicToNewRaster', target, whole_raster=whole)
                            spec['alias'] = 'mosaicwhole' if whole else 'mosaicbranches'
                            toolbox, _ = stage(target, spec)
                            for _ in self.run_native(target, toolbox, 'MosaicToNewRaster', spec['alias'], [inputs] if whole else inputs):
                                filename = str(target / 'mosaic.tif')
                                np.testing.assert_array_equal(arcpy.RasterToNumPyArray(filename), expected)
                                raster = arcpy.Describe(filename)
                                self.assertEqual(raster.spatialReference.factoryCode, 32650)
                                self.assertEqual((raster.extent.XMin, raster.extent.YMin, raster.meanCellWidth),
                                                 (500000.0, 4000000.0, 1.0))
            finally:
                arcpy.management.ClearWorkspaceCache()


if __name__ == '__main__':
    unittest.main()

"""Behavior contracts for bounded raster reads and staged geodatabase work."""
from pathlib import Path
from contextlib import nullcontext
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tool_workflows import Moments, checked_environment, validate_schema, new_output
from runtime_tools import run_gp


class ToolWorkflowBehavior(unittest.TestCase):
    def gp_fixture(self, execute):
        return SimpleNamespace(ListTools=lambda: ['Times_sa'], Exists=lambda value: Path(value).exists(),
            GetParameterInfo=lambda tool: [SimpleNamespace(name=name, direction=direction, datatype=datatype, parameterType='Required')
                for name,direction,datatype in [('in_raster_or_constant1','Input','GPRasterLayer'),('in_raster_or_constant2','Input','GPDouble'),('out_raster','Output','DERasterDataset')]],
            EnvManager=lambda **values: nullcontext(), gp=SimpleNamespace(Times_sa=execute))

    def test_installed_gp_tool_without_top_level_arcpy_alias_runs_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'result.tif'
            calls = []
            def execute(*parameters):
                calls.append(parameters)
                output.write_bytes(b'computed raster')
                return SimpleNamespace(getMessages=lambda: 'actual GP messages')
            result = run_gp(self.gp_fixture(execute), root,
                {'tool': 'Times_sa', 'parameters': [str(root / 'source.tif'), 2, str(output)], 'outputPath': str(output)})
            self.assertEqual(len(calls), 1)
            self.assertEqual(output.read_bytes(), b'computed raster')
            self.assertEqual(result['toolMessages'], 'actual GP messages')

    def test_gp_execution_attribute_error_does_not_retry_another_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'partial.tif'
            calls = []
            def fallback(*parameters):
                calls.append('fallback')
                raise AssertionError('A partially executed tool must not be replayed')
            def execute(*parameters):
                calls.append('primary')
                output.write_bytes(b'partial output')
                raise AttributeError('internal tool failure')
            arcpy = self.gp_fixture(fallback)
            arcpy.Times_sa = execute
            with self.assertRaisesRegex(AttributeError, 'internal tool failure'):
                run_gp(arcpy, root, {'tool': 'Times_sa', 'parameters': [str(root / 'source.tif'), 2, str(output)], 'outputPath': str(output)})
            self.assertEqual(calls, ['primary'])
            self.assertEqual(output.read_bytes(), b'partial output')

    def test_streaming_statistics_preserve_zero_and_ignore_only_declared_nodata(self):
        stats = Moments()
        stats.add([0, 1, -9999, 2], nodata=-9999)
        stats.add([3, float('nan'), 4], nodata=-9999)
        actual = stats.result()
        self.assertEqual((actual['validCount'], actual['noDataCount']), (5, 2))
        self.assertEqual((actual['minimum'], actual['maximum'], actual['mean']), (0, 4, 2))
        self.assertAlmostEqual(actual['populationStdDev'], 2 ** 0.5)

    def test_streaming_variance_is_stable_for_large_offset_and_empty_blocks(self):
        stats = Moments()
        stats.add([], nodata=None)
        stats.add([1e12, 1e12 + 1], nodata=None)
        stats.add([1e12 + 2, 1e12 + 3], nodata=None)
        self.assertAlmostEqual(stats.result()['populationStdDev'], 1.25 ** 0.5)
        empty = Moments()
        empty.add([-1, -1], nodata=-1)
        self.assertIsNone(empty.result()['mean'])

    def test_environment_is_explicit_and_cannot_override_output_protection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(checked_environment(root, {'cellSize': 10, 'parallelProcessingFactor': '50%'}),
                             {'cellSize': 10, 'parallelProcessingFactor': '50%'})
            for env in [{'overwriteOutput': True}, {'workspace': temp}, {'cellSize': 0},
                        {'snapRaster': str(root.parent / 'outside.tif')}, {'parallelProcessingFactor': '999%'}]:
                with self.subTest(env=env), self.assertRaises(ValueError):
                    checked_environment(root, env)

    def test_schema_is_fully_validated_before_any_copy_or_schema_write(self):
        good = {'fields': [{'name': 'grade', 'type': 'DOUBLE'}], 'attributeRules': []}
        self.assertEqual(validate_schema(good)['fields'][0]['name'], 'grade')
        for spec in [{'fields': [{'name': 'x', 'type': 'DOUBLE'}, {'name': 'X', 'type': 'TEXT'}]},
                     {'fields': [{'name': 'bad field', 'type': 'TEXT'}]},
                     {'attributeRules': [{'name': 'positive', 'expression': '$feature.grade > 0'}]},
                     {'fields': [{'name': 'x', 'type': 'PYTHON'}]}]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                validate_schema(spec)

    def test_new_output_never_reuses_or_escapes_a_project_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(new_output(root, root / 'new'), root / 'new')
            for p in [root, root / '..' / 'outside', root / 'old']:
                if p.name == 'old': p.mkdir()
                with self.subTest(path=p), self.assertRaises(ValueError):
                    new_output(root, p)


if __name__ == '__main__':
    unittest.main()

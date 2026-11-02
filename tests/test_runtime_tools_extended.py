"""Behavior tests for extended ArcPy GP execution: typed parameters, query, in_place, multiple outputs."""
from contextlib import nullcontext
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

gp_temp = Path(__file__).resolve().parents[1] / 'work' / 'tests' / 'gp-contract'
gp_temp.mkdir(parents=True, exist_ok=True)

def setUpModule():
    global previous_tempdir
    previous_tempdir = tempfile.tempdir
    tempfile.tempdir = str(gp_temp)


def tearDownModule():
    tempfile.tempdir = previous_tempdir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from runtime_tools import run_gp, validate_gp_request


class MockSpatialReference:
    def __init__(self, item=None, text=None):
        self.wkid = item if isinstance(item, int) else None
        self.wkt = text if text is not None else (item if isinstance(item, str) else None)


class MockValueTable:
    def __init__(self, cols=None):
        self.cols = cols
        self.rows = []

    def addRow(self, row):
        self.rows.append(row)


class MockFieldMappings:
    fieldCount = 0
    def __init__(self):
        self.loaded = None
        self.tables = []

    def addTable(self, table):
        self.tables.append(table)

    def loadFromString(self, value):
        self.loaded = value


class MockGeometry:
    def __init__(self, json_data, esri_json=True):
        self.json = json_data
        self.esri_json = esri_json


class MockResult:
    def __init__(self, outputs=None, messages="executed successfully"):
        self._outputs = outputs or []
        self.outputCount = len(self._outputs)
        self._messages = messages

    def getMessages(self):
        return self._messages

    def getOutput(self, i):
        if 0 <= i < len(self._outputs):
            return self._outputs[i]
        raise IndexError("Output index out of range")


class RuntimeToolsExtendedBehavior(unittest.TestCase):
    def test_derived_output_does_not_shift_later_callable_input_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'workspace').mkdir()
            copy_file, other = root / 'workspace/copy.csv', root / 'original.csv'
            copy_file.write_text('copy')
            other.write_text('original')
            calls = []
            metadata = [SimpleNamespace(name=name, direction=direction, parameterType=kind, datatype='GPTableView')
                        for name, direction, kind in [('source','Input','Required'),('derived','Output','Derived'),('later_input','Input','Optional')]]
            arcpy = self.make_arcpy({'Typed_tool':lambda *args: calls.append(args) or MockResult()}, {'Typed_tool':metadata})
            with self.assertRaisesRegex(ValueError, 'Declare every existing data input'):
                run_gp(arcpy, root, {'tool':'Typed_tool', 'parameters':[str(copy_file),str(other)],
                    'executionMode':'in_place', 'inPlacePaths':[str(copy_file)], 'confirmInPlace':True})
            self.assertEqual(calls, [])
            self.assertEqual(other.read_text(), 'original')

    def make_arcpy(self, tools_dict=None, param_info_dict=None):
        tools = tools_dict or {}
        param_infos = param_info_dict or {}

        def get_param_info(name):
            if name in param_infos:
                return param_infos[name]
            return [
                SimpleNamespace(name="in_data", direction="Input", datatype="GPFeatureLayer", parameterType="Required"),
                SimpleNamespace(name="out_data", direction="Output", datatype="GPFeatureLayer", parameterType="Required"),
            ]

        arcpy = SimpleNamespace(
            ListTools=lambda: list(tools.keys()),
            Exists=lambda p: Path(p).exists(),
            GetParameterInfo=get_param_info,
            EnvManager=lambda **kwargs: nullcontext(),
            SpatialReference=MockSpatialReference,
            ValueTable=MockValueTable,
            FieldMappings=MockFieldMappings,
            AsShape=MockGeometry,
            gp=SimpleNamespace(),
        )
        for name, fn in tools.items():
            setattr(arcpy, name, fn)
            setattr(arcpy.gp, name, fn)
        return arcpy

    def test_malformed_tags_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "out.shp"
            bad_params = [
                {"type": "unsupported_type"},
                {"no_type_field": "val"},
                {"type": "spatial_reference"},
                {"type": "spatial_reference", "wkid": -1},
                {"type": "spatial_reference", "wkt": ""},
                {"type": "value_table", "columns": [], "rows": []},
                {"type": "value_table", "columns": ["c1", "c2"], "rows": [["only_one"]]},
                {"type": "field_mappings", "value": "", "inputs": []},
                {"type": "field_mappings", "value": "val", "inputs": "not_a_list"},
                {"type": "geometry", "json": "not_a_dict"},
            ]
            arcpy = self.make_arcpy({"Buffer_analysis": lambda *args: MockResult()})
            for bad in bad_params:
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    run_gp(arcpy, root, {
                        "tool": "Buffer_analysis",
                        "parameters": [str(root / "in.shp"), str(output), bad],
                        "outputPath": str(output),
                    })

    def test_nested_escaping_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "out.shp"
            arcpy = self.make_arcpy({"Buffer_analysis": lambda *args: MockResult()})
            escaping_cases = [
                [["../outside.shp"], str(output)],
                [[str(root / "in.shp"), [r"..\outside.shp"]], str(output)],
                [{"type": "value_table", "columns": ["Path"], "rows": [["../outside.shp"]]}, str(output)],
                [{"type": "field_mappings", "value": "map_str", "inputs": ["../outside.shp"]}, str(output)],
                ["file.shp;../escape.shp", str(output)],
            ]
            for params in escaping_cases:
                with self.subTest(params=params), self.assertRaises(ValueError):
                    run_gp(arcpy, root, {
                        "tool": "Buffer_analysis",
                        "parameters": params,
                        "outputPath": str(output),
                    })

    def test_output_missing_and_existing_output_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "out.shp"
            # Tool returns without creating output
            arcpy = self.make_arcpy({"Buffer_analysis": lambda *args: MockResult()})
            with self.assertRaisesRegex(ValueError, "Tool returned without the declared output"):
                run_gp(arcpy, root, {
                    "tool": "Buffer_analysis",
                    "parameters": [str(root / "in.shp"), str(output)],
                    "outputPath": str(output),
                })

            # Output already exists before tool runs
            output.write_text("existing")
            with self.assertRaisesRegex(ValueError, "already exists"):
                run_gp(arcpy, root, {
                    "tool": "Buffer_analysis",
                    "parameters": [str(root / "in.shp"), str(output)],
                    "outputPath": str(output),
                })

    def test_multiple_outputs_in_create_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out1 = root / "out1.shp"
            out2 = root / "out2.shp"

            def execute(*args):
                out1.write_text("result1")
                out2.write_text("result2")
                return MockResult([str(out1), str(out2)])

            param_info = [
                SimpleNamespace(name="in_data", direction="Input", datatype="GPFeatureLayer", parameterType="Required"),
                SimpleNamespace(name="out_1", direction="Output", datatype="GPFeatureLayer", parameterType="Required"),
                SimpleNamespace(name="out_2", direction="Output", datatype="GPFeatureLayer", parameterType="Required"),
            ]
            arcpy = self.make_arcpy({"Custom_tool": execute}, {"Custom_tool": param_info})
            res = run_gp(arcpy, root, {
                "tool": "Custom_tool",
                "parameters": [str(root / "in.shp"), str(out1), str(out2)],
                "outputPaths": [str(out1), str(out2)],
                "executionMode": "create",
            })
            self.assertEqual(res["outputs"], [str(out1), str(out2)])
            self.assertEqual(res["executionMode"], "create")
            self.assertEqual(res["persistence_status"], "output_exists_requires_content_readback")
            self.assertEqual(res["verification_status"], "unverified")

    def test_query_mode_safe_allowlist_and_refusal_of_mutation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            in_file = root / "table.csv"
            in_file.write_text("id,val\n1,10\n")

            def get_count(table):
                return MockResult(["1"])

            param_info = [
                SimpleNamespace(name="in_rows", direction="Input", datatype="GPTableView", parameterType="Required"),
                SimpleNamespace(name="row_count", direction="Output", datatype="GPLong", parameterType="Derived"),
            ]
            arcpy = self.make_arcpy(
                {"GetCount_management": get_count, "Delete_management": lambda *args: MockResult()},
                {"GetCount_management": param_info}
            )

            # Valid query tool needs no output file
            res = run_gp(arcpy, root, {
                "tool": "GetCount_management",
                "parameters": [str(in_file)],
                "executionMode": "query",
            })
            self.assertEqual(res["executionMode"], "query")
            self.assertEqual(res["outputs"], [])
            self.assertEqual(res["persistence_status"], "no_file_output_query_only")
            self.assertEqual(len(res["derivedValues"]), 1)
            self.assertEqual(res["derivedValues"][0]["value"], "1")

            # Dangerous mutation tool masquerading as query must be rejected
            with self.assertRaisesRegex(ValueError, "query"):
                run_gp(arcpy, root, {
                    "tool": "Delete_management",
                    "parameters": [str(in_file)],
                    "executionMode": "query",
                })

    def test_in_place_workspace_and_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "workspace"
            workspace.mkdir()
            original = root / "data.csv"
            original.write_text("a,b\n1,2\n")
            copy_file = workspace / "data_copy.csv"
            copy_file.write_text("a,b\n1,2\n")

            def calc_field(table, field, expr):
                table_path = Path(table)
                table_path.write_text("a,b\n1,99\n")
                return MockResult([str(table_path)])

            param_info = [
                SimpleNamespace(name="in_table", direction="Input", datatype="GPTableView", parameterType="Required"),
                SimpleNamespace(name="field", direction="Input", datatype="Field", parameterType="Required"),
                SimpleNamespace(name="expression", direction="Input", datatype="GPSQLExpression", parameterType="Required"),
                SimpleNamespace(name="out_table", direction="Output", datatype="GPTableView", parameterType="Derived"),
            ]
            arcpy = self.make_arcpy({"CalculateField_management": calc_field}, {"CalculateField_management": param_info})

            # Missing confirmInPlace
            with self.assertRaisesRegex(ValueError, "confirmInPlace"):
                run_gp(arcpy, root, {
                    "tool": "CalculateField_management",
                    "parameters": [str(copy_file), "b", "99"],
                    "executionMode": "in_place",
                    "inPlacePaths": [str(copy_file)],
                })

            # Target outside workspace (on original)
            with self.assertRaisesRegex(ValueError, "workspace"):
                run_gp(arcpy, root, {
                    "tool": "CalculateField_management",
                    "parameters": [str(original), "b", "99"],
                    "executionMode": "in_place",
                    "inPlacePaths": [str(original)],
                    "confirmInPlace": True,
                })

            # Successful in-place edit on workspace copy
            res = run_gp(arcpy, root, {
                "tool": "CalculateField_management",
                "parameters": [str(copy_file), "b", "99"],
                "executionMode": "in_place",
                "inPlacePaths": [str(copy_file)],
                "confirmInPlace": True,
            })
            self.assertEqual(res["executionMode"], "in_place")
            self.assertEqual(res["outputs"], [str(copy_file)])
            self.assertEqual(res["persistence_status"], "workspace_target_modified_requires_readback")
            self.assertEqual(copy_file.read_text(), "a,b\n1,99\n")
            # Original untouched!
            self.assertEqual(original.read_text(), "a,b\n1,2\n")

    def test_one_call_failure_no_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "out.shp"
            calls = []

            def execute(*args):
                calls.append("called")
                raise RuntimeError("GP tool failed with error")

            arcpy = self.make_arcpy({"Buffer_analysis": execute})
            with self.assertRaisesRegex(RuntimeError, "GP tool failed with error"):
                run_gp(arcpy, root, {
                    "tool": "Buffer_analysis",
                    "parameters": [str(root / "in.shp"), str(output)],
                    "outputPath": str(output),
                })
            self.assertEqual(calls, ["called"])

    def test_typed_parameter_materialization(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "out.shp"
            staged_file = root / "points.shp"
            staged_file.write_text("points")

            passed_args = []

            def execute(*args):
                passed_args.extend(args)
                output.write_text("done")
                return MockResult([str(output)])

            arcpy = self.make_arcpy({"Custom_tool": execute})
            req = {
                "tool": "Custom_tool",
                "parameters": [
                    str(staged_file),
                    str(output),
                    {"type": "spatial_reference", "wkid": 4326},
                    {"type": "spatial_reference", "wkt": "GEOGCS[...]"},
                    {"type": "value_table", "columns": ["DEFile", "GPString"], "rows": [[str(staged_file), "code"]]},
                    {"type": "field_mappings", "value": "SERIALIZED_MAP", "inputs": [str(staged_file)]},
                    {"type": "geometry", "json": {"x": 10.0, "y": 20.0}},
                ],
                "outputPath": str(output),
            }
            res = run_gp(arcpy, root, req)
            self.assertEqual(len(passed_args), 7)
            self.assertIsInstance(passed_args[2], MockSpatialReference)
            self.assertEqual(passed_args[2].wkid, 4326)
            self.assertIsInstance(passed_args[3], MockSpatialReference)
            self.assertEqual(passed_args[3].wkt, "GEOGCS[...]")
            self.assertIsInstance(passed_args[4], MockValueTable)
            self.assertEqual(passed_args[4].rows, [[str(staged_file), "code"]])
            self.assertIsInstance(passed_args[5], MockFieldMappings)
            self.assertEqual(passed_args[5].loaded, "SERIALIZED_MAP")
            self.assertIsInstance(passed_args[6], MockGeometry)
            self.assertEqual(passed_args[6].json, {"x": 10.0, "y": 20.0})


if __name__ == "__main__":
    unittest.main()

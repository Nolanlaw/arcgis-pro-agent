"""Explicit workflow references must preserve branches and reject invalid plans."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from gp_workflow import compile_workflow


class WorkflowPlanBehavior(unittest.TestCase):
    def spec(self, root):
        return {'inputs': {'points': str(root / 'points.shp')}, 'steps': [
            {'id': 'merge', 'tool': 'Merge_management', 'output': 'merged.shp',
             'parameters': [[{'step': 'wide'}, {'step': 'small'}], {'output': 'merged.shp'}]},
            {'id': 'wide', 'tool': 'Buffer_analysis', 'output': 'wide.shp',
             'parameters': [{'input': 'points'}, {'output': 'wide.shp'}, '10 Meters']},
            {'id': 'small', 'tool': 'Buffer_analysis', 'output': 'small.shp',
             'parameters': [{'input': 'points'}, {'output': 'small.shp'}, '5 Meters']} ]}

    def test_forward_declared_branches_are_ordered_and_multivalue_edges_are_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'new'
            plan = compile_workflow(root, self.spec(root), out)
            self.assertEqual([s['id'] for s in plan], ['wide', 'small', 'merge'])
            self.assertEqual(plan[-1]['parameters'][0],
                             [str(out / 'wide.shp'), str(out / 'small.shp')])
            self.assertEqual(plan[0]['parameters'][0], str(root / 'points.shp'))
            self.assertFalse(out.exists())

    def test_cycles_are_rejected_before_any_output_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = self.spec(root)
            spec['steps'][1]['parameters'][0] = {'step': 'merge'}
            with self.assertRaisesRegex(ValueError, 'cycle'):
                compile_workflow(root, spec, root / 'new')
            self.assertFalse((root / 'new').exists())

    def test_path_escape_and_duplicate_outputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ['../outside.shp', r'..\outside.shp', str(root / 'old.shp')]:
                spec = self.spec(root)
                spec['steps'][1]['output'] = path
                with self.assertRaises(ValueError):
                    compile_workflow(root, spec, root / 'new')
            spec = self.spec(root)
            spec['steps'][2]['output'] = 'wide.shp'
            with self.assertRaisesRegex(ValueError, 'Duplicate output'):
                compile_workflow(root, spec, root / 'new')

    def test_unknown_reference_and_literal_path_are_not_silently_forwarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in [{'step': 'missing'}, {'input': 'missing'}, str(root / 'points.shp')]:
                spec = self.spec(root)
                spec['steps'][1]['parameters'][0] = value
                with self.assertRaises(ValueError):
                    compile_workflow(root, spec, root / 'new')


if __name__ == '__main__':
    unittest.main()

"""Exercise actual model graphs, dependency errors and preservation boundaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tool_models import create_staged_model, inspect_staged_model


class ModelToolBehavior(unittest.TestCase):
    def test_finite_iterator_precondition_and_literal_output_stay_connected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = self.spec()
            spec['steps'] = [
                {'tool':'mb.IterateCount','label':'Counter','params':{'from':1,'to':3,'increment':1},'output_param':'value','output_datatype':'GPVariant'},
                {'tool':'management.CopyFeatures','params':{'in_features':'{{features}}'},'preconditions':['{{step1}}'],
                 'output_param':'out_feature_class','output':str(root/'piece_%Counter output%.shp')},
                {'tool':'mb.CollectValues','params':{'in_value':['{{step2}}']},'output_param':'out_value','output':'{{result}}'}]
            spec['parameters'][1].update(parameter_type='derived',multi_value=True)
            source = root/'spec.json'
            source.write_text(json.dumps(spec),encoding='utf-8')
            output = root/'finite.atbx'
            create_staged_model(root,{'specPath':str(source),'outputPath':str(output)})
            import zipfile
            with zipfile.ZipFile(output) as z:
                graph=json.loads(z.read('BufferTwice.tool/tool.model'))
            first,second,third=graph['processes']
            self.assertEqual(graph['iteration_type'],'Conditional')
            self.assertEqual(second['precondition_id'],first['params']['value']['element_id'])
            self.assertEqual(third['params']['in_value']['element_id'],[second['params']['out_feature_class']['element_id']])
            variable=next(v for v in graph['variables'] if v['id']==second['params']['out_feature_class']['element_id'])
            self.assertEqual(variable['value'],str(root/'piece_%Counter output%.shp'))

    def test_bundle_resolves_a_child_model_and_rejects_cycles_without_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            child=self.spec()
            child['modelName']='Child'
            parent=self.spec()
            parent['submodels']=[child]
            parent['steps']=[{'model':'Child','params':{'features':'{{features}}'},'output_param':'result','output':'{{result}}'}]
            source=root/'bundle.json'
            source.write_text(json.dumps(parent),encoding='utf-8')
            output=root/'bundle.atbx'
            create_staged_model(root,{'specPath':str(source),'outputPath':str(output)})
            inspected=inspect_staged_model(root,{'toolboxPath':str(output)})
            self.assertEqual({t['name'] for t in inspected['tools']},{'Child','BufferTwice'})
            import zipfile
            with zipfile.ZipFile(output) as z:
                main=json.loads(z.read('BufferTwice.tool/tool.model'))
                self.assertEqual(main['processes'][0]['path'],'Child')
                self.assertEqual(main['processes'][0]['tool_type'],'ModelTool')
            child['steps']=[{'model':'BufferTwice','params':{}}]
            source.write_text(json.dumps(parent),encoding='utf-8')
            invalid=root/'cycle.atbx'
            with self.assertRaisesRegex(ValueError,'cycle'):
                create_staged_model(root,{'specPath':str(source),'outputPath':str(invalid)})
            self.assertFalse(invalid.exists())

    def test_branched_merge_retains_both_native_parameter_connections(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = self.spec()
            spec['steps'] = [
                {'tool': 'management.CopyFeatures', 'params': {'in_features': '{{features}}'}, 'output_param': 'out_feature_class'},
                {'tool': 'management.CopyFeatures', 'params': {'in_features': '{{features}}'}, 'output_param': 'out_feature_class'},
                {'tool': 'management.Merge', 'params': {'inputs': ['{{step1}}', '{{step2}}']},
                 'output_param': 'output', 'output': '{{result}}'}]
            source = root / 'spec.json'
            source.write_text(json.dumps(spec), encoding='utf-8')
            target = root / 'merge.atbx'
            create_staged_model(root, {'specPath': str(source), 'outputPath': str(target)})
            inspected = inspect_staged_model(root, {'toolboxPath': str(target)})['tools'][0]
            branches = [p['wired']['out_feature_class'] for p in inspected['processes'][:2]]
            self.assertEqual(inspected['processes'][2]['wired']['inputs'], branches)
            import zipfile
            with zipfile.ZipFile(target) as archive:
                graph = json.loads(archive.read('BufferTwice.tool/tool.model'))
            for variable in graph['variables']:
                if variable['id'] in branches:
                    self.assertEqual(variable['connection_type'], 'Parameter')

    def test_table_and_raster_intermediates_are_admitted_after_real_type_probes(self):
        for datatype, tool, inp, out, expected in [
            ('table', 'management.CopyRows', 'in_rows', 'out_table', 'DETable'),
            ('raster', 'management.CopyRaster', 'in_raster', 'out_rasterdataset', 'DERasterDataset')]:
            with self.subTest(datatype=datatype), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                spec = {'toolboxLabel': 'Typed model', 'modelName': 'CopyTwice',
                        'parameters': [{'name': 'source', 'datatype': datatype},
                                       {'name': 'result', 'datatype': datatype, 'direction': 'Output'}],
                        'steps': [{'tool': tool, 'params': {inp: '{{source}}'},
                                   'output_param': out, 'output_datatype': datatype},
                                  {'tool': tool, 'params': {inp: '{{step1}}'},
                                   'output_param': out, 'output': '{{result}}'}]}
                source = root / 'spec.json'
                source.write_text(json.dumps(spec), encoding='utf-8')
                toolbox = root / 'typed.atbx'
                create_staged_model(root, {'specPath': str(source), 'outputPath': str(toolbox)})
                import zipfile
                with zipfile.ZipFile(toolbox) as archive:
                    graph = json.loads(archive.read('CopyTwice.tool/tool.model'))
                typed = [v for v in graph['variables'] if v.get('intermediate') == 'true']
                self.assertEqual(len(typed), 1)
                self.assertEqual(typed[0]['datatype']['type'], expected)

    def spec(self):
        return {'toolboxLabel': 'Agent workflow', 'modelName': 'BufferTwice',
                'parameters': [{'name': 'features', 'datatype': 'feature_class'},
                               {'name': 'result', 'datatype': 'feature_class', 'direction': 'Output'}],
                'steps': [{'tool': 'analysis.Buffer', 'params': {'in_features': '{{features}}',
                    'buffer_distance_or_field': '10 Meters'}, 'output_param': 'out_feature_class'},
                    {'tool': 'analysis.Buffer', 'params': {'in_features': '{{step1}}',
                    'buffer_distance_or_field': '5 Meters'}, 'output_param': 'out_feature_class', 'output': '{{result}}'}]}

    def test_real_model_archive_contains_a_connected_two_process_graph(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = root / 'spec.json'
            spec.write_text(json.dumps(self.spec()), encoding='utf-8')
            model = root / 'workflow.atbx'
            result = create_staged_model(root, {'specPath': str(spec), 'outputPath': str(model)})
            self.assertEqual(result['processes'], 2)
            inspected = inspect_staged_model(root, {'toolboxPath': str(model)})
            self.assertEqual(inspected['tools'][0]['type'], 'ModelTool')
            processes = inspected['tools'][0]['processes']
            self.assertEqual(len({p['title'] for p in processes}), 2)
            self.assertEqual(processes[0]['wired']['out_feature_class'], processes[1]['wired']['in_features'])
            old = model.read_bytes()
            with self.assertRaises(ValueError):
                create_staged_model(root, {'specPath': str(spec), 'outputPath': str(model)})
            self.assertEqual(model.read_bytes(), old)

    def test_unsupported_model_does_not_leave_a_fake_successful_toolbox(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = self.spec()
            spec['steps'][1] = {'tool': 'analysis.Intersect', 'params': {'in_features': ['{{step1}}']},
                                'output_param': 'out_feature_class', 'output': '{{result}}'}
            input_path = root / 'spec.json'
            input_path.write_text(json.dumps(spec), encoding='utf-8')
            output = root / 'unsupported.atbx'
            with self.assertRaisesRegex(ValueError, 'multi-input'):
                create_staged_model(root, {'specPath': str(input_path), 'outputPath': str(output)})
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()

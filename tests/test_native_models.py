"""Regression for native models under Unicode project directories."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from native_models import staged_model


class NativeModelPaths(unittest.TestCase):
    def test_dlpk_is_exact_ascii_copy_and_removed_after_use(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root/'中文'/'original.dlpk'
            model.parent.mkdir()
            model.write_bytes(b'not interpreted or repackaged\x00\x01')
            cache = root/'cache'
            with staged_model(model, cache_root=cache) as staged:
                self.assertTrue(str(staged).isascii())
                self.assertEqual(staged.read_bytes(), model.read_bytes())
            self.assertFalse(staged.exists())
            self.assertEqual(list(cache.iterdir()), [])
            self.assertEqual(model.read_bytes(), b'not interpreted or repackaged\x00\x01')

    def test_emd_keeps_dependencies_and_rebases_absolute_model_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root/'模型'
            (assets/'definitions').mkdir(parents=True)
            (assets/'weights.bin').write_bytes(b'weights')
            (assets/'infer.py').write_text('MODEL=True', encoding='utf8')
            model = assets/'definitions'/'original.emd'
            original = json.dumps({'ModelFile': str(assets/'weights.bin'), 'InferenceFunction': '../infer.py'})
            model.write_text(original, encoding='utf8')
            with staged_model(model, asset_root=assets, cache_root=root/'cache') as staged:
                emd = json.loads(staged.read_text(encoding='utf8'))
                self.assertEqual((staged.parent/emd['ModelFile']).read_bytes(), b'weights')
                self.assertEqual((staged.parent/emd['InferenceFunction']).read_text(), 'MODEL=True')
            self.assertEqual(model.read_text(encoding='utf8'), original)

    def test_ascii_model_needs_no_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            model = Path(temp)/'original.dlpk'
            model.write_bytes(b'x')
            with staged_model(model, cache_root=Path(temp)/'never-created') as staged:
                self.assertEqual(staged, model.resolve())
            self.assertFalse((Path(temp)/'never-created').exists())

    def test_dependency_escape_fails_before_cache_creation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root/'模型'
            assets.mkdir()
            (root/'unrelated.bin').write_bytes(b'private unrelated data')
            model = assets/'model.emd'
            model.write_text(json.dumps({'ModelFile': '../unrelated.bin'}), encoding='utf8')
            with self.assertRaisesRegex(ValueError, 'escapes'):
                with staged_model(model, asset_root=assets, cache_root=root/'cache'):
                    self.fail('Escaped dependency accepted')
            self.assertFalse((root/'cache').exists())


if __name__ == '__main__':
    unittest.main()

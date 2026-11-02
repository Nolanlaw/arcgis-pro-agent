"""Temporary ASCII model paths for the observed Pro 3.7 native loader defect.

Only model assets are copied. Originals and global Python/Pro settings remain
unchanged. The caller keeps the context open through raster.save(), because
ArcPy image functions can evaluate lazily.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile


def _digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


@contextmanager
def staged_model(model_path, *, asset_root=None, cache_root=None):
    model = Path(model_path).resolve(strict=True)
    if model.suffix.lower() not in ('.dlpk', '.emd'):
        raise ValueError('Native model staging supports EMD and DLPK only')
    if str(model).isascii():
        yield model
        return
    if cache_root is None:
        local = os.environ.get('LOCALAPPDATA')
        if not local:
            raise ValueError('MODEL_ASCII_CACHE_REQUIRED: supply a private ASCII cache_root')
        cache_root = Path(local)/'ArcGISProAgent'/'NativeModels'
    cache = Path(cache_root).resolve()
    if not str(cache).isascii():
        raise ValueError('MODEL_ASCII_CACHE_REQUIRED: native model cache path must use ASCII characters')
    files = [model]
    root = model.parent
    definition = None
    if model.suffix.lower() == '.emd':
        if asset_root is None:
            raise ValueError('MODEL_ASSET_ROOT_REQUIRED: identify the dedicated EMD asset directory or use a DLPK')
        root = Path(asset_root).resolve(strict=True)
        if not model.is_relative_to(root) or root == Path(root.anchor):
            raise ValueError('Model must be inside a dedicated asset directory')
        files = []
        for directory, dirs, names in os.walk(root, followlinks=False):
            for name in dirs+names:
                item = Path(directory)/name
                attrs = item.lstat()
                if stat.S_ISLNK(attrs.st_mode) or getattr(attrs, 'st_file_attributes', 0) & 0x400:
                    raise ValueError('Model asset links/reparse points are not staged: '+str(item))
            files.extend(Path(directory)/name for name in names if not name.endswith(('.pyc', '.pyo')))
            dirs[:] = [name for name in dirs if name != '__pycache__']
            if len(files) > 10000:
                raise ValueError('Model asset directory is too broad; package the model as DLPK')
        definition = json.loads(model.read_text(encoding='utf-8-sig'))
        for key in ('ModelFile', 'InferenceFunction'):
            value = definition.get(key)
            if value:
                dependency = (model.parent/str(value)).resolve(strict=True)
                if not dependency.is_relative_to(root):
                    raise ValueError('Model dependency escapes the declared asset directory: '+key)
                definition[key] = dependency.relative_to(root).as_posix()
    cache.mkdir(parents=True, exist_ok=True)
    # Windows packaged applications may redirect a newly created LocalAppData
    # directory. Bind the existing physical directory before the containment
    # check; a pre-creation spelling can differ from the resolved child path.
    cache = cache.resolve(strict=True)
    if not str(cache).isascii():
        raise ValueError('MODEL_ASCII_CACHE_REQUIRED: resolved native model cache must use ASCII characters')
    with tempfile.TemporaryDirectory(prefix='model-', dir=cache) as temporary:
        destination = Path(temporary).resolve()
        if not destination.is_relative_to(cache) or destination == cache:
            raise ValueError('MODEL_CACHE_CHANGED: temporary model path escaped cache; '+str(destination)+' versus '+str(cache))
        for source in files:
            relative = source.relative_to(root) if definition is not None else Path('model.dlpk')
            target = destination/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            before = _digest(source)
            shutil.copyfile(source, target)
            if _digest(target) != before or _digest(source) != before:
                raise ValueError('SOURCE_DRIFT: model asset changed while staging')
        staged = destination/model.relative_to(root) if definition is not None else destination/'model.dlpk'
        if definition is not None:
            # Root the copied EMD beside its declared relative assets, even when
            # the original EMD lived in a nested directory.
            staged = destination/'model.emd'
            staged.write_text(json.dumps(definition, ensure_ascii=False, indent=2), encoding='utf8')
        yield staged

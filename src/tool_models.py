"""Scoped model authoring using the pinned Apache-2.0 implementation."""
import json
import copy
from pathlib import Path
import re
import zipfile
from modelbuilder_reuse.modelbuilder import create_model, inspect_model
from tool_workflows import new_output, staged_input


def _staged_literals(root, value):
    if isinstance(value, dict):
        for child in value.values(): _staged_literals(root, child)
    elif isinstance(value, list):
        for child in value: _staged_literals(root, child)
    elif isinstance(value, str) and (re.match(r'^[A-Za-z]:[\\/]|^\\\\', value) or value.startswith('/')):
        staged_input(root, value)


def create_staged_model(root, request):
    source = staged_input(root, request['specPath'])
    output = new_output(root, request['outputPath'])
    if output.suffix.lower() != '.atbx':
        raise ValueError('Model output must be a new .atbx toolbox')
    spec = json.loads(Path(source).read_text(encoding='utf-8'))
    if set(spec) - {'toolboxLabel', 'modelName', 'modelLabel', 'description', 'alias', 'parameters', 'steps'}:
        raise ValueError('Unknown model specification key')
    if not isinstance(spec.get('steps'), list) or not 1 <= len(spec['steps']) <= 100:
        raise ValueError('A model requires 1..100 explicit steps')
    _staged_literals(root, spec)
    # Pro 3.7 can skip the first process when two processes have the same display
    # name, even though their graph IDs differ. The unique-name diagnostic is
    # tested against real ArcPy model execution, not just the archive contents.
    steps, labels = copy.deepcopy(spec['steps']), set()
    for index, step in enumerate(steps, start=1):
        label = str(step.get('label') or str(step.get('tool', '')).split('.')[-1])
        candidate, suffix = label, index
        while candidate.casefold() in labels:
            candidate = f'{label} ({suffix})'
            suffix += 1
        step['label'] = candidate
        labels.add(candidate.casefold())
    result = create_model(str(output), spec['toolboxLabel'], spec['modelName'], steps,
        spec.get('parameters'), model_label=spec.get('modelLabel'), description=spec.get('description'),
        alias=spec.get('alias'), overwrite=False, allow_unverified=False, register_in_project=False)
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Model creation failed'))
    return {**result['data'], 'outputs': [str(output)], 'verification_status': 'unverified',
            'note': 'Generated editable .atbx graph; installed ImportToolbox and actual model execution must be checked separately. Feature-class, table and raster intermediate datasets are admitted; multi-input reference wiring remains explicitly checked.'}


def inspect_staged_model(root, request):
    source = staged_input(root, request['toolboxPath'])
    with zipfile.ZipFile(source) as archive:
        members = archive.infolist()
        if len(members) > 10000 or sum(m.file_size for m in members) > 64 * 1024 * 1024:
            raise ValueError('Model metadata exceeds the inspection limit')
    result = inspect_model(source)
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Model inspection failed'))
    return {**result['data'], 'note': 'Read-only .atbx metadata. Graph wiring is not evidence that installed tools, licenses or inputs are valid.'}

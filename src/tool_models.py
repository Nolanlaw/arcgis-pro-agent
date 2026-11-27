"""Scoped model authoring using the pinned Apache-2.0 implementation."""
import json
import copy
from pathlib import Path
import re
import zipfile
import tempfile
from modelbuilder_reuse.modelbuilder import create_model, inspect_model
from modelbuilder_reuse._compat import _identifier
from tool_workflows import new_output, staged_input


def _staged_literals(root, value):
    if isinstance(value, dict):
        for child in value.values(): _staged_literals(root, child)
    elif isinstance(value, list):
        for child in value: _staged_literals(root, child)
    elif isinstance(value, str) and (re.match(r'^[A-Za-z]:[\\/]|^\\\\', value) or value.startswith('/')):
        staged_input(root, value)


def _create_one(spec, output):
    if set(spec) - {'toolboxLabel', 'modelName', 'modelLabel', 'description', 'alias', 'parameters', 'steps'}:
        raise ValueError('Unknown model specification key')
    if not isinstance(spec.get('steps'), list) or not 1 <= len(spec['steps']) <= 100:
        raise ValueError('A model requires 1..100 explicit steps')
    # Pro 3.7 can skip the first process when two processes have the same display
    # name, even though their graph IDs differ. The unique-name diagnostic is
    # tested against real ArcPy model execution, not just the archive contents.
    steps, labels = copy.deepcopy(spec['steps']), set()
    for index, step in enumerate(steps, start=1):
        label = str(step.get('label') or step.get('model') or str(step.get('tool', '')).split('.')[-1])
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
    return result['data']


def create_staged_model(root, request):
    source = staged_input(root, request['specPath'])
    output = new_output(root, request['outputPath'])
    if output.suffix.lower() != '.atbx':
        raise ValueError('Model output must be a new .atbx toolbox')
    spec = json.loads(Path(source).read_text(encoding='utf-8'))
    children = spec.pop('submodels', [])
    if not isinstance(children, list) or len(children) > 32:
        raise ValueError('submodels requires at most 32 explicit model specifications')
    models, names = {}, {}
    for item in [spec, *children]:
        if not isinstance(item, dict):
            raise ValueError('Each bundled model requires an object specification')
        item = copy.deepcopy(item)
        raw = item.get('modelName', '')
        name = _identifier(raw, 'Model')
        if name in models:
            raise ValueError('Bundled model names must be unique after identifier normalization')
        names[raw] = name
        item.update(modelName=name)
        item.setdefault('toolboxLabel', spec['toolboxLabel'])
        _staged_literals(root, item)
        models[name] = item
    for item in models.values():
        for step in item.get('steps', []):
            if 'model' in step:
                target = names.get(step['model'], step['model'])
                if target not in models:
                    raise ValueError('Referenced model is not in this toolbox: ' + str(target))
                step['model'] = target
    order, visiting = [], set()

    def visit(name):
        if name in visiting:
            raise ValueError('Bundled model dependency cycle')
        if name in order:
            return
        visiting.add(name)
        for step in models[name].get('steps', []):
            if step.get('model'):
                visit(step['model'])
        visiting.remove(name)
        order.append(name)

    for name in models:
        visit(name)
    main = names[spec.get('modelName', '')]
    if len(models) == 1:
        result = _create_one(models[main], output)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        # TemporaryDirectory owns only fresh files below the declared output's
        # parent. All dependencies compile before the final archive is created.
        with tempfile.TemporaryDirectory(prefix='.model-bundle-', dir=output.parent) as folder:
            members, compiled = {}, {}
            for name in order:
                temporary = Path(folder) / (name + '.atbx')
                compiled[name] = _create_one(models[name], temporary)
                with zipfile.ZipFile(temporary) as archive:
                    members.update({n:archive.read(n) for n in archive.namelist() if n.startswith(name + '.tool/') or name == main and n.startswith('toolbox.')})
            registry = json.loads(members['toolbox.content'])
            registry['toolsets']['<root>']['tools'] = [name + ':' + name + '.tool' for name in models]
            members['toolbox.content'] = json.dumps(registry).encode('utf-8')
            with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
                for name, data in members.items():
                    archive.writestr(name, data)
            result = {**compiled[main], 'toolbox':str(output), 'models':list(models),
                      'usage':'Add this toolbox in ArcGIS Pro and edit the models, or import the final toolbox path with ArcPy.'}
    return {**result, 'outputs':[str(output)], 'verification_status':'unverified',
            'note':'Generated editable native model graph. Preconditions, finite iterators and bundled submodels require installed execution and actual output readback; authoring alone does not verify business results.'}


def inspect_staged_model(root, request):
    source = staged_input(root, request['toolboxPath'])
    with zipfile.ZipFile(source) as archive:
        members = archive.infolist()
        if len(members) > 10000 or sum(m.file_size for m in members) > 64 * 1024 * 1024:
            raise ValueError('Model metadata exceeds the inspection limit')
    result = inspect_model(source)
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Model inspection failed'))
    for tool in result['data']['tools']:
        for process in tool.get('processes', []):
            connected = process['connectedParameters']
            if process['tool'] == 'analysis.Intersect' and 'in_features' in connected:
                slots = process['wired']['in_features']
                if isinstance(slots, list) and len(slots) % 2 == 0 and all(isinstance(slot, str) for slot in slots):
                    process['inputRows'] = [{'featureVariable': feature, 'rankVariable': rank or None}
                                            for feature, rank in zip(slots[::2], slots[1::2])]
            if process['tool'] == 'management.MosaicToNewRaster' and 'input_rasters' in connected:
                slots = process['wired']['input_rasters']
                if isinstance(slots, list) and all(isinstance(slot, str) for slot in slots):
                    process['inputRasters'] = {'mode': 'variable_list', 'variables': slots}
                elif isinstance(slots, str):
                    process['inputRasters'] = {'mode': 'multivalue_variable', 'variable': slots}
    return {**result['data'], 'note': 'Read-only .atbx metadata. Graph wiring is not evidence that installed tools, licenses or inputs are valid.'}

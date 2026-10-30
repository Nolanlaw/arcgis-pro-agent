"""Explicit GP dependency graphs; reuse the existing staged ArcPy runner."""
import json
import math
from pathlib import Path, PureWindowsPath
import re

from runtime_tools import run_gp
from tool_workflows import checked_environment, new_output, staged_input


class WorkflowFailure(ValueError):
    def __init__(self, message, report_path):
        super().__init__(message)
        self.report_path = str(report_path)


def compile_workflow(root, spec, output):
    """Resolve an acyclic JSON graph without creating files or invoking ArcPy."""
    root = Path(root).resolve()
    output = new_output(root, output)
    if not isinstance(spec, dict) or set(spec) - {'inputs', 'steps', 'environment'}:
        raise ValueError('Unknown workflow specification key')
    inputs = spec.get('inputs', {})
    steps = spec.get('steps')
    if not isinstance(inputs, dict) or not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError('Workflow requires named inputs and 1..100 steps')
    inputs = {name: staged_input(root, value) for name, value in inputs.items()}
    common_environment = checked_environment(root, spec.get('environment'))
    nodes, outputs = {}, set()

    def relative_output(value):
        if not isinstance(value, str) or not value:
            raise ValueError('Every step requires a relative output path')
        clean = value.replace('\\', '/')
        if Path(clean).is_absolute() or PureWindowsPath(value).drive or '..' in clean.split('/'):
            raise ValueError('Output path must stay in the new workflow directory')
        target = (output / clean).resolve()
        if target == output or not target.is_relative_to(output) or target.name in ('workflow.json', 'workflow.tmp'):
            raise ValueError('Output path escapes or conflicts with the workflow report')
        return str(target)

    for step in steps:
        if not isinstance(step, dict) or set(step) - {'id', 'tool', 'parameters', 'output', 'environment'}:
            raise ValueError('Unknown workflow step key')
        identity = step.get('id', '')
        if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', identity) or identity in nodes:
            raise ValueError('Step IDs must be unique identifiers')
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', step.get('tool', '')):
            raise ValueError('Use an exact installed GP tool name')
        if not isinstance(step.get('parameters'), list):
            raise ValueError('Step parameters must be an ordered list')
        target = relative_output(step.get('output'))
        if target.casefold() in outputs:
            raise ValueError('Duplicate output path')
        outputs.add(target.casefold())
        nodes[identity] = {**step, 'outputPath': target, 'dependencies': set()}

    def resolve(value, current):
        if isinstance(value, dict):
            if len(value) != 1:
                raise ValueError('A reference must contain exactly one input, step or output key')
            kind, name = next(iter(value.items()))
            if kind == 'input' and name in inputs:
                return inputs[name]
            if kind == 'step' and name in nodes:
                current['dependencies'].add(name)
                return nodes[name]['outputPath']
            if kind == 'output' and name == current.get('output'):
                return current['outputPath']
            raise ValueError('Unknown reference or output does not match this step')
        if isinstance(value, list):
            return [resolve(item, current) for item in value]
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            if not math.isfinite(value):
                raise ValueError('Numeric workflow parameters must be finite')
            return value
        if isinstance(value, str):
            # Data paths require named references, so hidden absolute literals
            # cannot escape the reviewed input/output inventory inside lists.
            if Path(value).is_absolute() or PureWindowsPath(value).drive:
                raise ValueError('Use named input, step and output references for paths')
            return value
        raise ValueError('Unsupported workflow parameter value')

    for node in nodes.values():
        node['parameters'] = resolve(node['parameters'], node)
        if node['outputPath'] not in node['parameters']:
            raise ValueError('Declared output must be an explicit GP parameter')
        node['environment'] = checked_environment(root, {**common_environment, **node.get('environment', {})})

    ordered, visiting, finished = [], set(), set()

    def visit(identity):
        if identity in visiting:
            raise ValueError('Workflow dependency cycle')
        if identity in finished:
            return
        visiting.add(identity)
        node = nodes[identity]
        for dependency in nodes:
            if dependency in node['dependencies']:
                visit(dependency)
        visiting.remove(identity)
        finished.add(identity)
        ordered.append({key: node[key] for key in ('id', 'tool', 'parameters', 'outputPath', 'environment')})

    for identity in nodes:
        visit(identity)
    return ordered


def run_workflow(arcpy, root, request):
    source = staged_input(root, request['specPath'])
    spec = json.loads(Path(source).read_text(encoding='utf-8'))
    output = new_output(root, request['outputPath'])
    plan = compile_workflow(root, spec, output)
    installed = set(arcpy.ListTools())
    missing = sorted({step['tool'] for step in plan} - installed)
    if missing:
        raise ValueError('Tools are not installed: ' + ', '.join(missing))
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / 'workflow.json'
    report = {'state': 'running', 'plan': plan, 'steps': [], 'verification_status': 'unverified'}

    def save():
        temporary = output / 'workflow.tmp'
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(report_path)

    save()
    try:
        for step in plan:
            target = Path(step['outputPath'])
            if not any(parent.suffix.lower() == '.gdb' for parent in target.parents):
                target.parent.mkdir(parents=True, exist_ok=True)
            value = run_gp(arcpy, root, step)
            report['steps'].append({'id': step['id'], 'state': 'completed', **value})
            save()
        report['state'] = 'completed'
        save()
    except Exception as exc:
        report.update(state='failed', failedStep=step['id'], error=str(exc),
                      recovery='Inspect completed steps and residual outputs. No steps are replayed automatically.')
        save()
        raise WorkflowFailure(f"Workflow failed at {step['id']}; inspect {report_path}: {exc}", report_path) from exc
    return {'outputs': [str(output)], 'workflowReport': str(report_path), 'steps': report['steps'],
            'verification_status': 'unverified', 'persistence_status': 'outputs_exist_require_content_readback',
            'note': 'Executed installed GP tools as the current user. The JSON workflow is editable; it is not a ModelBuilder .atbx graph. Verify output content separately.'}

"""Shape checks for CodeAct's computational Python subset.

Static AST checks are the first defense. The security boundary is the credential-
free AppContainer compute process, its Windows Job Object, and the separate
typed GIS broker. No audited source is passed to Python's native exec or eval.
"""
import ast


SAFE_MODULES = frozenset(("math", "statistics", "json", "re", "datetime", "itertools", "functools", "collections"))
FORBIDDEN = frozenset((
    "eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "dir", "breakpoint", "input", "memoryview",
))
SHAPES = (
    ast.Module, ast.Import, ast.ImportFrom, ast.alias, ast.Expr, ast.Assign, ast.AugAssign,
    ast.If, ast.For, ast.While, ast.Break, ast.Continue, ast.Pass,
    ast.Name, ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.Subscript, ast.Slice,
    ast.Attribute, ast.Call, ast.keyword, ast.IfExp, ast.JoinedStr, ast.FormattedValue,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.ListComp, ast.SetComp, ast.DictComp,
    ast.GeneratorExp, ast.comprehension, ast.Load, ast.Store,
    ast.operator, ast.unaryop, ast.boolop, ast.cmpop,
)


class AuditError(ValueError):
    pass


def public(name):
    return isinstance(name, str) and not name.startswith("_") and name not in FORBIDDEN


def audit(source):
    """Return an AST whose nodes are understood by the bounded evaluator."""
    try:
        tree = ast.parse(source, filename="<gis-code>", mode="exec")
    except (SyntaxError, ValueError, RecursionError) as error:
        # Do not send source code or reprs from Python diagnostics.
        raise AuditError(f"Invalid Python syntax at line {getattr(error, 'lineno', None) or '?'}") from None
    for index, node in enumerate(ast.walk(tree), 1):
        if index > 12000:
            raise AuditError("Python AST exceeds the CodeAct shape limit")
        reason = None
        if not isinstance(node, SHAPES):
            reason = f"{node.__class__.__name__} is outside the CodeAct subset"
        elif isinstance(node, ast.Import) and any(alias.name not in SAFE_MODULES for alias in node.names):
            reason = "Import is outside the pure computation module allowlist"
        elif isinstance(node, ast.ImportFrom) and (node.level or node.module not in SAFE_MODULES):
            reason = "Import is outside the pure computation module allowlist"
        elif isinstance(node, ast.alias) and (not public(node.name) or node.name == "*" or node.asname and not public(node.asname)):
            reason = "Wildcard or restricted import binding"
        elif isinstance(node, ast.Attribute) and (not public(node.attr) or "__" in node.attr):
            reason = "Restricted attribute"
        elif isinstance(node, ast.Name) and (not public(node.id) or "__" in node.id):
            reason = "Restricted name"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type" and (
                len(node.args) != 1 or node.keywords):
            reason = "Only single-value type inspection is allowed"
        elif isinstance(node, ast.keyword) and (node.arg is None or not public(node.arg)):
            reason = "Dynamic keyword unpacking or restricted keyword"
        elif isinstance(node, ast.Dict) and None in node.keys:
            reason = "Dynamic dictionary unpacking"
        elif isinstance(node, ast.comprehension) and node.is_async:
            reason = "Asynchronous iteration is unavailable"
        elif isinstance(node, ast.Constant) and type(node.value) not in (type(None), bool, int, float, str):
            reason = "Unsupported literal type"
        if reason:
            raise AuditError(f"Line {getattr(node, 'lineno', '?')}: {reason}")
    return tree

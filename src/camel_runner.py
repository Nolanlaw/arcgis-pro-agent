"""Credential-free CodeAct interpreter. All GIS effects go through JSON-RPC."""
import ast
from dataclasses import dataclass
import importlib
import importlib.util
import json
import operator
import os
import sys

from camel_ast_audit import AuditError, audit


class ScriptError(ValueError):
    pass


class BrokerRejected(ScriptError):
    def __init__(self, code):
        self.code = code


@dataclass
class TaintedValue:
    """Conservative data provenance, independent of the value's Python type."""
    value: object
    tainted: bool = False


@dataclass(frozen=True)
class Callable:
    function: object
    mutates: bool = False


@dataclass(frozen=True)
class Namespace:
    name: str


MODULE_MEMBERS = {
    "math": "acos asin atan atan2 ceil cos degrees dist e exp fabs floor fsum gcd hypot inf isclose isfinite log log10 pi radians sin sqrt tan tau trunc",
    "statistics": "mean fmean median median_low median_high mode multimode pstdev pvariance quantiles stdev variance",
    "json": "dumps loads",
    "re": "escape findall split sub subn",
    "datetime": "date datetime time timedelta",
    "itertools": "accumulate chain combinations compress islice pairwise permutations product repeat",
    "functools": "cmp_to_key",  # Cannot be used with arbitrary Python callbacks.
    "collections": "Counter deque",
}
METHODS = {
    str: frozenset("capitalize casefold count endswith find index join lower lstrip partition replace rfind rsplit rstrip split splitlines startswith strip title upper".split()),
    list: frozenset(("count", "index", "append", "extend")),
    tuple: frozenset(("count", "index")),
    dict: frozenset(("get", "items", "keys", "values", "setdefault", "update")),
    set: frozenset(("difference", "intersection", "union", "issubset", "issuperset", "add")),
}
MUTATORS = frozenset(("add", "append", "extend", "setdefault", "update"))
GIS = frozenset(("search_tools", "describe_tool", "verify", "dataset_schema", "read_table_sample", "gp",
                 "record_step", "emit_result"))
BUILTINS = {function.__name__: Callable(function) for function in (
    abs, all, any, bool, dict, divmod, enumerate, float, int, len, list, max, min,
    range, reversed, round, set, sorted, str, sum, tuple, zip,
)}
BUILTINS["type"] = Callable(lambda value: type(value).__name__)
BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.BitOr: operator.or_,
    ast.BitAnd: operator.and_, ast.BitXor: operator.xor, ast.LShift: operator.lshift, ast.RShift: operator.rshift,
}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_, ast.Invert: operator.invert}
COMPARE = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b, ast.Is: operator.is_, ast.IsNot: operator.is_not,
}


def send(message):
    print(json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")), flush=True)


def receive():
    line = sys.stdin.buffer.readline(1024 * 1024 + 1)
    if not line or len(line) > 1024 * 1024:
        raise ScriptError("Invalid or oversized CodeAct RPC frame")
    return json.loads(line)


class Evaluator:
    def __init__(self):
        self.names = {"gis": TaintedValue(Namespace("gis"))}
        self.sequence = 0
        self.control_tainted = False
        self.comprehension_depth = 0

    def rpc(self, method, args, kwargs):
        if self.comprehension_depth:
            raise ScriptError("GIS calls require an explicit statement outside comprehensions")
        self.sequence += 1
        send({"jsonrpc": "2.0", "id": self.sequence, "method": method, "params": {
            "args": [self.wire(arg) for arg in args],
            "kwargs": {key: self.wire(arg) for key, arg in kwargs.items()},
            "controlTainted": self.control_tainted,
        }})
        reply = receive()
        if reply.get("jsonrpc") != "2.0" or reply.get("id") != self.sequence:
            raise ScriptError("Uncorrelated GIS broker response")
        if "error" in reply:
            raise BrokerRejected(reply["error"]["data"]["code"])
        return TaintedValue(reply["result"]["value"], reply["result"]["tainted"])

    @staticmethod
    def wire(argument):
        return {"value": argument.value, "tainted": argument.tainted}

    def run(self, statements):
        for stmt in statements:
            signal = self.statement(stmt)
            if signal:
                return signal
        return None

    def statement(self, stmt):
        if isinstance(stmt, ast.Expr):
            self.expr(stmt.value)
        elif isinstance(stmt, ast.Assign):
            value = self.expr(stmt.value)
            for target in stmt.targets:
                self.assign(target, value)
        elif isinstance(stmt, ast.AugAssign):
            left, right = self.expr(stmt.target), self.expr(stmt.value)
            self.assign(stmt.target, self.apply(BIN[type(stmt.op)], left, right))
        elif isinstance(stmt, ast.If):
            cond = self.expr(stmt.test)
            self.control_tainted |= cond.tainted
            return self.run(stmt.body if cond.value else stmt.orelse)
        elif isinstance(stmt, (ast.For, ast.While)):
            if isinstance(stmt, ast.For):
                driving = self.expr(stmt.iter)
                self.control_tainted |= driving.tainted
                for item in driving.value:
                    self.assign(stmt.target, TaintedValue(item, driving.tainted))
                    if self.run(stmt.body) == "break":
                        return None
            else:
                while True:
                    cond = self.expr(stmt.test)
                    self.control_tainted |= cond.tainted
                    if not cond.value:
                        break
                    if self.run(stmt.body) == "break":
                        return None
            return self.run(stmt.orelse)
        elif isinstance(stmt, ast.Break):
            return "break"
        elif isinstance(stmt, ast.Continue):
            return "continue"
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                self.bind(alias.asname or alias.name, TaintedValue(Namespace(alias.name)))
        elif isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                self.bind(alias.asname or alias.name, self.member(TaintedValue(Namespace(stmt.module)), alias.name))
        elif not isinstance(stmt, ast.Pass):
            raise ScriptError("Unsupported Python statement")
        return None

    def bind(self, name, value):
        if name == "gis":
            raise ScriptError("The GIS proxy binding is reserved")
        self.names[name] = value

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            self.bind(target.id, value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = list(value.value)
            if len(items) != len(target.elts):
                raise ScriptError("Unpacking requires the same number of items and targets")
            for subtarget, item in zip(target.elts, items):
                self.assign(subtarget, TaintedValue(item, value.tainted))
        elif isinstance(target, ast.Subscript):
            obj, key = self.expr(target.value), self.expr(target.slice)
            self.contaminate(obj, key, value)
            obj.value[key.value] = value.value
        else:
            raise ScriptError("Only names, unpacking and subscripts are assignment targets")

    def contaminate(self, receiver, *inputs):
        # Aliases to raw containers (including nested lists) may have escaped
        # earlier wrappers. Sticky control provenance prevents alias laundering.
        self.control_tainted |= receiver.tainted or any(item.tainted for item in inputs)
        receiver.tainted |= self.control_tainted

    @staticmethod
    def apply(function, *args, **kwargs):
        value = function(*(arg.value for arg in args), **{key: arg.value for key, arg in kwargs.items()})
        return TaintedValue(value, any(arg.tainted for arg in (*args, *kwargs.values())))

    def member(self, receiver, name):
        obj = receiver.value
        if isinstance(obj, Namespace):
            if obj.name == "gis" and name in GIS:
                return TaintedValue((obj, name), receiver.tainted)
            if name in MODULE_MEMBERS.get(obj.name, "").split():
                member = getattr(importlib.import_module(obj.name), name)
                return TaintedValue(Callable(member) if callable(member) else member, receiver.tainted)
        if name in METHODS.get(type(obj), ()):
            return TaintedValue(Callable(getattr(obj, name), name in MUTATORS), receiver.tainted)
        raise ScriptError("Member is unavailable in the computational subset")

    def expr(self, node):
        if isinstance(node, ast.Constant):
            return TaintedValue(node.value)
        if isinstance(node, ast.Name):
            if node.id in self.names:
                return self.names[node.id]
            if node.id in BUILTINS:
                return TaintedValue(BUILTINS[node.id])
            raise ScriptError("Unknown name in CodeAct script")
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            constructor = {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)]
            return self.apply(lambda *items: constructor(items), *(self.expr(item) for item in node.elts))
        if isinstance(node, ast.Dict):
            pairs = [(self.expr(key), self.expr(value)) for key, value in zip(node.keys, node.values)]
            return TaintedValue({key.value: value.value for key, value in pairs},
                                any(key.tainted or value.tainted for key, value in pairs))
        if isinstance(node, ast.Subscript):
            return self.apply(operator.getitem, self.expr(node.value), self.expr(node.slice))
        if isinstance(node, ast.Slice):
            return self.apply(slice, *(self.expr(part) if part else TaintedValue(None)
                                       for part in (node.lower, node.upper, node.step)))
        if isinstance(node, ast.Attribute):
            return self.member(self.expr(node.value), node.attr)
        if isinstance(node, ast.BinOp):
            return self.apply(BIN[type(node.op)], self.expr(node.left), self.expr(node.right))
        if isinstance(node, ast.UnaryOp):
            return self.apply(UNARY[type(node.op)], self.expr(node.operand))
        if isinstance(node, ast.BoolOp):
            tainted = False
            for operand in node.values:
                value = self.expr(operand)
                tainted |= value.tainted
                if bool(value.value) == isinstance(node.op, ast.Or):
                    break
                if value.tainted:
                    self.control_tainted = True
            return TaintedValue(value.value, tainted)
        if isinstance(node, ast.Compare):
            left = self.expr(node.left)
            tainted = left.tainted
            for op, comparand in zip(node.ops, node.comparators):
                right = self.expr(comparand)
                tainted |= right.tainted
                if not COMPARE[type(op)](left.value, right.value):
                    return TaintedValue(False, tainted)
                left = right
                if tainted and len(node.ops) > 1:
                    self.control_tainted = True
            return TaintedValue(True, tainted)
        if isinstance(node, ast.IfExp):
            cond = self.expr(node.test)
            if cond.tainted:
                self.control_tainted = True
            value = self.expr(node.body if cond.value else node.orelse)
            return TaintedValue(value.value, value.tainted or cond.tainted)
        if isinstance(node, ast.JoinedStr):
            return self.apply(lambda *items: "".join(items), *(self.expr(item) for item in node.values))
        if isinstance(node, ast.FormattedValue):
            value = self.expr(node.value)
            spec = self.expr(node.format_spec) if node.format_spec else TaintedValue("")
            convert = {-1: lambda item: item, 97: ascii, 114: repr, 115: str}[node.conversion]
            return self.apply(lambda item, fmt: format(convert(item), fmt), value, spec)
        if isinstance(node, ast.Call):
            called = self.expr(node.func)
            args = [self.expr(arg) for arg in node.args]
            kwargs = {kw.arg: self.expr(kw.value) for kw in node.keywords}
            if isinstance(called.value, tuple) and len(called.value) == 2 and called.value[0] == Namespace("gis"):
                self.control_tainted |= called.tainted
                return self.rpc(called.value[1], args, kwargs)
            if not isinstance(called.value, Callable):
                raise ScriptError("Callable is unavailable in the computational subset")
            function = called.value
            if function.mutates:
                if self.comprehension_depth:
                    raise ScriptError("Mutation is unavailable inside comprehensions")
                # This covers method aliases and any wrappers sharing the object.
                self.contaminate(called, *args, *kwargs.values())
            result = self.apply(function.function, *args, **kwargs)
            result.tainted |= called.tainted
            return result
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return self.comprehend(node)
        raise ScriptError("Unsupported Python expression")

    def comprehend(self, node):
        previous_names, previous_control = self.names, self.control_tainted
        self.names = self.names.copy()
        self.comprehension_depth += 1
        dictionary = isinstance(node, ast.DictComp)
        items = []
        tainted = False

        def expand(index):
            nonlocal tainted
            if index == len(node.generators):
                if dictionary:
                    key, value = self.expr(node.key), self.expr(node.value)
                    items.append((key.value, value.value))
                    tainted |= key.tainted
                else:
                    value = self.expr(node.elt)
                    items.append(value.value)
                tainted |= value.tainted
                return
            clause = node.generators[index]
            iterator = self.expr(clause.iter)
            tainted |= iterator.tainted
            for item in iterator.value:
                self.assign(clause.target, TaintedValue(item, iterator.tainted))
                for condition in clause.ifs:
                    observed = self.expr(condition)
                    tainted |= observed.tainted
                    if not observed.value:
                        break
                else:
                    expand(index + 1)

        try:
            expand(0)
            value = dict(items) if dictionary else set(items) if isinstance(node, ast.SetComp) else items
            return TaintedValue(value, tainted or self.control_tainted)
        finally:
            self.comprehension_depth -= 1
            self.control_tainted, self.names = previous_control, previous_names


def main():
    send({"ready": {"pid": os.getpid(), "environmentKeys": sorted(os.environ),
                    "arcpyLoaded": "arcpy" in sys.modules, "arcpyAvailable": importlib.util.find_spec("arcpy") is not None,
                    "socketExtensionAvailable": importlib.util.find_spec("_socket") is not None}})
    try:
        incoming = receive()
        tree = audit(incoming["code"])
        if Evaluator().run(tree.body):
            raise ScriptError("Loop control used outside a loop")
        send({"done": True})
    except AuditError as error:
        send({"done": False, "code": "CAMEL_AST_REJECTED", "message": str(error)})
    except BrokerRejected as error:
        send({"done": False, "code": error.code})
    except (ArithmeticError, KeyError, LookupError, RecursionError, TypeError, ValueError, OverflowError) as error:
        # Builtin exceptions can include source data such as a failed conversion.
        message = str(error) if isinstance(error, ScriptError) else type(error).__name__
        send({"done": False, "code": "CAMEL_SCRIPT_ERROR", "message": message})


if __name__ == "__main__":
    main()

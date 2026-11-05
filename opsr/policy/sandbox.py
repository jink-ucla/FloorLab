"""Policy sandbox: validation and isolated loading of policy programs."""
import ast
import builtins


ALLOWED_IMPORTS = frozenset({
    "math",
    "heapq",
    "collections",
    "itertools",
    "functools",
    "statistics",
    "bisect",
    "operator",
})

FORBIDDEN_NAMES = frozenset({
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "__import__",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "memoryview",
    "super",
    "type",
    "object",
    "attrgetter",
    "methodcaller",
})

FORBIDDEN_ATTRS = frozenset({
    "attrgetter",
    "methodcaller",
    "gi_frame",
    "gi_code",
    "gi_yieldfrom",
    "cr_frame",
    "cr_code",
    "ag_frame",
    "ag_code",
    "f_back",
    "f_globals",
    "f_locals",
    "f_builtins",
    "f_code",
    "tb_frame",
    "tb_next",
})

_MAX_SOURCE_CHARS = 40000


class PolicyError(Exception):
    """Raised when a policy program fails validation or loading."""


def _noop_print(*args, **kwargs):
    return None


def _make_safe_builtins():
    safe = {}
    for name in (
        "abs", "all", "any", "bool", "callable", "dict", "divmod",
        "enumerate", "filter", "float", "frozenset", "int", "isinstance",
        "iter", "len", "list", "map", "max", "min", "next", "pow",
        "range", "repr", "reversed", "round", "set", "slice", "sorted",
        "str", "sum", "tuple", "zip",
    ):
        safe[name] = getattr(builtins, name)
    safe["__build_class__"] = builtins.__build_class__
    safe["print"] = _noop_print
    for name in (
        "Exception", "ArithmeticError", "AssertionError", "AttributeError",
        "IndexError", "KeyError", "LookupError", "RuntimeError",
        "StopIteration", "TypeError", "ValueError", "ZeroDivisionError",
    ):
        safe[name] = getattr(builtins, name)
    return safe


SAFE_BUILTINS = _make_safe_builtins()


def validate_source(src: str) -> list:
    """Validate policy source; return a list of problem strings (empty = valid)."""
    problems: list = []
    if not isinstance(src, str):
        return ["source must be a string"]
    if len(src) > _MAX_SOURCE_CHARS:
        problems.append(
            "source exceeds 40000 characters (%d)" % len(src)
        )
        return problems
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return ["syntax error: %s" % exc]
    # Top-level decide with exactly one positional parameter.
    decides = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "decide"]
    if len(decides) == 0:
        problems.append("missing top-level 'decide' function")
    elif len(decides) > 1:
        problems.append("multiple top-level 'decide' definitions")
    else:
        node = decides[0]
        n_pos = len(node.args.posonlyargs) + len(node.args.args)
        if n_pos != 1:
            problems.append("decide must take exactly one positional parameter")
        elif node.args.vararg is not None:
            problems.append("decide must not take *args")
    # Imports.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top not in ALLOWED_IMPORTS:
                    problems.append("forbidden import: %s" % alias.name)
                for bind in (alias.asname, alias.name.split(".")[-1]):
                    if bind is not None and bind in FORBIDDEN_NAMES:
                        problems.append("forbidden name: %s" % bind)
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                problems.append("forbidden relative import")
            elif node.module is None:
                problems.append("forbidden import: unknown module")
            else:
                top = node.module.split(".")[0]
                if top not in ALLOWED_IMPORTS:
                    problems.append("forbidden import: %s" % node.module)
            for alias in node.names:
                if alias.name in FORBIDDEN_NAMES:
                    problems.append("forbidden name: %s" % alias.name)
                if alias.asname is not None and alias.asname in FORBIDDEN_NAMES:
                    problems.append("forbidden name: %s" % alias.asname)
    # Forbidden names, dunder names, dunder/private attribute access.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                problems.append("forbidden name: %s" % node.id)
            elif node.id.startswith("__"):
                problems.append("forbidden dunder name: %s" % node.id)
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                problems.append("forbidden attribute access: %s" % node.attr)
            elif node.attr in FORBIDDEN_ATTRS:
                problems.append("forbidden attribute access: %s" % node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in FORBIDDEN_NAMES:
                problems.append("forbidden name: %s" % node.name)
            elif node.name.startswith("__"):
                problems.append("forbidden dunder name: %s" % node.name)
        elif isinstance(node, ast.arg):
            if node.arg in FORBIDDEN_NAMES:
                problems.append("forbidden name: %s" % node.arg)
            elif node.arg.startswith("__"):
                problems.append("forbidden dunder name: %s" % node.arg)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, str) and "__" in node.value:
                problems.append("forbidden string constant containing '__'")
    return problems


def load_policy(src: str):
    """Validate and exec policy source in a fresh namespace; return decide."""
    problems = validate_source(src)
    if problems:
        raise PolicyError("invalid program: " + "; ".join(problems))
    real_import = builtins.__import__

    def restricted_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level != 0:
            raise ImportError("relative imports are not allowed")
        top = name.split(".")[0]
        if top not in ALLOWED_IMPORTS:
            raise ImportError("import of '%s' is not allowed" % name)
        return real_import(name, globals, locals, fromlist, level)

    builtins_dict = dict(SAFE_BUILTINS)
    builtins_dict["__import__"] = restricted_import
    namespace: dict = {"__builtins__": builtins_dict, "__name__": "policy"}
    try:
        exec(src, namespace)
    except Exception as exc:
        raise PolicyError("invalid program: exec failed: %s: %s" % (exc.__class__.__name__, exc))
    decide = namespace.get("decide")
    if not callable(decide):
        raise PolicyError("invalid program: missing top-level 'decide' function")
    return decide

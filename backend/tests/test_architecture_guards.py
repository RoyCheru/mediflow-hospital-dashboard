"""Architecture guards for the fix batch 1 invariants."""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"


def _function_name(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name
    return None


def _walk_with_functions(tree):
    """Yield (node, tuple_of_enclosing_function_names)."""

    def visit(node, parents):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node, parents + (node.name,)
            for child in ast.iter_child_nodes(node):
                yield from visit(child, parents + (node.name,))
        else:
            yield node, parents
            for child in ast.iter_child_nodes(node):
                yield from visit(child, parents)

    yield from visit(tree, ())


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def test_lab_critical_alert_is_constructed_only_by_open_critical_alert():
    sites = {}
    release_calls = set()
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text())
        rel = path.relative_to(BACKEND).as_posix()
        for node, parents in _walk_with_functions(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "LabCriticalAlert":
                    owner = next((name for name in reversed(parents) if name), "<module>")
                    sites.setdefault((rel, owner), 0)
                    sites[(rel, owner)] += 1
                if rel == "app/lab/results.py" and node.func.id == "open_critical_alert":
                    owner = next(
                        (name for name in reversed(parents) if name),
                        "<module>",
                    )
                    if owner == "_release":
                        release_calls.add(owner)
    assert sites == {("app/lab/alert_lifecycle.py", "open_critical_alert"): 1}
    assert release_calls == {"_release"}

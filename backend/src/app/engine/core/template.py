"""Functional Core: pure template interpolation and safe condition evaluation."""

from __future__ import annotations

import ast
import json
import operator
import re
from collections.abc import Callable
from typing import Any, cast

_EXPR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-]+)\s*\}\}")
_WHOLE_EXPR_PATTERN = re.compile(r"^\{\{\s*([a-zA-Z0-9_.\-]+)\s*\}\}$")


def lookup_path(path: str, context: dict[str, Any]) -> Any:
    parts = path.split(".")
    current: Any = context
    for part in parts:
        if isinstance(current, dict):
            mapping = cast(dict[str, Any], current)
            if part not in mapping:
                return None
            current = mapping[part]
        elif isinstance(current, list) and part.isdigit():
            seq = cast(list[Any], current)
            idx = int(part)
            if 0 <= idx < len(seq):
                current = seq[idx]
            else:
                return None
        else:
            return None
    return current


def render_string(text: str, context: dict[str, Any]) -> Any:
    """Resolve {{ path.to.value }} templates.

    If the entire string is a single template expression, preserve its original type
    (e.g. dict/list/int) instead of forcing string conversion.
    """
    whole_match = _WHOLE_EXPR_PATTERN.match(text.strip())
    if whole_match:
        return lookup_path(whole_match.group(1), context)

    def _replace(match: re.Match[str]) -> str:
        val = lookup_path(match.group(1), context)
        if val is None:
            return ""
        if isinstance(val, (dict, list)):
            return json.dumps(val, ensure_ascii=False)
        return str(val)

    return _EXPR_PATTERN.sub(_replace, text)


def render_value(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return render_string(value, context)
    if isinstance(value, list):
        seq = cast(list[Any], value)
        return [render_value(item, context) for item in seq]
    if isinstance(value, dict):
        mapping = cast(dict[str, Any], value)
        return {str(k): render_value(v, context) for k, v in mapping.items()}
    return value


_CMP_OPS: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def evaluate_condition(expression: str, context: dict[str, Any]) -> bool:
    """Evaluate a restricted boolean expression safely via AST (no eval())."""
    rendered = _EXPR_PATTERN.sub(
        lambda m: repr(lookup_path(m.group(1), context)),
        expression,
    )
    tree = ast.parse(rendered, mode="eval")
    return bool(_eval_ast(tree.body))


def _eval_ast(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List):
        return [_eval_ast(el) for el in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_ast(el) for el in node.elts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not bool(_eval_ast(node.operand))
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(_eval_ast(v)) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(bool(_eval_ast(v)) for v in node.values)
    if isinstance(node, ast.Compare):
        left = _eval_ast(node.left)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            op_fn = _CMP_OPS.get(type(op))
            if op_fn is None:
                raise ValueError(f"Unsupported comparison operator: {type(op).__name__}")
            right = _eval_ast(comparator)
            if not op_fn(left, right):
                return False
            left = right
        return True
    raise ValueError(f"Unsupported expression construct: {type(node).__name__}")

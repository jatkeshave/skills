#!/usr/bin/env python3
"""Compute function cognitive complexity, nesting depth, and structural code smells.

Stdlib-only Python 3.12+ CLI bundled with skills/code-quality.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

PYTHON_EXTENSIONS: frozenset[str] = frozenset({".py"})
BRACE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".h",
        ".hh",
        ".hpp",
        ".go",
        ".rs",
        ".java",
    }
)
ASI_EXTENSIONS: frozenset[str] = frozenset(
    {".go", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
)
SUPPORTED_EXTENSIONS: frozenset[str] = PYTHON_EXTENSIONS | BRACE_EXTENSIONS

IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
        "_site",
        ".worktrees",
        "vendor",
    }
)

BRACE_NON_FN_KEYWORDS: frozenset[str] = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "catch",
        "match",
        "else",
        "struct",
        "class",
        "namespace",
        "interface",
        "enum",
        "try",
        "do",
        "finally",
        "return",
        "sizeof",
        "typeof",
        "delete",
        "new",
        "throw",
        "case",
        "loop",
        "select",
        "synchronized",
        "unsafe",
        "where",
    }
)

BRACE_CONTROL_STOP_KEYWORDS: frozenset[str] = frozenset(
    {"if", "for", "while", "do", "switch", "match", "try", "else", "loop", "catch"}
)

BRACE_DECL_MODIFIERS: frozenset[str] = frozenset(
    {
        "export",
        "default",
        "async",
        "const",
        "let",
        "var",
        "pub",
        "public",
        "private",
        "protected",
        "static",
        "inline",
        "virtual",
        "constexpr",
        "extern",
        "unsafe",
        "final",
        "abstract",
        "synchronized",
    }
)

ASI_CONTINUATION_PREV: frozenset[str] = frozenset(
    {
        ",",
        ".",
        "?.",
        "??",
        "&&",
        "||",
        "=",
        "=>",
        "->",
        ":",
        "::",
        "+",
        "-",
        "*",
        "/",
        "%",
        "&",
        "|",
        "^",
        "!",
        "<",
        ">",
        "<=",
        ">=",
        "==",
        "!=",
        "?",
        "(",
        "[",
        "{",
        "export",
        "default",
        "async",
        "pub",
        "public",
        "private",
        "protected",
        "static",
        "inline",
        "virtual",
        "const",
        "let",
        "var",
        "function",
        "func",
        "fn",
        "class",
        "struct",
        "impl",
        "throw",
        "new",
        "typeof",
        "delete",
        "else",
    }
)

ASI_CONTINUATION_NEXT: frozenset[str] = frozenset(
    {
        ".",
        "?.",
        "??",
        "&&",
        "||",
        "=",
        "=>",
        "->",
        ":",
        ",",
        "?",
        ")",
        "]",
        "{",
        "}",
        "extends",
        "implements",
        "where",
        "throws",
        "else",
        "while",
        "|",
        "&",
    }
)

BRACE_TOKEN_RE = re.compile(
    r"""
    \?\?|\?\.|&&|\|\||=>|->|::|==|!=|<=|>=|\.\.\.
    |[A-Za-z_$~][A-Za-z0-9_$]*
    |[0-9][A-Za-z0-9_.]*
    |[(){}\[\];,?!=:<>.*&|^/+%@\#-]
    """,
    re.VERBOSE,
)

IDENT_RE = re.compile(r"^[A-Za-z_$~][A-Za-z0-9_$]*$")
RUST_CHAR_RE = re.compile(r"^'(?:\\[^'\n]{1,10}|[^'\\\n])'")

_PYTHON_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass(frozen=True)
class FunctionMetric:
    file: str
    qualname: str
    line: int
    end_line: int
    engine: str
    cognitive_complexity: int
    max_nesting: int
    param_count: int
    params: list[str]
    is_passthrough: bool
    passthrough_target: str | None
    catch_swallow_lines: list[int]


@dataclass(frozen=True)
class ParameterClump:
    params: list[str]
    occurrences: int
    locations: list[str]


@dataclass(frozen=True)
class MetricsReport:
    files_scanned: int
    max_cognitive_limit: int | None
    threshold_exceeded: bool
    parse_errors: list[str]
    functions: list[FunctionMetric]
    passthrough_wrappers: list[FunctionMetric]
    catch_swallows: list[FunctionMetric]
    parameter_clumps: list[ParameterClump]


# ---------------------------------------------------------------------------
# 1. Python AST Exact Analyzer
# ---------------------------------------------------------------------------


def _is_staticmethod_decorator(dec: ast.expr) -> bool:
    if isinstance(dec, ast.Name):
        return dec.id == "staticmethod"
    return isinstance(dec, ast.Attribute) and dec.attr == "staticmethod"


def _extract_python_params(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    is_method: bool,
) -> list[str]:
    positional = [a.arg for a in fn_node.args.posonlyargs] + [
        a.arg for a in fn_node.args.args
    ]
    is_static = any(_is_staticmethod_decorator(d) for d in fn_node.decorator_list)
    if is_method and not is_static and positional and positional[0] in {"self", "cls"}:
        positional = positional[1:]

    names = list(positional)
    if fn_node.args.vararg is not None:
        names.append(fn_node.args.vararg.arg)
    names.extend(a.arg for a in fn_node.args.kwonlyargs)
    if fn_node.args.kwarg is not None:
        names.append(fn_node.args.kwarg.arg)
    return names


def _flatten_same_boolop(node: ast.BoolOp) -> list[ast.expr]:
    op_type = type(node.op)
    flattened: list[ast.expr] = []
    stack: list[ast.expr] = list(reversed(node.values))
    while stack:
        current = stack.pop()
        if isinstance(current, ast.BoolOp) and type(current.op) is op_type:
            stack.extend(reversed(current.values))
        else:
            flattened.append(current)
    return flattened


def _is_direct_recursive_call(func_expr: ast.expr, fn_name: str) -> bool:
    if isinstance(func_expr, ast.Name) and func_expr.id == fn_name:
        return True
    return (
        isinstance(func_expr, ast.Attribute)
        and func_expr.attr == fn_name
        and isinstance(func_expr.value, ast.Name)
        and func_expr.value.id in {"self", "cls"}
    )


class _PythonCognitiveAnalyzer:
    """Compute Sonar-style cognitive complexity and max control-flow nesting."""

    def __init__(self, fn_name: str, initial_nesting: int) -> None:
        self.fn_name = fn_name
        self.initial_nesting = initial_nesting
        self.complexity = 0
        self.max_nesting = 0
        self.has_direct_recursion = False

    def _record_depth(self, depth: int) -> None:
        self.max_nesting = max(self.max_nesting, depth)

    def _visit_stmts(self, stmts: list[ast.stmt], nesting: int) -> None:
        for stmt in stmts:
            self._visit(stmt, nesting)

    def visit_body(self, stmts: list[ast.stmt]) -> tuple[int, int]:
        self._visit_stmts(stmts, self.initial_nesting)
        total = self.complexity + (1 if self.has_direct_recursion else 0)
        return total, self.max_nesting

    def _visit_if(self, node: ast.If, nesting: int, *, is_elif: bool = False) -> None:
        self.complexity += 1 if is_elif else (1 + nesting)
        body_nesting = nesting + 1
        self._record_depth(body_nesting)
        self._visit(node.test, nesting)
        self._visit_stmts(node.body, body_nesting)

        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            self._visit_if(node.orelse[0], nesting, is_elif=True)
        elif node.orelse:
            self.complexity += 1
            self._record_depth(body_nesting)
            self._visit_stmts(node.orelse, body_nesting)

    def _visit_loop(
        self, node: ast.For | ast.AsyncFor | ast.While, nesting: int
    ) -> None:
        self.complexity += 1 + nesting
        body_nesting = nesting + 1
        self._record_depth(body_nesting)

        if isinstance(node, ast.While):
            self._visit(node.test, nesting)
        else:
            self._visit(node.target, nesting)
            self._visit(node.iter, nesting)

        self._visit_stmts(node.body, body_nesting)
        if node.orelse:
            self.complexity += 1
            self._record_depth(body_nesting)
            self._visit_stmts(node.orelse, body_nesting)

    def _visit_try(self, node: ast.Try | ast.TryStar, nesting: int) -> None:
        self._visit_stmts(node.body, nesting)
        for handler in node.handlers:
            self.complexity += 1 + nesting
            handler_nesting = nesting + 1
            self._record_depth(handler_nesting)
            if handler.type is not None:
                self._visit(handler.type, nesting)
            self._visit_stmts(handler.body, handler_nesting)
        if node.orelse:
            self.complexity += 1
            self._record_depth(nesting + 1)
            self._visit_stmts(node.orelse, nesting + 1)
        self._visit_stmts(node.finalbody, nesting)

    def _visit_match(self, node: ast.Match, nesting: int) -> None:
        self.complexity += 1 + nesting
        case_nesting = nesting + 1
        self._record_depth(case_nesting)
        self._visit(node.subject, nesting)
        for case in node.cases:
            if case.guard is not None:
                self._visit(case.guard, case_nesting)
            self._visit_stmts(case.body, case_nesting)

    def _visit_ifexp(self, node: ast.IfExp, nesting: int) -> None:
        self.complexity += 1 + nesting
        inner = nesting + 1
        self._record_depth(inner)
        self._visit(node.test, inner)
        self._visit(node.body, inner)
        self._visit(node.orelse, inner)

    def _visit_comprehension(
        self,
        node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
        nesting: int,
    ) -> None:
        for gen in node.generators:
            self._visit(gen.target, nesting)
            self._visit(gen.iter, nesting)
            for if_clause in gen.ifs:
                self.complexity += 1 + nesting
                self._record_depth(nesting + 1)
                self._visit(if_clause, nesting + 1)

        if isinstance(node, ast.DictComp):
            self._visit(node.key, nesting)
            self._visit(node.value, nesting)
        else:
            self._visit(node.elt, nesting)

    def _visit_lambda(self, node: ast.Lambda, nesting: int) -> None:
        for default in node.args.defaults:
            self._visit(default, nesting)
        for kw_def in node.args.kw_defaults:
            if kw_def is not None:
                self._visit(kw_def, nesting)
        self._visit(node.body, nesting + 1)

    def _visit_boolop(self, node: ast.BoolOp, nesting: int) -> None:
        self.complexity += 1
        for operand in _flatten_same_boolop(node):
            self._visit(operand, nesting)

    def _visit(self, node: ast.AST, nesting: int) -> None:
        if isinstance(node, _PYTHON_SCOPE_NODES):
            return
        handler = _PYTHON_AST_DISPATCH.get(type(node))
        if handler is not None:
            handler(self, node, nesting)
            return
        if isinstance(node, ast.Call) and _is_direct_recursive_call(
            node.func, self.fn_name
        ):
            self.has_direct_recursion = True
        for child in ast.iter_child_nodes(node):
            self._visit(child, nesting)


_AstHandler = Callable[[_PythonCognitiveAnalyzer, ast.AST, int], None]

_PYTHON_AST_DISPATCH: dict[type[ast.AST], _AstHandler] = {
    ast.If: lambda self, n, d: self._visit_if(n, d),  # type: ignore[arg-type]
    ast.For: lambda self, n, d: self._visit_loop(n, d),  # type: ignore[arg-type]
    ast.AsyncFor: lambda self, n, d: self._visit_loop(n, d),  # type: ignore[arg-type]
    ast.While: lambda self, n, d: self._visit_loop(n, d),  # type: ignore[arg-type]
    ast.Try: lambda self, n, d: self._visit_try(n, d),  # type: ignore[arg-type]
    ast.TryStar: lambda self, n, d: self._visit_try(n, d),  # type: ignore[arg-type]
    ast.Match: lambda self, n, d: self._visit_match(n, d),  # type: ignore[arg-type]
    ast.IfExp: lambda self, n, d: self._visit_ifexp(n, d),  # type: ignore[arg-type]
    ast.ListComp: lambda self, n, d: self._visit_comprehension(n, d),  # type: ignore[arg-type]
    ast.SetComp: lambda self, n, d: self._visit_comprehension(n, d),  # type: ignore[arg-type]
    ast.DictComp: lambda self, n, d: self._visit_comprehension(n, d),  # type: ignore[arg-type]
    ast.GeneratorExp: lambda self, n, d: self._visit_comprehension(n, d),  # type: ignore[arg-type]
    ast.Lambda: lambda self, n, d: self._visit_lambda(n, d),  # type: ignore[arg-type]
    ast.BoolOp: lambda self, n, d: self._visit_boolop(n, d),  # type: ignore[arg-type]
}


def _is_super_init_call(call_node: ast.Call) -> bool:
    func = call_node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def _is_simple_call_value(expr: ast.expr) -> bool:
    if isinstance(expr, (ast.Name, ast.Constant)):
        return True
    return isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name)


def _strip_leading_docstring(stmts: list[ast.stmt]) -> list[ast.stmt]:
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        return stmts[1:]
    return stmts


def _extract_single_call_expr(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> ast.Call | None:
    stmts = _strip_leading_docstring(list(fn_node.body))
    if len(stmts) != 1:
        return None

    only = stmts[0]
    if isinstance(only, ast.Return) and only.value is not None:
        expr: ast.expr = only.value
    elif isinstance(only, ast.Expr):
        expr = only.value
    else:
        return None

    while isinstance(expr, ast.Await):
        expr = expr.value

    if not isinstance(expr, ast.Call):
        return None
    if fn_node.name == "__init__" and _is_super_init_call(expr):
        return None
    return expr


def _collect_forwarded_positional(
    args: list[ast.expr], param_set: set[str]
) -> set[str] | None:
    forwarded: set[str] = set()
    for arg in args:
        if isinstance(arg, ast.Name):
            if arg.id in param_set:
                forwarded.add(arg.id)
        elif isinstance(arg, ast.Starred) and isinstance(arg.value, ast.Name):
            if arg.value.id in param_set:
                forwarded.add(arg.value.id)
        elif not _is_simple_call_value(arg):
            return None
    return forwarded


def _collect_forwarded_keywords(
    keywords: list[ast.keyword], param_set: set[str]
) -> set[str] | None:
    forwarded: set[str] = set()
    for kw in keywords:
        if kw.arg is None:
            if not isinstance(kw.value, ast.Name):
                return None
            if kw.value.id in param_set:
                forwarded.add(kw.value.id)
        elif isinstance(kw.value, ast.Name) and kw.value.id in param_set:
            forwarded.add(kw.value.id)
        elif not _is_simple_call_value(kw.value):
            return None
    return forwarded


def _detect_passthrough(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    params: list[str],
    cognitive_complexity: int,
    max_nesting: int,
) -> tuple[bool, str | None]:
    if len(params) < 2 or cognitive_complexity != 0 or max_nesting != 0:
        return False, None

    call_expr = _extract_single_call_expr(fn_node)
    if call_expr is None:
        return False, None

    param_set = set(params)
    pos_fwd = _collect_forwarded_positional(call_expr.args, param_set)
    if pos_fwd is None:
        return False, None
    kw_fwd = _collect_forwarded_keywords(call_expr.keywords, param_set)
    if kw_fwd is None:
        return False, None

    forwarded = pos_fwd | kw_fwd
    if len(forwarded) >= 2 and len(forwarded) * 5 >= len(params) * 4:
        return True, ast.unparse(call_expr.func)
    return False, None


def _is_broad_exception_type(exc_type: ast.expr | None) -> bool:
    if exc_type is None:
        return True
    if isinstance(exc_type, ast.Name):
        return exc_type.id in {"Exception", "BaseException"}
    if isinstance(exc_type, ast.Attribute):
        return (
            isinstance(exc_type.value, ast.Name)
            and exc_type.value.id == "builtins"
            and exc_type.attr in {"Exception", "BaseException"}
        )
    if isinstance(exc_type, ast.Tuple):
        return any(_is_broad_exception_type(elt) for elt in exc_type.elts)
    return False


def _is_swallow_constant(const: object) -> bool:
    if const is None:
        return True
    if isinstance(const, bool):
        return const is True
    if isinstance(const, str):
        return len(const) > 0
    return isinstance(const, (int, float, complex))


def _is_signed_numeric_literal(val: ast.expr) -> bool:
    return (
        isinstance(val, ast.UnaryOp)
        and isinstance(val.op, (ast.UAdd, ast.USub))
        and isinstance(val.operand, ast.Constant)
        and not isinstance(val.operand.value, bool)
        and isinstance(val.operand.value, (int, float, complex))
    )


def _is_truthy_ok_dict(val: ast.Dict) -> bool:
    if len(val.keys) == 0:
        return True
    for key, item_val in zip(val.keys, val.values, strict=False):
        if (
            isinstance(key, ast.Constant)
            and key.value in {"ok", "success"}
            and isinstance(item_val, ast.Constant)
            and item_val.value is True
        ):
            return True
    return False


def _is_swallow_return_value(val: ast.expr | None) -> bool:
    if val is None:
        return True
    if isinstance(val, ast.Constant):
        return _is_swallow_constant(val.value)
    if _is_signed_numeric_literal(val):
        return True
    if isinstance(val, ast.List):
        return len(val.elts) == 0
    if isinstance(val, ast.Dict):
        return _is_truthy_ok_dict(val)
    return False


def _iter_own_nodes(stmts: list[ast.stmt]) -> list[ast.AST]:
    collected: list[ast.AST] = []
    stack: list[ast.AST] = list(reversed(stmts))
    while stack:
        current = stack.pop()
        if isinstance(current, _PYTHON_SCOPE_NODES):
            continue
        collected.append(current)
        stack.extend(reversed(list(ast.iter_child_nodes(current))))
    return collected


def _is_swallow_handler(handler: ast.ExceptHandler) -> bool:
    if not _is_broad_exception_type(handler.type):
        return False
    handler_nodes = _iter_own_nodes(handler.body)
    if any(isinstance(n, ast.Raise) for n in handler_nodes):
        return False
    returns = [n for n in handler_nodes if isinstance(n, ast.Return)]
    return not returns or any(_is_swallow_return_value(r.value) for r in returns)


def _detect_catch_swallow_lines(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[int]:
    return sorted(
        node.lineno
        for node in _iter_own_nodes(fn_node.body)
        if isinstance(node, ast.ExceptHandler) and _is_swallow_handler(node)
    )


def _build_python_function_metric(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    qualname: str,
    *,
    in_class: bool,
    in_function: bool,
) -> FunctionMetric:
    params = _extract_python_params(node, is_method=in_class)
    initial_nesting = 1 if in_function else 0
    analyzer = _PythonCognitiveAnalyzer(node.name, initial_nesting)
    complexity, max_nesting = analyzer.visit_body(node.body)
    is_pt, pt_target = _detect_passthrough(node, params, complexity, max_nesting)
    swallows = _detect_catch_swallow_lines(node)
    return FunctionMetric(
        file=rel_path,
        qualname=qualname,
        line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        engine="python-ast",
        cognitive_complexity=complexity,
        max_nesting=max_nesting,
        param_count=len(params),
        params=params,
        is_passthrough=is_pt,
        passthrough_target=pt_target,
        catch_swallow_lines=swallows,
    )


def _collect_python_functions(
    nodes: list[ast.AST],
    rel_path: str,
    qual_parts: tuple[str, ...],
    *,
    in_class: bool,
    in_function: bool,
    results: list[FunctionMetric],
) -> None:
    for node in nodes:
        if isinstance(node, ast.ClassDef):
            _collect_python_functions(
                list(node.body),
                rel_path,
                (*qual_parts, node.name),
                in_class=True,
                in_function=in_function,
                results=results,
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = ".".join((*qual_parts, node.name))
            results.append(
                _build_python_function_metric(
                    node,
                    rel_path,
                    qualname,
                    in_class=in_class,
                    in_function=in_function,
                )
            )
            _collect_python_functions(
                list(node.body),
                rel_path,
                (*qual_parts, node.name),
                in_class=False,
                in_function=True,
                results=results,
            )
        else:
            _collect_python_functions(
                list(ast.iter_child_nodes(node)),
                rel_path,
                qual_parts,
                in_class=in_class,
                in_function=in_function,
                results=results,
            )


def analyze_python_source(source: str, rel_path: str) -> list[FunctionMetric]:
    """Parse Python source with stdlib ast and compute exact function metrics."""
    tree = ast.parse(source, filename=rel_path)
    results: list[FunctionMetric] = []
    _collect_python_functions(
        list(tree.body),
        rel_path,
        (),
        in_class=False,
        in_function=False,
        results=results,
    )
    return results


# ---------------------------------------------------------------------------
# 2. Repeated Maximal (Closed) Parameter Clump Detection (LCM Bitset Miner)
# ---------------------------------------------------------------------------


class _LcmClumpMiner:
    """Mine closed frequent itemsets over function parameter bitsets."""

    def __init__(
        self,
        item_bit_list: list[int],
        *,
        min_clump_size: int,
        min_clump_occurrences: int,
    ) -> None:
        self.item_bit_list = item_bit_list
        self.num_items = len(item_bit_list)
        self.min_clump_size = min_clump_size
        self.min_clump_occurrences = min_clump_occurrences
        self.closed_records: list[tuple[int, int]] = []

    def _has_earlier_cover(self, c_mask: int, new_bits: int, idx: int) -> bool:
        for prev in range(idx):
            if not ((c_mask >> prev) & 1) and (
                (self.item_bit_list[prev] & new_bits) == new_bits
            ):
                return True
        return False

    def _compute_closure_mask(self, c_mask: int, new_bits: int, idx: int) -> int:
        closed_mask = c_mask | (1 << idx)
        for nxt in range(idx + 1, self.num_items):
            if not ((closed_mask >> nxt) & 1) and (
                (self.item_bit_list[nxt] & new_bits) == new_bits
            ):
                closed_mask |= 1 << nxt
        return closed_mask

    def expand(self, c_mask: int, support_bits: int, start_idx: int) -> None:
        for idx in range(start_idx, self.num_items):
            if (c_mask >> idx) & 1:
                continue
            new_bits = support_bits & self.item_bit_list[idx]
            if new_bits.bit_count() < self.min_clump_occurrences:
                continue
            if self._has_earlier_cover(c_mask, new_bits, idx):
                continue

            closed_mask = self._compute_closure_mask(c_mask, new_bits, idx)
            if closed_mask.bit_count() >= self.min_clump_size:
                self.closed_records.append((closed_mask, new_bits))
            self.expand(closed_mask, new_bits, idx + 1)


def _build_param_bitsets(
    candidates: list[FunctionMetric], min_occurrences: int
) -> dict[str, int]:
    param_bits: dict[str, int] = {}
    for idx, fn in enumerate(candidates):
        bit = 1 << idx
        for param in set(fn.params):
            if param:
                param_bits[param] = param_bits.get(param, 0) | bit
    return {
        param: bits
        for param, bits in param_bits.items()
        if bits.bit_count() >= min_occurrences
    }


def _materialize_clumps(
    closed_records: list[tuple[int, int]],
    items: list[str],
    candidates: list[FunctionMetric],
) -> list[ParameterClump]:
    num_items = len(items)
    clumps: list[ParameterClump] = []
    for c_mask, sup_bits in closed_records:
        clump_params = sorted(
            items[idx] for idx in range(num_items) if (c_mask >> idx) & 1
        )
        locs = [
            f"{candidates[f_idx].file}:{candidates[f_idx].qualname}"
            for f_idx in range(len(candidates))
            if (sup_bits >> f_idx) & 1
        ]
        clumps.append(
            ParameterClump(
                params=clump_params,
                occurrences=len(locs),
                locations=locs,
            )
        )
    clumps.sort(key=lambda c: (-c.occurrences, -len(c.params), c.params))
    return clumps


def find_parameter_clumps(
    functions: list[FunctionMetric],
    *,
    min_clump_size: int = 3,
    min_clump_occurrences: int = 3,
) -> list[ParameterClump]:
    """Mine closed frequent parameter subsets across all scanned functions."""
    ordered = sorted(functions, key=lambda fn: (fn.file, fn.line, fn.qualname))
    candidates = [fn for fn in ordered if len(set(fn.params)) >= min_clump_size]
    if len(candidates) < min_clump_occurrences:
        return []

    freq_bits = _build_param_bitsets(candidates, min_clump_occurrences)
    if len(freq_bits) < min_clump_size:
        return []

    items = sorted(freq_bits, key=lambda p: (freq_bits[p].bit_count(), p))
    item_bit_list = [freq_bits[p] for p in items]
    all_bits = (1 << len(candidates)) - 1

    miner = _LcmClumpMiner(
        item_bit_list,
        min_clump_size=min_clump_size,
        min_clump_occurrences=min_clump_occurrences,
    )
    root_mask = 0
    for idx, ibits in enumerate(item_bit_list):
        if ibits == all_bits:
            root_mask |= 1 << idx
    if root_mask.bit_count() >= min_clump_size:
        miner.closed_records.append((root_mask, all_bits))

    miner.expand(root_mask, all_bits, 0)
    return _materialize_clumps(miner.closed_records, items, candidates)


# ---------------------------------------------------------------------------
# 3. Brace-Language Heuristic Scanner
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _BraceToken:
    text: str
    line: int
    start: int
    end: int


class _BraceSourceStripper:
    """Strip comments and string/char literals to 0+spaces while preserving \\n."""

    def __init__(self, source: str, ext: str) -> None:
        self.source = source
        self.ext = ext
        self.total = len(source)
        self.idx = 0
        self.out: list[str] = []

    def _consume_line_comment(self) -> None:
        while self.idx < self.total and self.source[self.idx] != "\n":
            self.out.append(" ")
            self.idx += 1

    def _consume_block_comment(self) -> None:
        self.out.extend((" ", " "))
        self.idx += 2
        while self.idx < self.total:
            if (
                self.source[self.idx] == "*"
                and self.idx + 1 < self.total
                and self.source[self.idx + 1] == "/"
            ):
                self.out.extend((" ", " "))
                self.idx += 2
                return
            self.out.append("\n" if self.source[self.idx] == "\n" else " ")
            self.idx += 1

    def _consume_escape_pair(self) -> None:
        self.out.append(" ")
        self.idx += 1
        if self.idx < self.total:
            self.out.append("\n" if self.source[self.idx] == "\n" else " ")
            self.idx += 1

    def _consume_quoted_literal(self, quote: str, *, allow_escape: bool) -> None:
        self.out.append("0")
        self.idx += 1
        while self.idx < self.total:
            cur = self.source[self.idx]
            if allow_escape and cur == "\\":
                self._consume_escape_pair()
                continue
            if cur == quote:
                self.out.append(" ")
                self.idx += 1
                return
            self.out.append("\n" if cur == "\n" else " ")
            self.idx += 1

    def _handle_single_quote(self) -> None:
        if (
            self.idx > 0
            and self.idx + 1 < self.total
            and self.source[self.idx - 1].isalnum()
            and self.source[self.idx + 1].isalnum()
        ):
            self.out.append("_")
            self.idx += 1
            return
        if self.ext == ".rs" and not RUST_CHAR_RE.match(self.source[self.idx :]):
            self.out.append(" ")
            self.idx += 1
            return
        self._consume_quoted_literal("'", allow_escape=True)

    def strip(self) -> str:
        while self.idx < self.total:
            ch = self.source[self.idx]
            nxt = self.source[self.idx + 1] if self.idx + 1 < self.total else ""
            if ch == "\n":
                self.out.append("\n")
                self.idx += 1
            elif ch == "/" and nxt == "/":
                self._consume_line_comment()
            elif ch == "/" and nxt == "*":
                self._consume_block_comment()
            elif ch == "'":
                self._handle_single_quote()
            elif ch in {'"', "`"}:
                allow_esc = not (ch == "`" and self.ext == ".go")
                self._consume_quoted_literal(ch, allow_escape=allow_esc)
            else:
                self.out.append(ch)
                self.idx += 1
        return "".join(self.out)


def _strip_brace_comments_and_strings(source: str, ext: str) -> str:
    return _BraceSourceStripper(source, ext).strip()


def _tokenize_brace_source(stripped: str) -> list[_BraceToken]:
    tokens: list[_BraceToken] = []
    line = 1
    last_pos = 0
    for match in BRACE_TOKEN_RE.finditer(stripped):
        start, end = match.span()
        line += stripped.count("\n", last_pos, start)
        tokens.append(_BraceToken(text=match.group(0), line=line, start=start, end=end))
        line += stripped.count("\n", start, end)
        last_pos = end
    return tokens


def _pair_delimiters(
    tokens: list[_BraceToken], open_ch: str, close_ch: str
) -> dict[int, int]:
    pairs: dict[int, int] = {}
    stack: list[int] = []
    for idx, tok in enumerate(tokens):
        if tok.text == open_ch:
            stack.append(idx)
        elif tok.text == close_ch and stack:
            pairs[stack.pop()] = idx
    return pairs


def _is_asi_boundary(
    tokens: list[_BraceToken], idx: int, start: int, ext: str
) -> bool:
    if ext not in ASI_EXTENSIONS or idx <= start:
        return False
    prev_tok = tokens[idx - 1]
    cur_tok = tokens[idx]
    if cur_tok.line <= prev_tok.line:
        return False
    return (
        prev_tok.text not in ASI_CONTINUATION_PREV
        and cur_tok.text not in ASI_CONTINUATION_NEXT
    )


def _is_compound_separator(raw: str, idx: int, sep: str) -> bool:
    prev_ch = raw[idx - 1] if idx > 0 else ""
    next_ch = raw[idx + 1] if idx + 1 < len(raw) else ""
    if sep == ":":
        return next_ch == ":" or prev_ch == ":"
    if sep == "=":
        return next_ch in {"=", ">"} or prev_ch in {"=", "!", "<", ">"}
    return False


def _adjust_split_depth(raw: str, idx: int, depth: int) -> int:
    ch = raw[idx]
    if ch in "([{<":
        return depth + 1
    if ch in ")]}>":
        if ch == ">" and idx > 0 and raw[idx - 1] in {"-", "="}:
            return depth
        return max(0, depth - 1)
    return depth


def _split_top_level(raw: str, sep: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for idx, ch in enumerate(raw):
        depth = _adjust_split_depth(raw, idx, depth)
        if depth == 0 and ch == sep and not _is_compound_separator(raw, idx, sep):
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def _extract_single_brace_param(piece: str, ext: str) -> str | None:
    chunk = _split_top_level(piece.strip(), "=")[0].strip()
    if not chunk or chunk == "void":
        return None

    norm_self = re.sub(r"^[&\s]+", "", chunk)
    if norm_self in {"self", "mut self"}:
        return None

    colon_parts = _split_top_level(chunk, ":")
    if len(colon_parts) >= 2:
        lhs = colon_parts[0].strip().rstrip("?").strip()
        lhs = re.sub(
            r"^(?:\.\.\.|mut\b|ref\b|readonly\b|public\b|private\b|protected\b|&)+",
            "",
            lhs,
        ).strip()
        idents = re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", lhs)
        return idents[-1] if idents and idents[-1] != "self" else None

    no_arr = re.sub(r"(\s*\[[^\[\]]*\])+\s*$", "", chunk).strip()
    idents = re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", no_arr)
    if not idents:
        return None
    return idents[0] if ext == ".go" else idents[-1]


def _extract_brace_params(raw_params: str, ext: str) -> list[str]:
    cleaned_all = raw_params.strip()
    if not cleaned_all or cleaned_all == "void":
        return []
    result: list[str] = []
    for piece in _split_top_level(cleaned_all, ","):
        name = _extract_single_brace_param(piece, ext)
        if name:
            result.append(name)
    return result


def _skip_angle_generics(tokens: list[_BraceToken], start: int, limit: int) -> int:
    if start >= limit or tokens[start].text != "<":
        return start
    depth = 0
    for idx in range(start, limit):
        txt = tokens[idx].text
        if txt == "<":
            depth += 1
        elif txt == ">":
            depth -= 1
            if depth == 0:
                return idx + 1
        elif txt in {";", "{", "}"}:
            return start
    return start


def _rewind_angle_generics(header: list[_BraceToken], end_idx: int) -> int:
    if end_idx < 0 or header[end_idx].text != ">":
        return end_idx
    depth = 0
    for scan in range(end_idx, -1, -1):
        if header[scan].text == ">":
            depth += 1
        elif header[scan].text == "<":
            depth -= 1
            if depth == 0:
                return scan - 1
    return end_idx


def _skip_at_annotation(
    header: list[_BraceToken], idx: int, local_parens: dict[int, int]
) -> int | None:
    total = len(header)
    if idx + 1 >= total or not IDENT_RE.match(header[idx + 1].text):
        return None
    scan = idx + 2
    while (
        scan + 1 < total
        and header[scan].text == "."
        and IDENT_RE.match(header[scan + 1].text)
    ):
        scan += 2
    return local_parens[scan] + 1 if scan in local_parens else scan


def _skip_rust_attribute(
    header: list[_BraceToken], idx: int, local_brackets: dict[int, int]
) -> int | None:
    has_bang = idx + 1 < len(header) and header[idx + 1].text == "!"
    b_idx = idx + 2 if has_bang else idx + 1
    return local_brackets[b_idx] + 1 if b_idx in local_brackets else None


def _skip_leading_decoration(
    header: list[_BraceToken],
    idx: int,
    local_parens: dict[int, int],
    local_brackets: dict[int, int],
) -> int | None:
    txt = header[idx].text
    if (
        idx + 1 < len(header)
        and txt in {"public", "private", "protected", "default"}
        and header[idx + 1].text == ":"
    ):
        return idx + 2
    if txt == "@":
        return _skip_at_annotation(header, idx, local_parens)
    if txt == "#":
        return _skip_rust_attribute(header, idx, local_brackets)
    if txt == "[" and idx in local_brackets:
        return local_brackets[idx] + 1
    return None


def _strip_alignas_clauses(
    header: list[_BraceToken], local_parens: dict[int, int]
) -> list[_BraceToken]:
    out: list[_BraceToken] = []
    idx = 0
    while idx < len(header):
        if header[idx].text == "alignas" and (idx + 1) in local_parens:
            idx = local_parens[idx + 1] + 1
            continue
        out.append(header[idx])
        idx += 1
    return out


def _trim_leading_labels(header: list[_BraceToken]) -> list[_BraceToken]:
    local_parens = _pair_delimiters(header, "(", ")")
    local_brackets = _pair_delimiters(header, "[", "]")
    idx = 0
    total = len(header)
    while idx < total:
        next_idx = _skip_leading_decoration(
            header, idx, local_parens, local_brackets
        )
        if next_idx is None:
            break
        idx = next_idx
    trimmed = header[idx:]
    if any(t.text == "alignas" for t in trimmed):
        return _strip_alignas_clauses(
            trimmed, _pair_delimiters(trimmed, "(", ")")
        )
    return trimmed


def _first_ident_from(tokens: list[_BraceToken], start: int) -> str | None:
    for tok in tokens[start:]:
        if IDENT_RE.match(tok.text):
            return tok.text
    return None


def _detect_type_container(header: list[_BraceToken]) -> tuple[bool, str | None]:
    if not header:
        return False, None
    texts = [t.text for t in header]
    if "(" in texts:
        return False, None
    if texts[0] in {"namespace", "extern"}:
        return True, None
    if texts[0] == "impl":
        if "for" in texts:
            return True, _first_ident_from(header, texts.index("for") + 1)
        idx = _skip_angle_generics(header, 1, len(header))
        return True, _first_ident_from(header, idx)
    for idx, txt in enumerate(texts):
        if txt in {"class", "struct"}:
            return True, _first_ident_from(header, idx + 1)
    return False, None


@dataclass(frozen=True)
class _BraceHeaderContext:
    header: list[_BraceToken]
    texts: list[str]
    local_parens: dict[int, int]
    stripped: str
    ext: str
    enclosing_type: str | None


def _top_level_indices(
    texts: list[str], target: str, local_parens: dict[int, int]
) -> list[int]:
    matches: list[int] = []
    idx = 0
    total = len(texts)
    while idx < total:
        if idx in local_parens:
            idx = local_parens[idx] + 1
            continue
        if texts[idx] == target:
            matches.append(idx)
        idx += 1
    return matches


def _decl_start_line(header: list[_BraceToken], anchor_idx: int) -> int:
    idx = anchor_idx
    while idx > 0 and header[idx - 1].text in BRACE_DECL_MODIFIERS:
        idx -= 1
    return header[idx].line


def _format_qualname(owner: str | None, name: str) -> str:
    return f"{owner}.{name}" if owner else name


def _parse_arrow_fn_header(
    ctx: _BraceHeaderContext,
) -> tuple[str, list[str], int] | None:
    if ctx.texts[-1] != "=>":
        return None
    eq_positions = _top_level_indices(ctx.texts, "=", ctx.local_parens)
    if not eq_positions:
        return None
    eq_idx = eq_positions[-1]
    if eq_idx == 0 or not IDENT_RE.match(ctx.header[eq_idx - 1].text):
        return None
    name_idx = eq_idx - 1
    name_tok = ctx.header[name_idx].text
    if name_tok in BRACE_DECL_MODIFIERS or name_tok in BRACE_NON_FN_KEYWORDS:
        return None
    open_p = next(
        (idx for idx in range(eq_idx + 1, len(ctx.header)) if idx in ctx.local_parens),
        None,
    )
    if open_p is None:
        return None
    close_p = ctx.local_parens[open_p]
    raw_p = ctx.stripped[ctx.header[open_p].end : ctx.header[close_p].start]
    line_no = _decl_start_line(ctx.header, name_idx)
    return (
        _format_qualname(ctx.enclosing_type, name_tok),
        _extract_brace_params(raw_p, ctx.ext),
        line_no,
    )


def _extract_go_receiver_type(
    header: list[_BraceToken], open_idx: int, close_idx: int, fallback: str | None
) -> str | None:
    idents = [t.text for t in header[open_idx + 1 : close_idx] if IDENT_RE.match(t.text)]
    return idents[-1] if idents else fallback


def _parse_go_func_header(
    ctx: _BraceHeaderContext,
) -> tuple[str, list[str], int] | None:
    func_positions = _top_level_indices(ctx.texts, "func", ctx.local_parens)
    if not func_positions:
        return None
    f_idx = func_positions[-1]
    pos = f_idx + 1
    recv_type = ctx.enclosing_type
    if pos in ctx.local_parens:
        recv_close = ctx.local_parens[pos]
        recv_type = _extract_go_receiver_type(ctx.header, pos, recv_close, recv_type)
        pos = recv_close + 1
    if pos >= len(ctx.header) or not IDENT_RE.match(ctx.header[pos].text):
        return None
    fn_name = ctx.header[pos].text
    p_open = _skip_angle_generics(ctx.header, pos + 1, len(ctx.header))
    if p_open not in ctx.local_parens:
        return None
    p_close = ctx.local_parens[p_open]
    raw_p = ctx.stripped[ctx.header[p_open].end : ctx.header[p_close].start]
    return (
        _format_qualname(recv_type, fn_name),
        _extract_brace_params(raw_p, ctx.ext),
        _decl_start_line(ctx.header, f_idx),
    )


def _parse_keyword_fn_header(
    kw: str,
    ctx: _BraceHeaderContext,
) -> tuple[str, list[str], int] | None:
    kw_positions = _top_level_indices(ctx.texts, kw, ctx.local_parens)
    if not kw_positions:
        return None
    k_idx = kw_positions[-1]
    pos = k_idx + 1
    if pos < len(ctx.header) and ctx.header[pos].text == "*":
        pos += 1
    if pos >= len(ctx.header) or not IDENT_RE.match(ctx.header[pos].text):
        return None
    fn_name = ctx.header[pos].text
    p_open = _skip_angle_generics(ctx.header, pos + 1, len(ctx.header))
    if p_open not in ctx.local_parens:
        return None
    p_close = ctx.local_parens[p_open]
    raw_p = ctx.stripped[ctx.header[p_open].end : ctx.header[p_close].start]
    return (
        _format_qualname(ctx.enclosing_type, fn_name),
        _extract_brace_params(raw_p, ctx.ext),
        _decl_start_line(ctx.header, k_idx),
    )


def _is_ctor_initializer_paren(
    texts: list[str], p_open: int, close_to_open: dict[int, int]
) -> bool:
    if ":" not in texts[:p_open]:
        return False
    colon_idx = texts.index(":")
    return colon_idx > 0 and (colon_idx - 1) in close_to_open


def _resolve_cpp_qualified_owner(
    header: list[_BraceToken], name_idx: int, fallback: str | None
) -> str | None:
    if (
        name_idx >= 2
        and header[name_idx - 1].text == "::"
        and IDENT_RE.match(header[name_idx - 2].text)
    ):
        return header[name_idx - 2].text
    return fallback


def _parse_c_like_fn_header(
    ctx: _BraceHeaderContext,
) -> tuple[str, list[str], int] | None:
    if ctx.texts[0] in BRACE_NON_FN_KEYWORDS:
        return None
    close_to_open = {c: o for o, c in ctx.local_parens.items()}
    for p_open in sorted(ctx.local_parens):
        if p_open == 0 or _is_ctor_initializer_paren(ctx.texts, p_open, close_to_open):
            continue
        name_idx = _rewind_angle_generics(ctx.header, p_open - 1)
        if name_idx < 0:
            continue
        fn_name = ctx.header[name_idx].text
        if not IDENT_RE.match(fn_name) or fn_name in BRACE_NON_FN_KEYWORDS:
            continue
        owner = _resolve_cpp_qualified_owner(ctx.header, name_idx, ctx.enclosing_type)
        p_close = ctx.local_parens[p_open]
        raw_p = ctx.stripped[ctx.header[p_open].end : ctx.header[p_close].start]
        return (
            _format_qualname(owner, fn_name),
            _extract_brace_params(raw_p, ctx.ext),
            ctx.header[0].line,
        )
    return None


def _try_parse_brace_fn_header(
    header: list[_BraceToken],
    stripped: str,
    ext: str,
    enclosing_type: str | None,
) -> tuple[str, list[str], int] | None:
    if not header or header[-1].text == "=":
        return None
    texts = [t.text for t in header]
    local_parens = _pair_delimiters(header, "(", ")")
    ctx = _BraceHeaderContext(
        header=header,
        texts=texts,
        local_parens=local_parens,
        stripped=stripped,
        ext=ext,
        enclosing_type=enclosing_type,
    )

    arrow = _parse_arrow_fn_header(ctx)
    if arrow is not None:
        return arrow
    if "func" in texts:
        return _parse_go_func_header(ctx)
    for kw in ("fn", "function"):
        if kw in texts:
            return _parse_keyword_fn_header(kw, ctx)
    return _parse_c_like_fn_header(ctx)


def _is_bool_call_or_negation_barrier(
    tokens: list[_BraceToken], idx: int, lo: int
) -> bool:
    if idx <= lo:
        return False
    prev = tokens[idx - 1].text
    return prev in {"!", ")", "]"} or bool(IDENT_RE.match(prev))


class _BraceComplexityScanner:
    """Walk a brace-language function body to compute complexity and nesting."""

    def __init__(
        self,
        tokens: list[_BraceToken],
        close_brace: dict[int, int],
        close_paren: dict[int, int],
        close_bracket: dict[int, int],
        ext: str,
    ) -> None:
        self.tokens = tokens
        self.close_brace = close_brace
        self.close_paren = close_paren
        self.close_bracket = close_bracket
        self.ext = ext
        self.complexity = 0
        self.max_nesting = 0

    def _record_depth(self, depth: int) -> None:
        self.max_nesting = max(self.max_nesting, depth)

    def _skip_paired_group(self, idx: int, limit: int) -> int | None:
        txt = self.tokens[idx].text
        if txt == "(" and idx in self.close_paren:
            return min(limit, self.close_paren[idx] + 1)
        if txt == "[" and idx in self.close_bracket:
            return min(limit, self.close_bracket[idx] + 1)
        return None

    def find_stmt_end(self, start: int, limit: int) -> int:
        idx = start
        while idx < limit:
            txt = self.tokens[idx].text
            if txt == ";":
                return idx + 1
            if idx > start and txt in BRACE_CONTROL_STOP_KEYWORDS:
                return idx
            if _is_asi_boundary(self.tokens, idx, start, self.ext):
                return idx
            if txt == "{" and idx in self.close_brace:
                return min(limit, self.close_brace[idx] + 1)
            jumped = self._skip_paired_group(idx, limit)
            idx = jumped if jumped is not None else idx + 1
        return limit

    def _expr_brace_nesting(self, brace_idx: int, floor: int, base: int) -> int:
        if brace_idx > floor and self.tokens[brace_idx - 1].text == "=>":
            return base + 1
        return base

    def _handle_expr_brace(
        self, brace_idx: int, limit: int, inner_nesting: int
    ) -> int:
        b_end = min(limit, self.close_brace[brace_idx])
        self.walk_range(brace_idx + 1, b_end, inner_nesting)
        return b_end + 1

    def _handle_expr_separator(self, txt: str, idx: int, hi: int, nesting: int) -> None:
        if (
            txt == "?"
            and self.ext != ".rs"
            and (idx + 1 >= hi or self.tokens[idx + 1].text != ":")
        ):
            self.complexity += 1 + nesting
            self._record_depth(nesting + 1)

    @staticmethod
    def _pop_bool_group(bool_stack: list[tuple[str | None, bool]]) -> None:
        inner_op, was_barrier = bool_stack.pop()
        outer_op, outer_barrier = bool_stack[-1]
        if not was_barrier and outer_op is None and inner_op is not None:
            bool_stack[-1] = (inner_op, outer_barrier)

    def _record_bool_op(
        self, op: str, bool_stack: list[tuple[str | None, bool]]
    ) -> None:
        cur_op, barrier = bool_stack[-1]
        if cur_op != op:
            self.complexity += 1
            bool_stack[-1] = (op, barrier)

    def scan_expr(self, lo: int, hi: int, nesting: int) -> None:
        bool_stack: list[tuple[str | None, bool]] = [(None, False)]
        idx = lo
        while idx < hi:
            txt = self.tokens[idx].text
            if txt == "{" and idx in self.close_brace:
                inner_depth = self._expr_brace_nesting(idx, lo, nesting)
                idx = self._handle_expr_brace(idx, hi, inner_depth)
                bool_stack[-1] = (None, bool_stack[-1][1])
                continue
            if txt == "(":
                barrier = _is_bool_call_or_negation_barrier(self.tokens, idx, lo)
                inherited = None if barrier else bool_stack[-1][0]
                bool_stack.append((inherited, barrier))
            elif txt == ")" and len(bool_stack) > 1:
                self._pop_bool_group(bool_stack)
            elif txt in {"&&", "||"}:
                self._record_bool_op(txt, bool_stack)
            elif txt in {",", ";", "=", "?", ":"}:
                bool_stack[-1] = (None, bool_stack[-1][1])
                self._handle_expr_separator(txt, idx, hi, nesting)
            idx += 1

    def consume_body(self, start: int, limit: int, body_nesting: int) -> int:
        if (
            start < limit
            and self.tokens[start].text == "{"
            and start in self.close_brace
        ):
            b_end = min(limit, self.close_brace[start])
            self.walk_range(start + 1, b_end, body_nesting)
            return b_end + 1
        stmt_end = self.find_stmt_end(start, limit)
        self.walk_range(start, stmt_end, body_nesting)
        return stmt_end

    def consume_header_before_body(
        self, kw_idx: int, limit: int, nesting: int
    ) -> int:
        if (
            kw_idx + 1 < limit
            and self.tokens[kw_idx + 1].text == "("
            and (kw_idx + 1) in self.close_paren
        ):
            p_end = min(limit - 1, self.close_paren[kw_idx + 1])
            self.scan_expr(kw_idx + 2, p_end, nesting)
            return p_end + 1
        scan = kw_idx + 1
        while scan < limit and self.tokens[scan].text != "{":
            jumped = self._skip_paired_group(scan, limit)
            scan = jumped if jumped is not None else scan + 1
        self.scan_expr(kw_idx + 1, scan, nesting)
        return scan

    def consume_if_chain(self, if_idx: int, limit: int, if_nesting: int) -> int:
        cur_if = if_idx
        is_elif = False
        while True:
            self.complexity += 1 if is_elif else (1 + if_nesting)
            self._record_depth(if_nesting + 1)
            body_pos = self.consume_header_before_body(cur_if, limit, if_nesting)
            after_body = self.consume_body(body_pos, limit, if_nesting + 1)

            if after_body >= limit or self.tokens[after_body].text != "else":
                return after_body
            if after_body + 1 < limit and self.tokens[after_body + 1].text == "if":
                cur_if = after_body + 1
                is_elif = True
                continue
            self.complexity += 1
            self._record_depth(if_nesting + 1)
            return self.consume_body(after_body + 1, limit, if_nesting + 1)

    def consume_do_while(self, do_idx: int, limit: int, nesting: int) -> int:
        self.complexity += 1 + nesting
        self._record_depth(nesting + 1)
        after_do = self.consume_body(do_idx + 1, limit, nesting + 1)
        if after_do >= limit or self.tokens[after_do].text != "while":
            return after_do
        after_cond = self.consume_header_before_body(after_do, limit, nesting)
        if after_cond < limit and self.tokens[after_cond].text == ";":
            return after_cond + 1
        return after_cond

    def consume_neutral_block(self, kw_idx: int, limit: int, nesting: int) -> int:
        if kw_idx + 1 < limit and self.tokens[kw_idx + 1].text == "(":
            body_pos = self.consume_header_before_body(kw_idx, limit, nesting)
        else:
            body_pos = kw_idx + 1
        return self.consume_body(body_pos, limit, nesting)

    def walk_range(self, lo: int, hi: int, nesting: int) -> None:
        idx = lo
        while idx < hi:
            txt = self.tokens[idx].text
            if txt == "if":
                idx = self.consume_if_chain(idx, hi, nesting)
            elif txt in {"for", "while", "catch", "switch", "match", "loop"}:
                self.complexity += 1 + nesting
                self._record_depth(nesting + 1)
                body_pos = self.consume_header_before_body(idx, hi, nesting)
                idx = self.consume_body(body_pos, hi, nesting + 1)
            elif txt == "do":
                idx = self.consume_do_while(idx, hi, nesting)
            elif txt in {"try", "finally", "unsafe", "synchronized"}:
                idx = self.consume_neutral_block(idx, hi, nesting)
            else:
                stmt_end = max(idx + 1, self.find_stmt_end(idx, hi))
                self.scan_expr(idx, stmt_end, nesting)
                idx = stmt_end


class _BraceFileScanner:
    """Discover functions and type scopes across a tokenized brace-language file."""

    def __init__(self, source: str, rel_path: str) -> None:
        self.rel_path = rel_path
        self.ext = Path(rel_path).suffix.lower()
        self.stripped = _strip_brace_comments_and_strings(source, self.ext)
        self.tokens = _tokenize_brace_source(self.stripped)
        self.close_brace = _pair_delimiters(self.tokens, "{", "}")
        self.close_paren = _pair_delimiters(self.tokens, "(", ")")
        self.close_bracket = _pair_delimiters(self.tokens, "[", "]")
        self.results: list[FunctionMetric] = []

    def _is_inline_return_type_brace(
        self, brace_idx: int, b_end: int, limit: int
    ) -> bool:
        if brace_idx == 0 or self.tokens[brace_idx - 1].text not in {":", "|", "&"}:
            return False
        nxt = b_end + 1
        return nxt < limit and self.tokens[nxt].text in {"{", "|", "&", "=>"}

    def _handle_brace_block(
        self,
        raw_header: list[_BraceToken],
        brace_idx: int,
        b_end: int,
        enclosing_type: str | None,
    ) -> None:
        header = _trim_leading_labels(raw_header)
        is_container, type_name = _detect_type_container(header)
        if is_container:
            next_type = (
                f"{enclosing_type}.{type_name}"
                if enclosing_type and type_name
                else (type_name or enclosing_type)
            )
            self.scan_region(brace_idx + 1, b_end, next_type)
            return

        parsed = _try_parse_brace_fn_header(
            header, self.stripped, self.ext, enclosing_type
        )
        if parsed is None:
            return
        qualname, params, line_no = parsed
        scanner = _BraceComplexityScanner(
            self.tokens,
            self.close_brace,
            self.close_paren,
            self.close_bracket,
            self.ext,
        )
        scanner.walk_range(brace_idx + 1, b_end, 0)
        self.results.append(
            FunctionMetric(
                file=self.rel_path,
                qualname=qualname,
                line=line_no,
                end_line=self.tokens[b_end].line,
                engine="brace-heuristic",
                cognitive_complexity=scanner.complexity,
                max_nesting=scanner.max_nesting,
                param_count=len(params),
                params=params,
                is_passthrough=False,
                passthrough_target=None,
                catch_swallow_lines=[],
            )
        )

    def _skip_group_at_region(self, idx: int, end_idx: int) -> int | None:
        txt = self.tokens[idx].text
        if txt == "(" and idx in self.close_paren:
            return min(end_idx, self.close_paren[idx] + 1)
        if txt == "[" and idx in self.close_bracket:
            return min(end_idx, self.close_bracket[idx] + 1)
        return None

    def scan_region(
        self, start_idx: int, end_idx: int, enclosing_type: str | None
    ) -> None:
        stmt_start = start_idx
        idx = start_idx
        while idx < end_idx:
            if _is_asi_boundary(self.tokens, idx, stmt_start, self.ext):
                stmt_start = idx
            jumped = self._skip_group_at_region(idx, end_idx)
            if jumped is not None:
                idx = jumped
                continue
            txt = self.tokens[idx].text
            if txt == ";":
                stmt_start = idx + 1
                idx += 1
                continue
            if txt == "{" and idx in self.close_brace:
                b_end = self.close_brace[idx]
                if self._is_inline_return_type_brace(idx, b_end, end_idx):
                    idx = b_end + 1
                    continue
                self._handle_brace_block(
                    self.tokens[stmt_start:idx], idx, b_end, enclosing_type
                )
                idx = b_end + 1
                stmt_start = idx
                continue
            idx += 1


def analyze_brace_source(source: str, rel_path: str) -> list[FunctionMetric]:
    """Scan brace-delimited language files heuristically for function metrics."""
    scanner = _BraceFileScanner(source, rel_path)
    if not scanner.tokens:
        return []
    scanner.scan_region(0, len(scanner.tokens), None)
    return scanner.results


# ---------------------------------------------------------------------------
# 4. Path Discovery, Report Aggregation, and Markdown Rendering
# ---------------------------------------------------------------------------


def _walk_directory_files(resolved: Path, discovered: dict[Path, None]) -> None:
    for dirpath, dirnames, filenames in os.walk(resolved, topdown=True):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORED_DIRS and not (Path(dirpath) / d).is_symlink()
        )
        for fname in sorted(filenames):
            candidate = Path(dirpath) / fname
            if (
                not candidate.is_symlink()
                and candidate.is_file()
                and candidate.suffix.lower() in SUPPORTED_EXTENSIONS
            ):
                discovered[candidate.resolve()] = None


def _discover_source_files(targets: list[Path]) -> tuple[Path, list[Path]]:
    if not targets:
        return Path.cwd(), []

    anchors = [p.resolve() if p.is_dir() else p.resolve().parent for p in targets]
    common_root = Path(os.path.commonpath([str(a) for a in anchors]))

    discovered: dict[Path, None] = {}
    for target in targets:
        resolved = target.resolve()
        if resolved.is_file():
            if resolved.suffix.lower() in SUPPORTED_EXTENSIONS:
                discovered[resolved] = None
        else:
            _walk_directory_files(resolved, discovered)

    return common_root, list(discovered)


def _scan_single_file(
    file_path: Path,
    common_root: Path,
    all_functions: list[FunctionMetric],
    parse_errors: list[str],
) -> None:
    try:
        rel_path = file_path.relative_to(common_root).as_posix()
    except ValueError:
        rel_path = file_path.name

    source = file_path.read_text(encoding="utf-8", errors="replace")
    ext = file_path.suffix.lower()
    if ext in PYTHON_EXTENSIONS:
        try:
            all_functions.extend(analyze_python_source(source, rel_path))
        except SyntaxError as exc:
            parse_errors.append(f"{rel_path}: {exc.msg} (line {exc.lineno})")
            print(
                f"ERROR: Failed to parse Python file {rel_path}: {exc}",
                file=sys.stderr,
            )
    elif ext in BRACE_EXTENSIONS:
        all_functions.extend(analyze_brace_source(source, rel_path))


def scan_paths(
    targets: list[Path],
    *,
    max_cognitive: int | None = None,
    min_clump_size: int = 3,
    min_clump_occurrences: int = 3,
) -> MetricsReport:
    """Scan files or directories and return an aggregated MetricsReport."""
    common_root, source_files = _discover_source_files(targets)
    all_functions: list[FunctionMetric] = []
    parse_errors: list[str] = []

    for file_path in source_files:
        _scan_single_file(file_path, common_root, all_functions, parse_errors)

    sorted_functions = sorted(
        all_functions,
        key=lambda fn: (
            -fn.cognitive_complexity,
            -fn.max_nesting,
            -fn.param_count,
            fn.file,
            fn.line,
            fn.qualname,
        ),
    )
    passthroughs = sorted(
        (fn for fn in all_functions if fn.is_passthrough),
        key=lambda fn: (-fn.param_count, fn.file, fn.line, fn.qualname),
    )
    swallows = sorted(
        (fn for fn in all_functions if fn.catch_swallow_lines),
        key=lambda fn: (
            -len(fn.catch_swallow_lines),
            -fn.cognitive_complexity,
            fn.file,
            fn.line,
            fn.qualname,
        ),
    )
    clumps = find_parameter_clumps(
        all_functions,
        min_clump_size=min_clump_size,
        min_clump_occurrences=min_clump_occurrences,
    )
    exceeded = max_cognitive is not None and any(
        fn.cognitive_complexity > max_cognitive for fn in sorted_functions
    )

    return MetricsReport(
        files_scanned=len(source_files),
        max_cognitive_limit=max_cognitive,
        threshold_exceeded=exceeded,
        parse_errors=parse_errors,
        functions=sorted_functions,
        passthrough_wrappers=passthroughs,
        catch_swallows=swallows,
        parameter_clumps=clumps,
    )


def _md_code_cell(text: str) -> str:
    """Escape pipes and wrap text in collision-free CommonMark backtick fences."""
    clean = text.replace("\r", " ").replace("\n", " ").replace("|", r"\|")
    runs = [len(m.group(0)) for m in re.finditer(r"`+", clean)]
    fence = "`" * (max(runs, default=0) + 1)
    if clean.startswith(("`", " ")) or clean.endswith(("`", " ")):
        return f"{fence} {clean} {fence}"
    return f"{fence}{clean}{fence}"


def _render_complexity_section(functions: list[FunctionMetric], limit: int) -> list[str]:
    lines = ["", "## Highest Cognitive Complexity Functions", ""]
    if not functions:
        lines.append("_No functions found in scanned paths._")
        return lines
    lines.extend(
        [
            "| Function | File | Lines | Engine | Cognitive | Max Nesting | Params |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for fn in functions[:limit]:
        lines.append(
            f"| {_md_code_cell(fn.qualname)} | {_md_code_cell(fn.file)} | "
            f"{fn.line}-{fn.end_line} | `{fn.engine}` | "
            f"{fn.cognitive_complexity} | {fn.max_nesting} | {fn.param_count} |"
        )
    return lines


def _render_passthrough_section(
    wrappers: list[FunctionMetric], limit: int
) -> list[str]:
    lines = ["", "## Pass-Through Wrappers", ""]
    if not wrappers:
        lines.append("_No pass-through wrappers detected._")
        return lines
    lines.extend(
        [
            "| Wrapper | File | Line | Params | Forwards To |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for fn in wrappers[:limit]:
        target = fn.passthrough_target or ""
        lines.append(
            f"| {_md_code_cell(fn.qualname)} | {_md_code_cell(fn.file)} | "
            f"{fn.line} | {fn.param_count} | {_md_code_cell(target)} |"
        )
    return lines


def _render_swallows_section(swallows: list[FunctionMetric], limit: int) -> list[str]:
    lines = ["", "## Broad Catch-and-Swallow Handlers", ""]
    if not swallows:
        lines.append("_No broad catch-and-swallow handlers detected._")
        return lines
    lines.extend(
        [
            "| Function | File | Function Line | Swallow Handler Lines |",
            "| --- | --- | --- | --- |",
        ]
    )
    for fn in swallows[:limit]:
        line_list = ", ".join(str(ln) for ln in fn.catch_swallow_lines)
        lines.append(
            f"| {_md_code_cell(fn.qualname)} | {_md_code_cell(fn.file)} | "
            f"{fn.line} | {line_list} |"
        )
    return lines


def _render_clumps_section(clumps: list[ParameterClump], limit: int) -> list[str]:
    lines = ["", "## Repeated Parameter Clumps", ""]
    if not clumps:
        lines.append("_No repeated parameter clumps detected._")
        return lines
    lines.extend(
        [
            "| Parameters | Occurrences | Locations |",
            "| --- | --- | --- |",
        ]
    )
    for clump in clumps[:limit]:
        param_str = f"({', '.join(clump.params)})"
        loc_str = ", ".join(_md_code_cell(loc) for loc in clump.locations)
        lines.append(
            f"| {_md_code_cell(param_str)} | {clump.occurrences} | {loc_str} |"
        )
    return lines


def render_markdown(report: MetricsReport, top: int = 25) -> str:
    """Render a MetricsReport as GitHub-Flavored Markdown tables."""
    limit = max(1, top)
    limit_label = (
        str(report.max_cognitive_limit)
        if report.max_cognitive_limit is not None
        else "none"
    )
    exceeded_label = "yes" if report.threshold_exceeded else "no"

    lines = [
        "# Code Metrics and Smell Diagnostic Report",
        "",
        f"- **Files Scanned:** `{report.files_scanned}`",
        f"- **Functions Analyzed:** `{len(report.functions)}`",
        f"- **Max Cognitive Limit:** `{limit_label}`",
        f"- **Threshold Exceeded:** `{exceeded_label}`",
    ]
    if report.parse_errors:
        lines.append(f"- **Parse Errors:** `{len(report.parse_errors)}`")

    lines.extend(_render_complexity_section(report.functions, limit))
    lines.extend(_render_passthrough_section(report.passthrough_wrappers, limit))
    lines.extend(_render_swallows_section(report.catch_swallows, limit))
    lines.extend(_render_clumps_section(report.parameter_clumps, limit))
    lines.append("")
    return "\n".join(lines)


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compute function cognitive complexity, nesting depth, "
            "pass-through wrappers, broad catch-and-swallow handlers, "
            "and repeated parameter clumps."
        )
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Target file or directory paths to scan (default: current directory).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of Markdown tables.",
    )
    parser.add_argument(
        "--max-cognitive",
        type=int,
        default=None,
        help="Fail with exit 1 if any function exceeds this cognitive complexity (>= 0).",
    )
    parser.add_argument(
        "--min-clump-size",
        type=int,
        default=3,
        help="Minimum shared parameter count to report a clump (default: 3, >= 2).",
    )
    parser.add_argument(
        "--min-clump-occurrences",
        type=int,
        default=3,
        help="Minimum function occurrences to report a clump (default: 3, >= 2).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=25,
        help="Maximum rows per Markdown table (default: 25, >= 1).",
    )
    return parser


def _validate_cli_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    if args.max_cognitive is not None and args.max_cognitive < 0:
        parser.error("--max-cognitive must be >= 0.")
    if args.min_clump_size < 2:
        parser.error("--min-clump-size must be >= 2.")
    if args.min_clump_occurrences < 2:
        parser.error("--min-clump-occurrences must be >= 2.")
    if args.top < 1:
        parser.error("--top must be >= 1.")


def _resolve_cli_targets(raw_paths: list[str]) -> list[Path] | None:
    targets: list[Path] = []
    for raw in raw_paths:
        path_obj = Path(raw)
        if not path_obj.exists():
            print(f"ERROR: Target path does not exist: {raw}", file=sys.stderr)
            return None
        targets.append(path_obj)
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    _validate_cli_args(parser, args)

    target_paths = _resolve_cli_targets(args.paths or ["."])
    if target_paths is None:
        return 1

    report = scan_paths(
        target_paths,
        max_cognitive=args.max_cognitive,
        min_clump_size=args.min_clump_size,
        min_clump_occurrences=args.min_clump_occurrences,
    )

    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        sys.stdout.write(render_markdown(report, top=args.top))

    return 1 if (report.parse_errors or report.threshold_exceeded) else 0


if __name__ == "__main__":
    raise SystemExit(main())

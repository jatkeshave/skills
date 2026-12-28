#!/usr/bin/env python3
"""Build static module dependency graphs, detect Tarjan SCC cycles, and audit module depth.

Stdlib-only Python 3.12+ CLI bundled with skills/codebase-architecture.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import sys
import tokenize
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

PYTHON_EXTENSIONS: frozenset[str] = frozenset({".py"})
TS_JS_EXTENSIONS: frozenset[str] = frozenset(
    {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
)
CPP_HEADER_EXTENSIONS: frozenset[str] = frozenset({".h", ".hh", ".hpp", ".hxx"})
CPP_SOURCE_EXTENSIONS: frozenset[str] = frozenset({".c", ".cc", ".cpp", ".cxx"})
CPP_EXTENSIONS: frozenset[str] = CPP_HEADER_EXTENSIONS | CPP_SOURCE_EXTENSIONS
SUPPORTED_EXTENSIONS: frozenset[str] = (
    PYTHON_EXTENSIONS | TS_JS_EXTENSIONS | CPP_EXTENSIONS
)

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

SHALLOW_CLASSIFICATIONS: frozenset[str] = frozenset(
    {"barrel-reexport", "shallow-passthrough", "leaked-surface"}
)

TS_RESOLVE_EXTS: tuple[str, ...] = (
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
)

TS_NODENEXT_REMAP: dict[str, tuple[str, ...]] = {
    ".js": (".ts", ".tsx", ".d.ts", ".jsx"),
    ".jsx": (".tsx", ".ts"),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
}

JS_REGEX_PRECEDING_KEYWORDS: frozenset[str] = frozenset(
    {
        "await",
        "case",
        "delete",
        "do",
        "else",
        "in",
        "instanceof",
        "new",
        "of",
        "return",
        "throw",
        "typeof",
        "void",
        "yield",
    }
)

JS_NON_REGEX_PUNCT: frozenset[str] = frozenset({")", "]", "}", "++", "--", "<", ">"})

JS_IMPORT_EXPR_PRECEDERS: frozenset[str] = frozenset(
    {
        ".",
        "=",
        ":",
        "(",
        "[",
        ",",
        "?",
        "!",
        "&&",
        "||",
        "??",
        "+",
        "-",
        "*",
        "/",
        "==",
        "!=",
        "<=",
        ">=",
        "=>",
        "return",
        "throw",
        "yield",
        "await",
        "typeof",
        "void",
        "delete",
    }
)

JS_DECL_BREAK_KEYWORDS: frozenset[str] = frozenset(
    {
        "export",
        "import",
        "function",
        "class",
        "const",
        "let",
        "var",
        "interface",
        "type",
        "enum",
    }
)

JS_TWO_CHAR_PUNCT: frozenset[str] = frozenset(
    {"++", "--", "=>", "==", "!=", "<=", ">=", "&&", "||", "??"}
)

PY_COMPOUND_STMT_TYPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.TryStar,
    ast.Match,
)

PY_DOCSTRING_HOST_TYPES = (
    ast.Module,
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
)

PY_IGNORED_TOKEN_TYPES: frozenset[int] = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)

CPP_TOKEN_RE = re.compile(
    r"::|->|\[\[|\]\]|[A-Za-z_~][A-Za-z0-9_]*|[0-9][A-Za-z0-9_.]*|[{}()\[\];,=<>*&:+!/?|^%~-]"
)
CPP_INCLUDE_RE = re.compile(r'^#\s*include\s*(?:<([^>\n]+)>|"([^"\n]+)")')
CPP_INCLUDE_PREFIX_RE = re.compile(r"^#\s*include\s*$")
CPP_PRAGMA_ONCE_RE = re.compile(r"^#\s*pragma\s+once\b")
CPP_IFNDEF_GUARD_RE = re.compile(
    r"^#\s*(?:ifndef\s+([A-Za-z_][A-Za-z0-9_]*)|if\s+!\s*defined\s*\(?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)?)\s*$"
)
CPP_DEFINE_GUARD_RE = re.compile(r"^#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)\s*$")
CPP_ENDIF_RE = re.compile(r"^#\s*endif\b")


@dataclass(frozen=True)
class ModuleNode:
    node_id: str
    language: str
    files: list[str]
    public_symbols: int
    impl_lines: int
    reexport_symbols: int
    depth_ratio: float
    classification: str
    ca: int
    ce: int
    instability: float
    imports: list[str]


@dataclass(frozen=True)
class GraphReport:
    root: str
    subdir: str | None
    granularity: str
    modules_scanned: int
    cycles: list[list[str]]
    modules: list[ModuleNode]
    shallow_modules: list[ModuleNode]


@dataclass(frozen=True)
class _RawUnit:
    node_id: str
    language: str
    files: list[str]
    public_symbols: int
    impl_lines: int
    reexport_symbols: int
    imports: list[str]
    is_facade: bool = False


def compute_depth_ratio(impl_lines: int, public_symbols: int) -> float:
    """Compute implementation lines per public symbol rounded to 2 decimal places."""
    return round(impl_lines / max(1, public_symbols), 2)


def classify_module(
    public_symbols: int,
    impl_lines: int,
    reexport_symbols: int,
    depth_ratio: float,
) -> str:
    """Classify a module's interface-to-implementation depth profile."""
    if (
        public_symbols > 0
        and (reexport_symbols / public_symbols) >= 0.8
        and impl_lines <= 15
    ):
        return "barrel-reexport"
    if public_symbols >= 1 and depth_ratio < 5.0 and impl_lines < 25:
        return "shallow-passthrough"
    if public_symbols >= 8 and depth_ratio < 8.0:
        return "leaked-surface"
    if public_symbols >= 1 and depth_ratio >= 20.0:
        return "deep"
    return "normal"


# ---------------------------------------------------------------------------
# 1. File Discovery
# ---------------------------------------------------------------------------


def _discover_source_files(root_dir: Path) -> list[str]:
    discovered: list[str] = []
    for dirpath, dirnames, filenames in os.walk(
        root_dir, topdown=True, followlinks=False
    ):
        cur_dir = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORED_DIRS and not (cur_dir / d).is_symlink()
        )
        for fname in sorted(filenames):
            fpath = cur_dir / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue
            if fpath.suffix.lower() in SUPPORTED_EXTENSIONS:
                discovered.append(fpath.relative_to(root_dir).as_posix())
    discovered.sort()
    return discovered


# ---------------------------------------------------------------------------
# 2. Python Static Scanner (.py via ast + tokenize)
# ---------------------------------------------------------------------------


def _resolve_py_dotted(
    parts: tuple[str, ...],
    search_bases: tuple[str, ...],
    py_files: set[str],
) -> str | None:
    if not parts:
        return None
    for base in search_bases:
        full_parts = (base, *parts) if base else parts
        prefix = "/".join(full_parts)
        mod_candidate = f"{prefix}.py"
        if mod_candidate in py_files:
            return mod_candidate
        init_candidate = f"{prefix}/__init__.py"
        if init_candidate in py_files:
            return init_candidate
    return None


def _extract_str_sequence(expr: ast.AST) -> list[str] | None:
    if not isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return None
    return [
        elt.value
        for elt in expr.elts
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
    ]


def _collect_assign_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for elt in target.elts:
            inner = elt.value if isinstance(elt, ast.Starred) else elt
            names.extend(_collect_assign_names(inner))
        return names
    return []


def _split_dotted_module(module_name: str | None) -> tuple[str, ...]:
    if not module_name:
        return ()
    return tuple(part for part in module_name.split(".") if part)


@dataclass(frozen=True)
class _PyRepoIndex:
    py_files: set[str]
    search_bases: tuple[str, ...]


def _compute_py_import_context(
    rel_path: str,
    py_index: _PyRepoIndex,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    parent_posix = Path(rel_path).parent.as_posix()
    parent_parts = () if parent_posix == "." else tuple(parent_posix.split("/"))
    if (
        parent_posix != "."
        and f"{parent_posix}/__init__.py" not in py_index.py_files
        and parent_posix not in py_index.search_bases
    ):
        return parent_parts, (*py_index.search_bases, parent_posix)
    return parent_parts, py_index.search_bases


def _resolve_py_import_from_base(
    node: ast.ImportFrom,
    parent_parts: tuple[str, ...],
    abs_bases: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    if node.module == "__future__":
        return None
    extra = _split_dotted_module(node.module)
    if node.level >= 1:
        up = node.level - 1
        if up > len(parent_parts):
            return None
        anchor = parent_parts[: len(parent_parts) - up]
        return (*anchor, *extra), ("",)
    return extra, abs_bases


def _resolve_py_import_from_targets(
    node: ast.ImportFrom,
    rel_path: str,
    parent_parts: tuple[str, ...],
    abs_bases: tuple[str, ...],
    py_files: set[str],
) -> list[str]:
    resolved_base = _resolve_py_import_from_base(node, parent_parts, abs_bases)
    if resolved_base is None:
        return []
    mod_parts, bases = resolved_base
    is_bare_relative = node.level >= 1 and node.module is None
    hits: list[str] = []

    for alias in node.names:
        if alias.name != "*":
            sub = _resolve_py_dotted((*mod_parts, alias.name), bases, py_files)
            if sub is not None:
                hits.append(sub)
                continue
        base_hit = _resolve_py_dotted(mod_parts, bases, py_files)
        if base_hit is not None and not (is_bare_relative and base_hit == rel_path):
            hits.append(base_hit)
    return hits


def _extract_python_imports(
    tree: ast.Module,
    rel_path: str,
    py_index: _PyRepoIndex,
) -> list[str]:
    parent_parts, abs_bases = _compute_py_import_context(rel_path, py_index)
    targets: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hit = _resolve_py_dotted(
                    _split_dotted_module(alias.name), abs_bases, py_index.py_files
                )
                if hit is not None:
                    targets.add(hit)
        elif isinstance(node, ast.ImportFrom):
            targets.update(
                _resolve_py_import_from_targets(
                    node, rel_path, parent_parts, abs_bases, py_index.py_files
                )
            )

    return sorted(targets)


@dataclass
class _PythonSymbolAnalyzer:
    is_init: bool
    has_dunder_all: bool = False
    dunder_all: list[str] = field(default_factory=list)
    from_imported: set[str] = field(default_factory=set)
    star_reexports: int = 0
    local_defined: set[str] = field(default_factory=set)
    public_local: set[str] = field(default_factory=set)

    def _record_local(self, name: str) -> None:
        if name == "__all__":
            return
        self.local_defined.add(name)
        if not name.startswith("_"):
            self.public_local.add(name)

    def _set_dunder_all(self, expr: ast.AST | None) -> None:
        if expr is None:
            return
        seq = _extract_str_sequence(expr)
        if seq is not None:
            self.has_dunder_all = True
            self.dunder_all = list(seq)

    def _visit_import_from(self, stmt: ast.ImportFrom) -> None:
        if stmt.module == "__future__":
            return
        for alias in stmt.names:
            if alias.name == "*":
                self.star_reexports += 1
            else:
                self.from_imported.add(alias.asname or alias.name)

    def _visit_assign(self, stmt: ast.Assign) -> None:
        for tgt in stmt.targets:
            if isinstance(tgt, ast.Name) and tgt.id == "__all__":
                self._set_dunder_all(stmt.value)
            else:
                for nm in _collect_assign_names(tgt):
                    self._record_local(nm)

    def _visit_ann_assign(self, stmt: ast.AnnAssign) -> None:
        if not isinstance(stmt.target, ast.Name):
            return
        if stmt.target.id == "__all__":
            self._set_dunder_all(stmt.value)
        else:
            self._record_local(stmt.target.id)

    def _visit_aug_assign(self, stmt: ast.AugAssign) -> None:
        if (
            self.has_dunder_all
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == "__all__"
            and isinstance(stmt.op, ast.Add)
        ):
            seq = _extract_str_sequence(stmt.value)
            if seq is not None:
                self.dunder_all.extend(seq)

    def visit_body(self, body: list[ast.stmt]) -> tuple[int, int]:
        for stmt in body:
            if isinstance(stmt, ast.ImportFrom):
                self._visit_import_from(stmt)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._record_local(stmt.name)
            elif isinstance(stmt, ast.TypeAlias):
                self._record_local(stmt.name.id)
            elif isinstance(stmt, ast.Assign):
                self._visit_assign(stmt)
            elif isinstance(stmt, ast.AnnAssign):
                self._visit_ann_assign(stmt)
            elif isinstance(stmt, ast.AugAssign):
                self._visit_aug_assign(stmt)
        return self._finalize()

    def _finalize(self) -> tuple[int, int]:
        if self.has_dunder_all:
            reexp = sum(
                1
                for sym in self.dunder_all
                if sym in self.from_imported and sym not in self.local_defined
            )
            return len(self.dunder_all), reexp

        if self.is_init:
            reexp_names = {
                sym
                for sym in self.from_imported
                if not sym.startswith("_") and sym not in self.local_defined
            }
            pub = len(self.public_local | reexp_names) + self.star_reexports
            return pub, len(reexp_names) + self.star_reexports

        return len(self.public_local), 0


def _docstring_line_span(node: ast.AST) -> list[int]:
    if not isinstance(node, PY_DOCSTRING_HOST_TYPES) or not node.body:
        return []
    first = node.body[0]
    if not (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return []
    header_ln = getattr(node, "lineno", -1)
    end_ln = first.end_lineno or first.lineno
    return [ln for ln in range(first.lineno, end_ln + 1) if ln != header_ln]


def _collect_python_docstring_lines(tree: ast.Module) -> set[int]:
    doc_lines: set[int] = set()
    for node in ast.walk(tree):
        doc_lines.update(_docstring_line_span(node))
    return doc_lines


def _collect_python_pure_import_lines(
    tree: ast.Module, docstring_lines: set[int]
) -> set[int]:
    import_lines: set[int] = set()
    other_stmt_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            end_ln = node.end_lineno or node.lineno
            import_lines.update(range(node.lineno, end_ln + 1))
        elif (
            isinstance(node, ast.stmt)
            and not isinstance(node, PY_COMPOUND_STMT_TYPES)
            and node.lineno not in docstring_lines
        ):
            other_stmt_lines.add(node.lineno)
    return import_lines - other_stmt_lines


def _fallback_python_code_lines(raw_lines: list[str]) -> set[int]:
    return {
        idx
        for idx, raw in enumerate(raw_lines, start=1)
        if raw.strip() and not raw.lstrip().startswith("#")
    }


def _collect_python_code_lines(source: str) -> set[int]:
    raw_lines = source.splitlines()
    total_lines = len(raw_lines)
    code_lines: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in PY_IGNORED_TOKEN_TYPES:
                continue
            for ln in range(tok.start[0], tok.end[0] + 1):
                if 1 <= ln <= total_lines and raw_lines[ln - 1].strip():
                    code_lines.add(ln)
    except tokenize.TokenError:
        return _fallback_python_code_lines(raw_lines)
    return code_lines


def _count_python_impl_lines(source: str, tree: ast.Module) -> int:
    doc_lines = _collect_python_docstring_lines(tree)
    pure_imports = _collect_python_pure_import_lines(tree, doc_lines)
    code_lines = _collect_python_code_lines(source)
    return len(code_lines - doc_lines - pure_imports)


def _scan_python_file(
    rel_path: str,
    source: str,
    py_index: _PyRepoIndex,
) -> _RawUnit:
    is_init = Path(rel_path).name == "__init__.py"
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError:
        fallback_lines = sum(
            1
            for raw in source.splitlines()
            if raw.strip() and not raw.lstrip().startswith(("#", "import ", "from "))
        )
        return _RawUnit(
            node_id=rel_path,
            language="python",
            files=[rel_path],
            public_symbols=0,
            impl_lines=fallback_lines,
            reexport_symbols=0,
            imports=[],
            is_facade=is_init,
        )

    imports = _extract_python_imports(tree, rel_path, py_index)
    pub_syms, reexp_syms = _PythonSymbolAnalyzer(is_init=is_init).visit_body(tree.body)
    impl_lines = _count_python_impl_lines(source, tree)
    return _RawUnit(
        node_id=rel_path,
        language="python",
        files=[rel_path],
        public_symbols=pub_syms,
        impl_lines=impl_lines,
        reexport_symbols=reexp_syms,
        imports=imports,
        is_facade=is_init,
    )


# ---------------------------------------------------------------------------
# 3. TypeScript / JavaScript Static Scanner & JSONC tsconfig Resolver
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _JsToken:
    kind: str  # "IDENT", "STRING", "PUNCT", "OTHER"
    text: str
    value: str
    line: int
    end_line: int


@dataclass(frozen=True)
class _TsConfigRuleSet:
    config_dir: Path
    base_url_dir: Path | None
    paths_base_dir: Path
    exact_paths: dict[str, tuple[str, ...]]
    wildcard_paths: tuple[tuple[str, str, tuple[str, ...]], ...]


def _consume_json_string(text: str, start_idx: int, out: list[str]) -> int:
    total = len(text)
    out.append('"')
    idx = start_idx + 1
    while idx < total:
        ch = text[idx]
        out.append(ch)
        if ch == "\\" and idx + 1 < total:
            out.append(text[idx + 1])
            idx += 2
            continue
        idx += 1
        if ch == '"':
            break
    return idx


def _skip_jsonc_block_comment(text: str, start_idx: int, out: list[str]) -> int:
    total = len(text)
    idx = start_idx + 2
    while idx < total:
        if text[idx] == "*" and idx + 1 < total and text[idx + 1] == "/":
            return idx + 2
        if text[idx] == "\n":
            out.append("\n")
        idx += 1
    return idx


def _strip_jsonc_comments(raw: str) -> str:
    out: list[str] = []
    idx = 0
    total = len(raw)
    while idx < total:
        ch = raw[idx]
        nxt = raw[idx + 1] if idx + 1 < total else ""
        if ch == '"':
            idx = _consume_json_string(raw, idx, out)
        elif ch == "/" and nxt == "/":
            nl = raw.find("\n", idx + 2)
            idx = total if nl == -1 else nl
        elif ch == "/" and nxt == "*":
            idx = _skip_jsonc_block_comment(raw, idx, out)
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def _is_trailing_json_comma(text: str, comma_idx: int) -> bool:
    total = len(text)
    look = comma_idx + 1
    while look < total and text[look] in " \t\r\n":
        look += 1
    return look < total and text[look] in "}]"


def _strip_jsonc_trailing_commas(text: str) -> str:
    out: list[str] = []
    idx = 0
    total = len(text)
    while idx < total:
        ch = text[idx]
        if ch == '"':
            idx = _consume_json_string(text, idx, out)
        elif ch == "," and _is_trailing_json_comma(text, idx):
            idx += 1
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def _strip_jsonc(raw: str) -> str:
    """Strip // and /* */ comments and trailing commas while preserving strings."""
    return _strip_jsonc_trailing_commas(_strip_jsonc_comments(raw))


def _load_tsconfig_compiler_options(
    config_path: Path, seen: set[Path] | None = None
) -> tuple[Path, dict[str, object]]:
    visited = set() if seen is None else seen
    resolved_cfg = config_path.resolve()
    if resolved_cfg in visited or not resolved_cfg.is_file():
        return resolved_cfg.parent, {}
    visited.add(resolved_cfg)

    try:
        raw = resolved_cfg.read_text(encoding="utf-8", errors="replace")
        parsed = json.loads(_strip_jsonc(raw))
    except (OSError, json.JSONDecodeError):
        return resolved_cfg.parent, {}

    if not isinstance(parsed, dict):
        return resolved_cfg.parent, {}

    merged_opts: dict[str, object] = {}
    extends_val = parsed.get("extends")
    if isinstance(extends_val, str) and extends_val.startswith("."):
        parent_cfg = (resolved_cfg.parent / extends_val).resolve()
        if parent_cfg.suffix == "" and parent_cfg.with_suffix(".json").is_file():
            parent_cfg = parent_cfg.with_suffix(".json")
        if parent_cfg.is_file():
            _, inherited_opts = _load_tsconfig_compiler_options(parent_cfg, visited)
            merged_opts.update(inherited_opts)

    own_opts = parsed.get("compilerOptions")
    if isinstance(own_opts, dict):
        merged_opts.update(own_opts)

    return resolved_cfg.parent, merged_opts


def _parse_tsconfig_paths(
    raw_paths: object,
) -> tuple[dict[str, tuple[str, ...]], tuple[tuple[str, str, tuple[str, ...]], ...]]:
    if not isinstance(raw_paths, dict):
        return {}, ()
    exact_paths: dict[str, tuple[str, ...]] = {}
    wildcards: list[tuple[str, str, tuple[str, ...]]] = []

    for pattern, targets in raw_paths.items():
        if not isinstance(pattern, str) or not isinstance(targets, list):
            continue
        valid_targets = tuple(t for t in targets if isinstance(t, str))
        if not valid_targets:
            continue
        if "*" in pattern:
            prefix, suffix = pattern.split("*", 1)
            wildcards.append((prefix, suffix, valid_targets))
        else:
            exact_paths[pattern] = valid_targets

    wildcards.sort(key=lambda item: (-len(item[0]), -len(item[1]), item[0]))
    return exact_paths, tuple(wildcards)


def _build_tsconfig_ruleset(config_path: Path) -> _TsConfigRuleSet | None:
    cfg_dir, opts = _load_tsconfig_compiler_options(config_path)
    if not opts:
        return None

    base_url_raw = opts.get("baseUrl")
    base_url_dir = (
        (cfg_dir / base_url_raw).resolve()
        if isinstance(base_url_raw, str) and base_url_raw.strip()
        else None
    )
    paths_base_dir = base_url_dir if base_url_dir is not None else cfg_dir
    exact_paths, wildcards = _parse_tsconfig_paths(opts.get("paths"))

    if base_url_dir is None and not exact_paths and not wildcards:
        return None

    return _TsConfigRuleSet(
        config_dir=cfg_dir,
        base_url_dir=base_url_dir,
        paths_base_dir=paths_base_dir,
        exact_paths=exact_paths,
        wildcard_paths=wildcards,
    )


def _can_start_js_regex(prev: _JsToken | None) -> bool:
    if prev is None:
        return True
    if prev.kind == "PUNCT":
        return prev.text not in JS_NON_REGEX_PUNCT
    if prev.kind == "IDENT":
        return prev.text in JS_REGEX_PRECEDING_KEYWORDS
    return False


def _consume_regex_flags(source: str, idx: int) -> int:
    total = len(source)
    while idx < total and source[idx].isalpha():
        idx += 1
    return idx


def _next_regex_char_class(ch: str, in_char_class: bool) -> bool:
    if ch == "[":
        return True
    if ch == "]":
        return False
    return in_char_class


def _scan_js_regex_end(source: str, slash_idx: int) -> int | None:
    """Return index past regex literal if valid single-line regex, else None."""
    total = len(source)
    idx = slash_idx + 1
    in_char_class = False
    while idx < total:
        ch = source[idx]
        if ch in "\r\n":
            return None
        if ch == "\\":
            if idx + 1 >= total or source[idx + 1] in "\r\n":
                return None
            idx += 2
            continue
        if ch == "/" and not in_char_class:
            return _consume_regex_flags(source, idx + 1)
        in_char_class = _next_regex_char_class(ch, in_char_class)
        idx += 1
    return None


@dataclass
class _JsLexer:
    source: str
    total: int = field(init=False)
    idx: int = 0
    line: int = 1
    brace_depth: int = 0
    template_stack: list[int] = field(default_factory=list)
    tokens: list[_JsToken] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.total = len(self.source)

    def _skip_line_comment(self) -> None:
        nl = self.source.find("\n", self.idx + 2)
        self.idx = self.total if nl == -1 else nl

    def _skip_block_comment(self) -> None:
        end = self.source.find("*/", self.idx + 2)
        if end == -1:
            self.line += self.source.count("\n", self.idx + 2)
            self.idx = self.total
            return
        self.line += self.source.count("\n", self.idx + 2, end)
        self.idx = end + 2

    def _consume_escape(self, out: list[str]) -> None:
        if self.idx + 1 >= self.total:
            self.idx += 1
            return
        nxt = self.source[self.idx + 1]
        if nxt == "\n":
            self.line += 1
        out.append(nxt)
        self.idx += 2

    def _read_quoted_string(self, quote: str) -> None:
        start_line = self.line
        self.idx += 1
        chars: list[str] = []
        while self.idx < self.total:
            cur = self.source[self.idx]
            if cur == "\\":
                self._consume_escape(chars)
                continue
            self.idx += 1
            if cur == quote:
                break
            if cur == "\n":
                self.line += 1
            chars.append(cur)
        val = "".join(chars)
        self.tokens.append(
            _JsToken("STRING", f"{quote}{val}{quote}", val, start_line, self.line)
        )

    def _read_template_chunk(self) -> tuple[str, bool]:
        self.idx += 1
        buf: list[str] = []
        while self.idx < self.total:
            ch = self.source[self.idx]
            if ch == "\\":
                self._consume_escape(buf)
                continue
            if ch == "`":
                self.idx += 1
                return "".join(buf), True
            if ch == "$" and self.idx + 1 < self.total and self.source[self.idx + 1] == "{":
                self.idx += 2
                return "".join(buf), False
            if ch == "\n":
                self.line += 1
            buf.append(ch)
            self.idx += 1
        return "".join(buf), True

    def _read_template_start(self) -> None:
        start_line = self.line
        chunk_val, closed = self._read_template_chunk()
        if closed:
            self.tokens.append(
                _JsToken("STRING", f"`{chunk_val}`", chunk_val, start_line, self.line)
            )
        else:
            self.tokens.append(_JsToken("OTHER", "`${", "", start_line, self.line))
            self.template_stack.append(self.brace_depth)

    def _read_template_resume(self) -> None:
        self.template_stack.pop()
        start_line = self.line
        _, closed = self._read_template_chunk()
        marker = "}`" if closed else "}${"
        self.tokens.append(_JsToken("OTHER", marker, "", start_line, self.line))
        if not closed:
            self.template_stack.append(self.brace_depth)

    def _try_slash_construct(self) -> bool:
        nxt = self.source[self.idx + 1] if self.idx + 1 < self.total else ""
        if nxt == "/":
            self._skip_line_comment()
            return True
        if nxt == "*":
            self._skip_block_comment()
            return True
        prev = self.tokens[-1] if self.tokens else None
        if _can_start_js_regex(prev):
            regex_end = _scan_js_regex_end(self.source, self.idx)
            if regex_end is not None:
                raw = self.source[self.idx : regex_end]
                self.tokens.append(_JsToken("OTHER", raw, "", self.line, self.line))
                self.idx = regex_end
                return True
        return False

    def _read_word_or_number(self, *, is_ident: bool) -> None:
        start = self.idx
        self.idx += 1
        extra_chars = "_$" if is_ident else "_."
        while self.idx < self.total and (
            self.source[self.idx].isalnum() or self.source[self.idx] in extra_chars
        ):
            self.idx += 1
        word = self.source[start : self.idx]
        kind = "IDENT" if is_ident else "OTHER"
        self.tokens.append(_JsToken(kind, word, word, self.line, self.line))

    def _read_punct(self) -> None:
        two = self.source[self.idx : self.idx + 2]
        if two in JS_TWO_CHAR_PUNCT:
            self.tokens.append(_JsToken("PUNCT", two, two, self.line, self.line))
            self.idx += 2
            return
        ch = self.source[self.idx]
        if ch == "{":
            self.brace_depth += 1
        elif ch == "}" and self.brace_depth > 0:
            self.brace_depth -= 1
        self.tokens.append(_JsToken("PUNCT", ch, ch, self.line, self.line))
        self.idx += 1

    def _consume_whitespace(self, ch: str) -> None:
        if ch == "\n":
            self.line += 1
        self.idx += 1

    def _is_template_close_brace(self, ch: str) -> bool:
        return (
            ch == "}"
            and bool(self.template_stack)
            and self.brace_depth == self.template_stack[-1]
        )

    def tokenize(self) -> list[_JsToken]:
        while self.idx < self.total:
            ch = self.source[self.idx]
            if ch in " \t\r\f\v\n":
                self._consume_whitespace(ch)
            elif ch == "/" and self._try_slash_construct():
                continue
            elif ch in ("'", '"'):
                self._read_quoted_string(ch)
            elif ch == "`":
                self._read_template_start()
            elif self._is_template_close_brace(ch):
                self._read_template_resume()
            elif ch.isalpha() or ch in "_$":
                self._read_word_or_number(is_ident=True)
            elif ch.isdigit():
                self._read_word_or_number(is_ident=False)
            else:
                self._read_punct()
        return self.tokens


def _tokenize_ts_js(source: str) -> list[_JsToken]:
    """Single-pass JS/TS tokenizer stripping comments and isolating strings/regexes."""
    return _JsLexer(source).tokenize()


def _skip_ts_brace_block(tokens: list[_JsToken], open_idx: int) -> int:
    total = len(tokens)
    depth = 0
    cur = open_idx
    while cur < total:
        if tokens[cur].text == "{":
            depth += 1
        elif tokens[cur].text == "}":
            depth -= 1
            if depth == 0:
                return cur + 1
        cur += 1
    return total


def _skip_ts_import_attributes(tokens: list[_JsToken], idx: int) -> int:
    """Advance past optional `with { ... }` / `assert { ... }` and trailing `;`."""
    total = len(tokens)
    if (
        idx + 1 < total
        and tokens[idx].kind == "IDENT"
        and tokens[idx].text in {"with", "assert"}
        and tokens[idx + 1].text == "{"
    ):
        idx = _skip_ts_brace_block(tokens, idx + 1)
    if idx < total and tokens[idx].text == ";":
        idx += 1
    return idx


def _count_brace_export_items(
    tokens: list[_JsToken], open_idx: int
) -> tuple[int, int]:
    """Return (item_count, close_idx) for `export { a, b as c }`."""
    total = len(tokens)
    idx = open_idx + 1
    items = 0
    has_token_in_slot = False
    while idx < total:
        txt = tokens[idx].text
        if txt == "}":
            return items + (1 if has_token_in_slot else 0), idx
        if txt == ",":
            if has_token_in_slot:
                items += 1
                has_token_in_slot = False
        else:
            has_token_in_slot = True
        idx += 1
    return items, total - 1


def _declarator_depth_delta(
    tokens: list[_JsToken], idx: int, start_idx: int, angle: int
) -> tuple[int, int]:
    txt = tokens[idx].text
    if txt in "([{":
        return 1, 0
    if txt in ")]}":
        return -1, 0
    if txt == "<" and idx > start_idx and tokens[idx - 1].text == ":":
        return 0, 1
    if txt == ">" and angle > 0:
        return 0, -1
    return 0, 0


def _should_stop_var_declarator_scan(tok: _JsToken, start_line: int) -> bool:
    if tok.text == ";":
        return True
    return (
        tok.line > start_line
        and tok.kind == "IDENT"
        and tok.text in JS_DECL_BREAK_KEYWORDS
    )


def _count_var_export_declarators(tokens: list[_JsToken], start_idx: int) -> int:
    """Count top-level declarators in `export const a = 1, b = 2;`."""
    total = len(tokens)
    if start_idx >= total:
        return 1
    count = 1
    group_depth = 0
    angle = 0
    start_line = tokens[start_idx].line

    for idx in range(start_idx, total):
        tok = tokens[idx]
        if group_depth == 0 and angle == 0:
            if _should_stop_var_declarator_scan(tok, start_line):
                break
            if tok.text == ",":
                count += 1
                continue
        d_group, d_angle = _declarator_depth_delta(tokens, idx, start_idx, angle)
        group_depth = max(0, group_depth + d_group)
        angle = max(0, angle + d_angle)

    return count


@dataclass
class _TsJsFeatureAnalyzer:
    tokens: list[_JsToken]
    total: int = field(init=False)
    specifiers: list[str] = field(default_factory=list)
    excluded_indices: set[int] = field(default_factory=set)
    public_symbols: int = 0
    reexport_symbols: int = 0
    cjs_exports: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.total = len(self.tokens)

    def _collect_dynamic_calls(self) -> None:
        for idx, tok in enumerate(self.tokens):
            if (
                tok.kind != "IDENT"
                or tok.text not in {"import", "require"}
                or idx + 2 >= self.total
                or self.tokens[idx + 1].text != "("
                or self.tokens[idx + 2].kind != "STRING"
            ):
                continue
            prev_txt = self.tokens[idx - 1].text if idx > 0 else ""
            if prev_txt == "." or (tok.text == "require" and prev_txt == "function"):
                continue
            self.specifiers.append(self.tokens[idx + 2].value)

    def _is_static_import_start(self, idx: int) -> bool:
        tok = self.tokens[idx]
        if tok.kind != "IDENT" or tok.text != "import" or idx + 1 >= self.total:
            return False
        if self.tokens[idx + 1].text in {"(", "."}:
            return False
        return idx == 0 or self.tokens[idx - 1].text not in JS_IMPORT_EXPR_PRECEDERS

    def _match_import_equals_require(self, eq_idx: int) -> int | None:
        if (
            eq_idx + 4 < self.total
            and self.tokens[eq_idx + 1].text == "require"
            and self.tokens[eq_idx + 2].text == "("
            and self.tokens[eq_idx + 3].kind == "STRING"
            and self.tokens[eq_idx + 4].text == ")"
        ):
            end_req = eq_idx + 5
            if end_req < self.total and self.tokens[end_req].text == ";":
                end_req += 1
            return end_req
        return None

    def _eval_import_clause_token(self, cur: int) -> tuple[bool, int | None]:
        ctok = self.tokens[cur]
        if (
            ctok.kind == "IDENT"
            and ctok.text == "from"
            and cur + 1 < self.total
            and self.tokens[cur + 1].kind == "STRING"
        ):
            self.specifiers.append(self.tokens[cur + 1].value)
            return True, _skip_ts_import_attributes(self.tokens, cur + 2)
        if ctok.text == "=":
            return True, self._match_import_equals_require(cur)
        if ctok.text == ";" or (
            ctok.kind == "IDENT" and ctok.text in {"export", "import"}
        ):
            return True, None
        return False, None

    def _scan_import_clause_end(self, start_idx: int) -> int | None:
        inner_brace = 0
        for cur in range(start_idx, self.total):
            txt = self.tokens[cur].text
            if txt == "{":
                inner_brace += 1
            elif txt == "}" and inner_brace > 0:
                inner_brace -= 1
            elif inner_brace == 0:
                done, end_idx = self._eval_import_clause_token(cur)
                if done:
                    return end_idx
        return None

    def _consume_static_import(self, idx: int) -> int:
        if self.tokens[idx + 1].kind == "STRING":
            self.specifiers.append(self.tokens[idx + 1].value)
            end_idx = _skip_ts_import_attributes(self.tokens, idx + 2)
            self.excluded_indices.update(range(idx, end_idx))
            return end_idx

        matched_end = self._scan_import_clause_end(idx + 1)
        if matched_end is not None:
            self.excluded_indices.update(range(idx, matched_end))
            return matched_end
        return idx + 1

    def _consume_star_export(self, export_idx: int, star_idx: int) -> int:
        self.public_symbols += 1
        self.reexport_symbols += 1
        look = star_idx + 1
        if (
            look + 1 < self.total
            and self.tokens[look].text == "as"
            and self.tokens[look + 1].kind == "IDENT"
        ):
            look += 2
        if (
            look + 1 < self.total
            and self.tokens[look].kind == "IDENT"
            and self.tokens[look].text == "from"
            and self.tokens[look + 1].kind == "STRING"
        ):
            self.specifiers.append(self.tokens[look + 1].value)
            end_idx = _skip_ts_import_attributes(self.tokens, look + 2)
            self.excluded_indices.update(range(export_idx, end_idx))
            return end_idx
        return look

    def _consume_named_export(self, export_idx: int, brace_idx: int) -> int:
        item_count, close_idx = _count_brace_export_items(self.tokens, brace_idx)
        self.public_symbols += item_count
        after = close_idx + 1
        if (
            after + 1 < self.total
            and self.tokens[after].kind == "IDENT"
            and self.tokens[after].text == "from"
            and self.tokens[after + 1].kind == "STRING"
        ):
            self.reexport_symbols += item_count
            self.specifiers.append(self.tokens[after + 1].value)
            end_idx = _skip_ts_import_attributes(self.tokens, after + 2)
            self.excluded_indices.update(range(export_idx, end_idx))
            return end_idx
        return after

    def _consume_decl_export(self, export_idx: int, cur: int) -> int:
        if cur < self.total and self.tokens[cur].kind == "IDENT" and self.tokens[cur].text == "default":
            self.public_symbols += 1
            return cur + 1

        while (
            cur < self.total
            and self.tokens[cur].kind == "IDENT"
            and self.tokens[cur].text in {"declare", "abstract", "async"}
        ):
            cur += 1

        if cur < self.total and self.tokens[cur].kind == "IDENT":
            kw = self.tokens[cur].text
            if kw in {"function", "class", "interface", "type", "enum", "namespace"}:
                self.public_symbols += 1
            elif kw in {"const", "let", "var"}:
                self.public_symbols += _count_var_export_declarators(
                    self.tokens, cur + 1
                )
        return export_idx + 1

    def _consume_export(self, idx: int) -> int:
        cur = idx + 1
        if (
            self.tokens[cur].kind == "IDENT"
            and self.tokens[cur].text == "type"
            and cur + 1 < self.total
            and self.tokens[cur + 1].text in {"{", "*"}
        ):
            cur += 1

        if cur < self.total and self.tokens[cur].text == "*":
            return self._consume_star_export(idx, cur)
        if cur < self.total and self.tokens[cur].text == "{":
            return self._consume_named_export(idx, cur)
        return self._consume_decl_export(idx, cur)

    def _check_cjs_export(self, idx: int) -> None:
        if idx + 3 >= self.total or self.tokens[idx + 1].text != "." or self.tokens[idx + 3].text != "=":
            return
        head = self.tokens[idx].text
        prop = self.tokens[idx + 2].text
        if head == "exports" and self.tokens[idx + 2].kind == "IDENT" and prop != "__esModule":
            self.cjs_exports.add(prop)
        elif head == "module" and prop == "exports":
            self.cjs_exports.add("__default__")

    def _is_export_start(self, idx: int) -> bool:
        tok = self.tokens[idx]
        return (
            tok.kind == "IDENT"
            and tok.text == "export"
            and (idx == 0 or self.tokens[idx - 1].text != ".")
            and idx + 1 < self.total
        )

    def _step_top_level_token(self, idx: int) -> int:
        if self._is_static_import_start(idx):
            return self._consume_static_import(idx)
        if self._is_export_start(idx):
            return self._consume_export(idx)
        tok = self.tokens[idx]
        if tok.kind == "IDENT" and tok.text in {"exports", "module"}:
            self._check_cjs_export(idx)
        return idx + 1

    def _scan_top_level_statements(self) -> None:
        brace_depth = 0
        idx = 0
        while idx < self.total:
            tok = self.tokens[idx]
            if tok.kind == "PUNCT" and tok.text in "{}":
                brace_depth = max(0, brace_depth + (1 if tok.text == "{" else -1))
                idx += 1
            elif brace_depth != 0:
                idx += 1
            else:
                idx = self._step_top_level_token(idx)

    def _count_impl_lines(self, source: str) -> int:
        raw_lines = source.splitlines()
        total_lines = len(raw_lines)
        impl_line_set: set[int] = set()
        for t_idx, tok in enumerate(self.tokens):
            if t_idx in self.excluded_indices:
                continue
            for ln in range(tok.line, tok.end_line + 1):
                if 1 <= ln <= total_lines and raw_lines[ln - 1].strip():
                    impl_line_set.add(ln)
        return len(impl_line_set)

    def analyze(self, source: str) -> tuple[list[str], int, int, int]:
        self._collect_dynamic_calls()
        self._scan_top_level_statements()
        pub_syms = self.public_symbols or len(self.cjs_exports)
        return (
            self.specifiers,
            pub_syms,
            self.reexport_symbols,
            self._count_impl_lines(source),
        )


def _extract_ts_js_features(source: str) -> tuple[list[str], int, int, int]:
    """Return (specifiers, public_symbols, reexport_symbols, impl_lines)."""
    return _TsJsFeatureAnalyzer(_tokenize_ts_js(source)).analyze(source)


def _try_ts_nodenext_remap(rel: str, ts_files: set[str]) -> str | None:
    suffix = Path(rel).suffix.lower()
    if suffix not in TS_NODENEXT_REMAP:
        return None
    stem_rel = rel[: -len(suffix)]
    for mapped_ext in TS_NODENEXT_REMAP[suffix]:
        remapped = f"{stem_rel}{mapped_ext}"
        if remapped in ts_files:
            return remapped
    return None


def _resolve_ts_candidate_path(
    candidate: Path,
    root_dir: Path,
    ts_files: set[str],
) -> str | None:
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_dir):
        return None
    rel = resolved.relative_to(root_dir).as_posix()
    if rel in ts_files:
        return rel

    remapped = _try_ts_nodenext_remap(rel, ts_files)
    if remapped is not None:
        return remapped

    for ext in TS_RESOLVE_EXTS:
        if f"{rel}{ext}" in ts_files:
            return f"{rel}{ext}"

    index_prefix = "" if rel == "." else f"{rel}/"
    for ext in TS_RESOLVE_EXTS:
        if f"{index_prefix}index{ext}" in ts_files:
            return f"{index_prefix}index{ext}"
    return None


def _find_nearest_tsconfig(
    file_dir: Path,
    root_dir: Path,
    cache: dict[Path, _TsConfigRuleSet | None],
) -> _TsConfigRuleSet | None:
    cur = file_dir
    visited_dirs: list[Path] = []
    result: _TsConfigRuleSet | None = None

    while True:
        if cur in cache:
            result = cache[cur]
            break
        visited_dirs.append(cur)
        for cfg_name in ("tsconfig.json", "jsconfig.json"):
            cfg_file = cur / cfg_name
            if cfg_file.is_file():
                result = _build_tsconfig_ruleset(cfg_file)
                break
        if result is not None or cur == root_dir or not cur.is_relative_to(root_dir):
            break
        cur = cur.parent

    for d in visited_dirs:
        cache[d] = result
    return result


def _match_tsconfig_wildcards(
    spec: str,
    ruleset: _TsConfigRuleSet,
    root_dir: Path,
    ts_files: set[str],
) -> str | None:
    for prefix, suffix, targets in ruleset.wildcard_paths:
        if not (
            spec.startswith(prefix)
            and spec.endswith(suffix)
            and len(spec) >= len(prefix) + len(suffix)
        ):
            continue
        end_pos = len(spec) - len(suffix) if suffix else len(spec)
        captured = spec[len(prefix) : end_pos]
        for target in targets:
            mapped = target.replace("*", captured, 1)
            hit = _resolve_ts_candidate_path(
                ruleset.paths_base_dir / mapped, root_dir, ts_files
            )
            if hit is not None:
                return hit
    return None


def _resolve_ts_specifier(
    raw_spec: str,
    importing_rel: str,
    root_dir: Path,
    ts_files: set[str],
    tsconfig_cache: dict[Path, _TsConfigRuleSet | None],
) -> str | None:
    spec = raw_spec.split("?", 1)[0].split("#", 1)[0].strip()
    if not spec:
        return None

    importing_dir = (root_dir / importing_rel).parent
    if spec.startswith(("./", "../")) or spec in {".", ".."}:
        return _resolve_ts_candidate_path(importing_dir / spec, root_dir, ts_files)

    ruleset = _find_nearest_tsconfig(importing_dir, root_dir, tsconfig_cache)
    if ruleset is None:
        return None

    for target in ruleset.exact_paths.get(spec, ()):
        hit = _resolve_ts_candidate_path(
            ruleset.paths_base_dir / target, root_dir, ts_files
        )
        if hit is not None:
            return hit

    wildcard_hit = _match_tsconfig_wildcards(spec, ruleset, root_dir, ts_files)
    if wildcard_hit is not None:
        return wildcard_hit

    if ruleset.base_url_dir is not None:
        return _resolve_ts_candidate_path(
            ruleset.base_url_dir / spec, root_dir, ts_files
        )
    return None


def _scan_ts_js_file(
    rel_path: str,
    source: str,
    root_dir: Path,
    ts_files: set[str],
    tsconfig_cache: dict[Path, _TsConfigRuleSet | None],
) -> _RawUnit:
    raw_specs, pub_syms, reexp_syms, impl_lines = _extract_ts_js_features(source)
    resolved_targets: set[str] = set()
    for spec in raw_specs:
        hit = _resolve_ts_specifier(
            spec, rel_path, root_dir, ts_files, tsconfig_cache
        )
        if hit is not None:
            resolved_targets.add(hit)

    return _RawUnit(
        node_id=rel_path,
        language="ts-js",
        files=[rel_path],
        public_symbols=pub_syms,
        impl_lines=impl_lines,
        reexport_symbols=reexp_syms,
        imports=sorted(resolved_targets),
        is_facade=(Path(rel_path).stem == "index"),
    )


# ---------------------------------------------------------------------------
# 4. C / C++ Static Scanner & Header/Source Pairing
# ---------------------------------------------------------------------------


def _group_cpp_by_dir_and_stem(paths: list[str]) -> dict[tuple[str, str], list[str]]:
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for rel in paths:
        p = Path(rel)
        dir_key = "" if p.parent.as_posix() == "." else p.parent.as_posix()
        grouped[(dir_key, p.stem)].append(rel)
    return grouped


def _group_cpp_by_tree_segment(
    paths: list[str], excluded: set[str], segment: str
) -> dict[tuple[str, str], list[str]]:
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for rel in paths:
        if rel in excluded:
            continue
        parts = Path(rel).with_suffix("").parts
        if segment not in parts:
            continue
        idx = parts.index(segment)
        tail = "/".join(parts[idx + 1 :])
        if tail:
            grouped[("/".join(parts[:idx]), tail)].append(rel)
    return grouped


def _format_cpp_pair_node_id(
    key: tuple[str, str], *, cross_tree: bool
) -> str:
    prefix, tail = key
    if cross_tree:
        return f"{prefix}/src/{tail}" if prefix else f"src/{tail}"
    return f"{prefix}/{tail}" if prefix else tail


def _collect_unambiguous_cpp_pairs(
    hdr_groups: dict[tuple[str, str], list[str]],
    src_groups: dict[tuple[str, str], list[str]],
    used_node_ids: set[str],
    *,
    cross_tree: bool,
) -> tuple[list[tuple[str, list[str]]], set[str], set[str]]:
    units: list[tuple[str, list[str]]] = []
    paired_h: set[str] = set()
    paired_s: set[str] = set()
    for key in sorted(set(hdr_groups) & set(src_groups)):
        h_list, s_list = hdr_groups[key], src_groups[key]
        node_id = _format_cpp_pair_node_id(key, cross_tree=cross_tree)
        if len(h_list) == 1 and len(s_list) == 1 and node_id not in used_node_ids:
            units.append((node_id, sorted([h_list[0], s_list[0]])))
            used_node_ids.add(node_id)
            paired_h.add(h_list[0])
            paired_s.add(s_list[0])
    return units, paired_h, paired_s


def _pair_cpp_units(cpp_rel_paths: list[str]) -> list[tuple[str, list[str]]]:
    """Pair matching C/C++ header + source files into logical module units."""
    headers = [p for p in cpp_rel_paths if Path(p).suffix.lower() in CPP_HEADER_EXTENSIONS]
    sources = [p for p in cpp_rel_paths if Path(p).suffix.lower() in CPP_SOURCE_EXTENSIONS]
    used_node_ids: set[str] = set()

    units, paired_headers, paired_sources = _collect_unambiguous_cpp_pairs(
        _group_cpp_by_dir_and_stem(headers),
        _group_cpp_by_dir_and_stem(sources),
        used_node_ids,
        cross_tree=False,
    )
    cross_units, cross_h, cross_s = _collect_unambiguous_cpp_pairs(
        _group_cpp_by_tree_segment(headers, paired_headers, "include"),
        _group_cpp_by_tree_segment(sources, paired_sources, "src"),
        used_node_ids,
        cross_tree=True,
    )
    units.extend(cross_units)
    all_paired = paired_headers | paired_sources | cross_h | cross_s

    for rel in cpp_rel_paths:
        if rel not in all_paired:
            units.append((rel, [rel]))

    units.sort(key=lambda item: item[0])
    return units


def _match_cpp_raw_string_delim(source: str, r_idx: int) -> str | None:
    """If `source[r_idx]` starts `R"delim(...`, return `delim`, else None."""
    total = len(source)
    if source[r_idx] != "R" or r_idx + 2 >= total or source[r_idx + 1] != '"':
        return None
    if r_idx > 0 and (source[r_idx - 1].isalnum() or source[r_idx - 1] == "_"):
        return None
    idx = r_idx + 2
    delim_chars: list[str] = []
    while idx < total and len(delim_chars) <= 16:
        ch = source[idx]
        if ch == "(":
            return "".join(delim_chars)
        if ch in " )\\\t\v\f\r\n":
            return None
        delim_chars.append(ch)
        idx += 1
    return None


def _is_cpp_digit_separator(source: str, quote_idx: int) -> bool:
    return (
        quote_idx > 0
        and quote_idx + 1 < len(source)
        and source[quote_idx - 1].isalnum()
        and source[quote_idx + 1].isalnum()
    )


@dataclass
class _CppCommentStringStripper:
    source: str
    total: int = field(init=False)
    idx: int = 0
    out_chars: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.total = len(self.source)

    def _append_masked_span(self, end_idx: int) -> None:
        while self.idx < end_idx:
            self.out_chars.append("\n" if self.source[self.idx] == "\n" else " ")
            self.idx += 1

    def _skip_line_comment(self) -> None:
        nl = self.source.find("\n", self.idx)
        end = self.total if nl == -1 else nl
        self._append_masked_span(end)

    def _skip_block_comment(self) -> None:
        self.out_chars.extend((" ", " "))
        self.idx += 2
        close = self.source.find("*/", self.idx)
        if close == -1:
            self._append_masked_span(self.total)
            return
        self._append_masked_span(close)
        self.out_chars.extend((" ", " "))
        self.idx = close + 2

    def _consume_raw_string(self, delim: str) -> None:
        closing = f'){delim}"'
        self.out_chars.append('"')
        self.idx += 3 + len(delim)
        end_pos = self.source.find(closing, self.idx)
        if end_pos == -1:
            self._append_masked_span(self.total)
            return
        self._append_masked_span(end_pos)
        self.out_chars.append('"')
        self.idx = end_pos + len(closing)

    def _is_include_line_prefix(self) -> bool:
        nl_pos = len(self.out_chars) - 1
        while nl_pos >= 0 and self.out_chars[nl_pos] != "\n":
            nl_pos -= 1
        prefix = "".join(self.out_chars[nl_pos + 1 :]).lstrip()
        return bool(CPP_INCLUDE_PREFIX_RE.match(prefix))

    def _consume_quoted_escape(self, *, keep_text: bool) -> None:
        if keep_text:
            self.out_chars.extend((self.source[self.idx], self.source[self.idx + 1]))
        else:
            nxt_mask = "\n" if self.source[self.idx + 1] == "\n" else " "
            self.out_chars.extend((" ", nxt_mask))
        self.idx += 2

    def _consume_quoted(self, quote: str, *, keep_text: bool) -> None:
        self.out_chars.append('"' if quote == '"' else "0")
        self.idx += 1
        end_marker = '"' if quote == '"' else " "
        while self.idx < self.total:
            cur = self.source[self.idx]
            if cur == "\\" and self.idx + 1 < self.total:
                self._consume_quoted_escape(keep_text=keep_text)
                continue
            self.idx += 1
            if cur == quote:
                self.out_chars.append(end_marker)
                break
            if cur == "\n":
                self.out_chars.append("\n")
                break
            self.out_chars.append(cur if keep_text else " ")

    def strip(self) -> str:
        while self.idx < self.total:
            ch = self.source[self.idx]
            nxt = self.source[self.idx + 1] if self.idx + 1 < self.total else ""
            if ch == "/" and nxt == "/":
                self._skip_line_comment()
            elif ch == "/" and nxt == "*":
                self._skip_block_comment()
            elif ch == "R" and (delim := _match_cpp_raw_string_delim(self.source, self.idx)) is not None:
                self._consume_raw_string(delim)
            elif ch == '"':
                self._consume_quoted('"', keep_text=self._is_include_line_prefix())
            elif ch == "'" and not _is_cpp_digit_separator(self.source, self.idx):
                self._consume_quoted("'", keep_text=False)
            else:
                self.out_chars.append(ch)
                self.idx += 1
        return "".join(self.out_chars)


def _detect_classic_header_guard(
    non_empty_lines: list[tuple[int, str]],
) -> set[int]:
    if len(non_empty_lines) < 3:
        return set()
    first_ln, first_txt = non_empty_lines[0]
    second_ln, second_txt = non_empty_lines[1]
    last_ln, last_txt = non_empty_lines[-1]
    m_ifndef = CPP_IFNDEF_GUARD_RE.match(first_txt)
    m_define = CPP_DEFINE_GUARD_RE.match(second_txt)
    if (
        m_ifndef is None
        or m_define is None
        or CPP_ENDIF_RE.match(last_txt) is None
    ):
        return set()
    guard_name = m_ifndef.group(1) or m_ifndef.group(2)
    return {first_ln, second_ln, last_ln} if guard_name == m_define.group(1) else set()


def _blank_cpp_preprocessor_lines(stripped_lines: list[str]) -> str:
    decl_lines: list[str] = []
    in_continuation = False
    for raw_line in stripped_lines:
        trimmed = raw_line.strip()
        if in_continuation or trimmed.startswith("#"):
            in_continuation = trimmed.endswith("\\")
            decl_lines.append("")
        else:
            decl_lines.append(raw_line)
    return "\n".join(decl_lines)


def _preprocess_cpp(source: str) -> tuple[list[str], int, str]:
    """Strip C/C++ comments and strings in one pass; return (includes, impl_lines, code_only)."""
    stripped_lines = _CppCommentStringStripper(source).strip().splitlines()
    includes: list[str] = []
    excluded_line_nums: set[int] = set()
    non_empty_lines: list[tuple[int, str]] = []

    for ln_num, raw_line in enumerate(stripped_lines, start=1):
        trimmed = raw_line.strip()
        if not trimmed:
            continue
        non_empty_lines.append((ln_num, trimmed))
        inc_match = CPP_INCLUDE_RE.match(trimmed)
        if inc_match is not None:
            spec = inc_match.group(1) or inc_match.group(2)
            if spec:
                includes.append(spec.strip())
            excluded_line_nums.add(ln_num)
        elif CPP_PRAGMA_ONCE_RE.match(trimmed):
            excluded_line_nums.add(ln_num)

    excluded_line_nums.update(_detect_classic_header_guard(non_empty_lines))
    impl_lines = sum(
        1 for ln_num, _ in non_empty_lines if ln_num not in excluded_line_nums
    )
    return includes, impl_lines, _blank_cpp_preprocessor_lines(stripped_lines)


def _skip_balanced_cpp(
    tokens: list[str], idx: int, open_tok: str, close_tok: str
) -> int:
    total = len(tokens)
    depth = 0
    while idx < total:
        if tokens[idx] == open_tok:
            depth += 1
        elif tokens[idx] == close_tok:
            depth -= 1
            if depth == 0:
                return idx + 1
        idx += 1
    return total


def _step_cpp_template_depths(
    tok: str, paren: int, angle: int
) -> tuple[int, int]:
    if tok == "(":
        return paren + 1, angle
    if tok == ")":
        return max(0, paren - 1), angle
    if paren == 0 and tok == "<":
        return paren, angle + 1
    if paren == 0 and tok == ">":
        return paren, angle - 1
    return paren, angle


def _skip_cpp_template_head(tokens: list[str], idx: int) -> int:
    total = len(tokens)
    if idx + 1 >= total or tokens[idx] != "template" or tokens[idx + 1] != "<":
        return idx
    angle = 0
    paren = 0
    for cur in range(idx + 1, total):
        paren, angle = _step_cpp_template_depths(tokens[cur], paren, angle)
        if paren == 0 and angle == 0:
            return cur + 1
    return total


def _is_cpp_out_of_line_member(prefix_tokens: list[str]) -> bool:
    if "::" not in prefix_tokens:
        return False
    last_scope_pos = len(prefix_tokens) - 1 - prefix_tokens[::-1].index("::")
    after_scope = prefix_tokens[last_scope_pos + 1 :]
    return len(after_scope) == 1 or (
        bool(after_scope) and after_scope[0] == "operator"
    )


def _is_cpp_prototype_suffix_valid(
    tokens: list[str],
    first_paren_idx: int,
    after_paren_idx: int,
    stmt_end_idx: int,
) -> bool:
    tail = tokens[after_paren_idx:stmt_end_idx]
    if "=" in tail:
        return any(kw in tail for kw in ("delete", "default", "0"))
    inner_params = tokens[first_paren_idx + 1 : max(first_paren_idx + 1, after_paren_idx - 1)]
    return not (len(inner_params) == 1 and inner_params[0][0].isdigit())


@dataclass
class _CppSymbolCounter:
    tokens: list[str]
    is_header: bool
    total: int = field(init=False)
    idx: int = 0
    symbols: int = 0
    scope_stack: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.total = len(self.tokens)

    def _in_public_ns(self) -> bool:
        return all(scope == "namespace" for scope in self.scope_stack)

    def _skip_statement_or_body(self) -> None:
        while self.idx < self.total and self.tokens[self.idx] not in {";", "{"}:
            self.idx += 1
        if self.idx >= self.total:
            return
        if self.tokens[self.idx] == "{":
            self.idx = _skip_balanced_cpp(self.tokens, self.idx, "{", "}")
        else:
            self.idx += 1

    def _skip_to_semicolon_with_braces(self) -> None:
        while self.idx < self.total and self.tokens[self.idx] != ";":
            if self.tokens[self.idx] == "{":
                self.idx = _skip_balanced_cpp(self.tokens, self.idx, "{", "}")
            else:
                self.idx += 1
        self.idx += 1

    def _consume_namespace(self) -> None:
        look = self.idx + 1
        while look < self.total and self.tokens[look] not in {"{", ";"}:
            look += 1
        if look >= self.total or self.tokens[look] == ";":
            self.idx = look + 1
            return
        scope_kind = "anon_namespace" if look == self.idx + 1 else "namespace"
        self.scope_stack.append(scope_kind)
        self.idx = look + 1

    def _strip_template_prefixes(self) -> None:
        while self.idx < self.total and self.tokens[self.idx] == "template":
            nxt = _skip_cpp_template_head(self.tokens, self.idx)
            if nxt == self.idx:
                break
            self.idx = nxt

    def _consume_type_alias_or_concept(self, kw: str) -> None:
        is_using_ns = (
            kw == "using"
            and self.idx + 1 < self.total
            and self.tokens[self.idx + 1] == "namespace"
        )
        self._skip_to_semicolon_with_braces()
        if self.is_header and not is_using_ns:
            self.symbols += 1

    def _try_consume_tag_type(self) -> bool:
        look = self.idx + 1
        while look < self.total and self.tokens[look] not in {"{", ";", "("}:
            look += 1
        if look < self.total and self.tokens[look] == "(":
            return False
        if look < self.total and self.tokens[look] == "{":
            if self.is_header:
                self.symbols += 1
            self.idx = _skip_balanced_cpp(self.tokens, look, "{", "}")
            self._skip_to_semicolon_with_braces()
            return True
        self.idx = look + 1
        return True

    def _scan_callable_header(self) -> tuple[int, int | None, int, int, str]:
        stmt_start = self.idx
        first_paren: int | None = None
        after_paren = self.idx
        saw_assign = False

        while self.idx < self.total and self.tokens[self.idx] not in {";", "{"}:
            cur_tok = self.tokens[self.idx]
            if cur_tok == "=" and first_paren is None:
                saw_assign = True
                self.idx += 1
            elif cur_tok == "(":
                nxt = _skip_balanced_cpp(self.tokens, self.idx, "(", ")")
                if first_paren is None and not saw_assign:
                    first_paren = self.idx
                    after_paren = nxt
                self.idx = nxt
            else:
                self.idx += 1

        stmt_end = self.idx
        term = self.tokens[self.idx] if self.idx < self.total else ";"
        if term == "{":
            self.idx = _skip_balanced_cpp(self.tokens, self.idx, "{", "}")
        else:
            self.idx += 1
        return stmt_start, first_paren, after_paren, stmt_end, term

    def _consume_callable_or_stmt(self) -> None:
        stmt_start, first_paren, after_paren, stmt_end, term = self._scan_callable_header()
        if first_paren is None:
            return
        prefix = self.tokens[stmt_start:first_paren]
        if len(prefix) < 2 or "static" in prefix or _is_cpp_out_of_line_member(prefix):
            return
        if term == "{" or (
            self.is_header
            and _is_cpp_prototype_suffix_valid(
                self.tokens, first_paren, after_paren, stmt_end
            )
        ):
            self.symbols += 1

    def _dispatch_public_declaration(self) -> None:
        self._strip_template_prefixes()
        if self.idx >= self.total:
            return
        tok = self.tokens[self.idx]
        if tok == "inline" and self.idx + 1 < self.total and self.tokens[self.idx + 1] == "namespace":
            self.idx += 1
            self._consume_namespace()
        elif tok == "namespace":
            self._consume_namespace()
        elif tok == "extern" and self.idx + 1 < self.total and self.tokens[self.idx + 1] == "{":
            self.scope_stack.append("namespace")
            self.idx += 2
        elif tok == "friend":
            self._skip_statement_or_body()
        elif tok in {"concept", "using", "typedef"}:
            self._consume_type_alias_or_concept(tok)
        elif tok in {"class", "struct", "union", "enum"} and self._try_consume_tag_type():
            return
        else:
            self._consume_callable_or_stmt()

    def count(self) -> int:
        while self.idx < self.total:
            tok = self.tokens[self.idx]
            if tok == ";":
                self.idx += 1
            elif tok == "}":
                if self.scope_stack:
                    self.scope_stack.pop()
                self.idx += 1
            elif tok == "[[":
                self.idx = _skip_balanced_cpp(self.tokens, self.idx, "[[", "]]")
            elif not self._in_public_ns():
                if tok == "{":
                    self.idx = _skip_balanced_cpp(self.tokens, self.idx, "{", "}")
                else:
                    self.idx += 1
            else:
                self._dispatch_public_declaration()
        return self.symbols


def _count_cpp_public_symbols(decl_code: str, *, is_header: bool) -> int:
    return _CppSymbolCounter(CPP_TOKEN_RE.findall(decl_code), is_header).count()


def _resolve_cpp_include(
    spec: str,
    including_rel: str,
    root_dir: Path,
    cpp_file_to_node: dict[str, str],
) -> str | None:
    including_dir = (root_dir / including_rel).parent
    for base in (including_dir, root_dir, root_dir / "include", root_dir / "src"):
        cand = (base / spec).resolve()
        if not cand.is_relative_to(root_dir):
            continue
        rel = cand.relative_to(root_dir).as_posix()
        if rel in cpp_file_to_node:
            return cpp_file_to_node[rel]
    return None


def _scan_single_cpp_unit(
    node_id: str,
    unit_files: list[str],
    root_dir: Path,
    cpp_file_to_node: dict[str, str],
) -> _RawUnit:
    has_header = any(
        Path(f).suffix.lower() in CPP_HEADER_EXTENSIONS for f in unit_files
    )
    total_impl_lines = 0
    total_pub_symbols = 0
    target_nodes: set[str] = set()

    for rel in unit_files:
        source = (root_dir / rel).read_text(encoding="utf-8", errors="replace")
        includes, file_impl_lines, decl_code = _preprocess_cpp(source)
        total_impl_lines += file_impl_lines

        is_hdr = Path(rel).suffix.lower() in CPP_HEADER_EXTENSIONS
        if not has_header or is_hdr:
            total_pub_symbols += _count_cpp_public_symbols(
                decl_code, is_header=is_hdr
            )

        for inc_spec in includes:
            target_id = _resolve_cpp_include(
                inc_spec, rel, root_dir, cpp_file_to_node
            )
            if target_id is not None and target_id != node_id:
                target_nodes.add(target_id)

    return _RawUnit(
        node_id=node_id,
        language="c-cpp",
        files=unit_files,
        public_symbols=total_pub_symbols,
        impl_lines=total_impl_lines,
        reexport_symbols=0,
        imports=sorted(target_nodes),
        is_facade=False,
    )


def _scan_cpp_units(cpp_rel_paths: list[str], root_dir: Path) -> list[_RawUnit]:
    paired_units = _pair_cpp_units(cpp_rel_paths)
    cpp_file_to_node = {
        rel: node_id for node_id, unit_files in paired_units for rel in unit_files
    }
    return [
        _scan_single_cpp_unit(node_id, unit_files, root_dir, cpp_file_to_node)
        for node_id, unit_files in paired_units
    ]


# ---------------------------------------------------------------------------
# 5. Iterative Tarjan SCC & Directed Cycle Ordering
# ---------------------------------------------------------------------------


@dataclass
class _HamiltonianCycleFinder:
    start: str
    target_len: int
    sub_adj: dict[str, list[str]]
    path: list[str] = field(default_factory=list)
    visited: set[str] = field(default_factory=set)
    steps: int = 0

    def find(self) -> list[str] | None:
        self.path = [self.start]
        self.visited = {self.start}
        return self.path if self._step(self.start) else None

    def _step(self, cur: str) -> bool:
        self.steps += 1
        if self.steps > 4000:
            return False
        if len(self.path) == self.target_len:
            return self.start in self.sub_adj[cur]
        for nxt in self.sub_adj[cur]:
            if nxt in self.visited:
                continue
            self.visited.add(nxt)
            self.path.append(nxt)
            if self._step(nxt):
                return True
            self.path.pop()
            self.visited.remove(nxt)
        return False


def _dfs_scc_preorder(
    seeds: Sequence[str], sub_adj: dict[str, list[str]]
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for seed in seeds:
        if seed in seen:
            continue
        stack = [seed]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            ordered.append(cur)
            stack.extend(nxt for nxt in reversed(sub_adj[cur]) if nxt not in seen)
    return ordered


def _order_scc_along_edges(
    comp: list[str],
    graph: Mapping[str, Sequence[str]],
) -> list[str]:
    """Order an SCC along actual directed edges starting from min(comp)."""
    if len(comp) <= 1:
        return list(comp)

    comp_set = set(comp)
    start = min(comp)
    sub_adj = {
        u: [v for v in graph.get(u, ()) if v in comp_set and v != u] for u in comp
    }

    if len(comp) <= 12:
        ham = _HamiltonianCycleFinder(start, len(comp), sub_adj).find()
        if ham is not None:
            return ham

    return _dfs_scc_preorder((start, *sorted(comp_set)), sub_adj)


@dataclass
class _TarjanSccRunner:
    graph: dict[str, list[str]]
    index_counter: int = 0
    index: dict[str, int] = field(default_factory=dict)
    lowlink: dict[str, int] = field(default_factory=dict)
    on_stack: set[str] = field(default_factory=set)
    tarjan_stack: list[str] = field(default_factory=list)
    call_stack: list[tuple[str, int]] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)

    def _enter_node(self, node: str) -> None:
        self.index[node] = self.lowlink[node] = self.index_counter
        self.index_counter += 1
        self.tarjan_stack.append(node)
        self.on_stack.add(node)
        self.call_stack.append((node, 0))

    def _pop_scc(self, root: str) -> list[str]:
        comp: list[str] = []
        while True:
            member = self.tarjan_stack.pop()
            self.on_stack.remove(member)
            comp.append(member)
            if member == root:
                return comp

    def _finish_node(self, u: str) -> None:
        self.call_stack.pop()
        if self.call_stack:
            parent = self.call_stack[-1][0]
            self.lowlink[parent] = min(self.lowlink[parent], self.lowlink[u])
        if self.lowlink[u] != self.index[u]:
            return
        comp = self._pop_scc(u)
        if len(comp) > 1 or u in self.graph[u]:
            self.cycles.append(_order_scc_along_edges(comp, self.graph))

    def _walk_from(self, start: str) -> None:
        self._enter_node(start)
        while self.call_stack:
            u, nbr_idx = self.call_stack[-1]
            nbrs = self.graph[u]
            if nbr_idx >= len(nbrs):
                self._finish_node(u)
                continue
            self.call_stack[-1] = (u, nbr_idx + 1)
            w = nbrs[nbr_idx]
            if w not in self.index:
                self._enter_node(w)
            elif w in self.on_stack:
                self.lowlink[u] = min(self.lowlink[u], self.index[w])

    def run(self) -> list[list[str]]:
        for node in self.graph:
            if node not in self.index:
                self._walk_from(node)
        self.cycles.sort(key=lambda cyc: (-len(cyc), cyc))
        return self.cycles


def tarjan_cycles(adj: Mapping[str, Sequence[str]]) -> list[list[str]]:
    """Find all non-trivial Strongly Connected Components via iterative Tarjan SCC."""
    all_nodes = sorted(
        set(adj.keys()) | {target for nbrs in adj.values() for target in nbrs}
    )
    graph = {u: sorted(set(adj.get(u, ()))) for u in all_nodes}
    return _TarjanSccRunner(graph).run()


# ---------------------------------------------------------------------------
# 6. Graph Assembly, Package Roll-up, Coupling (Ca/Ce/I), and Subdir Filtering
# ---------------------------------------------------------------------------


def _package_id_for_unit(unit: _RawUnit) -> str:
    parent = Path(unit.node_id).parent.as_posix()
    return "." if parent == "." else parent


def _aggregate_package_unit(
    pkg_id: str,
    members: list[_RawUnit],
    unit_to_pkg: dict[str, str],
) -> _RawUnit:
    langs = {m.language for m in members}
    language = next(iter(langs)) if len(langs) == 1 else "mixed"
    all_files = sorted({f for m in members for f in m.files})
    total_impl = sum(m.impl_lines for m in members)
    ext_imports = sorted(
        {
            unit_to_pkg[t]
            for m in members
            for t in m.imports
            if t in unit_to_pkg and unit_to_pkg[t] != pkg_id
        }
    )

    facades = [m for m in members if m.is_facade and m.public_symbols > 0]
    if len(facades) == 1 and language != "mixed":
        facade = facades[0]
        pub_syms = facade.public_symbols
        has_internal = any(unit_to_pkg.get(t) == pkg_id for t in facade.imports)
        reexp_syms = 0 if has_internal else facade.reexport_symbols
    else:
        pub_syms = sum(m.public_symbols for m in members)
        reexp_syms = sum(m.reexport_symbols for m in members)

    return _RawUnit(
        node_id=pkg_id,
        language=language,
        files=all_files,
        public_symbols=pub_syms,
        impl_lines=total_impl,
        reexport_symbols=reexp_syms,
        imports=ext_imports,
        is_facade=False,
    )


def _rollup_package_units(file_units: list[_RawUnit]) -> list[_RawUnit]:
    unit_to_pkg = {u.node_id: _package_id_for_unit(u) for u in file_units}
    grouped: dict[str, list[_RawUnit]] = defaultdict(list)
    for unit in file_units:
        grouped[unit_to_pkg[unit.node_id]].append(unit)
    return [
        _aggregate_package_unit(pkg_id, grouped[pkg_id], unit_to_pkg)
        for pkg_id in sorted(grouped)
    ]


def _node_matches_subdir(node: ModuleNode, rel_subdir: str) -> bool:
    if rel_subdir == ".":
        return True
    prefix = f"{rel_subdir}/"
    if node.node_id == rel_subdir or node.node_id.startswith(prefix):
        return True
    return any(f == rel_subdir or f.startswith(prefix) for f in node.files)


def _collect_file_units(root_dir: Path) -> list[_RawUnit]:
    discovered = _discover_source_files(root_dir)
    py_files = {p for p in discovered if Path(p).suffix.lower() in PYTHON_EXTENSIONS}
    ts_files = {p for p in discovered if Path(p).suffix.lower() in TS_JS_EXTENSIONS}
    cpp_files = [p for p in discovered if Path(p).suffix.lower() in CPP_EXTENSIONS]

    py_bases: tuple[str, ...] = ("", "src") if (root_dir / "src").is_dir() else ("",)
    py_index = _PyRepoIndex(py_files=py_files, search_bases=py_bases)
    tsconfig_cache: dict[Path, _TsConfigRuleSet | None] = {}

    file_units: list[_RawUnit] = []
    for rel in sorted(py_files):
        src = (root_dir / rel).read_text(encoding="utf-8", errors="replace")
        file_units.append(_scan_python_file(rel, src, py_index))

    for rel in sorted(ts_files):
        src = (root_dir / rel).read_text(encoding="utf-8", errors="replace")
        file_units.append(
            _scan_ts_js_file(rel, src, root_dir, ts_files, tsconfig_cache)
        )

    if cpp_files:
        file_units.extend(_scan_cpp_units(cpp_files, root_dir))

    file_units.sort(key=lambda u: u.node_id)
    return file_units


def _compute_coupling_counts(
    adj: dict[str, list[str]],
) -> tuple[dict[str, int], dict[str, int]]:
    afferent: dict[str, int] = {nid: 0 for nid in adj}
    efferent: dict[str, int] = {}
    for src_id, targets in adj.items():
        ext_targets = [t for t in targets if t != src_id]
        efferent[src_id] = len(ext_targets)
        for dst_id in ext_targets:
            afferent[dst_id] += 1
    return afferent, efferent


def _materialize_module_node(
    unit: _RawUnit,
    ca: int,
    ce: int,
    imports: list[str],
) -> ModuleNode:
    instability = round(ce / (ca + ce), 4) if (ca + ce) > 0 else 0.0
    ratio = compute_depth_ratio(unit.impl_lines, unit.public_symbols)
    cls_name = classify_module(
        unit.public_symbols, unit.impl_lines, unit.reexport_symbols, ratio
    )
    return ModuleNode(
        node_id=unit.node_id,
        language=unit.language,
        files=unit.files,
        public_symbols=unit.public_symbols,
        impl_lines=unit.impl_lines,
        reexport_symbols=unit.reexport_symbols,
        depth_ratio=ratio,
        classification=cls_name,
        ca=ca,
        ce=ce,
        instability=instability,
        imports=imports,
    )


def build_module_graph(
    root_dir: Path,
    *,
    subdir: str | None = None,
    granularity: str = "file",
) -> GraphReport:
    """Scan root_dir, build full dependency graph, compute SCCs/coupling, and filter by subdir."""
    root_dir = root_dir.resolve()
    file_units = _collect_file_units(root_dir)
    active_units = (
        _rollup_package_units(file_units)
        if granularity == "package"
        else file_units
    )

    known_ids = {u.node_id for u in active_units}
    adj = {
        u.node_id: sorted(t for t in set(u.imports) if t in known_ids)
        for u in active_units
    }
    afferent, efferent = _compute_coupling_counts(adj)
    all_cycles = tarjan_cycles(adj)
    all_modules = [
        _materialize_module_node(
            unit, afferent[unit.node_id], efferent[unit.node_id], adj[unit.node_id]
        )
        for unit in active_units
    ]

    if subdir is not None:
        filtered_modules = [m for m in all_modules if _node_matches_subdir(m, subdir)]
        subdir_ids = {m.node_id for m in filtered_modules}
        filtered_cycles = [
            cyc for cyc in all_cycles if any(nid in subdir_ids for nid in cyc)
        ]
    else:
        filtered_modules = all_modules
        filtered_cycles = all_cycles

    filtered_modules.sort(
        key=lambda m: (-(m.ca + m.ce), -m.ca, -m.ce, m.node_id)
    )
    shallow_modules = sorted(
        (m for m in filtered_modules if m.classification in SHALLOW_CLASSIFICATIONS),
        key=lambda m: (m.depth_ratio, -m.public_symbols, -(m.ca + m.ce), m.node_id),
    )

    return GraphReport(
        root=root_dir.as_posix(),
        subdir=subdir,
        granularity=granularity,
        modules_scanned=len(filtered_modules),
        cycles=filtered_cycles,
        modules=filtered_modules,
        shallow_modules=shallow_modules,
    )


# ---------------------------------------------------------------------------
# 7. Markdown Rendering & CLI Entry Point
# ---------------------------------------------------------------------------


def _md_inline_code(text: str) -> str:
    """Wrap text in collision-free CommonMark backtick fences for non-table prose."""
    clean = text.replace("\r", " ").replace("\n", " ")
    runs = [len(m.group(0)) for m in re.finditer(r"`+", clean)]
    fence = "`" * (max(runs, default=0) + 1)
    if clean.startswith(("`", " ")) or clean.endswith(("`", " ")):
        return f"{fence} {clean} {fence}"
    return f"{fence}{clean}{fence}"


def _md_code_cell(text: str) -> str:
    """Escape pipes and wrap text in collision-free CommonMark backtick fences for GFM tables."""
    clean = text.replace("\r", " ").replace("\n", " ").replace("|", r"\|")
    runs = [len(m.group(0)) for m in re.finditer(r"`+", clean)]
    fence = "`" * (max(runs, default=0) + 1)
    if clean.startswith(("`", " ")) or clean.endswith(("`", " ")):
        return f"{fence} {clean} {fence}"
    return f"{fence}{clean}{fence}"


def render_markdown(report: GraphReport, top: int = 25) -> str:
    """Render a GraphReport as GitHub-Flavored Markdown tables."""
    limit = max(1, top)
    subdir_span = (
        _md_inline_code(report.subdir) if report.subdir is not None else "`none`"
    )
    lines = [
        "# Static Module Graph, Cycle, and Depth Report",
        "",
        f"- **Root:** {_md_inline_code(report.root)}",
        f"- **Subdir Filter:** {subdir_span}",
        f"- **Granularity:** `{report.granularity}`",
        f"- **Modules Scanned:** `{report.modules_scanned}`",
        f"- **Circular Dependency SCCs:** `{len(report.cycles)}`",
        f"- **Shallow / Leaked Modules:** `{len(report.shallow_modules)}`",
        "",
        "## Circular Dependencies (Tarjan SCCs)",
        "",
    ]

    if not report.cycles:
        lines.append("_No circular dependencies detected._")
    else:
        lines.extend(["| # | Size | Cycle Path |", "| --- | --- | --- |"])
        for idx, cycle in enumerate(report.cycles[:limit], start=1):
            chain = " -> ".join(_md_code_cell(nid) for nid in [*cycle, cycle[0]])
            lines.append(f"| {idx} | {len(cycle)} | {chain} |")

    lines.extend(["", "## Coupling and Instability (Ca / Ce / I)", ""])
    if not report.modules:
        lines.append("_No modules found in scanned path._")
    else:
        lines.extend(
            [
                "| Module | Language | Ca | Ce | Instability (I) | Depth Ratio | Classification |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for mod in report.modules[:limit]:
            lines.append(
                f"| {_md_code_cell(mod.node_id)} | `{mod.language}` | "
                f"{mod.ca} | {mod.ce} | {mod.instability:.4f} | "
                f"{mod.depth_ratio:.2f} | `{mod.classification}` |"
            )

    lines.extend(["", "## Shallow and Leaked-Surface Modules", ""])
    if not report.shallow_modules:
        lines.append("_No shallow or leaked-surface modules detected._")
    else:
        lines.extend(
            [
                "| Module | Language | Public Symbols | Re-Exports | Impl Lines | Depth Ratio | Classification |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for mod in report.shallow_modules[:limit]:
            lines.append(
                f"| {_md_code_cell(mod.node_id)} | `{mod.language}` | "
                f"{mod.public_symbols} | {mod.reexport_symbols} | "
                f"{mod.impl_lines} | {mod.depth_ratio:.2f} | `{mod.classification}` |"
            )

    lines.append("")
    return "\n".join(lines)


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Build static module dependency graphs, detect Tarjan SCC circular "
            "dependencies, and compute module coupling and interface depth."
        )
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Target root directory to scan (default: current directory).",
    )
    parser.add_argument(
        "--subdir",
        default=None,
        help="Optional relative subdirectory filter within --root.",
    )
    parser.add_argument(
        "--granularity",
        choices=("file", "package"),
        default="file",
        help="Graph node granularity: 'file' (default) or 'package' (directory roll-up).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of Markdown tables.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=25,
        help="Maximum rows per Markdown table (default: 25, must be >= 1).",
    )
    parser.add_argument(
        "--fail-on-cycles",
        action="store_true",
        help="Exit with status 1 if any circular dependencies are detected.",
    )
    return parser


def _resolve_cli_subdir(root_dir: Path, raw_subdir: str) -> str | None:
    sub_obj = Path(raw_subdir)
    resolved_sub = (
        None if sub_obj.is_absolute() else (root_dir / sub_obj).resolve()
    )
    if resolved_sub is None or not resolved_sub.is_relative_to(root_dir):
        print(
            f"ERROR: --subdir escapes root directory: {raw_subdir}",
            file=sys.stderr,
        )
        return None
    if not resolved_sub.exists():
        print(
            f"ERROR: Target --subdir path does not exist: {raw_subdir}",
            file=sys.stderr,
        )
        return None
    if not resolved_sub.is_dir():
        print(
            f"ERROR: Target --subdir path must be a directory: {raw_subdir}",
            file=sys.stderr,
        )
        return None
    return resolved_sub.relative_to(root_dir).as_posix()


def _resolve_cli_root(raw_root_str: str) -> Path | None:
    raw_root = Path(raw_root_str)
    if not raw_root.exists():
        print(f"ERROR: Target path does not exist: {raw_root_str}", file=sys.stderr)
        return None
    if not raw_root.is_dir():
        print(
            f"ERROR: Target --root path must be a directory: {raw_root_str}",
            file=sys.stderr,
        )
        return None
    return raw_root.resolve()


def main(argv: list[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top must be >= 1.")

    root_dir = _resolve_cli_root(args.root)
    if root_dir is None:
        return 1

    rel_subdir: str | None = None
    if args.subdir is not None:
        rel_subdir = _resolve_cli_subdir(root_dir, args.subdir)
        if rel_subdir is None:
            return 1

    report = build_module_graph(
        root_dir,
        subdir=rel_subdir,
        granularity=args.granularity,
    )

    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        sys.stdout.write(render_markdown(report, top=args.top))

    return 1 if (args.fail_on_cycles and len(report.cycles) > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())

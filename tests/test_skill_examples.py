"""Regression tests for embedded skill code examples and Strict STE-100 instruction caps."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib_frontmatter import parse_skill_file

CPP_SKILL_DIR = REPO_ROOT / "skills" / "modern-cpp-design"
CPP_REFS_DIR = CPP_SKILL_DIR / "references"
SNIPPET_STD_RE = re.compile(r"^// std: (c\+\+\d\d)\s*$")
CPP_STD_PREFIX_RE = re.compile(r"^//[ \t]*std:")
ALLOWED_CPP_STDS: frozenset[str] = frozenset({"c++17", "c++20", "c++23"})
MAX_SNIPPET_ONLY_ACTIVE_LINES = 6
MAX_REPO_SNIPPET_ONLY_BLOCKS = 3

CPP_SNIPPET_ONLY_RE = re.compile(r"^//[ \t]*snippet-only(?::[ \t]*(.*?))?[ \t]*$")
PY_SNIPPET_ONLY_RE = re.compile(r"^#[ \t]*snippet-only(?::[ \t]*(.*?))?[ \t]*$")

REF_LINK_RE = re.compile(r"\]\(\./references/([^)#]+)(?:#[^)]*)?\)")
GPP_STRICT_FLAGS = (
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Wconversion",
    "-Wsign-conversion",
    "-Werror",
)
FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([A-Za-z0-9_+-]*)[ \t]*$")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WORD_CHAR_RE = re.compile(r"[^\W_]")


@dataclass(frozen=True)
class FencedBlock:
    md_path: Path
    start_line: int
    lang: str
    body: str

    @property
    def label(self) -> str:
        try:
            rel = self.md_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        except ValueError:
            rel = self.md_path.as_posix()
        return f"{rel}:{self.start_line}"


def _is_closing_fence(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.strip(" \t")
    return len(stripped) >= fence_len and stripped == fence_char * len(stripped)


def _strip_fence_indent(line: str, max_strip: int) -> str:
    idx = 0
    limit = min(max_strip, len(line))
    while idx < limit and line[idx] in (" ", "\t"):
        idx += 1
    return line[idx:]


def extract_fenced_blocks_from_text(
    text: str,
    md_path: Path,
    lang: str | None = None,
) -> list[FencedBlock]:
    target_lang = lang.lower() if lang is not None else None
    blocks: list[FencedBlock] = []
    in_fence = False
    fence_indent_len = 0
    fence_char = ""
    fence_len = 0
    fence_lang = ""
    fence_start = 0
    buf: list[str] = []

    for lineno, line in enumerate(text.splitlines(), start=1):
        if not in_fence:
            match = FENCE_OPEN_RE.match(line)
            if match is None:
                continue
            in_fence = True
            fence_indent_len = len(match.group(1))
            marker = match.group(2)
            fence_char = marker[0]
            fence_len = len(marker)
            fence_lang = match.group(3).strip().lower()
            fence_start = lineno
            buf = []
            continue

        if _is_closing_fence(line, fence_char, fence_len):
            if target_lang is None or fence_lang == target_lang:
                blocks.append(
                    FencedBlock(
                        md_path=md_path,
                        start_line=fence_start,
                        lang=fence_lang,
                        body="\n".join(buf),
                    )
                )
            in_fence = False
            continue

        buf.append(_strip_fence_indent(line, fence_indent_len))

    return blocks


def _extract_fenced_blocks(md_path: Path, lang: str) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return [blk.body for blk in extract_fenced_blocks_from_text(text, md_path, lang)]


def _iter_skill_markdown_files() -> list[Path]:
    skills_dir = REPO_ROOT / "skills"
    files = list(skills_dir.glob("*/SKILL.md")) + list(
        skills_dir.glob("*/references/*.md")
    )
    return sorted(files)


def _is_comment_line(lang: str, stripped: str) -> bool:
    if lang == "cpp":
        return stripped.startswith("//") or (
            stripped.startswith("/*") and stripped.endswith("*/")
        )
    return lang == "python" and stripped.startswith("#")


def _count_active_code_lines(lang: str, body: str) -> int:
    return sum(
        1
        for raw in body.splitlines()
        if (s := raw.strip()) and not _is_comment_line(lang, s)
    )


def _check_single_opt_out(blk: FencedBlock) -> tuple[bool, list[str]]:
    if blk.lang not in {"cpp", "python"}:
        return False, []
    first_line = blk.body.splitlines()[0].strip() if blk.body else ""
    pattern = CPP_SNIPPET_ONLY_RE if blk.lang == "cpp" else PY_SNIPPET_ONLY_RE
    match = pattern.match(first_line)
    if match is None:
        return False, []

    errs: list[str] = []
    reason = (match.group(1) or "").strip()
    if not reason:
        errs.append(
            f"{blk.label} ({blk.lang}): snippet-only opt-out requires a non-empty <reason>"
        )
    active = _count_active_code_lines(blk.lang, blk.body)
    if active > MAX_SNIPPET_ONLY_ACTIVE_LINES:
        errs.append(
            f"{blk.label} ({blk.lang}): snippet-only block has {active} active lines "
            f"(max {MAX_SNIPPET_ONLY_ACTIVE_LINES})"
        )
    return True, errs


def validate_snippet_only_opt_outs(
    blocks: list[FencedBlock],
) -> tuple[set[tuple[Path, int]], list[str]]:
    opted_out: set[tuple[Path, int]] = set()
    errors: list[str] = []

    for blk in blocks:
        is_opt_out, blk_errors = _check_single_opt_out(blk)
        if is_opt_out:
            opted_out.add((blk.md_path, blk.start_line))
            errors.extend(blk_errors)

    if len(opted_out) > MAX_REPO_SNIPPET_ONLY_BLOCKS:
        errors.append(
            f"skills/ has {len(opted_out)} total snippet-only blocks across cpp+python "
            f"(max {MAX_REPO_SNIPPET_ONLY_BLOCKS})"
        )

    return opted_out, errors


def _collect_skill_code_blocks(*langs: str) -> list[FencedBlock]:
    wanted = {lang.lower() for lang in langs}
    collected: list[FencedBlock] = []
    for md_path in _iter_skill_markdown_files():
        text = md_path.read_text(encoding="utf-8")
        for blk in extract_fenced_blocks_from_text(text, md_path):
            if blk.lang in wanted:
                collected.append(blk)
    return collected


def _resolve_cpp_standard(blk: FencedBlock) -> tuple[str, str | None]:
    first_line = blk.body.splitlines()[0] if blk.body else ""
    match = SNIPPET_STD_RE.match(first_line)
    if match is not None:
        std = match.group(1)
        if std not in ALLOWED_CPP_STDS:
            return (
                std,
                f"{blk.label}: unsupported C++ standard {std!r} (allowed: {sorted(ALLOWED_CPP_STDS)})",
            )
        return std, None
    if CPP_STD_PREFIX_RE.match(first_line.strip()):
        return "c++20", f"{blk.label}: malformed '// std: <std>' directive: {first_line!r}"
    return "c++20", None


def _run_discovered_testcases(ns: dict[str, object], label: str) -> str | None:
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for obj in ns.values():
        if (
            isinstance(obj, type)
            and issubclass(obj, unittest.TestCase)
            and obj is not unittest.TestCase
        ):
            suite.addTests(loader.loadTestsFromTestCase(obj))
    if suite.countTestCases() == 0:
        return None
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    if not result.wasSuccessful() or result.testsRun == 0:
        return f"{label}: embedded unittest.TestCase failed:\n{stream.getvalue()}"
    return None


def _execute_python_block_isolated(blk: FencedBlock) -> str | None:
    compiled = compile(blk.body, blk.label, "exec")
    mod_name = "__skill_snippet__"
    prev_cwd = Path.cwd()
    prev_mod = sys.modules.get(mod_name)
    mod = types.ModuleType(mod_name)
    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            os.chdir(tmp_dir)
            # Python 3.12 dataclasses._is_type reads sys.modules[cls.__module__].__dict__
            # when from __future__ import annotations is active.
            sys.modules[mod_name] = mod
            exec(compiled, mod.__dict__)  # noqa: S102
            return _run_discovered_testcases(mod.__dict__, blk.label)
        finally:
            if prev_mod is None:
                sys.modules.pop(mod_name, None)
            else:
                sys.modules[mod_name] = prev_mod
            os.chdir(prev_cwd)


def _count_ste_words(sentence: str) -> int:
    return sum(1 for tok in sentence.split() if WORD_CHAR_RE.search(tok))


def _iter_non_fenced_lines(text: str) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if not in_fence:
            match = FENCE_OPEN_RE.match(raw_line)
            if match is not None:
                in_fence = True
                marker = match.group(2)
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            result.append((lineno, raw_line))
        elif _is_closing_fence(raw_line, fence_char, fence_len):
            in_fence = False

    return result


def _stage1_router_cells(skill_md: Path) -> list[str]:
    text = skill_md.read_text(encoding="utf-8")
    section = text.split("## Stage 1", 1)[1].split("## Stage 2", 1)[0]
    cells: list[str] = []
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or set(stripped) <= set("|- "):
            continue
        cells.extend(cell.strip() for cell in stripped.strip("|").split("|"))
    return cells


def _marked_cpp_snippets(md_path: Path) -> list[tuple[str, str]]:
    snippets: list[tuple[str, str]] = []
    for body in _extract_fenced_blocks(md_path, "cpp"):
        first_line = body.splitlines()[0] if body else ""
        match = SNIPPET_STD_RE.match(first_line)
        if match:
            snippets.append((match.group(1), body))
    return snippets


class TestSkillExamplesAndInstructionCaps(unittest.TestCase):
    def test_indent_aware_extractor_captures_indented_list_fences(self) -> None:
        sample = (
            "1. First item:\n\n"
            "   ```cpp\n"
            "   struct Foo {\n"
            "       int x;\n"
            "   };\n"
            "   ```\n\n"
            "2. Second item:\n\n"
            "     ~~~python\n"
            "     def add(a: int, b: int) -> int:\n"
            "         return a + b\n"
            "     ~~~\n"
        )
        dummy_path = REPO_ROOT / "skills" / "dummy" / "SKILL.md"
        cpp_blocks = extract_fenced_blocks_from_text(sample, dummy_path, "cpp")
        py_blocks = extract_fenced_blocks_from_text(sample, dummy_path, "python")
        self.assertEqual(len(cpp_blocks), 1)
        self.assertEqual(cpp_blocks[0].start_line, 3)
        self.assertEqual(cpp_blocks[0].body, "struct Foo {\n    int x;\n};")
        self.assertEqual(len(py_blocks), 1)
        self.assertEqual(py_blocks[0].start_line, 11)
        self.assertEqual(
            py_blocks[0].body,
            "def add(a: int, b: int) -> int:\n    return a + b",
        )

    def test_snippet_only_validator_enforces_reason_line_and_total_caps(self) -> None:
        dummy = REPO_ROOT / "skills" / "dummy" / "references" / "ref.md"
        missing_reason = FencedBlock(dummy, 10, "cpp", "// snippet-only:\nint a = 1;")
        too_long = FencedBlock(
            dummy,
            20,
            "python",
            "# snippet-only: demo\n" + "\n".join(f"x{i} = {i}" for i in range(7)),
        )
        _, errs = validate_snippet_only_opt_outs([missing_reason, too_long])
        self.assertEqual(len(errs), 2)
        self.assertTrue(any("non-empty <reason>" in e for e in errs))
        self.assertTrue(any("7 active lines" in e for e in errs))

        four_valid = [
            FencedBlock(
                dummy, idx * 10, "cpp", f"// snippet-only: reason {idx}\nint x = {idx};"
            )
            for idx in range(1, 5)
        ]
        _, cap_errs = validate_snippet_only_opt_outs(four_valid)
        self.assertEqual(len(cap_errs), 1)
        self.assertIn("4 total snippet-only blocks", cap_errs[0])

    @unittest.skipUnless(shutil.which("g++"), "g++ compiler not installed")
    def test_all_skill_and_reference_cpp_blocks_compile(self) -> None:
        all_blocks = _collect_skill_code_blocks("cpp", "python")
        opted_out, opt_errors = validate_snippet_only_opt_outs(all_blocks)
        self.assertEqual(opt_errors, [], "\n".join(opt_errors))

        cpp_blocks = [blk for blk in all_blocks if blk.lang == "cpp"]
        self.assertGreaterEqual(len(cpp_blocks), 10)

        failures: list[str] = []
        for blk in cpp_blocks:
            if (blk.md_path, blk.start_line) in opted_out:
                continue
            std, std_err = _resolve_cpp_standard(blk)
            if std_err is not None:
                failures.append(std_err)
                continue
            proc = subprocess.run(
                [
                    "g++",
                    f"-std={std}",
                    *GPP_STRICT_FLAGS,
                    "-x",
                    "c++",
                    "-fsyntax-only",
                    "-",
                ],
                input=blk.body,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                failures.append(
                    f"{blk.label} (std={std}) failed g++ -fsyntax-only:\n{proc.stderr.strip()}"
                )

        self.assertEqual(failures, [], "\n\n".join(failures))

    def test_all_skill_and_reference_python_blocks_compile_and_execute(self) -> None:
        all_blocks = _collect_skill_code_blocks("cpp", "python")
        opted_out, opt_errors = validate_snippet_only_opt_outs(all_blocks)
        self.assertEqual(opt_errors, [], "\n".join(opt_errors))

        py_blocks = [blk for blk in all_blocks if blk.lang == "python"]
        self.assertGreaterEqual(len(py_blocks), 2)

        for blk in py_blocks:
            if (blk.md_path, blk.start_line) in opted_out:
                continue
            with self.subTest(block=blk.label):
                tc_err = _execute_python_block_isolated(blk)
                self.assertIsNone(tc_err, tc_err)

    @unittest.skipUnless(shutil.which("g++"), "g++ compiler not installed")
    def test_modern_cpp_skill_code_blocks_compile_under_gpp_cpp20_werror(self) -> None:
        skill_md = REPO_ROOT / "skills" / "modern-cpp-design" / "SKILL.md"
        cpp_blocks = _extract_fenced_blocks(skill_md, "cpp")
        self.assertEqual(len(cpp_blocks), 1)
        snippet = cpp_blocks[0]
        self.assertIn("#include <cstddef>", snippet)

        harness = (
            snippet
            + "\nstruct ZeroHash {\n"
            + "    static constexpr std::uint32_t hash(std::span<const std::byte> b) noexcept {\n"
            + "        return static_cast<std::uint32_t>(b.size());\n"
            + "    }\n"
            + "};\n"
            + "int main() {\n"
            + "    const FeedEvent ev = Trade{7U, 100};\n"
            + "    return score_event<ZeroHash>(ev, {}) == 7ULL ? 0 : 1;\n"
            + "}\n"
        )
        proc = subprocess.run(
            [
                "g++",
                "-std=c++20",
                "-Wall",
                "-Wextra",
                "-Wpedantic",
                "-Wconversion",
                "-Wsign-conversion",
                "-Werror",
                "-x",
                "c++",
                "-fsyntax-only",
                "-",
            ],
            input=harness,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        poly_ref = (
            REPO_ROOT
            / "skills"
            / "modern-cpp-design"
            / "references"
            / "polymorphism-and-idioms.md"
        )
        first_poly_block = _extract_fenced_blocks(poly_ref, "cpp")[0]
        self.assertIn("#include <cstddef>", first_poly_block)

    def test_modern_cpp_router_cites_files_that_contain_claimed_topics(self) -> None:
        claims = {"deducing `this`": "deducing", "`C++17`": "c++17"}
        for cell in _stage1_router_cells(CPP_SKILL_DIR / "SKILL.md"):
            linked = REF_LINK_RE.findall(cell)
            for claim, needle in claims.items():
                if claim not in cell:
                    continue
                for ref_name in linked:
                    ref_text = (CPP_REFS_DIR / ref_name).read_text(encoding="utf-8")
                    self.assertIn(
                        needle,
                        ref_text.lower(),
                        f"Router cell claims {claim!r} but {ref_name} never mentions it: {cell!r}",
                    )

    @unittest.skipUnless(shutil.which("g++"), "g++ compiler not installed")
    def test_modern_cpp_marked_snippets_compile(self) -> None:
        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        snippets: list[tuple[Path, str, str]] = []
        for md_path in (idiom_ref, CPP_REFS_DIR / "polymorphism-and-idioms.md"):
            snippets.extend(
                (md_path, std, body) for std, body in _marked_cpp_snippets(md_path)
            )
        self.assertGreaterEqual(len(snippets), 3)
        for md_path, std, body in snippets:
            proc = subprocess.run(
                [
                    "g++",
                    f"-std={std}",
                    *GPP_STRICT_FLAGS,
                    "-x",
                    "c++",
                    "-fsyntax-only",
                    "-",
                ],
                input=body,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"{md_path.name} snippet ({std}) failed to compile:\n{proc.stderr}",
            )

    def test_idiom_selection_table_covers_kept_rows(self) -> None:
        text = (CPP_REFS_DIR / "idiom-selection.md").read_text(encoding="utf-8")
        # Kept rows from Task 1 baseline evaluation: R5, R7, R10, R11.
        for needle in ("profile", 'extern "C"', "function-local static", "cold path"):
            self.assertIn(needle, text)

    def test_idiom_selection_nullptr_t_snippets_include_cstddef(self) -> None:
        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        for idx, (_std, body) in enumerate(_marked_cpp_snippets(idiom_ref), start=1):
            if "std::nullptr_t" in body or "std::byte" in body:
                self.assertIn(
                    "#include <cstddef>",
                    body,
                    f"idiom-selection.md snippet #{idx} uses <cstddef> types without #include <cstddef>",
                )

    @unittest.skipUnless(shutil.which("g++"), "g++ compiler not installed")
    def test_plugin_abi_snippet_separates_lib_and_ctx_lifetimes(self) -> None:
        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        plugin_blocks = [
            body
            for _std, body in _marked_cpp_snippets(idiom_ref)
            if "CodecApiV1" in body
        ]
        self.assertEqual(len(plugin_blocks), 1)
        harness = (
            plugin_blocks[0]
            + """
struct CodecCtx { int id; };
static int g_events[4] = {};
static int g_count = 0;
extern "C" void fake_destroy(CodecCtx* c) noexcept {
    if (c != nullptr) { g_events[g_count++] = 1; delete c; }
}
extern "C" void fake_close(void* h) noexcept {
    if (h != nullptr) { g_events[g_count++] = 2; }
}
int main() {
    int dummy_lib = 42;
    const CodecApiV1 api{1U, "opus", nullptr, &fake_destroy};
    {
        // Null CodecCtx* (failed create) must still unload LibHandle cleanly.
        LoadedCodec failed{
            LibHandle{&dummy_lib, LibDeleter{&fake_close}},
            CodecHandle{nullptr, CodecDeleter{api.destroy}},
        };
    }
    if (g_count != 1 || g_events[0] != 2) { return 1; }
    g_count = 0;
    {
        // Valid CodecCtx* must run plugin destroy (1) strictly before close_lib (2).
        LoadedCodec ok{
            LibHandle{&dummy_lib, LibDeleter{&fake_close}},
            CodecHandle{new CodecCtx{7}, CodecDeleter{api.destroy}},
        };
    }
    return (g_count == 2 && g_events[0] == 1 && g_events[1] == 2) ? 0 : 2;
}
"""
        )
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "plugin_test"
            compile_proc = subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    *GPP_STRICT_FLAGS,
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    str(exe),
                ],
                input=harness,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(compile_proc.returncode, 0, compile_proc.stderr)
            run_proc = subprocess.run(
                [str(exe)], capture_output=True, text=True, check=False
            )
            self.assertEqual(run_proc.returncode, 0, f"exit={run_proc.returncode}")

    @unittest.skipUnless(
        shutil.which("g++") and shutil.which("clang-tidy"),
        "g++ or clang-tidy not installed",
    )
    def test_nodestroy_snippet_passes_clang_tidy_and_rejects_nonconst_copy(self) -> None:
        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        nodestroy_blocks = [
            body
            for _std, body in _marked_cpp_snippets(idiom_ref)
            if "class NoDestroy" in body
        ]
        self.assertEqual(len(nodestroy_blocks), 1)
        snippet = (
            nodestroy_blocks[0]
            + "\n#include <type_traits>\n"
            + "static_assert(!std::is_constructible_v<NoDestroy<AppConfig>, NoDestroy<AppConfig>&>);\n"
            + "static_assert(!std::is_constructible_v<NoDestroy<AppConfig>, NoDestroy<AppConfig>&&>);\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tu = Path(tmp) / "nodestroy_check.cpp"
            tu.write_text(
                snippet
                + "\nint main() { return global_config().timeout_ms == 2500U ? 0 : 1; }\n",
                encoding="utf-8",
            )
            gpp_proc = subprocess.run(
                ["g++", "-std=c++17", *GPP_STRICT_FLAGS, "-fsyntax-only", str(tu)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(gpp_proc.returncode, 0, gpp_proc.stderr)
            tidy_proc = subprocess.run(
                [
                    "clang-tidy",
                    str(tu),
                    "--checks=-*,bugprone-*,cppcoreguidelines-*,modernize-*,performance-*,-modernize-use-trailing-return-type,-cppcoreguidelines-avoid-magic-numbers",
                    "--warnings-as-errors=*",
                    "--",
                    "-std=c++17",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                tidy_proc.returncode,
                0,
                f"clang-tidy failed on NoDestroy:\n{tidy_proc.stdout}\n{tidy_proc.stderr}",
            )

    @unittest.skipUnless(shutil.which("clang-tidy"), "clang-tidy not installed")
    def test_all_modern_cpp_blocks_pass_clang_tidy(self) -> None:
        all_blocks = _collect_skill_code_blocks("cpp", "python")
        opted_out, opt_errors = validate_snippet_only_opt_outs(all_blocks)
        self.assertEqual(opt_errors, [], "\n".join(opt_errors))

        cpp_blocks = [
            blk
            for blk in all_blocks
            if blk.lang == "cpp"
            and blk.md_path.resolve().is_relative_to(CPP_SKILL_DIR.resolve())
            and (blk.md_path, blk.start_line) not in opted_out
        ]
        self.assertGreaterEqual(len(cpp_blocks), 10)

        checks = (
            "-*,bugprone-*,cppcoreguidelines-*,modernize-*,performance-*,"
            "-modernize-use-trailing-return-type,-cppcoreguidelines-avoid-magic-numbers"
        )
        failures: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            for idx, blk in enumerate(cpp_blocks):
                std, std_err = _resolve_cpp_standard(blk)
                if std_err is not None:
                    failures.append(std_err)
                    continue
                tu = Path(tmp) / f"block_{idx}.cpp"
                tu.write_text(blk.body + "\n", encoding="utf-8")
                proc = subprocess.run(
                    [
                        "clang-tidy",
                        str(tu),
                        f"--checks={checks}",
                        "--warnings-as-errors=*",
                        "--",
                        f"-std={std}",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0:
                    failures.append(
                        f"{blk.label} (std={std}) failed clang-tidy:\n{proc.stdout.strip()}\n{proc.stderr.strip()}"
                    )
        self.assertEqual(failures, [], "\n\n".join(failures))

    def test_modern_cpp_description_names_pattern_triggers(self) -> None:
        data, _body, _line = parse_skill_file(CPP_SKILL_DIR / "SKILL.md")
        description = str(data["description"])
        for term in (
            "design pattern",
            "idiom",
            "ownership",
            "special members",
            "polymorphism",
            "header coupling",
            "raw pointers",
        ):
            self.assertIn(term, description)

    def test_gof_builder_row_offers_cpp17_fallback(self) -> None:
        text = (CPP_REFS_DIR / "gof-modernized-cpp.md").read_text(encoding="utf-8")
        builder_rows = [
            line for line in text.splitlines() if line.startswith("| **Builder**")
        ]
        self.assertEqual(len(builder_rows), 1)
        self.assertIn("C++17", builder_rows[0])

    def test_gof_modernized_cpp_documents_const_char_ptr_overload_priority(self) -> None:
        gof_ref = (
            REPO_ROOT
            / "skills"
            / "modern-cpp-design"
            / "references"
            / "gof-modernized-cpp.md"
        )
        text = gof_ref.read_text(encoding="utf-8")
        self.assertNotIn("is ambiguous if both", text)
        self.assertIn("wins over", text)

    def test_code_quality_good_example_rejects_illegal_states_and_naive_timestamps(
        self,
    ) -> None:
        skill_md = REPO_ROOT / "skills" / "code-quality" / "SKILL.md"
        py_blocks = _extract_fenced_blocks(skill_md, "python")
        self.assertEqual(len(py_blocks), 1)
        ns: dict[str, object] = {}
        exec(py_blocks[0], ns)  # noqa: S102

        parse_carrier_event = ns["parse_carrier_event"]
        shipment_order_cls = ns["ShipmentOrder"]
        self.assertTrue(callable(parse_carrier_event))
        self.assertTrue(callable(shipment_order_cls))

        # Naive timestamp without timezone offset must raise ValueError
        with self.assertRaises(ValueError):
            parse_carrier_event(
                {"event": "delivered", "timestamp": "2026-03-15T12:00:00"}
            )

        # Illegal state combination (state='delivered' with delivered_at=None) must be rejected
        with self.assertRaises(ValueError):
            shipment_order_cls("ord-1", state="delivered", delivered_at=None)

        # Legal transition sequence succeeds cleanly
        order = shipment_order_cls("ord-1")
        ev1 = parse_carrier_event(
            {
                "event": "dispatched",
                "timestamp": "2026-03-15T12:00:00Z",
                "tracking_number": "TRK-9",
            }
        )
        order2 = order.apply(ev1)
        self.assertEqual(order2.state, "in_transit")
        self.assertEqual(order2.tracking_number, "TRK-9")

        ev2 = parse_carrier_event(
            {"event": "delivered", "timestamp": "2026-03-15T15:00:00+00:00"}
        )
        order3 = order2.apply(ev2)
        self.assertEqual(order3.state, "delivered")
        self.assertEqual(
            order3.delivered_at, datetime(2026, 3, 15, 15, 0, tzinfo=UTC)
        )

    def test_new_skills_instruction_sentences_stay_within_20_words(self) -> None:
        targets = sorted((REPO_ROOT / "skills").glob("*/SKILL.md"))
        self.assertGreaterEqual(len(targets), 6)
        numbered_item_re = re.compile(r"^\s*\d+\.\s+(.*)$")

        for skill_md in targets:
            text = skill_md.read_text(encoding="utf-8")
            for lineno, raw_line in _iter_non_fenced_lines(text):
                match = numbered_item_re.match(raw_line)
                if match is None:
                    continue
                cleaned = LINK_RE.sub(r"\1", match.group(1))
                cleaned = INLINE_CODE_RE.sub(" CODE ", cleaned)
                cleaned = cleaned.replace("**", "")
                for sentence in re.split(r'[.!?]+["\')\]]*(?:\s+|$)', cleaned):
                    sentence = sentence.strip()
                    if not sentence:
                        continue
                    words = _count_ste_words(sentence)
                    self.assertLessEqual(
                        words,
                        20,
                        f"{skill_md.relative_to(REPO_ROOT)}:{lineno} exceeds 20 words ({words}): {sentence!r}",
                    )


if __name__ == "__main__":
    unittest.main()

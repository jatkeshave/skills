"""Regression tests for embedded skill code examples and Strict STE-100 instruction caps."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unittest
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
REF_LINK_RE = re.compile(r"\]\(\./references/([^)#]+)(?:#[^)]*)?\)")
GPP_STRICT_FLAGS = (
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Wconversion",
    "-Wsign-conversion",
    "-Werror",
)
FENCED_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_+-]+)\n(.*?)\n```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`]*`")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WORD_CHAR_RE = re.compile(r"[^\W_]")


def _extract_fenced_blocks(md_path: Path, lang: str) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return [
        body
        for block_lang, body in FENCED_BLOCK_RE.findall(text)
        if block_lang.strip().lower() == lang.lower()
    ]


def _count_ste_words(sentence: str) -> int:
    return sum(1 for tok in sentence.split() if WORD_CHAR_RE.search(tok))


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
            snippets.extend((md_path, std, body) for std, body in _marked_cpp_snippets(md_path))
        self.assertGreaterEqual(len(snippets), 3)
        for md_path, std, body in snippets:
            proc = subprocess.run(
                ["g++", f"-std={std}", *GPP_STRICT_FLAGS, "-x", "c++", "-fsyntax-only", "-"],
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
        import tempfile

        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        plugin_blocks = [
            body for _std, body in _marked_cpp_snippets(idiom_ref) if "CodecApiV1" in body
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
                ["g++", "-std=c++17", *GPP_STRICT_FLAGS, "-x", "c++", "-", "-o", str(exe)],
                input=harness,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(compile_proc.returncode, 0, compile_proc.stderr)
            run_proc = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
            self.assertEqual(run_proc.returncode, 0, f"exit={run_proc.returncode}")

    @unittest.skipUnless(
        shutil.which("g++") and shutil.which("clang-tidy"),
        "g++ or clang-tidy not installed",
    )
    def test_nodestroy_snippet_passes_clang_tidy_and_rejects_nonconst_copy(self) -> None:
        import tempfile

        idiom_ref = CPP_REFS_DIR / "idiom-selection.md"
        nodestroy_blocks = [
            body for _std, body in _marked_cpp_snippets(idiom_ref) if "class NoDestroy" in body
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
            tu.write_text(snippet + "\nint main() { return global_config().timeout_ms == 2500U ? 0 : 1; }\n", encoding="utf-8")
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
        builder_rows = [line for line in text.splitlines() if line.startswith("| **Builder**")]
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
        targets = (
            REPO_ROOT / "skills" / "code-quality" / "SKILL.md",
            REPO_ROOT / "skills" / "codebase-architecture" / "SKILL.md",
            REPO_ROOT / "skills" / "modern-cpp-design" / "SKILL.md",
        )
        numbered_item_re = re.compile(r"^\s*\d+\.\s+(.*)$")

        for skill_md in targets:
            lines = skill_md.read_text(encoding="utf-8").splitlines()
            in_fence = False
            for lineno, raw_line in enumerate(lines, start=1):
                if raw_line.lstrip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                match = numbered_item_re.match(raw_line)
                if not match:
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

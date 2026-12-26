"""Regression tests for embedded skill code examples and Strict STE-100 instruction caps."""

from __future__ import annotations

from datetime import datetime, timezone
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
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
            order3.delivered_at, datetime(2026, 3, 15, 15, 0, tzinfo=timezone.utc)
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

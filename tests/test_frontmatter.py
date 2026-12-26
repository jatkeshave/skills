"""Stdlib unit tests for scripts/lib_frontmatter.py."""

from __future__ import annotations

import random
import string
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib_frontmatter import (  # noqa: E402
    NAME_RE,
    SEMVER_RE,
    FrontmatterError,
    parse_frontmatter,
    parse_skill_file,
    yaml_quote,
)


class TestFrontmatterDelimitersAndLayout(unittest.TestCase):
    def test_empty_frontmatter_and_body_start_line(self) -> None:
        data, body, start = parse_frontmatter("---\n---\n# Title\nBody\n")
        self.assertEqual(data, {})
        self.assertEqual(body, "# Title\nBody\n")
        self.assertEqual(start, 3)

    def test_empty_body_after_closing_delimiter(self) -> None:
        data, body, start = parse_frontmatter("---\nname: demo\n---")
        self.assertEqual(data, {"name": "demo"})
        self.assertEqual(body, "")
        self.assertEqual(start, 4)

    def test_dots_closing_delimiter_is_accepted(self) -> None:
        data, body, start = parse_frontmatter("---\nname: demo\n...\nHello")
        self.assertEqual(data, {"name": "demo"})
        self.assertEqual(body, "Hello")
        self.assertEqual(start, 4)

    def test_trailing_spaces_on_delimiters_are_accepted(self) -> None:
        data, body, start = parse_frontmatter("---   \nname: demo\n---  \nText")
        self.assertEqual(data, {"name": "demo"})
        self.assertEqual(body, "Text")
        self.assertEqual(start, 4)

    def test_crlf_and_cr_line_endings_are_normalized(self) -> None:
        data, body, start = parse_frontmatter("---\r\nname: demo\r\n---\r\nLine 1\rLine 2")
        self.assertEqual(data, {"name": "demo"})
        self.assertEqual(body, "Line 1\nLine 2")
        self.assertEqual(start, 4)

    def test_missing_opening_delimiter_raises(self) -> None:
        for text in ("", "name: demo\n---\n", " --\nname: demo\n---\n"):
            with self.subTest(text=text):
                with self.assertRaises(FrontmatterError):
                    parse_frontmatter(text)

    def test_missing_closing_delimiter_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\nname: demo\ndescription: oops\n")

    def test_invalid_top_level_line_without_colon_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\njust-a-word\n---\n")

    def test_leading_tab_at_top_level_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\n\tname: demo\n---\n")

    def test_unexpected_leading_spaces_at_top_level_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\n  name: demo\n---\n")

    def test_duplicate_top_level_key_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\nname: first\nname: second\n---\n")

    def test_duplicate_quoted_and_unquoted_top_level_key_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter('---\n"name": first\nname: second\n---\n')


class TestQuotedScalarsAndEscapes(unittest.TestCase):
    def test_unquoted_and_quoted_single_line_strings(self) -> None:
        text = (
            "---\n"
            "plain: hello world\n"
            'dbl: "hello world"\n'
            "sgl: 'hello world'\n"
            'empty_d: ""\n'
            "empty_s: ''\n"
            "empty_bare:\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(
            data,
            {
                "plain": "hello world",
                "dbl": "hello world",
                "sgl": "hello world",
                "empty_d": "",
                "empty_s": "",
                "empty_bare": "",
            },
        )

    def test_double_quoted_supported_escapes(self) -> None:
        text = '---\nmsg: "a\\nb\\tc\\rd\\\\e\\"f\\/g"\n---\n'
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["msg"], 'a\nb\tc\rd\\e"f/g')

    def test_single_quoted_doubled_apostrophe(self) -> None:
        text = "---\nmsg: 'it''s a ''test'''\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["msg"], "it's a 'test'")

    def test_single_quoted_keeps_backslashes_literal(self) -> None:
        text = "---\npath: 'C:\\temp\\new'\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["path"], "C:\\temp\\new")

    def test_unterminated_double_quoted_string_raises(self) -> None:
        for raw in ('"', '"abc', '"abc\\"'):
            with self.subTest(raw=raw):
                with self.assertRaises(FrontmatterError):
                    parse_frontmatter(f"---\nkey: {raw}\n---\n")

    def test_unterminated_single_quoted_string_raises(self) -> None:
        for raw in ("'", "'abc"):
            with self.subTest(raw=raw):
                with self.assertRaises(FrontmatterError):
                    parse_frontmatter(f"---\nkey: {raw}\n---\n")

    def test_trailing_backslash_and_unsupported_escape_raise(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter('---\nkey: "bad\\x"\n---\n')
        with self.assertRaises(FrontmatterError):
            parse_frontmatter('---\nkey: "bad\\a"\n---\n')


class TestInlineComments(unittest.TestCase):
    def test_unquoted_trailing_comment_is_stripped(self) -> None:
        text = "---\n# header comment\n\nname: demo # trailing comment\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data, {"name": "demo"})

    def test_hash_without_preceding_whitespace_is_preserved(self) -> None:
        text = "---\nurl: https://example.com/page#section\ntag: c#sharp\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["url"], "https://example.com/page#section")
        self.assertEqual(data["tag"], "c#sharp")

    def test_hash_inside_quotes_is_preserved_and_outer_comment_stripped(self) -> None:
        text = (
            "---\n"
            'dbl: "value # not comment" # outer\n'
            'esc: "say \\"hi\\" # keep" # outer\n'
            "sgl: 'value # not comment' # outer\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["dbl"], "value # not comment")
        self.assertEqual(data["esc"], 'say "hi" # keep')
        self.assertEqual(data["sgl"], "value # not comment")

    def test_comment_only_value_becomes_empty_string(self) -> None:
        text = "---\nempty: # only a comment\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data, {"empty": ""})


class TestBlockScalars(unittest.TestCase):
    def test_folded_default_strip_and_keep_chomp_modes(self) -> None:
        text = (
            "---\n"
            "f_default: >\n"
            "  first line\n"
            "  second line\n"
            "\n"
            "f_strip: >-\n"
            "  alpha\n"
            "  beta\n"
            "\n"
            "f_keep: >+\n"
            "  one\n"
            "  two\n"
            "\n"
            "next: done\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["f_default"], "first line second line")
        self.assertEqual(data["f_strip"], "alpha beta")
        self.assertEqual(data["f_keep"], "one two\n\n")
        self.assertEqual(data["next"], "done")

    def test_literal_default_strip_and_keep_chomp_modes(self) -> None:
        text = (
            "---\n"
            "l_default: |\n"
            "  line 1\n"
            "  line 2\n"
            "\n"
            "l_strip: |-\n"
            "  line A\n"
            "  line B\n"
            "\n"
            "l_keep: |+\n"
            "  line X\n"
            "  line Y\n"
            "\n"
            "after: ok\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["l_default"], "line 1\nline 2")
        self.assertEqual(data["l_strip"], "line A\nline B")
        self.assertEqual(data["l_keep"], "line X\nline Y\n\n")
        self.assertEqual(data["after"], "ok")

    def test_explicit_indent_and_indented_lines_in_folded_scalar(self) -> None:
        text = (
            "---\n"
            "lit: |2-\n"
            "    indented\n"
            "  base\n"
            "fold: >2-\n"
            "  para one\n"
            "  continued\n"
            "\n"
            "    code line\n"
            "  para two\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["lit"], "  indented\nbase")
        self.assertEqual(data["fold"], "para one continued\n\n  code line\npara two")

    def test_empty_block_scalar_returns_empty_string(self) -> None:
        text = "---\nempty_fold: >-\nempty_lit: |\nnext: ok\n---\n"
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(data["empty_fold"], "")
        self.assertEqual(data["empty_lit"], "")
        self.assertEqual(data["next"], "ok")

    def test_block_scalar_inside_nested_metadata(self) -> None:
        text = (
            "---\n"
            "metadata:\n"
            "  note: |-\n"
            "    line 1\n"
            "    line 2\n"
            "  summary: >\n"
            "    hello\n"
            "    world\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(
            data["metadata"],
            {"note": "line 1\nline 2", "summary": "hello world"},
        )


class TestNestedMapsAndCollections(unittest.TestCase):
    def test_nested_metadata_map_with_comments_quotes_and_empty_value(self) -> None:
        text = (
            "---\n"
            "name: demo\n"
            "metadata: # map comment\n"
            "  # child comment\n"
            '  version: "1.2.3" # semver\n'
            "  'author': 'Jane Doe'\n"
            "  empty:\n"
            "  tags: alpha,beta\n"
            "license: MIT\n"
            "---\n"
        )
        data, _, _ = parse_frontmatter(text)
        self.assertEqual(
            data["metadata"],
            {"version": "1.2.3", "author": "Jane Doe", "empty": "", "tags": "alpha,beta"},
        )
        self.assertEqual(data["license"], "MIT")

    def test_nested_map_tab_indentation_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\nmetadata:\n\tversion: '1.0.0'\n---\n")

    def test_nested_map_inconsistent_indentation_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\nmetadata:\n  a: '1'\n    b: '2'\n---\n")

    def test_nested_map_duplicate_key_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\nmetadata:\n  version: '1.0.0'\n  version: '2.0.0'\n---\n")

    def test_nested_list_item_raises(self) -> None:
        with self.assertRaises(FrontmatterError):
            parse_frontmatter("---\ntags:\n  - alpha\n  - beta\n---\n")

    def test_flow_collections_are_rejected_unless_quoted(self) -> None:
        for raw in ("[a, b]", "{a: 1}", "[]", "{}"):
            with self.subTest(raw=raw):
                with self.assertRaises(FrontmatterError):
                    parse_frontmatter(f"---\nitems: {raw}\n---\n")

        data, _, _ = parse_frontmatter('---\narr: "[a, b]"\nobj: "{a: 1}"\n---\n')
        self.assertEqual(data["arr"], "[a, b]")
        self.assertEqual(data["obj"], "{a: 1}")


class TestYamlQuoteAndProperties(unittest.TestCase):
    def test_yaml_quote_escapes_special_characters(self) -> None:
        raw = 'line1\nline2\r\t"quoted"\\slash'
        quoted = yaml_quote(raw)
        self.assertEqual(quoted, '"line1\\nline2\\r\\t\\"quoted\\"\\\\slash"')

    def test_yaml_quote_round_trip_seeded_property(self) -> None:
        rng = random.Random(20261226)
        alphabet = string.ascii_letters + string.digits + ' \t\r\n"\'\\/#[]{},:-_é中'
        for _ in range(250):
            length = rng.randint(0, 60)
            sample = "".join(rng.choice(alphabet) for _ in range(length))
            doc = f"---\nvalue: {yaml_quote(sample)}\n---\nbody"
            data, body, start = parse_frontmatter(doc)
            self.assertEqual(data["value"], sample)
            self.assertEqual(body, "body")
            self.assertEqual(start, 4)

    def test_parse_frontmatter_deterministic_fuzz_contract(self) -> None:
        rng = random.Random(1337)
        tokens = ["---", "...", ":", "#", '"', "'", "\\", ">", "|", "-", "+", "\t", "  ", "[", "]", "{", "}", "\n", "\r\n", "a", "1", " "]
        for _ in range(400):
            piece_count = rng.randint(0, 24)
            text = "".join(rng.choice(tokens) for _ in range(piece_count))
            try:
                data, body, start = parse_frontmatter(text)
            except FrontmatterError:
                continue
            self.assertIsInstance(data, dict)
            self.assertIsInstance(body, str)
            self.assertIsInstance(start, int)
            self.assertGreaterEqual(start, 3)


class TestParseSkillFileAndPatterns(unittest.TestCase):
    def test_parse_skill_file_reads_utf8_and_reports_io_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "SKILL.md"
            valid.write_text("---\nname: demo\ndescription: Use when testing — café.\n---\n# Demo\n", encoding="utf-8")
            data, body, start = parse_skill_file(valid)
            self.assertEqual(data["name"], "demo")
            self.assertIn("café", data["description"])
            self.assertEqual(body, "# Demo\n")
            self.assertEqual(start, 5)

            with self.assertRaises(FileNotFoundError):
                parse_skill_file(root / "missing.md")

            bad_utf8 = root / "bad.md"
            bad_utf8.write_bytes(b"\xff\xfe---\n")
            with self.assertRaises(UnicodeDecodeError):
                parse_skill_file(bad_utf8)

    def test_name_and_semver_regex_boundaries(self) -> None:
        for ok_name in ("a", "0", "demo-skill", "a1-b2-c3"):
            with self.subTest(ok_name=ok_name):
                self.assertIsNotNone(NAME_RE.match(ok_name))
        for bad_name in ("", "-lead", "trail-", "double--dash", "Upper", "with space", "a_b"):
            with self.subTest(bad_name=bad_name):
                self.assertIsNone(NAME_RE.match(bad_name))

        for ok_ver in ("0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+build.4"):
            with self.subTest(ok_ver=ok_ver):
                self.assertIsNotNone(SEMVER_RE.match(ok_ver))
        for bad_ver in ("", "v1.2.3", "1.2", "1.2.3.4", "latest", "1.2.x", "1.2.3-rc.1+sha.abc"):
            with self.subTest(bad_ver=bad_ver):
                self.assertIsNone(SEMVER_RE.match(bad_ver))


if __name__ == "__main__":
    unittest.main()

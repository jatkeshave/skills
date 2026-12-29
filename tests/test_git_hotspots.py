"""Stdlib unit tests for skills/codebase-architecture/scripts/git-hotspots.py."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent
HOTSPOTS_SCRIPT = (
    REPO_ROOT / "skills" / "codebase-architecture" / "scripts" / "git-hotspots.py"
)


def _load_hotspots_module() -> ModuleType:
    if not HOTSPOTS_SCRIPT.is_file():
        raise FileNotFoundError(f"Missing script under test: {HOTSPOTS_SCRIPT}")
    spec = importlib.util.spec_from_file_location("git_hotspots", HOTSPOTS_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec for {HOTSPOTS_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOTSPOTS_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "bot@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "bot@example.com",
    }
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")


def _write_and_stage(repo: Path, rel_path: str, content: str | bytes) -> None:
    full = repo / rel_path
    full.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        full.write_bytes(content)
    else:
        full.write_text(content, encoding="utf-8")
    _git(repo, "add", rel_path)


class TestGitHotspotsCLIAndEdgeCases(unittest.TestCase):
    def test_non_git_directory_exits_1_with_error_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli("--repo", tmp, "--json")
            self.assertEqual(proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path is not inside a git repository: {tmp}",
                proc.stderr,
            )

    def test_missing_path_and_broken_symlink_exit_1_with_does_not_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "no_such_repo"
            missing_proc = _run_cli("--repo", str(missing), "--json")
            self.assertEqual(missing_proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {missing}",
                missing_proc.stderr,
            )

            broken_link = Path(tmp) / "dangling_repo_link"
            os.symlink(Path(tmp) / "missing_target", broken_link)
            broken_proc = _run_cli("--repo", str(broken_link), "--json")
            self.assertEqual(broken_proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {broken_link}",
                broken_proc.stderr,
            )

    def test_regular_file_passed_to_repo_exits_1_with_must_be_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            _write_and_stage(repo, "README.md", "# Demo\n")
            _git(repo, "commit", "-m", "docs: add readme")

            file_target = repo / "README.md"
            proc = _run_cli("--repo", str(file_target), "--json")
            self.assertEqual(proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target --repo path must be a directory: {file_target}",
                proc.stderr,
            )

    def test_empty_and_single_commit_repositories_exit_0_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            empty_proc = _run_cli("--repo", str(repo), "--json")
            self.assertEqual(empty_proc.returncode, 0, empty_proc.stderr)
            empty_payload = json.loads(empty_proc.stdout)
            self.assertEqual(empty_payload["commits_scanned"], 0)
            self.assertEqual(empty_payload["bulk_commits_skipped"], 0)
            self.assertEqual(empty_payload["top_churn"], [])
            self.assertEqual(empty_payload["cochange_pairs"], [])

            _write_and_stage(repo, "src/app.py", "print('v1')\n")
            _git(repo, "commit", "-m", "feat: initial")

            single_json_proc = _run_cli("--repo", str(repo), "--json")
            self.assertEqual(single_json_proc.returncode, 0, single_json_proc.stderr)
            single_payload = json.loads(single_json_proc.stdout)
            self.assertEqual(single_payload["commits_scanned"], 1)
            self.assertEqual(len(single_payload["top_churn"]), 1)
            self.assertEqual(single_payload["top_churn"][0]["path"], "src/app.py")
            self.assertEqual(single_payload["top_churn"][0]["commits"], 1)
            self.assertEqual(single_payload["top_churn"][0]["current_lines"], 1)
            self.assertEqual(single_payload["cochange_pairs"], [])

            single_md_proc = _run_cli("--repo", str(repo))
            self.assertEqual(single_md_proc.returncode, 0, single_md_proc.stderr)
            self.assertIn("# Git Hotspot and Co-Change Report", single_md_proc.stdout)
            self.assertIn("`src/app.py`", single_md_proc.stdout)

    def test_churn_cross_directory_cochanges_and_jaccard_scores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            # 4 commits coupling src/orders/checkout.py + src/billing/ledger.py (cross-dir)
            for idx in range(1, 5):
                _write_and_stage(
                    repo,
                    "src/orders/checkout.py",
                    "\n".join(f"line_{n} = {idx}" for n in range(idx + 1)) + "\n",
                )
                _write_and_stage(
                    repo,
                    "src/billing/ledger.py",
                    "\n".join(f"entry_{n} = {idx}" for n in range(idx)) + "\n",
                )
                if idx <= 3:
                    # 3 commits also touch same-dir src/orders/types.py
                    _write_and_stage(
                        repo,
                        "src/orders/types.py",
                        f"SCHEMA_VERSION = {idx}\n",
                    )
                _git(repo, "commit", "-m", f"feat: order flow {idx}")

            # 1 extra commit touching only src/orders/checkout.py (total commits = 5)
            _write_and_stage(
                repo,
                "src/orders/checkout.py",
                "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\n",
            )
            _git(repo, "commit", "-m", "fix: checkout solo")

            proc = _run_cli("--repo", str(repo), "--min-cochanges", "3", "--top", "10", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)

            self.assertEqual(report["commits_scanned"], 5)
            self.assertEqual(report["bulk_commits_skipped"], 0)

            churn_by_path = {row["path"]: row for row in report["top_churn"]}
            self.assertEqual(churn_by_path["src/orders/checkout.py"]["commits"], 5)
            self.assertEqual(churn_by_path["src/orders/checkout.py"]["current_lines"], 6)
            self.assertEqual(churn_by_path["src/billing/ledger.py"]["commits"], 4)
            self.assertEqual(churn_by_path["src/orders/types.py"]["commits"], 3)

            pairs = {
                (row["file_a"], row["file_b"]): row
                for row in report["cochange_pairs"]
            }
            cross_key = ("src/billing/ledger.py", "src/orders/checkout.py")
            same_key = ("src/orders/checkout.py", "src/orders/types.py")
            self.assertIn(cross_key, pairs)
            self.assertIn(same_key, pairs)

            self.assertEqual(pairs[cross_key]["cochanges"], 4)
            self.assertTrue(pairs[cross_key]["cross_directory"])
            # commits(ledger)=4, commits(checkout)=5, cochanges=4 -> union=5 -> 4/5 = 0.8
            self.assertAlmostEqual(pairs[cross_key]["jaccard"], 0.8, places=4)

            self.assertEqual(pairs[same_key]["cochanges"], 3)
            self.assertFalse(pairs[same_key]["cross_directory"])
            # commits(checkout)=5, commits(types)=3, cochanges=3 -> union=5 -> 3/5 = 0.6
            self.assertAlmostEqual(pairs[same_key]["jaccard"], 0.6, places=4)

    def test_skips_bulk_commits_for_cochange_explosion_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            # 3 bulk commits touching 5 files each; with --max-files-per-commit 3, all 3 are skipped for pairing
            for rev in range(3):
                for file_idx in range(5):
                    _write_and_stage(repo, f"pkg{file_idx}/mod.py", f"v = {rev}\n")
                _git(repo, "commit", "-m", f"style: mass format {rev}")

            proc = _run_cli(
                "--repo",
                str(repo),
                "--max-files-per-commit",
                "3",
                "--min-cochanges",
                "2",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["commits_scanned"], 3)
            self.assertEqual(report["bulk_commits_skipped"], 3)
            self.assertEqual(report["cochange_pairs"], [])
            # Individual file churn is still tracked accurately
            self.assertEqual(len(report["top_churn"]), 5)

    def test_handles_binary_numstat_renames_and_deleted_files_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            _write_and_stage(repo, "assets/icon.bin", b"\x00\x89PNG\x00\xff\xfe")
            _write_and_stage(repo, "legacy/remove_me.py", "old = 1\n")
            _write_and_stage(repo, "core/keep.py", "keep = 1\n")
            _git(repo, "commit", "-m", "feat: add binary and legacy")

            _write_and_stage(repo, "assets/icon.bin", b"\x00\x89PNG\x01\x02\x03\x04")
            _write_and_stage(repo, "legacy/remove_me.py", "old = 2\n")
            _write_and_stage(repo, "core/keep.py", "keep = 2\n")
            _git(repo, "commit", "-m", "fix: update binary and legacy")

            _git(repo, "rm", "legacy/remove_me.py")
            _write_and_stage(repo, "core/keep.py", "keep = 3\n")
            _git(repo, "commit", "-m", "chore: delete legacy file")

            default_proc = _run_cli("--repo", str(repo), "--min-cochanges", "2", "--json")
            self.assertEqual(default_proc.returncode, 0, default_proc.stderr)
            default_report = json.loads(default_proc.stdout)
            default_paths = {row["path"] for row in default_report["top_churn"]}
            self.assertIn("core/keep.py", default_paths)
            self.assertIn("assets/icon.bin", default_paths)
            self.assertNotIn("legacy/remove_me.py", default_paths)

            inc_proc = _run_cli(
                "--repo",
                str(repo),
                "--min-cochanges",
                "2",
                "--include-deleted",
                "--json",
            )
            self.assertEqual(inc_proc.returncode, 0, inc_proc.stderr)
            inc_report = json.loads(inc_proc.stdout)
            by_path = {row["path"]: row for row in inc_report["top_churn"]}
            self.assertIn("legacy/remove_me.py", by_path)
            self.assertEqual(by_path["legacy/remove_me.py"]["current_lines"], 0)
            self.assertEqual(by_path["assets/icon.bin"]["lines_added"], 0)
            self.assertEqual(by_path["assets/icon.bin"]["lines_deleted"], 0)

    def test_direct_parser_normalizes_brace_and_plain_rename_paths(self) -> None:
        mod = _load_hotspots_module()
        sample_stream = (
            "__COMMIT__:abc1234\n"
            "10\t4\tsrc/{old_name.py => new_name.py}\n"
            "5\t2\tlegacy.py => modern/service.py\n"
            "-\t-\tassets/logo.png\n"
        )
        commits = mod.parse_git_numstat_stream(sample_stream)
        self.assertEqual(len(commits), 1)
        paths = [entry.path for entry in commits[0].files]
        self.assertEqual(
            paths,
            ["src/new_name.py", "modern/service.py", "assets/logo.png"],
        )

    def test_non_ascii_and_arrow_or_brace_rename_paths_tracked_accurately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            _write_and_stage(repo, "src/café.py", "x = 1\n")
            _write_and_stage(repo, "src/file{1}.py", "a = 1\nb = 2\n")
            _write_and_stage(repo, "docs/a=>b.md", "arrow\n")
            _git(repo, "commit", "-m", "feat: unicode and special filenames")

            _git(repo, "mv", "src/file{1}.py", "src/file{2}.py")
            _write_and_stage(repo, "src/café.py", "x = 2\ny = 3\n")
            _git(repo, "commit", "-m", "refactor: rename braced file and edit unicode")

            proc = _run_cli("--repo", str(repo), "--min-cochanges", "1", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            by_path = {row["path"]: row for row in report["top_churn"]}

            self.assertIn("src/café.py", by_path)
            self.assertEqual(by_path["src/café.py"]["commits"], 2)
            self.assertEqual(by_path["src/café.py"]["current_lines"], 2)
            self.assertIn("src/file{2}.py", by_path)
            self.assertIn("docs/a=>b.md", by_path)

        mod = _load_hotspots_module()
        self.assertEqual(
            mod.normalize_numstat_path("src/file{1}.py => src/file{2}.py"),
            "src/file{2}.py",
        )
        self.assertEqual(
            mod.normalize_numstat_path("docs/a=>b.md"),
            "docs/a=>b.md",
        )

    def test_bulk_commit_with_later_deleted_files_still_skipped_for_pairing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            # Commit 1 touches 6 files (bulk > --max-files-per-commit 4): 2 surviving + 4 temporary
            _write_and_stage(repo, "a/survive.py", "v = 1\n")
            _write_and_stage(repo, "b/survive.py", "v = 1\n")
            for idx in range(4):
                _write_and_stage(repo, f"tmp/drop_{idx}.py", "temp = 1\n")
            _git(repo, "commit", "-m", "style: bulk commit across 6 files")

            # Commit 2 deletes the 4 temporary files
            for idx in range(4):
                _git(repo, "rm", f"tmp/drop_{idx}.py")
            _git(repo, "commit", "-m", "chore: remove temp files")

            # Commit 3 touches only the 2 surviving files together once
            _write_and_stage(repo, "a/survive.py", "v = 2\n")
            _write_and_stage(repo, "b/survive.py", "v = 2\n")
            _git(repo, "commit", "-m", "feat: genuine cochange")

            proc = _run_cli(
                "--repo",
                str(repo),
                "--max-files-per-commit",
                "4",
                "--min-cochanges",
                "1",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["bulk_commits_skipped"], 1)
            self.assertEqual(len(report["cochange_pairs"]), 1)
            self.assertEqual(report["cochange_pairs"][0]["cochanges"], 1)

    def test_rejects_invalid_numeric_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            bad_invocations = (
                ("--max-commits", "0"),
                ("--max-commits", "-5"),
                ("--top", "0"),
                ("--top", "-2"),
                ("--max-files-per-commit", "1"),
                ("--min-cochanges", "0"),
                ("--min-cochanges", "-1"),
            )
            for flag, val in bad_invocations:
                with self.subTest(flag=flag, val=val):
                    proc = _run_cli("--repo", str(repo), flag, val)
                    self.assertEqual(proc.returncode, 2)

    def test_split_cochange_arrays_and_markdown_sections_prevent_crowding_out(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            # 3 weaker cross-directory pairs (each co-changes 3 times, plus solo commits)
            cross_pairs = (
                ("src/alpha/a.py", "src/beta/b.py"),
                ("src/gamma/c.py", "src/delta/d.py"),
                ("src/epsilon/e.py", "src/zeta/f.py"),
            )
            for idx in range(3):
                for file_a, file_b in cross_pairs:
                    _write_and_stage(repo, file_a, f"v = {idx}\n")
                    _write_and_stage(repo, file_b, f"v = {idx}\n")
                    _git(repo, "commit", "-m", f"feat: cross pair {file_a} {idx}")
            for file_a, _ in cross_pairs:
                _write_and_stage(repo, file_a, "solo = True\n")
                _git(repo, "commit", "-m", f"fix: solo {file_a}")

            # 2 high-Jaccard (1.0) same-directory micro-file clusters (5 co-changes each)
            same_pairs = (
                ("src/orders/dto.py", "src/orders/mapper.py"),
                ("src/orders/handler.py", "src/orders/validator.py"),
            )
            for idx in range(5):
                for file_a, file_b in same_pairs:
                    _write_and_stage(repo, file_a, f"step = {idx}\n")
                    _write_and_stage(repo, file_b, f"step = {idx}\n")
                    _git(repo, "commit", "-m", f"feat: micro cluster {file_a} {idx}")

            json_proc = _run_cli(
                "--repo",
                str(repo),
                "--min-cochanges",
                "3",
                "--top",
                "2",
                "--json",
            )
            self.assertEqual(json_proc.returncode, 0, json_proc.stderr)
            report = json.loads(json_proc.stdout)

            self.assertIsNone(report["subdir"])
            self.assertEqual(len(report["cross_directory_pairs"]), 2)
            self.assertTrue(
                all(p["cross_directory"] for p in report["cross_directory_pairs"])
            )

            # Same-directory micro-file pairs get their own [:top] budget and are NOT crowded out
            self.assertEqual(len(report["same_directory_pairs"]), 2)
            self.assertTrue(
                all(not p["cross_directory"] for p in report["same_directory_pairs"])
            )
            same_found = {
                (p["file_a"], p["file_b"]): p for p in report["same_directory_pairs"]
            }
            self.assertEqual(set(same_found), set(same_pairs))
            for pair_key in same_pairs:
                self.assertEqual(same_found[pair_key]["cochanges"], 5)
                self.assertAlmostEqual(same_found[pair_key]["jaccard"], 1.0, places=4)

            # Backward-compatible combined cochange_pairs keeps cross-dir-first ordering sliced to [:top]
            self.assertEqual(len(report["cochange_pairs"]), 2)
            self.assertEqual(report["cochange_pairs"], report["cross_directory_pairs"])

            md_proc = _run_cli(
                "--repo",
                str(repo),
                "--min-cochanges",
                "3",
                "--top",
                "2",
            )
            self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
            md = md_proc.stdout
            self.assertNotIn("Subdirectory Filter:", md)
            self.assertNotIn("## Top Co-Change Coupling Pairs", md)
            self.assertIn("## Cross-Directory Seam Leakage Pairs", md)
            self.assertIn("## Same-Directory Shallow Fragmentation Pairs", md)
            self.assertIn("| File A | File B | Co-Changes | Jaccard |", md)
            self.assertIn("`src/orders/handler.py`", md)
            self.assertIn("`src/orders/validator.py`", md)

    def test_boundary_aware_subdir_filtering_and_escape_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            # 3 commits coupling src/orders/checkout.py + src/orders/types.py + src/billing/ledger.py
            for idx in range(3):
                _write_and_stage(repo, "src/orders/checkout.py", f"v = {idx}\n")
                _write_and_stage(repo, "src/orders/types.py", f"v = {idx}\n")
                _write_and_stage(repo, "src/billing/ledger.py", f"v = {idx}\n")
                _git(repo, "commit", "-m", f"feat: orders and billing {idx}")

            # 1 external solo commit on src/billing/ledger.py -> commits(ledger)=4, jaccard(checkout, ledger)=3/4=0.75
            _write_and_stage(repo, "src/billing/ledger.py", "solo = 1\n")
            _git(repo, "commit", "-m", "fix: billing solo")

            # 3 commits in sibling prefix trap src/orders_v2/* (must NOT match --subdir src/orders)
            for idx in range(3):
                _write_and_stage(repo, "src/orders_v2/a.py", f"v = {idx}\n")
                _write_and_stage(repo, "src/orders_v2/b.py", f"v = {idx}\n")
                _git(repo, "commit", "-m", f"feat: orders_v2 {idx}")

            # 3 external-only cross-directory commits src/auth/* <-> src/audit/* (must be excluded)
            for idx in range(3):
                _write_and_stage(repo, "src/auth/login.py", f"v = {idx}\n")
                _write_and_stage(repo, "src/audit/events.py", f"v = {idx}\n")
                _git(repo, "commit", "-m", f"feat: auth and audit {idx}")

            proc = _run_cli(
                "--repo",
                str(repo),
                "--subdir",
                "./src/orders/",
                "--min-cochanges",
                "2",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)

            self.assertEqual(report["subdir"], "src/orders")
            self.assertEqual(report["commits_scanned"], 10)

            churn_paths = {row["path"] for row in report["top_churn"]}
            self.assertEqual(
                churn_paths,
                {"src/orders/checkout.py", "src/orders/types.py"},
            )

            self.assertEqual(len(report["same_directory_pairs"]), 1)
            same_pair = report["same_directory_pairs"][0]
            self.assertEqual(
                (same_pair["file_a"], same_pair["file_b"]),
                ("src/orders/checkout.py", "src/orders/types.py"),
            )
            self.assertAlmostEqual(same_pair["jaccard"], 1.0, places=4)

            cross_map = {
                (p["file_a"], p["file_b"]): p for p in report["cross_directory_pairs"]
            }
            self.assertEqual(
                set(cross_map),
                {
                    ("src/billing/ledger.py", "src/orders/checkout.py"),
                    ("src/billing/ledger.py", "src/orders/types.py"),
                },
            )
            self.assertAlmostEqual(
                cross_map[("src/billing/ledger.py", "src/orders/checkout.py")][
                    "jaccard"
                ],
                0.75,
                places=4,
            )
            self.assertEqual(
                len(report["cochange_pairs"]),
                len(report["cross_directory_pairs"])
                + len(report["same_directory_pairs"]),
            )

            md_proc = _run_cli(
                "--repo",
                str(repo),
                "--subdir",
                "src/orders",
                "--min-cochanges",
                "2",
            )
            self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
            self.assertIn("- **Subdirectory Filter:** `src/orders`", md_proc.stdout)

            dot_proc = _run_cli("--repo", str(repo), "--subdir", ".", "--json")
            self.assertEqual(dot_proc.returncode, 0, dot_proc.stderr)
            self.assertIsNone(json.loads(dot_proc.stdout)["subdir"])

            escape_proc = _run_cli("--repo", str(repo), "--subdir", "../escape")
            self.assertEqual(escape_proc.returncode, 1)
            self.assertIn(
                "ERROR: --subdir escapes repository root: ../escape",
                escape_proc.stderr,
            )

            with tempfile.TemporaryDirectory() as outside_tmp:
                (repo / "src" / "linked_out").symlink_to(Path(outside_tmp))
                sym_proc = _run_cli("--repo", str(repo), "--subdir", "src/linked_out")
                self.assertEqual(sym_proc.returncode, 1)
                self.assertIn(
                    "ERROR: --subdir escapes repository root: src/linked_out",
                    sym_proc.stderr,
                )

    def test_markdown_escapes_pipes_and_backticks_without_corrupting_columns(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")

            pipe_file = "src/orders/a|b.py"
            tick_file = "src/billing/c`d.py"
            trailing_double_tick_file = "src/orders/edge``"

            for idx in range(2):
                _write_and_stage(repo, pipe_file, f"x = {idx}\n")
                _write_and_stage(repo, tick_file, f"y = {idx}\n")
                _write_and_stage(repo, trailing_double_tick_file, f"z = {idx}\n")
                _git(repo, "commit", "-m", f"feat: weird names {idx}")

            md_proc = _run_cli(
                "--repo",
                str(repo),
                "--subdir",
                "src/orders",
                "--min-cochanges",
                "2",
            )
            self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
            md = md_proc.stdout

            self.assertIn(r"`src/orders/a\|b.py`", md)
            self.assertIn("``src/billing/c`d.py``", md)
            self.assertIn("``` src/orders/edge`` ```", md)

            section = ""
            for line in md.splitlines():
                if line.startswith("## "):
                    section = line
                    continue
                if not line.startswith("|"):
                    continue
                # Split only on unescaped table cell delimiters '|'
                raw_cells = re.split(r"(?<!\\)\|", line.strip())
                interior_cells = raw_cells[1:-1]
                if section == "## Top Churn Hotspots":
                    self.assertEqual(len(interior_cells), 6, line)
                elif section in (
                    "## Cross-Directory Seam Leakage Pairs",
                    "## Same-Directory Shallow Fragmentation Pairs",
                ):
                    self.assertEqual(len(interior_cells), 4, line)

        mod = _load_hotspots_module()
        synthetic = mod.HotspotReport(
            repo="/tmp/repo|with`tick",
            subdir="sub|dir`x`",
            commits_scanned=1,
            bulk_commits_skipped=0,
            top_churn=[],
            cross_directory_pairs=[],
            same_directory_pairs=[],
            cochange_pairs=[],
        )
        rendered_header = mod.render_markdown(synthetic)
        self.assertIn(r"- **Repository:** ``/tmp/repo\|with`tick``", rendered_header)
        self.assertIn(r"- **Subdirectory Filter:** `` sub\|dir`x` ``", rendered_header)


if __name__ == "__main__":
    unittest.main()

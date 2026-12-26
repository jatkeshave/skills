"""Stdlib unit tests for skills/codebase-architecture/scripts/git-hotspots.py."""

from __future__ import annotations

import importlib.util
import json
import os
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
            self.assertIn("ERROR:", proc.stderr)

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


if __name__ == "__main__":
    unittest.main()

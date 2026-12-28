"""Stdlib unit tests for skills/codebase-architecture/scripts/module-graph.py."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE_GRAPH_SCRIPT = (
    REPO_ROOT / "skills" / "codebase-architecture" / "scripts" / "module-graph.py"
)
CODE_METRICS_SCRIPT = (
    REPO_ROOT / "skills" / "code-quality" / "scripts" / "code-metrics.py"
)


def _load_module_graph() -> ModuleType:
    if not MODULE_GRAPH_SCRIPT.is_file():
        raise FileNotFoundError(f"Missing script under test: {MODULE_GRAPH_SCRIPT}")
    spec = importlib.util.spec_from_file_location("module_graph", MODULE_GRAPH_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec for {MODULE_GRAPH_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(MODULE_GRAPH_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    full_path = root / rel_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_text(content, encoding="utf-8")
    return full_path


class TestScriptPermissionsAndCLIValidation(unittest.TestCase):
    def test_script_exists_with_0755_mode_and_python3_shebang(self) -> None:
        self.assertTrue(
            MODULE_GRAPH_SCRIPT.is_file(),
            f"Expected script at {MODULE_GRAPH_SCRIPT}",
        )
        mode = stat.S_IMODE(MODULE_GRAPH_SCRIPT.stat().st_mode)
        self.assertEqual(mode, 0o755, f"Expected 0o755 permissions, got {oct(mode)}")
        first_line = MODULE_GRAPH_SCRIPT.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")

    def test_missing_root_and_broken_symlink_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            proc = _run_cli("--root", str(missing))
            self.assertEqual(proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {missing}",
                proc.stderr,
            )

            broken_link = Path(tmp) / "broken-link"
            os.symlink(missing, broken_link)
            self.assertTrue(os.path.lexists(broken_link))
            link_proc = _run_cli("--root", str(broken_link))
            self.assertEqual(link_proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {broken_link}",
                link_proc.stderr,
            )

    def test_regular_file_root_exits_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            regular = _write_file(Path(tmp), "single.py", "x = 1\n")
            proc = _run_cli("--root", str(regular))
            self.assertEqual(proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target --root path must be a directory: {regular}",
                proc.stderr,
            )

    def test_subdir_escape_and_missing_subdir_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            _write_file(root, "app.py", "x = 1\n")

            for escaping in ("../outside", "sub/../../outside"):
                with self.subTest(escaping=escaping):
                    esc_proc = _run_cli("--root", str(root), "--subdir", escaping)
                    self.assertEqual(esc_proc.returncode, 1)
                    self.assertIn(
                        f"ERROR: --subdir escapes root directory: {escaping}",
                        esc_proc.stderr,
                    )

            miss_proc = _run_cli("--root", str(root), "--subdir", "missing/pkg")
            self.assertEqual(miss_proc.returncode, 1)
            self.assertIn(
                "ERROR: Target --subdir path does not exist: missing/pkg",
                miss_proc.stderr,
            )

    def test_invalid_top_and_granularity_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for bad_args in (
                ("--top", "0"),
                ("--top", "-4"),
                ("--granularity", "class"),
            ):
                with self.subTest(bad_args=bad_args):
                    proc = _run_cli("--root", tmp, *bad_args)
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn("usage:", proc.stderr.lower())

    def test_ignores_vendor_node_modules_venv_and_build_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "src/keep.py", "def keep() -> int:\n    return 1\n")
            for ignored in (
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
            ):
                _write_file(root, f"{ignored}/skip.py", "import skip\n")

            proc = _run_cli("--root", str(root), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["modules_scanned"], 1)
            self.assertEqual([m["node_id"] for m in report["modules"]], ["src/keep.py"])
            self.assertEqual(report["cycles"], [])


class TestPythonScannerAndClassifications(unittest.TestCase):
    def test_python_dunder_all_relative_imports_src_layout_and_type_checking_cycles(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Barrel __init__.py using explicit __all__ and relative imports
            _write_file(
                root,
                "src/orders/__init__.py",
                '"""Orders public package."""\n'
                "from .checkout import place_order, cancel_order\n"
                "\n"
                '__all__ = ["place_order", "cancel_order"]\n',
            )

            # Deep checkout module (1 public symbol via __all__, >= 20 impl lines)
            # Also has a TYPE_CHECKING import back to billing.invoice creating a cycle!
            checkout_body_lines = "\n".join(f"    step_{i} = {i}" for i in range(22))
            _write_file(
                root,
                "src/orders/checkout.py",
                '"""Checkout engine."""\n'
                "from __future__ import annotations\n"
                "import os\n"
                "from typing import TYPE_CHECKING\n"
                "from orders import pricing\n"
                "\n"
                "if TYPE_CHECKING:\n"
                "    from ..billing.invoice import InvoiceRecord\n"
                "\n"
                '__all__ = ["place_order", "cancel_order"]\n'
                "\n"
                "def _private_helper(val: int) -> int:\n"
                '    """Docstring excluded from impl_lines."""\n'
                "    # Comment excluded from impl_lines\n"
                f"{checkout_body_lines}\n"
                "    return val + step_0\n"
                "\n"
                "def place_order(amount: int) -> int:\n"
                f"{checkout_body_lines}\n"
                "    return _private_helper(pricing.apply_tax(amount))\n"
                "\n"
                "def cancel_order(order_id: str) -> bool:\n"
                "    return bool(order_id)\n",
            )

            # Leaf pricing module (note: `from orders import pricing` must resolve
            # to src/orders/pricing.py without creating a spurious cycle with __init__.py)
            _write_file(
                root,
                "src/orders/pricing.py",
                "TAX_RATE = 0.08\n"
                "\n"
                "def apply_tax(amount: int) -> int:\n"
                "    subtotal = amount\n"
                "    tax = int(subtotal * TAX_RATE)\n"
                "    total = subtotal + tax\n"
                "    adjusted = max(0, total)\n"
                "    rounded = int(adjusted)\n"
                "    final_val = rounded\n"
                "    if final_val == 0:\n"
                "        return 0\n"
                "    return final_val\n",
            )

            # Billing invoice imports orders.checkout -> cycle with TYPE_CHECKING import!
            _write_file(
                root,
                "src/billing/__init__.py",
                "",
            )
            _write_file(
                root,
                "src/billing/invoice.py",
                "from orders.checkout import place_order\n"
                "\n"
                "class InvoiceRecord:\n"
                "    def issue(self, amount: int) -> int:\n"
                "        return place_order(amount)\n",
            )

            # Leaked-surface utility bag (9 public functions, ~36 impl lines -> ratio 4.0, >= 25 lines)
            bag_fns = "\n\n".join(
                f"def helper_{idx}(x: int) -> int:\n"
                f"    a = x + {idx}\n"
                f"    b = a * 2\n"
                f"    return b"
                for idx in range(9)
            )
            _write_file(root, "src/orders/leaked_bag.py", bag_fns + "\n")

            proc = _run_cli("--root", str(root), "--fail-on-cycles", "--json")
            self.assertEqual(proc.returncode, 1, "Expected exit 1 due to TYPE_CHECKING cycle")
            report = json.loads(proc.stdout)

            by_id = {m["node_id"]: m for m in report["modules"]}
            self.assertIn("src/orders/__init__.py", by_id)
            self.assertIn("src/orders/checkout.py", by_id)
            self.assertIn("src/orders/pricing.py", by_id)
            self.assertIn("src/billing/invoice.py", by_id)
            self.assertIn("src/orders/leaked_bag.py", by_id)

            init_mod = by_id["src/orders/__init__.py"]
            self.assertEqual(init_mod["public_symbols"], 2)
            self.assertEqual(init_mod["reexport_symbols"], 2)
            self.assertEqual(init_mod["classification"], "barrel-reexport")
            self.assertEqual(init_mod["imports"], ["src/orders/checkout.py"])

            checkout_mod = by_id["src/orders/checkout.py"]
            self.assertEqual(checkout_mod["public_symbols"], 2)
            self.assertEqual(checkout_mod["reexport_symbols"], 0)
            self.assertEqual(checkout_mod["classification"], "deep")
            self.assertGreaterEqual(checkout_mod["depth_ratio"], 20.0)
            self.assertEqual(
                checkout_mod["imports"],
                ["src/billing/invoice.py", "src/orders/pricing.py"],
            )

            invoice_mod = by_id["src/billing/invoice.py"]
            self.assertEqual(invoice_mod["classification"], "shallow-passthrough")
            self.assertEqual(invoice_mod["imports"], ["src/orders/checkout.py"])

            bag_mod = by_id["src/orders/leaked_bag.py"]
            self.assertEqual(bag_mod["public_symbols"], 9)
            self.assertEqual(bag_mod["classification"], "leaked-surface")

            # Verify exact TYPE_CHECKING cycle and absence of false __init__.py cycle
            self.assertEqual(
                report["cycles"],
                [["src/billing/invoice.py", "src/orders/checkout.py"]],
            )

            shallow_ids = {m["node_id"] for m in report["shallow_modules"]}
            self.assertIn("src/orders/__init__.py", shallow_ids)
            self.assertIn("src/billing/invoice.py", shallow_ids)
            self.assertIn("src/orders/leaked_bag.py", shallow_ids)
            self.assertNotIn("src/orders/checkout.py", shallow_ids)


class TestTypeScriptAndJavaScriptScanner(unittest.TestCase):
    def test_ts_nodenext_tsconfig_paths_barrels_and_comment_string_stripping(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # tsconfig.json with // and /* */ comments, "@/*" wildcards, and trailing commas
            _write_file(
                root,
                "tsconfig.json",
                "{\n"
                "  // Line comment before compilerOptions\n"
                "  /* Block comment */\n"
                '  "compilerOptions": {\n'
                '    "baseUrl": ".",\n'
                '    "paths": {\n'
                '      "@core/*": ["src/core/*",],\n'
                '      "@ui": ["src/ui/index.ts"],\n'
                "    },\n"
                "  },\n"
                "}\n",
            )

            # Barrel index.ts re-exporting via NodeNext .js -> .ts and wildcard export
            _write_file(
                root,
                "src/ui/index.ts",
                'export { Button, Card as CardView } from "./widgets.js";\n'
                'export * from "./theme.mjs";\n',
            )

            # widgets.ts has commented-out cycle imports and fake string imports that MUST be ignored
            _write_file(
                root,
                "src/ui/widgets.ts",
                '// import "./index.js";\n'
                '/* import { cycle } from "@ui"; */\n'
                'import { formatLabel } from "@core/format";\n'
                'const fake1 = "import \'./index.js\'";\n'
                'const fake2 = `require("@ui")`;\n'
                "const protoRegex = /https?:\\/\\//;\n"
                "\n"
                "export function Button(text: string): string {\n"
                "  const clean = text.trim();\n"
                "  const formatted = formatLabel(clean);\n"
                "  const prefix = protoRegex.test(formatted) ? 'link:' : 'btn:';\n"
                "  const label = prefix + formatted;\n"
                "  return `<button>${label}</button>`;\n"
                "}\n"
                "\n"
                "export class Card {\n"
                "  render(body: string): string {\n"
                "    const header = formatLabel('card');\n"
                "    const wrapped = `<div>${header}:${body}</div>`;\n"
                "    return wrapped;\n"
                "  }\n"
                "}\n",
            )

            # theme.mts resolved from ./theme.mjs
            _write_file(
                root,
                "src/ui/theme.mts",
                "export const PRIMARY_COLOR = '#0055ff';\n",
            )

            # core/format.ts using dynamic import() and require()
            _write_file(
                root,
                "src/core/format.ts",
                'const rules = require("./rules");\n'
                "\n"
                "export async function loadExtra(): Promise<unknown> {\n"
                '  return import("./extra.js");\n'
                "}\n"
                "\n"
                "export function formatLabel(raw: string): string {\n"
                "  const trimmed = raw.trim();\n"
                "  const normalized = trimmed.toLowerCase();\n"
                "  const Tag = String(rules.PREFIX ?? '');\n"
                "  const out = `${Tag}${normalized}`;\n"
                "  return out;\n"
                "}\n",
            )

            _write_file(
                root,
                "src/core/rules.js",
                "exports.PREFIX = 'ui_';\n",
            )
            _write_file(
                root,
                "src/core/extra.ts",
                "export default function extra(): number {\n  return 42;\n}\n",
            )

            proc = _run_cli("--root", str(root), "--fail-on-cycles", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["cycles"], [])

            by_id = {m["node_id"]: m for m in report["modules"]}
            barrel = by_id["src/ui/index.ts"]
            self.assertEqual(barrel["language"], "ts-js")
            self.assertEqual(barrel["public_symbols"], 3)
            self.assertEqual(barrel["reexport_symbols"], 3)
            self.assertEqual(barrel["impl_lines"], 0)
            self.assertEqual(barrel["classification"], "barrel-reexport")
            self.assertEqual(
                barrel["imports"],
                ["src/ui/theme.mts", "src/ui/widgets.ts"],
            )

            widgets = by_id["src/ui/widgets.ts"]
            self.assertEqual(widgets["imports"], ["src/core/format.ts"])
            self.assertEqual(widgets["public_symbols"], 2)
            self.assertEqual(widgets["reexport_symbols"], 0)

            fmt = by_id["src/core/format.ts"]
            self.assertEqual(
                fmt["imports"],
                ["src/core/extra.ts", "src/core/rules.js"],
            )


class TestCppScannerAndHeaderSourcePairing(unittest.TestCase):
    def test_cpp_pairing_forward_decls_and_comment_or_string_includes_ignored(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Same-dir pair: src/order_book.hpp + src/order_book.cpp -> node_id "src/order_book"
            _write_file(
                root,
                "src/order_book.hpp",
                "#ifndef ORDER_BOOK_HPP\n"
                "#define ORDER_BOOK_HPP\n"
                '#include "types.hpp"\n'
                "\n"
                "namespace trading {\n"
                "class AuditSink;\n"
                "struct ForwardTag;\n"
                "\n"
                "class OrderBook {\n"
                "public:\n"
                "    void add_order(int id, double price);\n"
                "    int best_bid() const;\n"
                "};\n"
                "\n"
                "bool validate_tick(double price);\n"
                "} // namespace trading\n"
                "#endif\n",
            )
            body_cpp = "\n".join(f"    acc += {i};" for i in range(38))
            _write_file(
                root,
                "src/order_book.cpp",
                '#include "order_book.hpp"\n'
                '#include "engine/matcher.hpp"\n'
                '// #include "fake_cycle.hpp"\n'
                '/* #include "order_book.hpp" */\n'
                "\n"
                "namespace trading {\n"
                'static const char* kBanner = "#include \\"fake_cycle.hpp\\"";\n'
                'static const char* kRaw = R"(\n#include "fake_cycle.hpp"\n)";\n'
                "\n"
                "void OrderBook::add_order(int id, double price) {\n"
                "    int acc = id + static_cast<int>(price);\n"
                f"{body_cpp}\n"
                "    (void)acc;\n"
                "}\n"
                "\n"
                "int OrderBook::best_bid() const { return match_top(1); }\n"
                "bool validate_tick(double price) { return price > 0.0; }\n"
                "} // namespace trading\n",
            )

            # Cross-tree pair: include/engine/matcher.hpp + src/engine/matcher.cpp
            _write_file(
                root,
                "include/engine/matcher.hpp",
                "#pragma once\n"
                '#include "types.hpp"\n'
                "\n"
                "namespace trading {\n"
                "int match_top(int depth);\n"
                "}\n",
            )
            _write_file(
                root,
                "src/engine/matcher.cpp",
                '#include "engine/matcher.hpp"\n'
                "namespace trading {\n"
                "static int clamp_depth(int d) { return d < 1 ? 1 : d; }\n"
                "int match_top(int depth) { return clamp_depth(depth); }\n"
                "}\n",
            )

            # Header-only unpaired file: include/types.hpp (enum, using, typedef, concept)
            _write_file(
                root,
                "include/types.hpp",
                "#pragma once\n"
                "namespace trading {\n"
                "enum class Side { Buy, Sell };\n"
                "using OrderId = long long;\n"
                "typedef int TickCount;\n"
                "template <typename T>\n"
                "concept NumericTick = true;\n"
                "}\n",
            )

            # Source-only unpaired file: src/cli_main.cpp (#include after R"(...)" raw string)
            _write_file(
                root,
                "src/cli_main.cpp",
                'static const char* kHelp = R"(\n#include "nonexistent.hpp"\n)";\n'
                '#include "order_book.hpp"\n'
                "static int parse_arg() { return 1; }\n"
                "int main() {\n"
                "    (void)kHelp;\n"
                "    return parse_arg();\n"
                "}\n",
            )

            proc = _run_cli("--root", str(root), "--fail-on-cycles", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["cycles"], [])

            by_id = {m["node_id"]: m for m in report["modules"]}
            self.assertIn("src/order_book", by_id)
            self.assertIn("include/types.hpp", by_id)
            self.assertIn("src/cli_main.cpp", by_id)

            matcher_candidates = [
                nid for nid in by_id if nid in {"engine/matcher", "src/engine/matcher"}
            ]
            self.assertEqual(len(matcher_candidates), 1)
            matcher_id = matcher_candidates[0]

            ob = by_id["src/order_book"]
            self.assertEqual(ob["language"], "c-cpp")
            self.assertEqual(
                ob["files"],
                ["src/order_book.cpp", "src/order_book.hpp"],
            )
            # OrderBook class + validate_tick prototype = 2 (AuditSink & ForwardTag ignored)
            self.assertEqual(ob["public_symbols"], 2)
            self.assertEqual(ob["classification"], "deep")
            self.assertNotIn("src/order_book", ob["imports"])
            self.assertEqual(
                ob["imports"],
                sorted(["include/types.hpp", matcher_id]),
            )

            matcher = by_id[matcher_id]
            self.assertEqual(
                matcher["files"],
                ["include/engine/matcher.hpp", "src/engine/matcher.cpp"],
            )
            self.assertEqual(matcher["public_symbols"], 1)
            self.assertEqual(matcher["imports"], ["include/types.hpp"])

            types_hdr = by_id["include/types.hpp"]
            self.assertEqual(types_hdr["public_symbols"], 4)

            cli_main = by_id["src/cli_main.cpp"]
            # parse_arg is static -> only main counts
            self.assertEqual(cli_main["public_symbols"], 1)
            self.assertEqual(cli_main["imports"], ["src/order_book"])


class TestTarjanCouplingPackageSubdirAndMarkdown(unittest.TestCase):
    def test_tarjan_directed_cycle_order_self_loop_dag_and_deep_stack_safety(
        self,
    ) -> None:
        mod = _load_module_graph()

        # Directed 3-cycle: a -> c -> b -> a (NOT a -> b -> c), plus 2-cycle d <-> e,
        # plus self-loop s -> s, plus acyclic tail
        adj = {
            "a": ["c", "leaf"],
            "c": ["b"],
            "b": ["a"],
            "d": ["e"],
            "e": ["d"],
            "s": ["s"],
            "leaf": [],
        }
        cycles = mod.tarjan_cycles(adj)
        self.assertEqual(
            cycles,
            [
                ["a", "c", "b"],
                ["d", "e"],
                ["s"],
            ],
        )

        # Pure DAG -> zero cycles
        dag = {"entry": ["mid1", "mid2"], "mid1": ["leaf"], "mid2": ["leaf"], "leaf": []}
        self.assertEqual(mod.tarjan_cycles(dag), [])

        # Deep linear chain (2500 nodes) -> no RecursionError
        deep_chain = {f"n_{idx:04d}": [f"n_{idx + 1:04d}"] for idx in range(2500)}
        deep_chain["n_2500"] = []
        self.assertEqual(mod.tarjan_cycles(deep_chain), [])

    def test_ca_ce_instability_math_and_subdir_preserves_full_graph_coupling(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Graph:
            # app/entry.py -> domain/service.py, shared/leaf.py  (Ca=0, Ce=2, I=1.0)
            # jobs/worker.py -> domain/service.py                (Ca=0, Ce=1, I=1.0)
            # domain/service.py -> shared/leaf.py                (Ca=2, Ce=1, I=1/3=0.3333)
            # shared/leaf.py -> (none)                           (Ca=2, Ce=0, I=0.0)
            # isolated/alone.py -> (none)                        (Ca=0, Ce=0, I=0.0)
            # Plus two cycles: one touching domain/ (domain/c1.py <-> ext/c2.py)
            # and one completely outside domain/ (other/x.py <-> other/y.py)
            _write_file(
                root,
                "app/entry.py",
                "from domain import service\nfrom shared import leaf\nx = 1\n",
            )
            _write_file(
                root,
                "jobs/worker.py",
                "from domain import service\ny = 1\n",
            )
            _write_file(
                root,
                "domain/service.py",
                "from shared import leaf\ndef run() -> int:\n    return leaf.VAL\n",
            )
            _write_file(root, "shared/leaf.py", "VAL = 42\n")
            _write_file(root, "isolated/alone.py", " SOLO = 1\n")

            _write_file(root, "domain/c1.py", "import ext.c2\na = 1\n")
            _write_file(root, "ext/c2.py", "import domain.c1\nb = 2\n")
            _write_file(root, "other/x.py", "import other.y\nx = 1\n")
            _write_file(root, "other/y.py", "import other.x\ny = 2\n")

            full_proc = _run_cli("--root", str(root), "--json")
            self.assertEqual(full_proc.returncode, 0, full_proc.stderr)
            full_report = json.loads(full_proc.stdout)
            full_by_id = {m["node_id"]: m for m in full_report["modules"]}

            self.assertEqual(full_by_id["app/entry.py"]["ca"], 0)
            self.assertEqual(full_by_id["app/entry.py"]["ce"], 2)
            self.assertAlmostEqual(full_by_id["app/entry.py"]["instability"], 1.0, places=4)

            self.assertEqual(full_by_id["domain/service.py"]["ca"], 2)
            self.assertEqual(full_by_id["domain/service.py"]["ce"], 1)
            self.assertAlmostEqual(
                full_by_id["domain/service.py"]["instability"], 0.3333, places=4
            )

            self.assertEqual(full_by_id["shared/leaf.py"]["ca"], 2)
            self.assertEqual(full_by_id["shared/leaf.py"]["ce"], 0)
            self.assertAlmostEqual(full_by_id["shared/leaf.py"]["instability"], 0.0, places=4)

            self.assertEqual(full_by_id["isolated/alone.py"]["ca"], 0)
            self.assertEqual(full_by_id["isolated/alone.py"]["ce"], 0)
            self.assertAlmostEqual(
                full_by_id["isolated/alone.py"]["instability"], 0.0, places=4
            )

            # Now filter with --subdir domain: Ca/Ce/I on domain/service.py MUST stay 2/1/0.3333!
            sub_proc = _run_cli("--root", str(root), "--subdir", "domain", "--json")
            self.assertEqual(sub_proc.returncode, 0, sub_proc.stderr)
            sub_report = json.loads(sub_proc.stdout)
            self.assertEqual(sub_report["subdir"], "domain")
            sub_by_id = {m["node_id"]: m for m in sub_report["modules"]}
            self.assertEqual(
                set(sub_by_id.keys()),
                {"domain/service.py", "domain/c1.py"},
            )
            self.assertEqual(sub_by_id["domain/service.py"]["ca"], 2)
            self.assertEqual(sub_by_id["domain/service.py"]["ce"], 1)
            self.assertAlmostEqual(
                sub_by_id["domain/service.py"]["instability"], 0.3333, places=4
            )
            # Keeps cycle touching domain/, drops other/x.py <-> other/y.py
            self.assertEqual(
                sub_report["cycles"],
                [["domain/c1.py", "ext/c2.py"]],
            )

    def test_package_granularity_rollup_mixed_language_and_no_intra_package_self_cycle(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # orders has internal edges (a.py -> b.py) plus cross-package edge to billing
            _write_file(
                root,
                "orders/a.py",
                "from . import b\nfrom billing import ledger\ndef run_a() -> int:\n    return b.run_b()\n",
            )
            _write_file(
                root,
                "orders/b.py",
                "def run_b() -> int:\n    return 1\n",
            )
            # billing mixes Python + TypeScript -> language == "mixed", and imports orders -> package cycle!
            _write_file(
                root,
                "billing/ledger.py",
                "from orders import b\ndef record() -> int:\n    return b.run_b()\n",
            )
            _write_file(
                root,
                "billing/widget.ts",
                "export const CURRENCY = 'USD';\n",
            )

            proc = _run_cli(
                "--root",
                str(root),
                "--granularity",
                "package",
                "--fail-on-cycles",
                "--json",
            )
            self.assertEqual(proc.returncode, 1)
            report = json.loads(proc.stdout)
            self.assertEqual(report["granularity"], "package")
            by_id = {m["node_id"]: m for m in report["modules"]}
            self.assertEqual(set(by_id.keys()), {"orders", "billing"})
            self.assertEqual(by_id["orders"]["language"], "python")
            self.assertEqual(by_id["billing"]["language"], "mixed")
            self.assertEqual(by_id["orders"]["imports"], ["billing"])
            self.assertEqual(by_id["billing"]["imports"], ["orders"])
            self.assertEqual(report["cycles"], [["billing", "orders"]])

    def test_markdown_sections_top_limit_and_pipe_backtick_escaping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tricky_rel = "pkg/weird|name`file.ts"
            _write_file(
                root,
                tricky_rel,
                'import { pong } from "./z_other.js";\n'
                "export function ping(): number {\n  return pong();\n}\n",
            )
            _write_file(
                root,
                "pkg/z_other.ts",
                "export function pong(): number {\n"
                "  const base = 1;\n"
                "  const next = base + 1;\n"
                "  return next;\n"
                "}\n",
            )
            _write_file(
                root,
                "pkg/zz_isolated.ts",
                "export function solo(): number {\n"
                "  const a = 1;\n"
                "  const b = 2;\n"
                "  const c = 3;\n"
                "  const d = 4;\n"
                "  return a + b + c + d;\n"
                "}\n",
            )

            proc = _run_cli("--root", str(root), "--top", "1")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = proc.stdout

            self.assertIn("# Static Module Graph, Cycle, and Depth Report", md)
            self.assertIn("## Circular Dependencies (Tarjan SCCs)", md)
            self.assertIn("## Coupling and Instability (Ca / Ce / I)", md)
            self.assertIn("## Shallow and Leaked-Surface Modules", md)
            self.assertIn(r"weird\|name`file.ts", md)
            self.assertIn("``", md)
            self.assertNotIn("zz_isolated.ts", md)

    def test_python_init_without_dunder_all_self_cycle_and_jsconfig_dir_index(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Python __init__.py without __all__ re-exporting from .impl
            _write_file(
                root,
                "py_pkg/__init__.py",
                "from .impl import alpha, beta\n",
            )
            _write_file(
                root,
                "py_pkg/impl.py",
                "def alpha() -> int:\n    return 1\n\ndef beta() -> int:\n    return 2\n",
            )
            # Python self-import cycle
            _write_file(
                root,
                "py_pkg/self_loop.py",
                "import py_pkg.self_loop\ndef loop() -> int:\n    return 0\n",
            )
            # jsconfig.json + directory index.tsx resolution
            _write_file(
                root,
                "jsconfig.json",
                '{\n  "compilerOptions": {\n    "paths": { "~comp/*": ["./web/*"] }\n  }\n}\n',
            )
            _write_file(
                root,
                "web/nav/index.tsx",
                "export function Nav(): string {\n  return '<nav/>';\n}\n",
            )
            _write_file(
                root,
                "web/app.jsx",
                'import { Nav } from "~comp/nav";\nexport default function App(): string {\n  return Nav();\n}\n',
            )

            proc = _run_cli("--root", str(root), "--fail-on-cycles", "--json")
            self.assertEqual(proc.returncode, 1)
            report = json.loads(proc.stdout)
            by_id = {m["node_id"]: m for m in report["modules"]}

            self.assertEqual(by_id["py_pkg/__init__.py"]["public_symbols"], 2)
            self.assertEqual(by_id["py_pkg/__init__.py"]["reexport_symbols"], 2)
            self.assertEqual(
                by_id["py_pkg/__init__.py"]["classification"], "barrel-reexport"
            )
            self.assertEqual(report["cycles"], [["py_pkg/self_loop.py"]])
            self.assertEqual(by_id["web/app.jsx"]["imports"], ["web/nav/index.tsx"])


class TestReviewRegressionsBvaAndSelfDogfood(unittest.TestCase):
    def test_cpp_qualified_return_types_and_inline_namespaces_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root,
                "include/api.hpp",
                "#pragma once\n"
                "namespace core {\n"
                "std::string format_name(int id);\n"
                "inline std::size_t count_items();\n"
                "inline namespace v1 {\n"
                "class Engine {\n"
                "public:\n"
                "    void run();\n"
                "    bool operator==(const Engine& other) const;\n"
                "};\n"
                "int start_engine();\n"
                "}\n"
                "inline void Engine::run() {}\n"
                "inline bool Engine::operator==(const Engine&) const { return true; }\n"
                "}\n",
            )

            proc = _run_cli("--root", str(root), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            by_id = {m["node_id"]: m for m in report["modules"]}
            # format_name + count_items + Engine + start_engine = 4
            # Out-of-line Engine::run and Engine::operator== must NOT be counted
            self.assertEqual(by_id["include/api.hpp"]["public_symbols"], 4)

    def test_ts_semicolon_free_import_meta_and_namespace_alias_do_not_swallow_exports(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root,
                "src/dep.ts",
                "export const dep = 10\n",
            )
            _write_file(
                root,
                "src/entry.ts",
                "const here = import.meta.url\n"
                "export function activeFn(x: number): number {\n"
                "  return x + dep\n"
                "}\n"
                "import Foo = Bar.Baz\n"
                "export const ACTIVE_CONST = here.length\n"
                'import { dep } from "./dep.js"\n',
            )

            proc = _run_cli("--root", str(root), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            by_id = {m["node_id"]: m for m in report["modules"]}
            entry = by_id["src/entry.ts"]
            self.assertEqual(entry["public_symbols"], 2)
            self.assertEqual(entry["imports"], ["src/dep.ts"])
            self.assertGreaterEqual(entry["impl_lines"], 5)

    def test_build_module_graph_resolves_relative_and_symlinked_root_paths(
        self,
    ) -> None:
        mod = _load_module_graph()
        with tempfile.TemporaryDirectory() as tmp:
            real_root = Path(tmp) / "real_workspace"
            real_root.mkdir()
            _write_file(
                real_root,
                "web/util.ts",
                "export const K = 1;\n",
            )
            _write_file(
                real_root,
                "web/main.ts",
                'import { K } from "./util.js";\nexport const V = K;\n',
            )
            _write_file(
                real_root,
                "cpp/helper.hpp",
                "#pragma once\nint help();\n",
            )
            _write_file(
                real_root,
                "cpp/app.cpp",
                '#include "helper.hpp"\nint run() { return help(); }\n',
            )

            symlink_root = Path(tmp) / "linked_workspace"
            os.symlink(real_root, symlink_root)
            sym_report = mod.build_module_graph(symlink_root)
            sym_by_id = {m.node_id: m for m in sym_report.modules}
            self.assertEqual(sym_by_id["web/main.ts"].imports, ["web/util.ts"])
            self.assertEqual(sym_by_id["cpp/app.cpp"].imports, ["cpp/helper.hpp"])

            prev_cwd = Path.cwd()
            try:
                os.chdir(real_root)
                rel_report = mod.build_module_graph(Path("."))
            finally:
                os.chdir(prev_cwd)

            rel_by_id = {m.node_id: m for m in rel_report.modules}
            self.assertEqual(rel_by_id["web/main.ts"].imports, ["web/util.ts"])
            self.assertEqual(rel_by_id["cpp/app.cpp"].imports, ["cpp/helper.hpp"])

    def test_markdown_summary_bullets_leave_pipes_unescaped_while_table_cells_escape_pipes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws|pipe`root"
            sub = "sub|dir"
            _write_file(
                root,
                f"{sub}/mod|cell.py",
                "def ping() -> int:\n    return 1\n",
            )
            proc = _run_cli("--root", str(root), "--subdir", sub)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = proc.stdout

            bullet_lines = [ln for ln in md.splitlines() if ln.startswith("- **")]
            root_bullet = next(ln for ln in bullet_lines if ln.startswith("- **Root:**"))
            sub_bullet = next(
                ln for ln in bullet_lines if ln.startswith("- **Subdir Filter:**")
            )
            self.assertIn("ws|pipe`root", root_bullet)
            self.assertNotIn(r"ws\|pipe", root_bullet)
            self.assertIn("`sub|dir`", sub_bullet)
            self.assertNotIn(r"sub\|dir", sub_bullet)

            table_rows = [ln for ln in md.splitlines() if ln.startswith("|")]
            self.assertTrue(any(r"sub\|dir/mod\|cell.py" in ln for ln in table_rows))

    def test_classify_module_three_value_boundary_value_analysis(self) -> None:
        mod = _load_module_graph()

        # 1. barrel-reexport boundaries: reexport ratio (0.79, 0.80, 0.81) & impl_lines (14, 15, 16)
        self.assertNotEqual(
            mod.classify_module(100, 10, 79, mod.compute_depth_ratio(10, 100)),
            "barrel-reexport",
        )
        self.assertEqual(
            mod.classify_module(100, 10, 80, mod.compute_depth_ratio(10, 100)),
            "barrel-reexport",
        )
        self.assertEqual(
            mod.classify_module(100, 10, 81, mod.compute_depth_ratio(10, 100)),
            "barrel-reexport",
        )
        self.assertEqual(
            mod.classify_module(5, 14, 5, mod.compute_depth_ratio(14, 5)),
            "barrel-reexport",
        )
        self.assertEqual(
            mod.classify_module(5, 15, 5, mod.compute_depth_ratio(15, 5)),
            "barrel-reexport",
        )
        self.assertNotEqual(
            mod.classify_module(5, 16, 5, mod.compute_depth_ratio(16, 5)),
            "barrel-reexport",
        )

        # 2. shallow-passthrough boundaries: depth_ratio (4.99, 5.00, 5.01) & impl_lines (24, 25, 26)
        self.assertEqual(mod.classify_module(4, 19, 0, 4.99), "shallow-passthrough")
        self.assertEqual(mod.classify_module(4, 20, 0, 5.00), "normal")
        self.assertEqual(mod.classify_module(4, 20, 0, 5.01), "normal")
        self.assertEqual(
            mod.classify_module(6, 24, 0, mod.compute_depth_ratio(24, 6)),
            "shallow-passthrough",
        )
        self.assertEqual(
            mod.classify_module(6, 25, 0, mod.compute_depth_ratio(25, 6)),
            "normal",
        )
        self.assertEqual(
            mod.classify_module(6, 26, 0, mod.compute_depth_ratio(26, 6)),
            "normal",
        )

        # 3. leaked-surface boundaries: public_symbols (7, 8, 9) & depth_ratio (7.99, 8.00, 8.01)
        self.assertEqual(mod.classify_module(7, 28, 0, 4.00), "normal")
        self.assertEqual(mod.classify_module(8, 32, 0, 4.00), "leaked-surface")
        self.assertEqual(mod.classify_module(9, 36, 0, 4.00), "leaked-surface")
        self.assertEqual(mod.classify_module(8, 63, 0, 7.99), "leaked-surface")
        self.assertEqual(mod.classify_module(8, 64, 0, 8.00), "normal")
        self.assertEqual(mod.classify_module(8, 65, 0, 8.01), "normal")

        # 4. deep boundaries: depth_ratio (19.99, 20.00, 20.01) & public_symbols == 0
        self.assertEqual(mod.classify_module(10, 199, 0, 19.99), "normal")
        self.assertEqual(mod.classify_module(1, 20, 0, 20.00), "deep")
        self.assertEqual(mod.classify_module(10, 201, 0, 20.01), "deep")
        self.assertEqual(mod.classify_module(0, 30, 0, 30.00), "normal")

    def test_self_dogfood_cognitive_complexity_gate(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(CODE_METRICS_SCRIPT),
                str(MODULE_GRAPH_SCRIPT),
                "--max-cognitive",
                "15",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["threshold_exceeded"])
        self.assertEqual(payload["passthrough_wrappers"], [])
        self.assertEqual(payload["catch_swallows"], [])
        self.assertEqual(payload["parameter_clumps"], [])
        max_seen = max(fn["cognitive_complexity"] for fn in payload["functions"])
        self.assertLessEqual(max_seen, 15)


if __name__ == "__main__":
    unittest.main()

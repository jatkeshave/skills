"""Stdlib unit tests for skills/code-quality/scripts/code-metrics.py."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent
METRICS_SCRIPT = REPO_ROOT / "skills" / "code-quality" / "scripts" / "code-metrics.py"


def _load_metrics_module() -> ModuleType:
    if not METRICS_SCRIPT.is_file():
        raise FileNotFoundError(f"Missing script under test: {METRICS_SCRIPT}")
    spec = importlib.util.spec_from_file_location("code_metrics", METRICS_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec for {METRICS_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(METRICS_SCRIPT), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


class TestPythonAstCognitiveComplexity(unittest.TestCase):
    def test_script_exists_and_has_executable_0755_mode(self) -> None:
        self.assertTrue(METRICS_SCRIPT.is_file(), f"Missing {METRICS_SCRIPT}")
        mode = METRICS_SCRIPT.stat().st_mode & 0o777
        self.assertEqual(mode, 0o755)
        first_line = METRICS_SCRIPT.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")

    def test_flat_elif_else_and_nested_control_flow(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def linear(a, b):
                x = a + b
                return x

            def branch_chain(code):
                if code == 1:
                    return "one"
                elif code == 2:
                    return "two"
                elif code == 3:
                    return "three"
                else:
                    return "other"

            def nested_loop_chain(items):
                total = 0
                for item in items:
                    if item > 10:
                        if item > 100:
                            total += 2
                    elif item > 0:
                        total += 1
                    else:
                        total -= 1
                else:
                    total += 0
                return total
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "sample.py")}

        self.assertEqual(metrics["linear"].cognitive_complexity, 0)
        self.assertEqual(metrics["linear"].max_nesting, 0)
        self.assertEqual(metrics["linear"].engine, "python-ast")

        # if (+1) + elif (+1 flat) + elif (+1 flat) + else (+1 flat) = 4; max_nesting = 1
        self.assertEqual(metrics["branch_chain"].cognitive_complexity, 4)
        self.assertEqual(metrics["branch_chain"].max_nesting, 1)

        # for (+1, depth 1) + if (+2, depth 2) + inner if (+3, depth 3)
        # + elif (+1 flat, depth 2) + else (+1 flat, depth 2) + for-else (+1 flat) = 9
        self.assertEqual(metrics["nested_loop_chain"].cognitive_complexity, 9)
        self.assertEqual(metrics["nested_loop_chain"].max_nesting, 3)

    def test_boolean_operator_sequences_flattening_and_switches(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def same_and(a, b, c, d):
                return (a and b) and c and d

            def mixed_ops(a, b, c):
                return a and b or c

            def negated_group(a, b, c):
                return a and not (b and c)
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "bools.py")}
        self.assertEqual(metrics["same_and"].cognitive_complexity, 1)
        self.assertEqual(metrics["mixed_ops"].cognitive_complexity, 2)
        self.assertEqual(metrics["negated_group"].cognitive_complexity, 2)

    def test_match_ternary_comprehensions_try_else_and_recursion(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def match_stmt(event):
                match event:
                    case {"kind": "a"}:
                        return 1
                    case {"kind": "b", "flag": flag} if flag and True:
                        return 2
                    case _:
                        return 0

            def ternary_and_comp(items, flag):
                filtered = [x for x in items if x > 0 if x < 10]
                plain = [x * 2 for x in filtered]
                if flag:
                    return plain[0] if plain else 0
                return 0

            def try_except_else(raw):
                try:
                    val = int(raw)
                except ValueError:
                    return -1
                else:
                    return val

            def fib(n):
                if n <= 1:
                    return n
                return fib(n - 1) + fib(n - 2)

            class Tree:
                def walk(self, depth):
                    if depth > 0:
                        return self.walk(depth - 1)
                    return 0
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "advanced.py")}

        # match (+1) + guard boolean `and` (+1) = 2; cases add 0 extra
        self.assertEqual(metrics["match_stmt"].cognitive_complexity, 2)
        self.assertEqual(metrics["match_stmt"].max_nesting, 1)

        # 2 comprehension `if` filters (+1 + +1 = 2), plain comp (+0),
        # `if flag` (+1, depth 1) + nested ternary `IfExp` (+2, depth 2) = 5
        self.assertEqual(metrics["ternary_and_comp"].cognitive_complexity, 5)
        self.assertEqual(metrics["ternary_and_comp"].max_nesting, 2)

        # except (+1) + try-else (+1 flat) = 2
        self.assertEqual(metrics["try_except_else"].cognitive_complexity, 2)
        self.assertEqual(metrics["try_except_else"].max_nesting, 1)

        # if (+1) + direct recursion counted once (+1) = 2
        self.assertEqual(metrics["fib"].cognitive_complexity, 2)
        self.assertEqual(metrics["Tree.walk"].cognitive_complexity, 2)
        self.assertEqual(metrics["Tree.walk"].param_count, 1)
        self.assertEqual(metrics["Tree.walk"].params, ["depth"])

    def test_nested_functions_and_lambdas_do_not_double_count(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def outer(items):
                if not items:
                    return []

                async def inner(val):
                    if val > 0:
                        return val
                    return 0

                mapper = lambda x: 1 if x else 0
                plain_key = lambda x: x + 1
                return [mapper(i) for i in items], plain_key
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "nested.py")}
        self.assertEqual(set(metrics), {"outer", "outer.inner"})

        # outer: `if not items` (+1) + `IfExp` inside `lambda` (lambda nesting=1 -> +2) = 3
        # inner's body is NOT double-counted into outer
        self.assertEqual(metrics["outer"].cognitive_complexity, 3)
        self.assertEqual(metrics["outer"].max_nesting, 2)

        # outer.inner starts at nesting=1 -> `if val > 0` adds +1 + 1 = 2
        self.assertEqual(metrics["outer.inner"].cognitive_complexity, 2)
        self.assertEqual(metrics["outer.inner"].max_nesting, 2)

    def test_functions_defined_inside_try_except_and_conditional_class_blocks(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            try:
                from _native import fast_parse
            except ImportError:
                def fast_parse(raw, strict=False):
                    if strict and not raw:
                        return None
                    return raw

            class Adapter:
                if True:
                    def send(self, host, port):
                        return transport.send(host, port)
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "compat.py")}
        self.assertIn("fast_parse", metrics)
        self.assertEqual(metrics["fast_parse"].cognitive_complexity, 2)
        self.assertIn("Adapter.send", metrics)
        self.assertEqual(metrics["Adapter.send"].param_count, 2)
        self.assertTrue(metrics["Adapter.send"].is_passthrough)


class TestPassthroughAndCatchSwallowSmells(unittest.TestCase):
    def test_passthrough_wrapper_positives_and_negative_controls(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def create_order(user_id, items, currency="USD"):
                \"\"\"Thin wrapper that just forwards parameters.\"\"\"
                return order_repo.insert(user_id, items, currency=currency, source="api")

            class Gateway:
                def __init__(self, host, port, timeout):
                    super().__init__(host, port, timeout)

                async def send(self, channel, payload, *args, **kwargs):
                    await self.transport.dispatch(channel, payload, *args, **kwargs)

                def partial_forward(self, a, b, c, d, e):
                    return self.transport.run(a, b, c, d)

                def below_80_percent(self, a, b, c, d):
                    return self.transport.run(a, b, c)

            def single_param(x):
                return helper(x)

            def transforms_arg(a, b):
                return helper(a.strip(), b)

            def conditional_wrapper(a, b):
                if a:
                    return helper(a, b)
                return None

            def multi_stmt(a, b):
                audit(a)
                return helper(a, b)
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "wrappers.py")}

        self.assertTrue(metrics["create_order"].is_passthrough)
        self.assertEqual(metrics["create_order"].passthrough_target, "order_repo.insert")

        self.assertTrue(metrics["Gateway.send"].is_passthrough)
        self.assertEqual(metrics["Gateway.send"].passthrough_target, "self.transport.dispatch")

        # 4/5 = 80% >= 80%
        self.assertTrue(metrics["Gateway.partial_forward"].is_passthrough)
        self.assertEqual(metrics["Gateway.partial_forward"].passthrough_target, "self.transport.run")

        # Negative controls
        self.assertFalse(metrics["Gateway.__init__"].is_passthrough)
        self.assertIsNone(metrics["Gateway.__init__"].passthrough_target)
        self.assertFalse(metrics["Gateway.below_80_percent"].is_passthrough)
        self.assertFalse(metrics["single_param"].is_passthrough)
        self.assertFalse(metrics["transforms_arg"].is_passthrough)
        self.assertFalse(metrics["conditional_wrapper"].is_passthrough)
        self.assertFalse(metrics["multi_stmt"].is_passthrough)

    def test_broad_catch_and_swallow_positives_and_negative_controls(self) -> None:
        mod = _load_metrics_module()
        source = textwrap.dedent(
            """\
            def swallow_cases(payload):
                try:
                    step1(payload)
                except:
                    pass

                try:
                    step2(payload)
                except Exception as exc:
                    logger.warning("ignored %s", exc)

                try:
                    step3(payload)
                except (ValueError, BaseException):
                    return []

                try:
                    step4(payload)
                except Exception as exc:
                    return {"ok": True, "error": str(exc)}

            def swallow_literals(x):
                try:
                    return work(x)
                except Exception:
                    return "fallback"

            def clean_handlers(payload):
                try:
                    step1(payload)
                except ValueError:
                    return None

                try:
                    step2(payload)
                except Exception as exc:
                    logger.error(exc)
                    raise

                try:
                    step3(payload)
                except Exception:
                    return False

                try:
                    step4(payload)
                except Exception as exc:
                    return {"ok": False, "error": str(exc)}

                try:
                    step5(payload)
                except Exception as exc:
                    return Err(str(exc))
            """
        )
        metrics = {m.qualname: m for m in mod.analyze_python_source(source, "errors.py")}

        self.assertEqual(len(metrics["swallow_cases"].catch_swallow_lines), 4)
        self.assertEqual(len(metrics["swallow_literals"].catch_swallow_lines), 1)
        self.assertEqual(metrics["clean_handlers"].catch_swallow_lines, [])


class TestParameterClumpsAndBraceHeuristic(unittest.TestCase):
    def test_maximal_parameter_clumps_and_wide_signature_performance(self) -> None:
        mod = _load_metrics_module()
        wide_params = ", ".join(f"p{i:02d}" for i in range(18))
        source = textwrap.dedent(
            f"""\
            class Client:
                def connect(self, host, port, timeout, use_tls):
                    return 1

                @classmethod
                def from_cfg(cls, host, port, timeout, use_tls, retries=3):
                    return 2

            def open_socket(host, port, timeout, use_tls, backoff=1.0):
                return 3

            def healthcheck(host, port, timeout):
                return 4

            def wide_a({wide_params}, extra_a=1):
                return 1

            def wide_b({wide_params}, extra_b=2):
                return 2

            def wide_c({wide_params}, extra_c=3):
                return 3
            """
        )
        t0 = time.perf_counter()
        fns = mod.analyze_python_source(source, "net.py")
        clumps = mod.find_parameter_clumps(
            fns, min_clump_size=3, min_clump_occurrences=3
        )
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.5, f"Clump mining took too long: {elapsed:.3f}s")

        by_params = {tuple(c.params): c for c in clumps}
        # 4 functions share (host, port, timeout); 3 of them share maximal 4-tuple (host, port, timeout, use_tls)
        self.assertIn(("host", "port", "timeout"), by_params)
        self.assertEqual(by_params[("host", "port", "timeout")].occurrences, 4)

        self.assertIn(("host", "port", "timeout", "use_tls"), by_params)
        self.assertEqual(by_params[("host", "port", "timeout", "use_tls")].occurrences, 3)

        # Wide 18-param clump emitted as a single maximal 18-tuple, NOT C(18, 3)=816 sub-clumps!
        expected_wide = tuple(f"p{i:02d}" for i in range(18))
        self.assertIn(expected_wide, by_params)
        self.assertEqual(by_params[expected_wide].occurrences, 3)
        self.assertEqual(len(clumps), 3)

    def test_brace_heuristic_ts_and_cpp_ignores_comments_and_strings(self) -> None:
        mod = _load_metrics_module()
        ts_source = textwrap.dedent(
            """\
            // if (fake && comment) { while (true) {} }
            /*
             * Multi-line comment with fake control flow:
             * if (a && b || c) { for (;;) {} }
             */
            export function evaluateOrder(orderId: string, amount: number, urgent = false): string {
                const msg = "if (inString && other) { while (true) {} }";
                const tpl = `for (const x of y) { if (a || b) {} }`;
                if (amount > 100 && urgent) {
                    for (let i = 0; i < 3; i++) {
                        if (i === 1) {
                            return msg;
                        }
                    }
                } else if (amount > 0) {
                    return urgent ? "fast" : tpl;
                } else {
                    return "none";
                }
                return orderId;
            }
            """
        )
        ts_fns = mod.analyze_brace_source(ts_source, "order.ts")
        self.assertEqual(len(ts_fns), 1)
        fn = ts_fns[0]
        self.assertEqual(fn.qualname, "evaluateOrder")
        self.assertEqual(fn.engine, "brace-heuristic")
        self.assertEqual(fn.line, 6)
        self.assertEqual(fn.end_line, 21)
        self.assertEqual(fn.param_count, 3)
        self.assertEqual(fn.params, ["orderId", "amount", "urgent"])
        # if (+1) + `&&` (+1) + for (+2, depth 2) + inner if (+3, depth 3)
        # + else if (+1 flat, depth 1) + ternary `?` (+2, depth 2) + else (+1 flat, depth 1) = 11
        self.assertEqual(fn.cognitive_complexity, 11)
        self.assertEqual(fn.max_nesting, 3)

        cpp_source = textwrap.dedent(
            """\
            class BillingEngine {
            public:
                int computeFee(const std::string& account_id, int cents, double rate) const {
                    int literal = 1'000; // C++ digit separator must not eat code
                    if (cents <= 0 || rate <= 0.0) {
                        return 0;
                    }
                    return literal;
                }
            };
            """
        )
        cpp_fns = mod.analyze_brace_source(cpp_source, "billing.cpp")
        self.assertEqual(len(cpp_fns), 1)
        cpp_fn = cpp_fns[0]
        self.assertEqual(cpp_fn.qualname, "BillingEngine.computeFee")
        self.assertEqual(cpp_fn.line, 3)
        self.assertEqual(cpp_fn.param_count, 3)
        self.assertEqual(cpp_fn.params, ["account_id", "cents", "rate"])
        # if (+1) + `||` (+1) = 2
        self.assertEqual(cpp_fn.cognitive_complexity, 2)
        self.assertEqual(cpp_fn.max_nesting, 1)

    def test_brace_heuristic_go_rust_arrow_and_inline_ts_object_types(self) -> None:
        mod = _load_metrics_module()
        go_source = textwrap.dedent(
            """\
            func (s *OrderSvc) Apply(ctx context.Context, a, b int) (int, error) {
                if a > 0 && b > 0 {
                    return a + b, nil
                }
                return 0, nil
            }
            """
        )
        go_fns = mod.analyze_brace_source(go_source, "svc.go")
        self.assertEqual(len(go_fns), 1)
        self.assertEqual(go_fns[0].qualname, "OrderSvc.Apply")
        self.assertEqual(go_fns[0].params, ["ctx", "a", "b"])
        self.assertEqual(go_fns[0].cognitive_complexity, 2)

        rs_source = textwrap.dedent(
            """\
            impl<'a> Parser<'a> {
                pub fn next_token(&mut self, input: &'a str, limit: usize) -> Option<&'a str> {
                    let sep = ':';
                    if limit == 0 {
                        return None;
                    }
                    Some(input)
                }
            }
            """
        )
        rs_fns = mod.analyze_brace_source(rs_source, "parser.rs")
        self.assertEqual(len(rs_fns), 1)
        self.assertEqual(rs_fns[0].qualname, "Parser.next_token")
        self.assertEqual(rs_fns[0].params, ["input", "limit"])
        self.assertEqual(rs_fns[0].cognitive_complexity, 1)

        ts_inline_types = textwrap.dedent(
            """\
            export const checkCfg = (
                opts: { host: string; port: number },
                strict: boolean
            ): { ok: boolean } => {
                if (strict) {
                    return { ok: true };
                }
                return { ok: false };
            };
            """
        )
        ts_fns = mod.analyze_brace_source(ts_inline_types, "cfg.ts")
        self.assertEqual(len(ts_fns), 1)
        self.assertEqual(ts_fns[0].qualname, "checkCfg")
        self.assertEqual(ts_fns[0].params, ["opts", "strict"])
        self.assertEqual(ts_fns[0].cognitive_complexity, 1)

    def test_java_rust_cpp_parameterized_attributes_and_bare_return_asi(self) -> None:
        mod = _load_metrics_module()
        java_source = textwrap.dedent(
            """\
            @SuppressWarnings("all")
            public class OrderValidator {
                @Deprecated
                int check(int amount) {
                    if (amount > 0) {
                        return amount;
                    }
                    return 0;
                }
            }
            """
        )
        java_fns = mod.analyze_brace_source(java_source, "OrderValidator.java")
        self.assertEqual(len(java_fns), 1)
        self.assertEqual(java_fns[0].qualname, "OrderValidator.check")
        self.assertEqual(java_fns[0].params, ["amount"])
        self.assertEqual(java_fns[0].cognitive_complexity, 1)

        rs_attr_source = textwrap.dedent(
            """\
            #[cfg(test)]
            impl Guard {
                #[inline(always)]
                pub fn allow(flag: bool) -> bool {
                    if flag { true } else { false }
                }
            }
            """
        )
        rs_fns = mod.analyze_brace_source(rs_attr_source, "guard.rs")
        self.assertEqual(len(rs_fns), 1)
        self.assertEqual(rs_fns[0].qualname, "Guard.allow")
        self.assertEqual(rs_fns[0].params, ["flag"])
        self.assertEqual(rs_fns[0].cognitive_complexity, 2)

        cpp_alignas_source = textwrap.dedent(
            """\
            struct alignas(64) PaddedSlot {
                [[nodiscard("check")]] int load(int x) const noexcept {
                    return x > 0 ? x : 0;
                }
            };
            """
        )
        cpp_fns = mod.analyze_brace_source(cpp_alignas_source, "slot.hpp")
        self.assertEqual(len(cpp_fns), 1)
        self.assertEqual(cpp_fns[0].qualname, "PaddedSlot.load")
        self.assertEqual(cpp_fns[0].cognitive_complexity, 1)

        ts_bare_return = textwrap.dedent(
            """\
            function guard(a: boolean, b: boolean): number {
                if (a)
                    return
                const x = b ? 1 : 2
                return x
            }
            """
        )
        ts_fns = mod.analyze_brace_source(ts_bare_return, "guard.ts")
        self.assertEqual(len(ts_fns), 1)
        # if (+1, nesting=0) + top-level ternary after ASI bare return (+1, nesting=0) = 2
        self.assertEqual(ts_fns[0].cognitive_complexity, 2)
        self.assertEqual(ts_fns[0].max_nesting, 1)

    def test_brace_semicolon_free_go_ts_rust_let_if_and_call_bool_barriers(self) -> None:
        mod = _load_metrics_module()
        go_source = textwrap.dedent(
            """\
            package svc

            type Handler func(int) error

            func Process(a, b int) int {
                x := a + 1
                if a > 0 && b > 0 {
                    if a > 10 {
                        return 10
                    }
                    return x
                }
                return 0
            }
            """
        )
        go_fns = mod.analyze_brace_source(go_source, "process.go")
        self.assertEqual(len(go_fns), 1)
        self.assertEqual(go_fns[0].qualname, "Process")
        self.assertEqual(go_fns[0].line, 5)
        self.assertEqual(go_fns[0].params, ["a", "b"])
        # if (+1) + && (+1) + nested if (+2) = 4; max_nesting = 2
        self.assertEqual(go_fns[0].cognitive_complexity, 4)
        self.assertEqual(go_fns[0].max_nesting, 2)

        ts_asi_source = textwrap.dedent(
            """\
            const DEFAULT_LIMIT = 10

            export const checkCfg = (a: number, b: number) => {
                const x = a + 1
                if (a > 0 && b > 0) {
                    return x
                }
                return DEFAULT_LIMIT
            }

            new SideEffect()
            export function run(a: number, b: number): number {
                if (check(a > 0 && b > 0) && verify(a < 10 && b < 10)) {
                    return 1
                }
                return 0
            }
            """
        )
        ts_fns = {fn.qualname: fn for fn in mod.analyze_brace_source(ts_asi_source, "asi.ts")}
        self.assertEqual(set(ts_fns), {"checkCfg", "run"})
        self.assertEqual(ts_fns["checkCfg"].line, 3)
        self.assertEqual(ts_fns["checkCfg"].cognitive_complexity, 2)
        self.assertEqual(ts_fns["run"].line, 12)
        # if (+1) + check(a && b) (+1) + outer && (+1) + verify(c && d) (+1) = 4
        self.assertEqual(ts_fns["run"].cognitive_complexity, 4)

        rs_let_source = textwrap.dedent(
            """\
            pub fn eval_expr(cond: bool, flag: bool, code: i32) -> i32 {
                let x = if cond {
                    if flag { 10 } else { 20 }
                } else {
                    30
                };
                let y = match code {
                    1 => x + 1,
                    _ => x,
                };
                y
            }
            """
        )
        rs_fns = mod.analyze_brace_source(rs_let_source, "expr.rs")
        self.assertEqual(len(rs_fns), 1)
        # outer if (+1) + inner if (+2) + inner else (+1) + outer else (+1) + match (+1) = 6
        self.assertEqual(rs_fns[0].cognitive_complexity, 6)
        self.assertEqual(rs_fns[0].max_nesting, 2)


class TestCodeMetricsCLIAndRendering(unittest.TestCase):
    def test_cli_json_markdown_threshold_and_ignored_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "node_modules" / "pkg").mkdir(parents=True)
            (root / "vendor" / "lib").mkdir(parents=True)

            # Ignored files that would explode metrics if traversed
            (root / "node_modules" / "pkg" / "index.js").write_text(
                "function ignored(a, b, c) { if (a) { if (b) { if (c) {} } } }\n",
                encoding="utf-8",
            )
            (root / "vendor" / "lib" / "vendored.py").write_text(
                "def vendored(a, b, c):\n    if a:\n        if b:\n            return c\n",
                encoding="utf-8",
            )

            (root / "src" / "service.py").write_text(
                textwrap.dedent(
                    """\
                    def complex_handler(host, port, timeout):
                        if host:
                            for attempt in range(3):
                                if port > 0 and timeout > 0:
                                    return True
                        return False

                    def proxy_a(host, port, timeout):
                        return _connect(host, port, timeout)

                    def proxy_b(host, port, timeout):
                        try:
                            return _connect(host, port, timeout)
                        except Exception:
                            return None
                    """
                ),
                encoding="utf-8",
            )

            ok_proc = _run_cli(str(root), "--max-cognitive", "10", "--json")
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
            payload = json.loads(ok_proc.stdout)
            self.assertEqual(payload["files_scanned"], 1)
            self.assertEqual(payload["max_cognitive_limit"], 10)
            self.assertFalse(payload["threshold_exceeded"])
            self.assertEqual(payload["parse_errors"], [])
            self.assertEqual(len(payload["functions"]), 3)
            # complex_handler: if (+1) + for (+2) + if (+3) + and (+1) = 7
            self.assertEqual(payload["functions"][0]["qualname"], "complex_handler")
            self.assertEqual(payload["functions"][0]["cognitive_complexity"], 7)
            self.assertEqual(len(payload["passthrough_wrappers"]), 1)
            self.assertEqual(len(payload["catch_swallows"]), 1)
            self.assertEqual(len(payload["parameter_clumps"]), 1)
            self.assertEqual(
                payload["parameter_clumps"][0]["params"],
                ["host", "port", "timeout"],
            )

            # Threshold breached: cognitive_complexity 7 > 5 -> exits 1 AND still outputs report
            fail_proc = _run_cli(str(root), "--max-cognitive", "5", "--json")
            self.assertEqual(fail_proc.returncode, 1)
            fail_payload = json.loads(fail_proc.stdout)
            self.assertTrue(fail_payload["threshold_exceeded"])

            md_proc = _run_cli(str(root), "--max-cognitive", "5")
            self.assertEqual(md_proc.returncode, 1)
            self.assertIn("# Code Metrics and Smell Diagnostic Report", md_proc.stdout)
            self.assertIn("## Highest Cognitive Complexity Functions", md_proc.stdout)
            self.assertIn("## Pass-Through Wrappers", md_proc.stdout)
            self.assertIn("## Broad Catch-and-Swallow Handlers", md_proc.stdout)
            self.assertIn("## Repeated Parameter Clumps", md_proc.stdout)

            # Exact threshold equality (7 <= 7) passes with exit 0
            exact_proc = _run_cli(str(root), "--max-cognitive", "7")
            self.assertEqual(exact_proc.returncode, 0, exact_proc.stderr)

            # Default paths=["."] works when invoked from cwd=root
            cwd_proc = _run_cli("--top", "1", "--json", cwd=root)
            self.assertEqual(cwd_proc.returncode, 0, cwd_proc.stderr)
            self.assertEqual(len(json.loads(cwd_proc.stdout)["functions"]), 3)

            # --top 1 truncates Markdown table rows while keeping summary accurate
            top1_md = _run_cli(str(root), "--top", "1")
            self.assertEqual(top1_md.returncode, 0, top1_md.stderr)
            self.assertIn("- **Functions Analyzed:** `3`", top1_md.stdout)
            comp_sec = top1_md.stdout.split("## Highest Cognitive Complexity Functions")[1].split(
                "## Pass-Through Wrappers"
            )[0]
            table_rows = [ln for ln in comp_sec.splitlines() if ln.startswith("|")]
            # Header + separator + 1 data row = 3 lines
            self.assertEqual(len(table_rows), 3, comp_sec)
            self.assertIn("`complex_handler`", table_rows[2])

    def test_markdown_escapes_pipes_and_backticks_in_table_cells(self) -> None:
        mod = _load_metrics_module()
        weird_file = "pkg/weird|file`name.py"
        fn = mod.FunctionMetric(
            file=weird_file,
            qualname="wrap",
            line=1,
            end_line=2,
            engine="python-ast",
            cognitive_complexity=0,
            max_nesting=0,
            param_count=2,
            params=["a", "b"],
            is_passthrough=True,
            passthrough_target="(left | right).call",
            catch_swallow_lines=[],
        )
        report = mod.MetricsReport(
            files_scanned=1,
            max_cognitive_limit=None,
            threshold_exceeded=False,
            parse_errors=[],
            functions=[fn],
            passthrough_wrappers=[fn],
            catch_swallows=[],
            parameter_clumps=[],
        )
        rendered = mod.render_markdown(report, top=10)
        self.assertIn(r"``pkg/weird\|file`name.py``", rendered)
        self.assertIn(r"`(left \| right).call`", rendered)
        for line in rendered.splitlines():
            if line.startswith("|"):
                unescaped_pipes = line.count("|") - line.count(r"\|")
                self.assertIn(unescaped_pipes, {6, 8}, f"Broken table row: {line}")

        double_tick_fn = mod.FunctionMetric(
            file="pkg/double``tick.py",
            qualname="fn",
            line=1,
            end_line=2,
            engine="python-ast",
            cognitive_complexity=0,
            max_nesting=0,
            param_count=0,
            params=[],
            is_passthrough=False,
            passthrough_target=None,
            catch_swallow_lines=[],
        )
        rendered_double = mod.render_markdown(
            mod.MetricsReport(
                files_scanned=1,
                max_cognitive_limit=None,
                threshold_exceeded=False,
                parse_errors=[],
                functions=[double_tick_fn],
                passthrough_wrappers=[],
                catch_swallows=[],
                parameter_clumps=[],
            ),
            top=10,
        )
        self.assertIn("```pkg/double``tick.py```", rendered_double)

    def test_empty_scan_paths_and_self_dogfood_cognitive_gate(self) -> None:
        mod = _load_metrics_module()
        empty_report = mod.scan_paths([])
        self.assertEqual(empty_report.files_scanned, 0)
        self.assertEqual(empty_report.functions, [])

        dogfood = _run_cli(str(METRICS_SCRIPT), "--max-cognitive", "15", "--json")
        self.assertEqual(dogfood.returncode, 0, dogfood.stdout + "\n" + dogfood.stderr)
        payload = json.loads(dogfood.stdout)
        self.assertFalse(payload["threshold_exceeded"])
        self.assertEqual(payload["passthrough_wrappers"], [])
        self.assertEqual(payload["catch_swallows"], [])
        self.assertEqual(payload["parameter_clumps"], [])
        max_seen = max(fn["cognitive_complexity"] for fn in payload["functions"])
        self.assertLessEqual(max_seen, 15)

    def test_missing_path_syntax_error_and_invalid_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "does_not_exist.py"
            missing_proc = _run_cli(str(missing))
            self.assertEqual(missing_proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {missing}",
                missing_proc.stderr,
            )

            broken_link = root / "dangling.py"
            broken_link.symlink_to(missing)
            link_proc = _run_cli(str(broken_link))
            self.assertEqual(link_proc.returncode, 1)
            self.assertIn(
                f"ERROR: Target path does not exist: {broken_link}",
                link_proc.stderr,
            )

            bad_py = root / "syntax_broken.py"
            bad_py.write_text("def broken(:\n    pass\n", encoding="utf-8")
            syn_proc = _run_cli(str(bad_py), "--json")
            self.assertEqual(syn_proc.returncode, 1)
            self.assertIn("ERROR: Failed to parse Python file", syn_proc.stderr)
            syn_payload = json.loads(syn_proc.stdout)
            self.assertEqual(len(syn_payload["parse_errors"]), 1)

            bad_flags = (
                ("--max-cognitive", "-1"),
                ("--min-clump-size", "1"),
                ("--min-clump-occurrences", "1"),
                ("--top", "0"),
                ("--top", "-5"),
            )
            for flag, val in bad_flags:
                with self.subTest(flag=flag, val=val):
                    proc = _run_cli(str(root), flag, val)
                    self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()

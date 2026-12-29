# Severity Calibration and Blast-Radius Rubric

Calibrate every code review finding by **observable blast radius** in production and across repository callers. Use only the three canonical severity tiers (`Critical`, `Important`, `Minor`) and the three canonical verdicts (`BLOCK`, `APPROVE WITH NITS`, `APPROVE`).

---

## 1. Three-Tier Blast-Radius Taxonomy

| Severity Tier | Blast-Radius Criterion | Merge Impact |
| --- | --- | --- |
| **`Critical`** | Causes data loss or silent state corruption, crosses a security or trust boundary unsafely, leaks secrets or PII, triggers undefined behavior or resource leaks, or introduces deadlocks or data races. | Always `BLOCK` |
| **`Important`** | Breaks public API or caller error/sentinel contracts, omits outbound timeouts/idempotency/bounded concurrency, introduces circular dependencies or `3+`-module seam leakage, permits illegal domain states or unsafe primitive coercions, or omits mutant-killing boundary/rollback tests for changed behavior. | `BLOCK` |
| **`Minor`** | Local naming, parameter ordering, or control-flow simplification inside touched code that measurably lowers cognitive complexity without altering external behavior. | `APPROVE WITH NITS` (never `BLOCK` alone) |

Never emit intermediate or hybrid severity labels (`High`, `Medium-High`, `Medium`, `Low-Medium`, `Style`). Map every legitimate finding into `Critical`, `Important`, or `Minor`, and discard automated formatter/linter style noise altogether.

---

## 2. Concrete Defect Checklist by Tier

### `Critical` — Immediate Production, Security, or Memory Hazard

1. **Partial State Mutation Without Rollback:**
   - Mutating caller maps, balances, caches, or database rows *before* validating preconditions or completing dependent I/O.
   - Example: `wallets[acct_id] = wallets.get(acct_id, 0) - cents` before checking `cents <= 0` allows negative `cents` (`-50000`) to permanently credit `+50000` when validation raises `ValueError`.
2. **Security and Trust-Boundary Defects:**
   - **Path Escape / Arbitrary File Overwrite:** Joining untrusted paths directly (`audit_root / payload["receipt_path"]`). In Python `pathlib.Path`, a leading `/` in the right operand discards `audit_root` completely (`Path("/var/audit") / "/etc/cron.d/pwn" == Path("/etc/cron.d/pwn")`), and `../` escapes `audit_root`. Require server-generated filenames or `resolved.is_relative_to(audit_root.resolve())` plus exclusive creation (`"x"`).
   - **SSRF and Unrestricted URL Schemes:** Passing payload-supplied URLs to `urllib.request.urlopen`, `fetch`, or HTTP clients without restricting schemes (`https://` only — blocking `file://`, `ftp://`, `http://`), allowlisting hosts, and blocking loopback/RFC1918/link-local metadata IPs (`169.254.169.254`).
   - **Missing Authentication / Authorization Verification:** Accepting `headers` or caller identity arguments without verifying credentials/HMAC (`hmac.compare_digest`) or resource ownership before acting.
   - **SQL, Command, Template, or Deserialization Injection:** String-interpolated SQL, `shell=True` with untrusted tokens, `pickle.loads`/`yaml.load` on untrusted bytes.
   - **Secret or PII Leakage in Logs and Error Responses:** Logging raw `headers` (`Authorization`, `Cookie`, webhook signatures), tokens, passwords, or full raw PII payloads inside `except` blocks (`logger.error("failed headers=%s payload=%s", headers, payload)`).
3. **Undefined Behavior, Lifetime Hazards, and Concurrency Corruption:**
   - Constructing `std::string_view(nullptr)` from unguarded `const char*`, returning views/references to temporaries, signed overflow, out-of-bounds spans, or incomplete `Rule of Seven` RAII handles leaking or double-closing descriptors/pointers.
   - Unsynchronized shared-state access (data races), unverified `memory_order_relaxed` flags guarding non-atomic payloads, inconsistent multi-mutex lock ordering without `std::scoped_lock`, or `TOCTOU` check-then-act races on balances, files, or unique claims.

### `Important` — Contract Breaks, Reliability Gaps, Architecture Drift, and Missing Tests

1. **Silent Caller or Public API Contract Breaks:**
   - Deleting or renaming an exported function/class/overload still part of the module's public surface (`apply_refund` deleted while callers import it).
   - Changing return sentinels or error contracts that untouched callers rely on (e.g., changing `send_batch(empty_vec)` from `0` to `-1` when a periodic heartbeat caller treats `< 0` as fatal emergency shutdown).
2. **Boundary Parsing, Off-by-One, and Primitive Coercion Defects:**
   - Relational boundary bugs (`cents >= max_refundable` rejecting the exact allowed cap `50000`, or deleting an insufficient-funds guard `cents > balance`).
   - Unsafe dynamic type coercions at trust boundaries: `str(payload.get("id"))` turning `None` into truthy `"None"`, or `int(payload.get("cents", 0))` accepting `True` as `1` (`isinstance(True, int)` in Python) and truncating `19.99` to `19`.
3. **Outbound I/O and Async Reliability Hazards:**
   - Outbound network, RPC, or database calls lacking explicit timeouts/deadlines (`urlopen(url)` with default `timeout=None`).
   - Webhook or mutation handlers lacking idempotency-key deduplication, or retry loops retrying non-idempotent mutations / permanent `4xx` errors / sleeping without exponential backoff and jitter.
   - Unbounded async/thread fan-out (`asyncio.gather` over arbitrary input lists without a `Semaphore`) or hidden `N+1` queries inside loops.
4. **Architectural Seam Leakage and Cycles:**
   - Introducing circular dependencies (Tarjan `SCC`s), leaking internal persistence/transport representations across module seams, or scattering `Shotgun Surgery` across `3+` directories.
5. **Test Coverage and Mutant-Killing Gaps:**
   - Deleting baseline unit tests without equivalent replacement.
   - Shipping boundary, boolean, or mutating logic with only a happy-path test—omitting 3-value `BVA` (`cap - 1`, `cap`, `cap + 1`), `MC/DC` boolean pairs, isolated invalid-input checks, or post-error state-rollback assertions.

### `Minor` — Material Cognitive-Complexity Improvements Only

- Mixed-case or misleading parameter/variable names introduced in the diff (`max_refundable_Amount` -> `max_refundable_amount`).
- Redundant nested conditionals or duplicated constructor initializer logic that can delegate cleanly inside the same class (`BatchClient(const char*)` delegating to `BatchClient(std::string_view)` after a null check).

---

## 3. Executable Blast-Radius Verification Example

```python
from __future__ import annotations
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
from typing import Any, Mapping
import unittest


@dataclass(frozen=True)
class ValidatedRefund:
    account_id: str
    cents: int
    receipt_id: str


def parse_refund_request(payload: Mapping[str, Any], max_cents: int) -> ValidatedRefund:
    acct = payload.get("account_id")
    raw_cents = payload.get("cents")
    receipt_id = payload.get("receipt_id")
    if not isinstance(acct, str) or not acct.strip():
        raise ValueError("account_id must be a non-empty string")
    if type(raw_cents) is not int or raw_cents <= 0 or raw_cents > max_cents:
        raise ValueError("cents must be a positive int within max_cents")
    if (
        not isinstance(receipt_id, str)
        or not receipt_id.isascii()
        or not receipt_id.replace("-", "").isalnum()
    ):
        raise ValueError("receipt_id must be an ASCII alphanumeric token")
    return ValidatedRefund(account_id=acct.strip(), cents=raw_cents, receipt_id=receipt_id)


def apply_atomic_refund(
    wallets: dict[str, int], req: ValidatedRefund, audit_root: Path
) -> int:
    if req.account_id not in wallets:
        raise KeyError("unknown account_id")
    balance = wallets[req.account_id]
    if req.cents > balance:
        raise ValueError("insufficient funds")
    root_resolved = audit_root.resolve()
    target = (root_resolved / f"{req.receipt_id}.json").resolve()
    if not target.is_relative_to(root_resolved):
        raise ValueError("receipt path escaped audit_root")
    with target.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps({"account_id": req.account_id, "cents": req.cents}) + "\n")
    wallets[req.account_id] = balance - req.cents
    return wallets[req.account_id]


class BlastRadiusFixSelfTest(unittest.TestCase):
    def test_rejects_bool_negative_and_exact_cap_3_value_bva(self) -> None:
        self.assertEqual(
            parse_refund_request(
                {"account_id": "a1", "cents": 49999, "receipt_id": "r1"}, 50000
            ).cents,
            49999,
        )
        self.assertEqual(
            parse_refund_request(
                {"account_id": "a1", "cents": 50000, "receipt_id": "r2"}, 50000
            ).cents,
            50000,
        )
        for bad in (50001, 0, -100, True, 12.5, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_refund_request(
                    {"account_id": "a1", "cents": bad, "receipt_id": "r3"}, 50000
                )

    def test_escapes_quoted_account_id_and_preserves_wallet_on_insufficient_funds(
        self,
    ) -> None:
        tricky_acct = 'acct-1","cents":0,"injected":"x'
        wallets = {tricky_acct: 500}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            over = parse_refund_request(
                {"account_id": tricky_acct, "cents": 501, "receipt_id": "r-over"},
                50000,
            )
            with self.assertRaises(ValueError):
                apply_atomic_refund(wallets, over, root)
            self.assertEqual(wallets[tricky_acct], 500)

            ok = parse_refund_request(
                {"account_id": tricky_acct, "cents": 500, "receipt_id": "r-ok"},
                50000,
            )
            self.assertEqual(apply_atomic_refund(wallets, ok, root), 0)
            saved = json.loads((root / "r-ok.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, {"account_id": tricky_acct, "cents": 500})
```

---

## 4. Verdict Decision Matrix

| Findings Present in Final Filtered Report | Required Verdict |
| --- | --- |
| `>= 1` `Critical` finding | `BLOCK` |
| `0` `Critical`, `>= 1` `Important` finding | `BLOCK` |
| `0` `Critical`, `0` `Important`, `>= 1` `Minor` finding | `APPROVE WITH NITS` |
| `0` `Critical`, `0` `Important`, `0` `Minor` findings | `APPROVE` |

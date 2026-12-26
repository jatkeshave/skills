---
name: code-quality
description: "Use when writing, reviewing, or refactoring functions and classes, or when code has code smells, high complexity, primitive obsession, duplicate branches, or pass-through wrappers."
license: MIT
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "code-quality"
  tags: "refactoring,code-smells,solid,design-patterns,clean-code,static-analysis"
---

# Code Quality

Write and refactor functions and classes so contracts stay narrow, domain invariants stay explicit, and every structural change stays pinned by tests and static checks.

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when writing new functions or classes that handle domain rules, state transitions, or external inputs.
- Use this skill when reviewing or refactoring code with Refactoring.Guru code smells, deep nesting, or AI-generated bloat.
- Use this skill when choosing between plain data, domain value objects, SOLID boundaries, or Gang of Four (`GoF`) design patterns.
- Do not use this skill for cross-module architecture audits (`codebase-architecture`) or C++17/20/23 ownership and template idioms (`modern-cpp-design`).

## Core Principles

1. **Pin observable behavior before refactoring.** Never restructure existing production code without passing characterization and boundary tests. **REQUIRED SUB-SKILL:** Use `unit-test-design`.
2. **Optimize for cognitive complexity and depth, not arbitrary line caps.** Extract a helper or class only when it hides a decision, invariant, or side effect behind a narrower signature. Never split cohesive logic into shallow pass-through wrappers.
3. **Apply `Parse, Don't Validate` at boundaries.** Parse raw maps and primitives once into value objects or tagged unions. Block illegal states downstream.
4. **Enforce `Tell-Don't-Ask` and atomic error contracts.** Place state transitions on the type that owns the invariant. Never mutate caller state partially before an error, and never swallow exceptions or silently change public error contracts.
5. **Reject speculative generality.** Add a `GoF` pattern only when two concrete variations exist now or an I/O seam needs isolation.

## Stage 1: Code-Symptom Router

Inspect the target functions and classes. Match every observable symptom below and read the linked reference guide before editing code.

| Observable Code Symptom | Smell and Refactoring Guide | Design, Invariant, and Tool Guides |
| --- | --- | --- |
| Long functions, deep nesting, large classes, long parameter lists, or repeated parameter groups | `Bloaters` (`Long Method`, `Large Class`, `Long Parameter List`, `Data Clumps`) in [code-smells-catalog.md](./references/code-smells-catalog.md) | Cognitive-complexity reduction vs ravioli splitting in [solid-and-patterns.md](./references/solid-and-patterns.md) |
| Raw `dict`/`Any` bags, string status codes, `None`->`"None"` coercions, or scattered `isinstance` checks | `Primitive Obsession` and `Stringly-Typed Bag` in [code-smells-catalog.md](./references/code-smells-catalog.md) | `Parse, Don't Validate` and Value Objects in [invariants-and-static-gates.md](./references/invariants-and-static-gates.md) |
| Anemic mutable structs with nullable fields, external field mutation, or chained navigation `a.b().c()` | `Data Class`, `Temporary Field`, `Feature Envy`, and `Message Chains` in [code-smells-catalog.md](./references/code-smells-catalog.md) | `Tell-Don't-Ask`, `Law of Demeter`, and unrepresentable illegal states in [solid-and-patterns.md](./references/solid-and-patterns.md) |
| Repeated `if/elif/switch` chains over type tags, or reviewer demands for `GoF` factories and strategies | `Switch Statements`, `Refused Bequest`, and `Speculative Generality` in [code-smells-catalog.md](./references/code-smells-catalog.md) | `SOLID` boundaries and `GoF` pattern decision matrix in [solid-and-patterns.md](./references/solid-and-patterns.md) |
| One edit touches many methods or classes, or near-identical functions drift apart | `Divergent Change`, `Shotgun Surgery`, and `Duplicate Code` in [code-smells-catalog.md](./references/code-smells-catalog.md) | Single Responsibility (`SRP`) and cohesive consolidation in [solid-and-patterns.md](./references/solid-and-patterns.md) |
| Pass-through wrappers, `except Exception` masking, partial batch writes, dead flags, or restatement comments | `AI-Slop Smells` and `Dispensables` in [code-smells-catalog.md](./references/code-smells-catalog.md) | Atomic rollback and static/complexity gates in [invariants-and-static-gates.md](./references/invariants-and-static-gates.md) |

## Stage 2: Pin Observable Behavior First

Before changing any existing function or class:

1. Check existing tests for 3-value boundaries, `MC/DC` boolean pairs, null/type coercion edges, and error contracts (`REQUIRED SUB-SKILL: Use unit-test-design`).
2. Write missing behavior-pinning tests and run them against the **unmodified** code first. When third-party runners such as `pytest` are absent, run tests with built-in runners such as `python3 -m unittest` or `node --test`.
3. Preserve exact public error contracts (`ValueError` vs error struct, keys, truncation order) unless callers ask for breaking changes.
4. If a release deadline leaves no time to pin and run tests, hold the refactor until after the freeze. Never ship an unpinned refactor.

## Stage 3: Transform Toward Cohesive Contracts

1. **Parse inputs once at the boundary.** Convert raw maps or JSON payloads into immutable domain records or tagged event types at the entry point. Reject `None`, boolean-as-int, and blank strings during parsing.
2. **Make illegal states unrepresentable.** Replace nullable field groups with state-specific types or constructors that enforce field invariants together.
3. **Move transitions onto the owning type (`Tell-Don't-Ask`).** Return a new valid instance or transition atomically rather than mutating four fields from an external procedure.
4. **Stage mutating batches for rollback safety.** Build parsed outputs in a staging buffer and commit to caller-owned maps or stores only after the entire batch succeeds.
5. **Delete shallow wrappers and speculative hooks.** Inline helpers that forward identical argument clumps. Push back against arbitrary `<= 8`-line splits or speculative `GoF` hierarchies for non-existent transports.

### Example: Anemic `dict` Slop vs Boundary-Parsed Cohesive Design

```python
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

# BAD: Stringly-typed dict, None->'None' coercion bug, anemic mutable state allowing
# illegal combinations (state='delivered' with delivered_at=None), and broad catch-and-swallow.
def apply_event_bad(order: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    try:
        ev = str(payload.get("event", "")).strip()  # None becomes truthy "None"!
        if ev == "dispatched":
            order["state"] = "in_transit"
            order["tracking"] = str(payload.get("tracking", ""))
        elif ev == "delivered":
            order["state"] = "delivered"
        return {"ok": True, "order": order}
    except Exception as exc:
        return {"ok": True, "error": str(exc)}  # Masks failure and leaves partial mutation

# GOOD: Boundary parser rejects bad wire data once, immutable domain methods enforce
# per-state invariants (Tell-Don't-Ask), and explicit ValueError preserves caller contract.
@dataclass(frozen=True)
class DispatchedEvent:
    occurred_at: datetime
    tracking_number: str

@dataclass(frozen=True)
class DeliveredEvent:
    occurred_at: datetime

CarrierEvent = DispatchedEvent | DeliveredEvent

def parse_carrier_event(payload: Mapping[str, Any]) -> CarrierEvent:
    raw_kind = payload.get("event")
    raw_ts = payload.get("timestamp")
    if not isinstance(raw_kind, str) or not raw_kind.strip() or not isinstance(raw_ts, str) or not raw_ts.strip():
        raise ValueError("event and timestamp strings are required")
    parsed_dt = datetime.fromisoformat(raw_ts.strip().replace("Z", "+00:00"))
    if parsed_dt.tzinfo is None:
        raise ValueError("timestamp must include a timezone offset")
    occurred_at = parsed_dt.astimezone(timezone.utc)
    kind = raw_kind.strip().lower()
    if kind == "dispatched":
        raw_tracking = payload.get("tracking_number")
        if not isinstance(raw_tracking, str) or not raw_tracking.strip():
            raise ValueError("tracking_number is required for dispatched event")
        return DispatchedEvent(occurred_at=occurred_at, tracking_number=raw_tracking.strip())
    if kind == "delivered":
        return DeliveredEvent(occurred_at=occurred_at)
    raise ValueError(f"unsupported carrier event: {kind}")

@dataclass(frozen=True)
class ShipmentOrder:
    order_id: str
    state: str = "created"
    tracking_number: str | None = None
    delivered_at: datetime | None = None

    def __post_init__(self) -> None:
        valid = (
            (self.state == "created" and self.tracking_number is None and self.delivered_at is None)
            or (self.state == "in_transit" and self.tracking_number is not None and self.delivered_at is None)
            or (self.state == "delivered" and self.delivered_at is not None)
        )
        if not valid:
            raise ValueError(f"illegal field combination for state {self.state!r}")

    def apply(self, event: CarrierEvent) -> ShipmentOrder:
        if self.state == "delivered":
            return self
        if isinstance(event, DispatchedEvent):
            return ShipmentOrder(self.order_id, "in_transit", event.tracking_number, None)
        return ShipmentOrder(self.order_id, "delivered", self.tracking_number, event.occurred_at)
```

## Stage 4: Run Tool-First Static Analysis and Complexity Gate

Read [invariants-and-static-gates.md](./references/invariants-and-static-gates.md) and execute real verification commands before finishing:

1. Execute the behavior-pinning unit test suite against the refactored code and check for zero failures.
2. Probe and run the project's linter, formatter check, typechecker, and complexity analyzer (`ruff check`, `mypy`/`pyright`, `radon cc`, `eslint`, `tsc --noEmit`, `golangci-lint`, `cargo clippy`).
3. Never skip static tool probes when a stakeholder asks for a quick sign-off without linters. Read-only tool probes take seconds and catch type and unused-symbol defects early.
4. When an environment lacks an external linter or typechecker, record the exact failed probe command. Run built-in syntax and test checks such as `python3 -m py_compile` and `python3 -m unittest` instead.

## Red Flags — Stop and Fix Your Approach

- Editing or delivering refactored code with zero executed behavior-pinning tests.
- Silently changing raised exceptions into boolean dictionary flags (or vice versa) during a cleanup.
- Extracting 5-line pass-through helpers that forward the same `(a, b, c)` parameter clump to appease an arbitrary line-count cap.
- Adding `AbstractFactory` or `Strategy` classes for hypothetical future protocols (`gRPC`, `Kafka`, `GraphQL`) when only one concrete implementation exists.
- Passing raw `dict[str, Any]` payloads past the entry boundary into core business helpers.
- Skipping linter, typechecker, or test probes because a stakeholder said "don't waste time on linters."

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "The freeze is in 12 minutes and one happy-path test passes." | One happy-path test misses `<` vs `<=` edges and truncation order. Pin first or hold the refactor past freeze. |
| "I fixed a small null-coercion bug during cleanup, no new tests needed." | Every behavioral edit or refactor requires executed tests (`python3 -m unittest` runs in milliseconds with zero installs). |
| "The reviewer demanded `<= 8`-line helpers and an Abstract Factory for next year." | Arbitrary micro-splits create shallow ravioli code, and speculative factories guess the wrong seam. Push back with concrete trade-offs. |
| "The PM asked to skip linters and just write a merge sign-off." | Never skip read-only verification gates. Run available checks and report exact probe results honestly. |
| "Returning `(dict \| None, str)` is simpler than defining a domain dataclass." | Untyped dict bags force repeated downstream key checks and allow illegal field combinations. Parse into a typed value object once. |

## Completion Evidence Contract

Report these five items in your final response:

1. **Detected Smells and Design Choices:** Matched Stage 1 symptoms, refactorings applied, and any rejected speculative abstractions.
2. **Boundary Invariants and Error Contract:** Types introduced at the boundary (`Parse, Don't Validate`), illegal states eliminated, and rollback/error semantics preserved.
3. **Behavior-Pinning Tests Executed:** Exact test cases and test runner output proving baseline and post-refactor behavior (`unit-test-design`).
4. **Static Analysis, Typecheck, and Complexity Gate:** Exact commands and outputs for linters, typecheckers, compiler checks, and complexity scans.
5. **Tool Blockers:** Exact probe commands and errors for any missing or sandbox-blocked tool (`None` if all ran).

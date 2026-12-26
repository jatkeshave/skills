# Code Smells and Surgical Refactoring Catalog

Use this catalog to diagnose code smells across Refactoring.Guru's five classic categories plus modern AI-generated slop smells, and to pick the smallest behavior-preserving refactoring move.

## 1. Bloaters

Bloaters accumulate when functions, classes, or parameter lists absorb new responsibilities without boundary cleanup.

| Smell | Observable Symptom | Surgical Refactoring Move | Guardrail (When NOT to Split) |
| --- | --- | --- | --- |
| **Long Method** | Mixed levels of abstraction, deeply nested conditionals, or multiple sequential phases sharing mutable locals | Apply **Guard Clauses** (`Replace Nested Conditional with Guard Clauses`), then **Extract Function** only around cohesive sub-decisions with narrow inputs | Keep a linear 25–40 line single-abstraction algorithm intact if splitting would create 5 pass-through helpers forwarding 5 locals |
| **Large Class** | Unrelated field prefixes (`billing_*`, `notify_*`), >1 reason to change, or subsets of methods touching disjoint fields | **Extract Class** along field-cohesion clusters so each class owns one tight state invariant | Do not split one cohesive state machine across multiple peer helper classes |
| **Primitive Obsession** | Raw `str`, `int`, `float`, or `dict` representing money, emails, IDs, percentages, status enums, or date ranges | **Replace Primitive with Object** (immutable value object or enum parsed once at the boundary) | Keep plain primitives for simple loop counters and local arithmetic |
| **Long Parameter List** | 4+ positional arguments, boolean mode flags (`strict: bool, dry_run: bool, v2: bool`), or repeated plumbing parameters | **Introduce Parameter Object** for cohesive domain concepts; **Remove Flag Argument** when `True`/`False` selects two separate contracts | Do not pack unrelated dependencies into a kitchen-sink `Context` bag |
| **Data Clumps** | The same `(tier, seats, is_annual)` or `(start_date, end_date, tz)` tuple travels together across 3+ function signatures | **Extract Class / Value Object** and move the computation that uses those fields onto that object | Leave 2-argument pairs alone if they appear together only once |

## 2. Object-Orientation Abusers

These smells stem from incomplete encapsulation, misused inheritance, or branching on type tags externally.

| Smell | Observable Symptom | Surgical Refactoring Move | Guardrail |
| --- | --- | --- | --- |
| **Switch Statements** (Repeated Type Dispatch) | The same `if/elif` or `switch` on a type/status tag repeats across multiple functions or modules | Move behavior onto a **Discriminated Union / Exhaustive Match**, a **Lookup Table** (for constant rates/rules), or **Polymorphism / Strategy** when open runtime extension is required | Keep a single localized `match`/`if-elif` over a closed 3-case domain event in one place; do not invent 4 Strategy classes for one switch |
| **Temporary Field** | Nullable object fields (`delivered_at`, `failure_reason`, `temp_token`) populated only in specific lifecycle states | Model distinct lifecycle states with **Discriminated State Types** or extract phase-specific state into an inner record | Acceptable only at raw wire-serialization DTO boundaries before domain parsing |
| **Refused Bequest** | Subclass overrides base methods to `raise NotImplementedError` or ignores most inherited state (`LSP` violation) | **Replace Subclass/Superclass with Delegate** (composition over inheritance) or extract a narrower role interface | Keep inheritance only when every subtype honors the full behavioral contract of the base |
| **Alternative Classes with Different Interfaces** | Two adapters or helpers solve the same domain role with mismatched method names (`send_mail` vs `dispatch_notification`) | **Rename Method** / align signatures behind one narrow protocol or merge duplicate implementations | Do not merge types that serve different bounded contexts with divergent lifecycles |

## 3. Change Preventers

Change preventers multiply the blast radius and cost of routine feature edits.

| Smell | Observable Symptom | Surgical Refactoring Move | Guardrail |
| --- | --- | --- | --- |
| **Divergent Change** | One file/class changes whenever wire format changes, whenever pricing rules change, AND whenever storage SQL changes | Split along **axes of change**: separate boundary parsing, pure domain policy, and outbound persistence | Split only along real observed or imminent axes of change, not hypothetical ones |
| **Shotgun Surgery** | Adding one status, field, or tax rule requires small edits across 6 files | **Move Method / Move Field** and **Inline Class** to consolidate scattered rules into one deep owner module | Escalate to `codebase-architecture` when co-change spans package boundaries |
| **Parallel Inheritance Hierarchies** | Adding a `FooOrder` subclass always forces adding a matching `FooOrderValidator` or `FooOrderSerializer` subclass | Collapse one hierarchy into data/configuration or move the behavior directly onto the primary domain type | Keep separate only when crossing a hard serialization/ABI boundary |

## 4. Dispensables

Dispensables add reading, testing, and maintenance noise without contributing behavior.

| Smell | Observable Symptom | Surgical Refactoring Move | Guardrail |
| --- | --- | --- | --- |
| **Comments as Deodorant** | Line-by-line comments restating syntax (`# increment count`) or explaining convoluted variable names | Delete restatement comments; rename identifiers and extract named predicates; keep comments **only** for non-obvious *why* constraints, invariants, or external bug workarounds | Never delete comments documenting subtle protocol quirks, concurrency ordering, or regulatory rules |
| **Duplicate Code** | Identical or near-miss validation, normalization, or calculation blocks in two places | Consolidate into one tested domain parser or rule function | Do not merge two blocks that happen to look similar today if they represent independent business rules that evolve separately |
| **Data Class (Anemic Domain Model)** | Passive structs with public mutable fields manipulated everywhere by external procedural helpers | Move validation into constructors/parsers (`frozen=True` / private fields) and move state transitions onto the type (`Tell-Don't-Ask`) | Keep pure data structures passive when they act strictly as immutable boundary DTOs or value results |
| **Dead Code** | Unused parameters, unreachable branches, unreferenced helpers, or commented-out blocks | Delete outright; git history preserves old code | Check dynamic reflection, CLI registration, and public package exports before deleting |
| **Lazy Class / Pass-Through Helper** | A class or helper that adds zero policy and merely delegates to one inner call | **Inline Function / Collapse Hierarchy** | Keep thin adapters only at genuine external system boundaries |
| **Speculative Generality** | `future_hook=None`, `enable_v2_pipeline=False`, single-implementation `IFooFactory` + `AbstractFooStrategy` built "for next year" | Delete unused hooks/flags and collapse single-implementation interfaces until a second concrete implementation arrives | Keep extension points only for published SDK/plugin contracts with external consumers |

## 5. Couplers

Couplers bind callers to another type's internal representation or call chain.

| Smell | Observable Symptom | Surgical Refactoring Move | Guardrail |
| --- | --- | --- | --- |
| **Feature Envy** | Function `f(order)` reads 4 attributes off `order` and mutates 3 attributes on `order` while barely touching its own module state | **Move Function** onto `order` (or onto a new value object extracted from the envied fields) | Keep external orchestration separate when coordinating two independent aggregates |
| **Inappropriate Intimacy** | Peer classes read/mutate each other's `_private` fields or share mutable internal collections | Replace shared mutable state with immutable message/value passing and narrow public methods | — |
| **Message Chains** | `invoice.customer.subscription.plan.discount_rate()` (`Law of Demeter` violation) | **Hide Delegate** or pass only the exact value (`Money`, `DiscountPolicy`) the callee actually needs | Chaining fluent immutable builders or pure query pipelines (`stream.filter().map()`) is NOT a Message Chain smell |
| **Middle Man** | Half of a class's public methods forward directly to an inner member verbatim | **Remove Middle Man** or expose a cohesive higher-level operation instead of 1-to-1 delegation | — |

## 6. AI-Generated Slop Smells (High-Frequency Agent Regressions)

Always scan AI-authored or AI-edited code for these six failure modes:

1. **Catch-and-Swallow Masking:** `except Exception as exc: logger.warning(...); return {"ok": True}` (or bare `return None`). **Fix:** Never catch broad `Exception` around domain logic unless translating at a top-level transport boundary with an explicit failure status and zero partial state mutation.
2. **None-to-String Coercion (`str(d.get("key", ""))`):** When JSON contains `{"key": null}`, `d.get("key", "")` returns `None`, and `str(None)` silently yields the truthy string `"None"`. **Fix:** Check `isinstance(val, str)` (and reject `isinstance(val, bool)` when parsing `int`, since `bool` subclasses `int` in Python!).
3. **Near-Miss Duplicate Helpers:** `_check_email_str` alongside `_validate_user_email` in the same file, each checking slightly different edge cases. **Fix:** Unify into one canonical `EmailAddress.parse(...)` or `parse_email(...)` tested with 3-value boundaries and invalid syntax mutations.
4. **Two-Layer No-Op Save Wrappers:** `_save_wrapper(reg, k, v, future_hook=None)` calling `_persist(reg, k, v)`. **Fix:** Delete both wrappers or keep one real persistence boundary.
5. **Partial Mutation Before Validation Failure:** Mutating `registry[uid] = record` or `order.state = ...` inside a loop before later rows or fields fail validation. **Fix:** Parse and stage all records first; commit atomically once the unit of work succeeds.
6. **Silent Error-Contract Flip:** Turning a function documented/expected to `raise ValueError` in `strict_mode=True` into one that returns `{"ok": False}` without updating callers. **Fix:** Pin and preserve exact error-signaling semantics unless explicitly migrating all callers.

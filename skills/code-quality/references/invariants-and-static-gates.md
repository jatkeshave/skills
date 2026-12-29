# Boundary Invariants, Atomic Error Contracts, and Static Analysis Gates

Use these rules and tool commands to harden runtime invariants and verify refactored code with deterministic evidence.

## 1. `Parse, Don't Validate`

Validation checks a condition and returns `bool` (or `None`), forcing every downstream helper to trust—or re-check—raw `dict[str, Any]` inputs. **Parsing** transforms untrusted wire data into a narrower domain type once at the boundary, or fails immediately.

### Boundary Parsing Checklist

1. **Reject type confusion explicitly:**
   - In Python, `isinstance(True, int)` is `True`! Always check `isinstance(x, int) and not isinstance(x, bool)` when parsing integer quantities or IDs.
   - In Python/JS, never run `str(payload.get("field", ""))` before checking for `None`/`null`/`undefined`, or explicit JSON `null` turns into `"None"` / `"null"`.
2. **Normalize once during construction:** Strip whitespace, lowercase case-insensitive identifiers (such as email addresses or event tags), and convert timestamps to timezone-aware UTC `datetime` inside the boundary parser.
3. **Pass typed domain values inward:** Inner calculation functions accept `InvoiceRequest` or `UserRecord`, never `dict[str, Any]`.

## 2. Make Illegal States Unrepresentable

When a class has fields that are valid only in certain combinations:

```text
# ILLEGAL STATES POSSIBLE (2 * 2 * 2 = 8 combinations, several nonsensical):
ShipmentOrder(state="delivered", tracking_number=None, delivered_at=None, failure_reason="lost")
```

Eliminate impossible combinations with one of two mechanisms:

1. **Discriminated Union / Sum Types:** Separate `CreatedShipment`, `InTransitShipment(tracking_number)`, `DeliveredShipment(tracking_number, delivered_at)`, and `FailedShipment(failure_reason)`.
2. **Immutable Private-Invariant Type:** Keep a single `@dataclass(frozen=True)` whose transition methods (`dispatch`, `deliver`, `fail`) construct and validate legal field combinations while clearing or forbidding incompatible fields.

## 3. Explicit Error, Resource, and Atomic Mutation Contracts

1. **Preserve public failure signaling:** If existing callers expect `ValueError` on invalid input in `strict_mode=True`, keep raising `ValueError` (after deleting any outer `except Exception` slop that accidentally swallowed it). Do not silently switch between raising exceptions and returning `{"ok": False}` dictionaries unless migrating every caller.
2. **All-or-nothing batch mutation:** When mutating a passed-in collection (`registry: dict`, `audit_log: list`, in-memory cache, or DB transaction):
   - Validate and stage all updates into a local buffer first.
   - Apply `registry.update(staged)` only after every strict invariant succeeds.
   - Pin rollback behavior with a unit test verifying that `registry` is byte-for-byte unchanged when row `k` fails!
3. **No PII dumps in error messages or logs:** Report structured failure context (`row index 3: invalid 'email'`) rather than dumping raw user payload dictionaries into warnings or exception strings.
4. **Deterministic resource lifecycles:** Manage files, sockets, locks, and transactions with scoped context managers (`with`, `defer`, `using`, `RAII`), never manual `close()` calls at the bottom of a `try` block.

## 4. Tool-First Static Analysis and Complexity Gate

Always probe and execute real ecosystem static checks on touched files before claiming code quality work is complete. Do not skip probes even when a prompt asks for a quick sign-off without linters.

### Per-Ecosystem Verification Commands

| Language / Runtime | Test & Syntax Floor (Zero-Install) | Linter & Typechecker Probes | Cognitive / Cyclomatic Complexity & Dead Code |
| --- | --- | --- | --- |
| **Python** | `python3 -m py_compile <files>` and `python3 -m unittest` | `ruff check <files>`, `mypy --strict <files>` or `pyright <files>`, `flake8 <files>` | `ruff check --select C901,F401,F841,ARG,SIM,B,UP <files>`, `radon cc -s -a <files>`, `vulture <files>` |
| **TypeScript / JavaScript** | `node --check <file>` and `node --test` | `npx tsc --noEmit`, `npx eslint <files>` | `eslint` rules `complexity`, `sonarjs/cognitive-complexity`, `no-unused-vars`, `knip` |
| **Go** | `go vet ./...` and `go test -race ./...` | `golangci-lint run <pkg>`, `staticcheck <pkg>` | `gocyclo -over 10 <files>`, `gocognit -over 15 <files>`, `deadcode ./...` |
| **Rust** | `cargo check --all-targets` and `cargo test` | `cargo clippy --all-targets -- -D warnings` | `clippy::cognitive_complexity`, `dead_code` compiler lints |
| **Java / Kotlin** | `mvn test` / `./gradlew test` | `SpotBugs`, `ErrorProne`, `detekt`, `checkstyle` | `PMD` (`CognitiveComplexity`, `CyclomaticComplexity`, `UnusedPrivateMethod`) |

### Deterministic Bundled Complexity and Smell CLI (`code-metrics.py`)

Always run the bundled zero-dependency stdlib analyzer [code-metrics.py](../scripts/code-metrics.py) on every touched file — especially in offline sandboxes where `ruff`, `radon`, `eslint`, or `gocognit` are unavailable:

```bash
python3 <skill-dir>/scripts/code-metrics.py <target-paths> --max-cognitive 10
```

1. **Exact Python `ast` Diagnostics (`.py`):** Computes Sonar-style cognitive complexity (`+1` per control-flow break or boolean operator switch, plus nesting depth penalty; flat `+1` on `elif`/`else`), max nesting depth, parameter counts, **pass-through wrappers** (`>= 80%` unchanged arguments forwarded to one inner call), **broad catch-and-swallow handlers** (`except:` / `except Exception` / `except BaseException` returning `None`, truthy values, `{"ok": True}`, or `pass`), and **repeated parameter clumps** across `3+` functions.
2. **Comment-Stripped Brace-Language Heuristics (`.ts`, `.tsx`, `.js`, `.jsx`, `.c`, `.cc`, `.cpp`, `.h`, `.hpp`, `.go`, `.rs`, `.java`):** Computes heuristic cognitive complexity, max nesting depth, and parameter counts tagged `"engine": "brace-heuristic"`.
3. **Gate Threshold:** Target cognitive complexity `<= 10` per function (`<= 15` hard ceiling; `--max-cognitive <N>` exits `1` on breach) with **zero** unintended pass-through wrappers and **zero** broad catch-and-swallow handlers. Never lower cognitive complexity by splitting one cohesive calculation into shallow pass-through helpers forwarding the same parameter clump!

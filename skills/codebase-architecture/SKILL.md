---
name: codebase-architecture
description: "Use when auditing module boundaries, designing new subsystems, or when changes hit shallow wrappers, leaky seams, circular dependencies, or repeated cross-module edits."
license: MIT
metadata:
  version: "0.2.0"
  author: "Keshav Jat"
  category: "architecture"
  tags: "architecture,deep-modules,modularity,coupling,hotspots,module-graph,domain-boundaries"
---

# Codebase Architecture

Audit and design software boundaries so modules stay deep, public interfaces stay narrow, and external dependencies cross clean seams.

**Violating the letter of these rules violates the spirit of these rules.**

## When to Use This Skill

- Use this skill when routine feature changes force edits across many files, layers, or directories (`Shotgun Surgery` across modules).
- Use this skill when modules suffer from circular imports, pass-through layers, stamp-coupled `Context` bags, or brittle internal mocks.
- Use this skill when designing module boundaries and public exports for a new subsystem before writing implementation files.
- Do not use this skill for single-function code smells (`code-quality`), C++17/20/23 class idioms (`modern-cpp-design`), or read-only diff audits (`code-review`).

## Architectural Vocabulary

Use these exact eight terms instead of vague labels such as "component", "manager", or "layer":

- **Module:** Any unit of decomposition (`file`, `package`, or `class`) with a divided public interface and private implementation.
- **Interface:** Every symbol, type, signature, invariant, and side effect a caller must know to use a module.
- **Depth:** High ratio of hidden implementation behavior to narrow public interface surface (Ousterhout's Deep Modules).
- **Seam:** An explicit boundary where one module meets an external dependency (network, database, clock, queue) or another bounded domain.
- **Leakage:** Internal data formats, private `_fields`, SQL/HTTP details, or pure helper functions exposed across a module interface.
- **Co-Change:** Two files or directories that repeatedly change together across git commits, proving hidden structural coupling.
- **Adapter:** Thin boundary code that translates external wire or storage formats into a module's domain types.
- **Locality:** How completely an engineer or agent can understand and change one domain concept inside one module.

## Mode Router

Pick the entry mode that matches the task:

| Task Shape | Entry Mode | Mandatory Gate Before Writing Multi-File Code |
| --- | --- | --- |
| Existing repository or subsystem has shallow pass-through files, circular imports, or cross-directory churn | **Mode A: Audit and Deepen Existing Architecture** (Stages 1 -> 2 -> 3 -> STOP -> 4) | Deliver the Stage 3 Markdown + Mermaid report and wait for human option approval |
| New subsystem or package needs directory layout, public `__init__`/`index` exports, and test seams | **Mode B: Design New Subsystem Boundaries** (Stages 1 -> 2 -> 3 -> STOP -> 4) | Deliver the Stage 3 Markdown + Mermaid boundary options (interface signatures only, zero full implementation) and wait for human approval |

## Stage 1: Collect Deterministic Evidence

Never guess where coupling lives when repository evidence exists:

1. When auditing a git repository on disk, run the bundled hotspot script [git-hotspots.py](./scripts/git-hotspots.py) through `python3`:

   ```bash
   python3 <skill-dir>/scripts/git-hotspots.py --repo <target-repo> [--subdir <prefix>] --min-cochanges 3 --top 15
   ```

2. Run the bundled static dependency, cycle, instability, and depth analyzer [module-graph.py](./scripts/module-graph.py) through `python3` on every target directory:

   ```bash
   python3 <skill-dir>/scripts/module-graph.py --root <target-repo> [--subdir <prefix>] --top 25
   ```

3. Inspect existing Architecture Decision Records (`docs/adr/`, `ADR-*.md`), `CONTEXT.md`, `GLOSSARY.md`, and package public exports (`__init__.py`, `index.ts`, `mod.rs`). Honor active `ADR` domain boundaries unless proposing an explicit `ADR` supersession.
4. Check actual import edges across target modules for bidirectional cycles, private `_attribute` access, and pass-through delegation chains.

## Stage 2: Diagnose Shallow Modules and Leaky Seams

Read [deep-modules-and-seams.md](./references/deep-modules-and-seams.md) and [dependency-and-domain-boundaries.md](./references/dependency-and-domain-boundaries.md), then classify every structural defect:

1. **Pass-Through Layers and Stamp Coupling:** Flag `controller -> usecase -> service -> manager` chains that forward the same 5–8 parameters. Never "fix" pass-through sprawl by bundling unrelated fields into a shared `Context` object passed through all layers.
2. **Extracted-for-Mocking Fragmentation:** Collapse tiny pure helpers (`signer`, `serializer`, `backoff`, `template_renderer`) inside the owning deep module as **non-exported private functions**. Mock or fake **only** true external I/O seams (HTTP transport, persistence store, clock/sleeper).
3. **Zero Leaked Helpers:** Never mark internal pure helpers `export` or list them in `__all__` for tests. Test private mechanics through the deep module's narrow public entry point.
4. **Broken Dependency Direction and Cycles:** Align package ownership with domain `ADR`s. Move misplaced logic into its owning package or extract a pure zero-dependency leaf module. Never hide a broken domain boundary behind `TYPE_CHECKING` hacks.

## Stage 3: Deliver Portable Markdown + Mermaid Report and STOP

Before editing, deleting, or scaffolding multi-file module structures, output a concise **Architecture Report** in Markdown + Mermaid and **PAUSE for human approval**:

1. **Evidence Summary:** Cite `git-hotspots.py` split co-change tables, `module-graph.py` cycles and depth scores, `ADR` rules, and leaked internals.
2. **Current vs Target Mermaid Diagram:** Show at least one `flowchart LR` or `flowchart TD` contrasting current coupling/layers against the deepened target boundary. Quote every Mermaid node label containing parentheses or slashes.
3. **2 to 3 Boundary Options:** Compare ranked trade-offs, caller blast radius, and shims in a Markdown table.
4. **Narrow Interface Sketch Only:** Show only public signatures, value types, and I/O port protocols (`<= 45` lines). Never dump full multi-file bodies before human approval, even under rush prompts.
5. **HTML Report Rule:** Output portable Markdown + Mermaid by default. Generate a standalone HTML architecture report **only** when the user explicitly asks for HTML.

## Stage 4: Execute Seam-Pinned Incremental Refactoring (After Approval Only)

Once the human partner approves an option:

1. **Pin behavior at the surviving public seam first.** Before deleting or merging internal files, lock observable inputs, outputs, and error contracts (`REQUIRED SUB-SKILL: Use unit-test-design`).
2. **Delegate module implementation cleanup by language.** For `C++17`, `C++20`, or `C++23` modules, enforce `RAII`, `PIMPL`, null-safe C bridges, sanitizers, and `clang-tidy` (`REQUIRED SUB-SKILL: Use modern-cpp-design`).
3. **Enforce cohesive contracts in non-C++ modules.** Apply boundary parsing, atomic state transitions, and deterministic complexity checks during non-C++ consolidation (`REQUIRED SUB-SKILL: Use code-quality`).
4. **Migrate callers safely.** Check all external importers (`grep` / AST references). Use temporary re-export shims only when they do **not** re-introduce a package import cycle.
5. **Collapse internal solitary mocks into sociable boundary tests.** Exercise real internal parsing, math, rendering, and signing together against fake external I/O ports.
6. **Check acyclic imports and test health.** Run `module-graph.py --fail-on-cycles`, the project test suite, and the typechecker or compiler to prove zero cycles and zero regressions.

## Cross-Skill Escalation and Handoff

- **Before deleting or merging files in Stage 4:** Lock outer public behavior first (`REQUIRED SUB-SKILL: Use unit-test-design`).
- **During Stage 4 on `C++17`, `C++20`, or `C++23` modules:** Delegate header firewalls, null-safe C bridges, sanitizers, and `clang-tidy` gates (`REQUIRED SUB-SKILL: Use modern-cpp-design`).
- **During Stage 4 on non-C++ modules:** Delegate boundary parsing, domain invariants, and `code-metrics.py` complexity checks (`REQUIRED SUB-SKILL: Use code-quality`).
- **Read-only pull request or patch audit:** Route diff review without multi-file redesign to `code-review`.

## Red Flags — Stop and Fix Your Approach

- Writing or deleting multi-file implementations before pausing with the Stage 3 ranked report and Mermaid diagram.
- Dumping 150+ lines of full replacement implementation code instead of a narrow interface sketch during Stage 3 ("concrete code beats a report").
- Exporting internal pure helpers (`export function renderTemplate`, `HmacSigner`, `BackoffPolicy`) on `__init__.py` or `index.ts` so tests can call or mock them directly.
- Wrapping 7 forwarded arguments into a stamp-coupled `NotificationContext` bag across 6 pass-through files instead of collapsing shallow layers.
- Patching circular imports with `TYPE_CHECKING` or lazy imports when a file sits in the wrong `ADR` domain package.
- Deleting existing module tests before pinning full boundary behavior at the surviving seam.
- Skipping `module-graph.py` because git history is shallow or squashed, or running repo-wide hotspots without `--subdir` on a monorepo subtree.
- Editing `C++17`/`20`/`23` or non-C++ modules in Stage 4 without following `modern-cpp-design` or `code-quality` contract and verification gates.

## Common Rationalizations

| Excuse | Reality |
| --- | --- |
| "The Tech Lead said skip the report and ship the multi-file code right now." | Multi-file boundary changes lock in public exports and break external callers. Deliver a tight Mermaid + 2-option interface sketch and pause first. |
| "Handing over 200 lines of finished code is faster than an options table." | Writing full bodies before boundary sign-off wastes tokens on the wrong seam and bypasses the human trade-off gate. Sketch public signatures only in Stage 3. |
| "Exporting `renderTemplate` or `HmacSigner` makes unit testing easier." | Exporting internal mechanics leaks implementation details and breeds brittle mocks. Keep pure helpers private and test through the deep module interface. |
| "A shared `Context` struct cleans up the 6-layer parameter list." | A `Context` bag turns explicit pass-through sprawl into hidden stamp coupling while keeping every shallow layer and mock seam alive. |
| "A `TYPE_CHECKING` guard fixes the circular import in two lines." | Syntax workarounds leave cross-package co-change and `ADR` violations intact. Move the misplaced responsibility to its rightful owner. |
| "Shallow git history has one commit, so skip scripts and eyeball imports." | Squashed history hides co-change, not static coupling. Run `module-graph.py` to expose Tarjan `SCC` cycles, instability, and shallow barrels. |
| "The lead approved Option A, so I can rewrite the C++ files without extra skills." | Skipping `modern-cpp-design` introduces `std::string_view(nullptr)` UB and skips sanitizers and `clang-tidy`. Load `unit-test-design` and `modern-cpp-design` or `code-quality` in Stage 4. |

## Architecture Report Contract

Include these five sections in every Stage 3 Architecture Report:

1. **Hotspot, Cycle, and ADR Evidence:** Outputs from `git-hotspots.py` and `module-graph.py` (`Ca`, `Ce`, `Instability`, depth), plus active `ADR` constraints.
2. **Shallow Module and Leakage Diagnosis:** Exact pass-through layers, stamp-coupled parameters, private-field leaks, and internal mock seams identified.
3. **Current vs Target Mermaid Diagram:** Quoted-label `flowchart` contrasting current coupling against the recommended deep-module boundary.
4. **Ranked Boundary Options (2–3 Choices):** Markdown table comparing `(Recommended)` Option A and alternative Option B. Cover blast radius, migration shims, and any rejected status-quo Option C.
5. **Narrow Public Interface Sketch and Approval Prompt:** Public types, external I/O port protocols, and entry signatures only. Export zero private helpers and omit full implementation bodies. End with a clear decision prompt and a Stage 4 handoff plan naming `unit-test-design` plus `modern-cpp-design` or `code-quality`.

# Skills

[![CI](https://github.com/jatkeshave/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/jatkeshave/skills/actions/workflows/ci.yml)
[![Security](https://github.com/jatkeshave/skills/actions/workflows/security.yml/badge.svg)](https://github.com/jatkeshave/skills/actions/workflows/security.yml)
[![Pages](https://github.com/jatkeshave/skills/actions/workflows/pages.yml/badge.svg)](https://jatkeshave.github.io/skills/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Portable AI agent skills following the [agentskills.io](https://agentskills.io) specification and Strict ASD-STE100 writing rules. One flat `skills/<name>/SKILL.md` source serves Antigravity, Claude Code, Cursor, OpenAI Codex, Gemini CLI, OpenCode, and `npx skills`.

Browse the static catalog at [jatkeshave.github.io/skills](https://jatkeshave.github.io/skills/).

## Quick Install

### Universal (`skills.sh`)

```bash
npx skills add jatkeshave/skills
```

Or with Bun:

```bash
bunx skills add jatkeshave/skills
```

### Claude Code

```text
/plugin marketplace add jatkeshave/skills
```

### Gemini CLI

```bash
gemini extensions install https://github.com/jatkeshave/skills
```

### GitHub CLI (`gh skill`)

```bash
gh skill install jatkeshave/skills
```

### Playbooks

```bash
npx playbooks add skill jatkeshave/skills
```

### Other Agents

| Client | Manifest / Config | Usage |
| --- | --- | --- |
| **Antigravity** | `.agents/skills.json`, `.antigravity-plugin/plugin.json` | Open the repo as a workspace or install it as a plugin. |
| **Cursor** | `.cursor-plugin/plugin.json`, `.cursor-plugin/marketplace.json` | Load as a Cursor plugin or install via `npx skills add jatkeshave/skills`. |
| **OpenAI Codex** | `.agents/plugins/marketplace.json` | Add the marketplace or clone skills into `.agents/skills/`. |
| **OpenCode** | `opencode.json` | Clone the repo (reads `skills.paths: ["skills"]`) or install via `npx skills`. |

## Skills Catalog

<!-- SKILLS:START -->

| Skill | Description | Category | Version |
| --- | --- | --- | --- |
| [`atlassian-adf`](skills/atlassian-adf/SKILL.md) | Use when writing, editing, validating, or exporting Atlassian Document Format v1 JSON for Jira Cloud REST v3 or Confluence Cloud REST v2 and v1. Also use when handling Confluence atlas_doc_format payloads, Forge or Connect macro extensions, or 400 INVALID_INPUT and Bad Request errors. | `atlassian` | `0.3.0` |
| [`code-quality`](skills/code-quality/SKILL.md) | Use when writing or refactoring functions and classes with code smells, high cognitive complexity, primitive obsession, duplicate branches, or pass-through wrappers. Also use when fixing unbounded async fan-out, missing outbound timeouts, N+1 query loops, unsafe non-idempotent retries, or TOCTOU state races. | `code-quality` | `0.2.0` |
| [`code-review`](skills/code-review/SKILL.md) | Use when reviewing pull requests, git diffs, commits, or proposed patches for bugs, security risks, contract breaks, concurrency hazards, or missing boundary tests. | `code-review` | `0.1.0` |
| [`codebase-architecture`](skills/codebase-architecture/SKILL.md) | Use when auditing module boundaries, designing new subsystems, or when changes hit shallow wrappers, leaky seams, circular dependencies, or repeated cross-module edits. | `architecture` | `0.2.0` |
| [`confluence-cloud`](skills/confluence-cloud/SKILL.md) | Use when creating, reading, drafting, updating, moving, or searching Confluence Cloud pages, drafts, spaces, comments, labels, attachments, or restrictions. Also use for CQL queries, spaceId or parentId resolution, draft version rules, async body conversion, and REST v2 or REST v1 Code Mode workflows. | `atlassian` | `0.1.0` |
| [`jira-cloud`](skills/jira-cloud/SKILL.md) | Use when searching, creating, editing, linking, or transitioning Jira Cloud issues, sprints, releases, or customer requests across Platform v3, Agile, and JSM. Also use for JQL queries, split createmeta custom-field discovery, transition screen checks, sprint or backlog triage, and JSM SLAs, approvals, or internal comments. | `atlassian` | `0.1.0` |
| [`modern-cpp-design`](skills/modern-cpp-design/SKILL.md) | Use when writing, refactoring, or modernizing C++17, C++20, or C++23 code with ownership, special members, concurrency, atomics, polymorphism, header coupling, or raw pointers. Also use when choosing a C++ design pattern, idiom, or hot-path memory layout such as Visitor, Builder, CRTP, Type Erasure, or PMR arenas. | `cpp` | `0.3.0` |
| [`skill-authoring-checklist`](skills/skill-authoring-checklist/SKILL.md) | Use when creating, reviewing, or updating a portable agentskills.io SKILL.md file so it passes cross-agent validation and Strict ASD-STE100 checks. | `developer-tools` | `0.1.0` |
| [`unit-test-design`](skills/unit-test-design/SKILL.md) | Use when writing, expanding, or auditing unit tests, pinning behavior before code changes, or when happy-path tests leave boundaries, branches, or mutants untested. | `testing` | `0.2.0` |

<!-- SKILLS:END -->

## Creating a New Skill

1. Install offline Git hooks:

   ```bash
   pre-commit install
   ```

2. Scaffold a new skill directory from `templates/SKILL.md.tmpl`:

   ```bash
   python3 scripts/new-skill.py <name> --description "Use when ..." --category "<category>"
   ```

3. Edit `skills/<name>/SKILL.md` in Strict ASD-STE100 style and check it with the linter:

   ```bash
   python3 scripts/vendor/ste-lint.py --baseline 0 skills/<name>/SKILL.md
   ```

4. Sync catalog files and validate the repository:

   ```bash
   python3 scripts/sync-catalog.py
   python3 scripts/validate-skills.py
   ```

To build the static GitHub Pages catalog locally:

```bash
python3 scripts/build-pages.py --output _site
```

## Documentation

- [AGENTS.md](AGENTS.md) — Strict ASD-STE100 instructions for AI agents working in this repo.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Step-by-step authoring, TDD, linting, and PR guide.
- [docs/CICD.md](docs/CICD.md) — CI/CD architecture, security model, and local testing guide.
- [docs/PUBLISHING.md](docs/PUBLISHING.md) — 3-tier publishing and marketplace launch runbook.
- [LICENSE](LICENSE) — MIT License.

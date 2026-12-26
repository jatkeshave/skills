# Contributing

Thank you for contributing skills to `jatkeshave/skills`. Every skill follows the flat `agentskills.io` layout (`skills/<name>/SKILL.md`) and Strict ASD-STE100 prose rules.

## Prerequisites

- Python 3.11+ (repository scripts use the Python standard library only)
- `pre-commit` (optional, recommended for local checks)
- Git

## Step-by-Step Authoring Guide

### 1. Set Up Local Hooks

Install the offline `pre-commit` hooks defined in `.pre-commit-config.yaml`:

```bash
pre-commit install
```

These hooks run:

- `python3 scripts/validate-skills.py`
- `python3 scripts/sync-catalog.py --check`
- `python3 scripts/vendor/ste-lint.py --selftest`
- `python3 -m unittest discover -s tests`

### 2. Scaffold the Skill

Create a new skill from `templates/SKILL.md.tmpl`:

```bash
python3 scripts/new-skill.py <name> \
  --description "Use when ..." \
  --category "developer-tools"
```

Pass `--with-scripts`, `--with-references`, or `--with-assets` when the skill needs supporting directories.

Naming rules:

- Use lowercase letters, digits, and single hyphens (`^[a-z0-9]+(-[a-z0-9]+)*$`).
- Keep names between 1 and 64 characters.
- Match the parent directory name under `skills/`.
- Keep `skills/` flat. Store categories in `metadata.category`.

### 3. Validate with Skill TDD

Test the skill against realistic prompts before finalizing prose:

1. Write three task prompts that match your target workflow and one unrelated negative prompt.
2. Run the prompts *without* the skill to capture baseline failure modes.
3. Write the smallest clear set of instructions in `skills/<name>/SKILL.md` that addresses those failures.
4. Run the same prompts *with* the skill loaded and verify expected behavior.
5. Verify the negative prompt does not trigger the skill.

Keep `SKILL.md` under 500 lines. Move detailed references into `references/`, templates into `assets/`, and deterministic helpers into `scripts/`. Call bundled scripts through explicit interpreters (`python3 scripts/...`, `bash scripts/...`).

### 4. Follow Frontmatter Rules

Use only the six `agentskills.io` top-level frontmatter keys:

- `name` (required)
- `description` (required, 1–1024 chars, start with `Use when`)
- `license` (optional, e.g., `MIT`)
- `compatibility` (optional, max 500 chars)
- `metadata` (optional string-to-string map for `version`, `author`, `category`, `tags`)
- `allowed-tools` (optional, omit unless necessary)

Avoid vendor-specific top-level keys such as `disable-model-invocation` or `argument-hint`. They fail strict `agentskills.io` validators.

### 5. Write in Strict ASD-STE100 Style

Every `SKILL.md` and rule file (`AGENTS.md`) must pass `ste-lint.py --baseline 0` with zero hard violations.

Key rules:

- Use active voice and one instruction per sentence.
- Cap instructions at 20 words and descriptions at 25 words.
- Never use semicolons. Split into separate sentences.
- Avoid phrasal verbs (`spin up`, `kick off`, `set up`).
- Prefer verbs over nominalizations (`analyze the log`, not `perform an analysis of the log`).
- Remove marketing adjectives (`seamless`, `robust`, `powerful`, `effortless`).
- Reuse one consistent term per concept across the file.
- Preserve hedges (`may`, `could`) when uncertainty is real.

Run the linter directly:

```bash
python3 scripts/vendor/ste-lint.py --baseline 0 skills/<name>/SKILL.md
```

### 6. Sync Catalog and Validate

Before committing, regenerate derived files and run all checks:

```bash
python3 scripts/sync-catalog.py
python3 scripts/validate-skills.py
python3 scripts/sync-catalog.py --check
python3 -m unittest discover -s tests -v
```

`sync-catalog.py` updates:

- `catalog.json`
- `README.md` (between `<!-- SKILLS:START -->` and `<!-- SKILLS:END -->`)
- `.claude-plugin/marketplace.json`
- `.cursor-plugin/marketplace.json`
- `.agents/plugins/marketplace.json`

To preview the static site locally:

```bash
python3 scripts/build-pages.py --output _site
```

To run GitHub Actions jobs locally with Docker and `act` (configured via `.actrc`):

```bash
act --list
act pull_request -j validate-and-ste-lint
act pull_request -j scripts-and-tests
```

Do not commit `_site/` or `results.sarif`.

## Commit Messages (Conventional Commits)

This repository uses `release-please` (`.github/workflows/release.yml`) to bump manifest versions and publish releases from commit messages. Use Conventional Commits:

| Prefix | When to Use | Version Bump |
| --- | --- | --- |
| `feat:` | Add a new skill or major capability | Minor (`0.1.0` → `0.2.0`) |
| `fix:` | Fix a skill bug, script bug, or broken link | Patch (`0.1.0` → `0.1.1`) |
| `docs:` | Update README, guides, or non-behavioral docs | None |
| `chore:` | Maintenance, CI tweaks, or tooling updates | None |
| `feat!:` / `BREAKING CHANGE:` | Breaking skill contract or layout change | Major (`0.1.0` → `1.0.0`) |

## Pull Request Expectations

Before opening a PR, confirm:

- `SKILL.md` uses only the six `agentskills.io` top-level frontmatter keys.
- `python3 scripts/vendor/ste-lint.py --baseline 0 skills/<name>/SKILL.md` exits `0`.
- `python3 scripts/validate-skills.py` exits `0`.
- `python3 scripts/sync-catalog.py --check` exits `0`.
- `python3 -m unittest discover -s tests -v` exits `0`.
- Bundled scripts (if any) are invoked with explicit interpreters (`python3`, `bash`) and use relative links.
- You tested baseline vs. with-skill scenarios (include brief notes in the PR description).
- The PR title follows Conventional Commits (`feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`, `build`, `perf`, or `revert`).

CI runs read-only checks through `.github/workflows/ci.yml` (`prepare`, `semantic-pr-title`, `validate-and-ste-lint`, `spec-validators` using `coolapso/agent-skills-validator`, `claude-plugin-validate`, `docs-and-links`, `scripts-and-tests`, `pages-dry-run`, and `workflow-lint` running `actionlint` and `zizmor`) plus the single `ci-gate` status check. Security scanning runs in `.github/workflows/security.yml` (`gitleaks` and `cisco-ai-skill-scanner`). See [docs/CICD.md](docs/CICD.md) for the workflow inventory, security model, and local `act` recipes.

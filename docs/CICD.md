# CI/CD Architecture and Operations

This repository runs seven GitHub Actions workflows and one Dependabot configuration. All pull request checks in `ci.yml` stay read-only so fork pull requests run safely without write tokens or secrets.

## Architecture Overview

```mermaid
flowchart TD
    PR["Pull Request or Push to main"] --> CI["ci.yml (Read-Only)"]
    PR --> SEC["security.yml"]
    PUSH_MAIN["Push to main"] --> PAGES["pages.yml (path-filtered)"]
    PUSH_MAIN --> REL["release.yml (Release Please)"]

    SCHED["Monday 06:00 UTC or Manual"] --> SChecks["scheduled-checks.yml"]
    SCHED --> SEC
    SCHED_ADF["Monday 07:00 UTC or Manual"] --> SADF["sync-adf-schema.yml"]
    SADF -->|"Changed schemas"| PR
    DEP["dependabot.yml (Weekly Monday)"] --> PR

    subgraph CI_JOBS["ci.yml Jobs"]
        PREP["prepare"] --> VAL["validate-and-ste-lint"]
        PREP --> SPEC["spec-validators (matrix)"]
        PREP --> CLAUDE["claude-plugin-validate"]
        PREP --> DOCS["docs-and-links"]
        PREP --> TESTS["scripts-and-tests"]
        PREP --> PDRY["pages-dry-run"]
        PREP --> WLINT["workflow-lint"]
        TITLE["semantic-pr-title"]
        VAL --> GATE["ci-gate (CI Gate)"]
        SPEC --> GATE
        CLAUDE --> GATE
        DOCS --> GATE
        TESTS --> GATE
        PDRY --> GATE
        WLINT --> GATE
        TITLE --> GATE
    end

    CI --> PREP
    CI --> TITLE

    subgraph REL_CHAIN["Release & Publish Chain"]
        RP["release-please"] -->|"workflow_call (release_tag, explicit secrets)"| PUB["publish-registries.yml"]
        PUB --> CH["publish-clawhub"]
        PUB --> TS["publish-tessl"]
    end

    REL --> RP
    MANUAL["workflow_dispatch / release published"] --> PUB

    subgraph PAGES_JOBS["pages.yml Jobs"]
        PB["build"] --> PD["deploy (skipped under act)"]
    end

    PAGES --> PB

    subgraph SEC_JOBS["security.yml Jobs"]
        GL["gitleaks"]
        SS["skill-scanner (SARIF upload)"]
    end

    SEC --> GL
    SEC --> SS

    subgraph SCHED_JOBS["scheduled-checks.yml Jobs"]
        OL["online-link-check"]
        FV["full-skill-validation"]
    end

    SChecks --> OL
    SChecks --> FV
```

## Workflow Inventory

All seven workflows set top-level `permissions: {}` and grant only the scopes each job needs.

| File | Triggers | Jobs | Permissions (per job) | Concurrency | Timeout |
| --- | --- | --- | --- | --- | --- |
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | `push` (`main`), `pull_request`, `workflow_dispatch` | `prepare`, `semantic-pr-title`, `validate-and-ste-lint`, `spec-validators`, `claude-plugin-validate`, `docs-and-links`, `scripts-and-tests`, `pages-dry-run`, `workflow-lint`, `ci-gate` | `semantic-pr-title`: `pull-requests: read`; `ci-gate`: `{}`; all other jobs: `contents: read` | `ci-${{ github.workflow }}-${{ github.ref }}` (`cancel-in-progress` on PRs) | 5 min (`prepare`, `semantic-pr-title`, `ci-gate`), 10 min (others) |
| [`.github/workflows/security.yml`](../.github/workflows/security.yml) | `push` (`main`), `pull_request`, `schedule` (`0 6 * * 1`), `workflow_dispatch` | `gitleaks`, `skill-scanner` | `gitleaks`: `contents: read`; `skill-scanner`: `contents: read`, `security-events: write` | `security-${{ github.ref }}` (`cancel-in-progress` on PRs) | 10 min (`gitleaks`), 15 min (`skill-scanner`) |
| [`.github/workflows/scheduled-checks.yml`](../.github/workflows/scheduled-checks.yml) | `schedule` (`0 6 * * 1`), `workflow_dispatch` | `online-link-check`, `full-skill-validation` | Both jobs: `contents: read` | `scheduled-checks` (`cancel-in-progress: false`) | 15 min (`online-link-check`), 10 min (`full-skill-validation`) |
| [`.github/workflows/sync-adf-schema.yml`](../.github/workflows/sync-adf-schema.yml) | `schedule` (`0 7 * * 1`), `workflow_dispatch` | `sync-adf-schema` | `contents: write`, `pull-requests: write` | `sync-adf-schema` (`cancel-in-progress: false`) | 10 min |
| [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) | `push` (`main`, paths: `skills/**`, `catalog.json`, `scripts/build-pages.py`, `.github/workflows/pages.yml`), `workflow_dispatch` | `build`, `deploy` | `build`: `contents: read`; `deploy`: `pages: write`, `id-token: write` | `pages` (`cancel-in-progress: false`) | 10 min (`build`, `deploy`) |
| [`.github/workflows/release.yml`](../.github/workflows/release.yml) | `push` (`main`), `workflow_dispatch` | `release-please`, `publish-registries` (reusable call) | `release-please`: `contents: write`, `pull-requests: write`; `publish-registries`: `contents: read` | `release-please` (`cancel-in-progress: false`) | 10 min (`release-please`); called jobs use 15 min |
| [`.github/workflows/publish-registries.yml`](../.github/workflows/publish-registries.yml) | `workflow_call`, `release` (`published`), `workflow_dispatch` | `publish-clawhub`, `publish-tessl` | Both jobs: `contents: read` | `publish-registries` (`cancel-in-progress: false`) | 15 min (`publish-clawhub`, `publish-tessl`) |

[`.github/dependabot.yml`](../.github/dependabot.yml) opens one grouped pull request every Monday for all GitHub Actions dependencies in `/` using commit prefix `chore(deps)` and a `cooldown` of `default-days: 7`.

## Job-by-Job Reference

### `ci.yml` (100% Read-Only)

- **`prepare`**: Discovers `skills/<name>` directories and detects changed file groups. Emits `skills` (JSON array), `has_skills`, `skills_changed`, `docs_changed`, `scripts_changed`, `claude_changed`, `pages_changed`, and `workflows_changed`. On `push`, `workflow_dispatch`, `env.ACT == 'true'`, or when the git diff base is unavailable, it sets every `*_changed` output to `true` so full checks run.
- **`semantic-pr-title`**: Runs `amannn/action-semantic-pull-request` on `pull_request` events (skipped under `act`). Enforces Conventional Commit types matching [CONTRIBUTING.md](../CONTRIBUTING.md): `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`, `build`, `perf`, and `revert`.
- **`validate-and-ste-lint`**: Runs when skills, scripts, or docs change. Executes `python3 scripts/vendor/ste-lint.py --selftest`, `python3 scripts/validate-skills.py --summary-file "$GITHUB_STEP_SUMMARY"`, and `python3 scripts/sync-catalog.py --check`.
- **`spec-validators`**: Runs as a `fail-fast: false` matrix over discovered skills when `has_skills` is `true` and skills or workflows change. Runs `coolapso/agent-skills-validator` with `strict: true`. This workflow omits `Flash-Brew-Digital/validate-skill` because `coolapso/agent-skills-validator`, `scripts/validate-skills.py`, and offline `lychee` already cover all required checks with zero Node.js 20 deprecation warnings.
- **`claude-plugin-validate`**: Runs when Claude plugin files or skills change. Sets up Node.js 24 and runs `npx --yes @anthropic-ai/claude-code plugin validate .`.
- **`docs-and-links`**: Runs when docs or skills change. Runs `DavidAnson/markdownlint-cli2-action` (ignoring `CHANGELOG.md` and `scripts/vendor/**`) and offline `lycheeverse/lychee-action` (`--offline --no-progress --verbose --exclude-path "scripts/vendor" --exclude-all-private .`).
- **`scripts-and-tests`**: Runs when scripts or skills change. Sets up Python 3.12 and `uv` (cached), runs `uvx ruff check --exclude scripts/vendor scripts tests`, conditionally runs Ruff on `skills/*/scripts/*.py` and ShellCheck on `skills/*/scripts/*.sh`, and runs `python3 -m unittest discover -s tests -v`.
- **`pages-dry-run`**: Runs when Pages inputs or skills change. Builds `_site/` with `python3 scripts/build-pages.py --output _site` and verifies `_site/index.html` and `_site/catalog.json` exist and are non-empty.
- **`workflow-lint`**: Runs when workflow files change. Runs `reviewdog/action-actionlint` with `reporter: local` (no write permissions needed) and `zizmorcore/zizmor-action` with `advanced-security: false` (CLI-only, failing on findings).
- **`ci-gate` (`CI Gate`)**: Runs with `if: always()` and `permissions: {}`. Reads `NEEDS_JSON` from `env:`, prints a job status table, and exits `1` if any upstream job ended in `failure` or `cancelled`. Skipped jobs count as passing, so branch protection can require this single status check.

### `security.yml`

- **`gitleaks`**: Checks out full history (`fetch-depth: 0`, `persist-credentials: false`) with `contents: read` and runs `gitleaks/gitleaks-action`. It requires no write permissions and writes artifact output when applicable.
- **`skill-scanner`**: Checks for `skills/*/SKILL.md`, enables `uv` caching, and runs `uvx --from cisco-ai-skill-scanner==2.3.4 skill-scanner scan-all ./skills --format sarif --output results.sarif`. Uploads `results.sarif` via `github/codeql-action/upload-sarif` only when `always() && !env.ACT && hashFiles('results.sarif') != ''`.

### `scheduled-checks.yml`

- Runs every Monday at `06:00 UTC` and on manual `workflow_dispatch`.
- **`online-link-check`**: Runs `lycheeverse/lychee-action` without `--offline` to verify external URLs. Isolating live network checks here prevents external timeouts or rate limits from turning the main `CI` badge red.
- **`full-skill-validation`**: Runs `ste-lint.py --selftest`, `validate-skills.py --summary-file "$GITHUB_STEP_SUMMARY"`, `sync-catalog.py --check`, and `python3 -m unittest discover -s tests -v` unconditionally on `main`.

### `sync-adf-schema.yml`

- Runs every Monday at `07:00 UTC` and on manual `workflow_dispatch`.
- **`sync-adf-schema`**: Runs `python3 scripts/sync-adf-schema.py` to fetch `@atlaskit/adf-schema/latest` from npm, verify SRI integrity, extract and minify `full.json` and `stage-0.json` in memory, refresh `skills/atlassian-adf/assets/` and `SKILL.md` frontmatter, run `sync-catalog.py`, `validate-skills.py`, and the full `unittest` suite, and open a pull request on `chore/sync-adf-schema` via `peter-evans/create-pull-request` when files change.

### `pages.yml`

- **`build`**: Runs with `contents: read`. Generates `_site/` with `python3 scripts/build-pages.py --output _site`. Skips `actions/configure-pages` and `actions/upload-pages-artifact` when `env.ACT` is set.
- **`deploy`**: Depends on `build`, runs with `pages: write` and `id-token: write`, and skips under `act`. Deploys the artifact to the `github-pages` environment.

### `release.yml` and `publish-registries.yml`

GitHub does not trigger downstream `on: release: [published]` workflows for releases created with the default `GITHUB_TOKEN`. To avoid silently skipped publishes, `release.yml` chains directly into `publish-registries.yml` via `workflow_call`:

1. `release-please` runs `googleapis/release-please-action` and exports `release_created` and `tag_name`.
2. When `release_created == 'true'`, the `publish-registries` job invokes `./.github/workflows/publish-registries.yml` with `release_tag: ${{ needs.release-please.outputs.tag_name }}`.
3. `release.yml` passes `CLAWHUB_TOKEN` and `TESSL_TOKEN` explicitly rather than using `secrets: inherit`.
4. Both `publish-clawhub` (Node.js 24) and `publish-tessl` resolve each skill's SemVer using the shared helper [`scripts/get-skill-version.py`](../scripts/get-skill-version.py) with `--fallback "$FALLBACK_VERSION"`.

Manual `workflow_dispatch` runs and releases published by a user PAT still trigger `publish-registries.yml` directly.

## Security and Supply-Chain Model

- **Least-privilege permissions**: Every workflow declares top-level `permissions: {}`. Write scopes appear only on the four jobs that require them: `security.yml` `skill-scanner` (`security-events: write`), `pages.yml` `deploy` (`pages: write`, `id-token: write`), `release.yml` `release-please` (`contents: write`, `pull-requests: write`), and `sync-adf-schema.yml` `sync-adf-schema` (`contents: write`, `pull-requests: write`).
- **40-character SHA pinning**: Every third-party action references a full 40-character commit SHA with a trailing `# vX.Y.Z` comment instead of a mutable tag. [`.github/dependabot.yml`](../.github/dependabot.yml) groups SHA updates into one weekly Monday pull request.
- **Credential hygiene**: Every `actions/checkout` step sets `persist-credentials: false` so git tokens do not remain on disk after checkout.
- **Injection prevention**: Workflows never interpolate `${{ ... }}` directly inside `run:` blocks. All expressions pass through `env:` variables before shell or Python scripts read them.
- **Read-only workflow linting**: `actionlint` runs with `reporter: local` and `zizmor` runs with `advanced-security: false` (CLI-only), keeping `ci.yml` 100% read-only and safe for fork pull requests.
- **Explicit reusable-workflow secrets**: `release.yml` passes named secrets to `publish-registries.yml` and avoids `secrets: inherit`.
- **Job timeouts**: Every job sets an explicit `timeout-minutes` value (5 to 15 minutes) to prevent hung jobs from consuming runner minutes.

## Secrets, Variables, and Repository Settings

| Name | Type | Used By | Required | Purpose and Behavior |
| --- | --- | --- | --- | --- |
| `CLAWHUB_TOKEN` | Secret | `release.yml`, `publish-registries.yml` | No | Authenticates `clawhub login`. When empty, `publish-clawhub` logs a notice and skips. |
| `ENABLE_CLAWHUB` | Variable | `publish-registries.yml` | No | Set to `true` to run ClawHub publishing on releases. Leave unset or `false` to skip. |
| `TESSL_TOKEN` | Secret | `release.yml`, `publish-registries.yml` | No | Authenticates `tesslio/setup-tessl`. When empty, `publish-tessl` logs a notice and skips. |
| `ENABLE_TESSL` | Variable | `publish-registries.yml` | No | Set to `true` to run Tessl publishing on releases. Leave unset or `false` to skip. |
| `TESSL_WORKSPACE` | Variable | `publish-registries.yml` | No | Optional Tessl workspace name passed via `--workspace` during `tessl skill publish`. |
| `ADF_SYNC_TOKEN` | Secret | `sync-adf-schema.yml` | No | Optional PAT or GitHub App token for `create-pull-request` so schema-sync PRs auto-trigger `pull_request` checks. Falls back to `GITHUB_TOKEN`. |

> **Optional GitHub Repository Setting**: Release Please pull requests authored by `github-actions[bot]` work without extra configuration by default. If you later enable Branch Protection on `main` that requires PR checks to pass before merging, adjust **Settings → Actions → General → Workflow permissions** (or approve runs manually on bot PRs) so Release Please PRs trigger required checks.

## Local Testing and Verification

### Python, Catalog, and Pre-Commit Checks

Install local hooks once:

```bash
pre-commit install
```

Run the same checks CI runs:

```bash
python3 scripts/vendor/ste-lint.py --selftest
python3 scripts/validate-skills.py
python3 scripts/sync-catalog.py --check
python3 -m unittest discover -s tests -v
python3 scripts/build-pages.py --output _site
```

If derived files are out of date, regenerate them before re-checking:

```bash
python3 scripts/sync-catalog.py
```

### Running Workflows Locally with `act`

[`.actrc`](../.actrc) maps `ubuntu-latest` to `catthehacker/ubuntu:act-latest` so `act` runs without extra flags. Ensure Docker is running, then list or execute jobs:

```bash
act --list
act pull_request -j prepare
act pull_request -j validate-and-ste-lint
act pull_request -j scripts-and-tests
act pull_request -j pages-dry-run
act pull_request -j workflow-lint
```

`act` sets `ACT=true` automatically. Workflow guards skip GitHub-only steps (`semantic-pr-title`, SARIF upload, and Pages configure/upload/deploy) during local runs.

### Verifying the Built Pages Site with Playwright

After generating `_site/`, serve it locally or open `_site/index.html` in Playwright to confirm the catalog renders cleanly:

```bash
python3 -m http.server 4173 --directory _site
```

In a separate shell or Playwright script, open `http://127.0.0.1:4173/index.html`, verify that skill cards appear, test the search/filter input, and check for zero browser console errors. Remove `_site/` when finished (it is gitignored).

## Troubleshooting Runbook

| Symptom | Likely Cause | Fix |
| --- | --- | --- |
| `sync-catalog.py --check` fails | Skill metadata changed without regenerating `catalog.json`, `README.md`, or marketplace manifests. | Run `python3 scripts/sync-catalog.py`, inspect the diff, and commit the updated files. |
| `ste-lint.py --baseline 0` fails | Hard Strict ASD-STE100 violation (passive voice, semicolon, long sentence, phrasal verb, or marketing word). | Rewrite the flagged line to satisfy the reported rule and re-run `python3 scripts/vendor/ste-lint.py --baseline 0 <file>`. |
| `semantic-pr-title` fails | PR title does not start with an allowed Conventional Commit type. | Rename the PR title to start with `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`, `ci:`, `build:`, `perf:`, or `revert:`. |
| `workflow-lint` fails on `actionlint` | Invalid YAML syntax, wrong action input, or shell issue in a `run:` block. | Inspect the local `actionlint` output, fix the workflow file, and re-run `act pull_request -j workflow-lint`. |
| `workflow-lint` fails on `zizmor` | Unpinned action tag, missing `persist-credentials: false`, overly broad permissions, `secrets: inherit`, or `${{ ... }}` inside `run:`. | Pin to a 40-char commit SHA, narrow `permissions:`, pass expressions through `env:`, and pass secrets explicitly. |
| `docs-and-links` fails on `lychee` | Broken relative file path or anchor in Markdown. | Fix the path or anchor. Offline checks ignore external URLs; if `scheduled-checks.yml` fails on an external URL, confirm whether the site is down or moved. |
| `publish-registries.yml` skips publishing | `ENABLE_CLAWHUB` / `ENABLE_TESSL` is not `true`, or the matching token secret is empty. | Set the variable to `true` and add `CLAWHUB_TOKEN` or `TESSL_TOKEN`. See [PUBLISHING.md](PUBLISHING.md). |
| Release exists, but registry publish never ran | Release was created outside `release.yml` with `GITHUB_TOKEN`, which suppresses downstream `on: release` events. | Trigger `publish-registries.yml` manually with `workflow_dispatch` (`publish_clawhub` / `publish_tessl`). |

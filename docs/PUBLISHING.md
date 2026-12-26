# Publishing & Launch Runbook

This guide covers publishing `jatkeshave/skills` across all major agent skill ecosystems in three tiers: zero-secret GitHub-native publishing, automated GitHub Actions CD, and one-time manual directory submissions.

## Tier 1: Zero-Secret / GitHub-Native

Use this tier first. It requires no external registry tokens and activates most major discovery ecosystems immediately.

### 1. Authenticate GitHub CLI

```bash
gh auth login
gh auth status
```

### 2. Create and Push the Public Repository

Initialize the repository locally (if not yet initialized), commit, and create the public `jatkeshave/skills` repo:

```bash
git init -b main
git add .
git commit -m "chore: initial skills repository scaffold"
gh repo create jatkeshave/skills --public --source=. --remote=origin --push
```

### 3. Configure GitHub Topics

Add discovery topics used by GitHub search, `gh skill`, and SkillsMP crawlers:

```bash
gh repo edit jatkeshave/skills \
  --add-topic agent-skills \
  --add-topic skillsmp \
  --add-topic claude-skills \
  --add-topic claude-code-skill \
  --add-topic skill-md
```

### 4. Enable GitHub Pages

1. Open **Settings → Pages** in `https://github.com/jatkeshave/skills`.
2. Set **Source** to **GitHub Actions**.
3. Wait for `.github/workflows/pages.yml` to run (or trigger it manually from **Actions → Deploy GitHub Pages → Run workflow**).
4. Verify the static catalog is live at `https://jatkeshave.github.io/skills/`.

### 5. Trigger Initial Ecosystem Indexing

| Ecosystem | Action Required | How Discovery Works |
| --- | --- | --- |
| **skills.sh** (`npx skills`) | Run `npx skills add jatkeshave/skills` (or `bunx skills add jatkeshave/skills`) once after pushing. | Auto-indexed via install telemetry; no manual submit form. |
| **SkillsMP** (`skillsmp.com`) | Keep repo public with the `skillsmp` topic and valid `SKILL.md` frontmatter. | Auto-crawled daily from GitHub. Note: SkillsMP applies a ~2-star spam filter threshold. |
| **Playbooks** (`playbooks.com`) | Push valid `SKILL.md` files to `main`. Install with `npx playbooks add skill jatkeshave/skills`. | Pull-based directly from GitHub; no separate token required. |
| **GitHub CLI** (`gh skill`) | Cut SemVer GitHub Releases (`vX.Y.Z`) and keep the `agent-skills` topic. Optionally run `gh skill publish --tag vX.Y.Z`. | Pull-based via GitHub Releases (`GITHUB_TOKEN` only). |
| **Claude Code (self-hosted)** | Users run `/plugin marketplace add jatkeshave/skills`. | Served directly from `.claude-plugin/marketplace.json`. |
| **Cursor (self-hosted)** | Users load `.cursor-plugin/plugin.json` / `.cursor-plugin/marketplace.json` or run `npx skills add jatkeshave/skills`. | Served directly from GitHub. |
| **OpenAI Codex (self-hosted)** | Users add `.agents/plugins/marketplace.json` or install into `.agents/skills/`. | Served directly from GitHub. |
| **Gemini CLI** | Users run `gemini extensions install https://github.com/jatkeshave/skills`. | Served directly from `gemini-extension.json`. |
| **OpenCode** | Users clone the repo (`opencode.json` sets `skills.paths: ["skills"]`) or install via `npx skills`. | Served directly from GitHub. |
| **Antigravity** | Open repo as a workspace (`.agents/skills.json`) or install via `.antigravity-plugin/plugin.json`. | Served directly from GitHub. |

## Tier 2: Automated CD via GitHub Actions

Release automation runs in two chained workflows:

- `.github/workflows/release.yml` runs `release-please` to bump all six manifest version paths from Conventional Commits and create SemVer GitHub Releases.
- When `release_created` is `true`, `release.yml` calls `.github/workflows/publish-registries.yml` directly via `workflow_call`, passing `release_tag` and explicit secrets (`CLAWHUB_TOKEN` and `TESSL_TOKEN`, without `secrets: inherit`).

GitHub suppresses downstream `on: release: [published]` triggers for releases created with the default `GITHUB_TOKEN`. Chaining through `workflow_call` runs registry publishing after every Release Please release. `publish-registries.yml` also supports `workflow_dispatch` and `release: [published]` for manual runs or PAT-authored releases.

Both registry publishers are opt-in and skip cleanly if secrets are absent or disabled. See [CICD.md](CICD.md) for full workflow permissions, concurrency, and troubleshooting details.

### ClawHub (`https://clawhub.ai`)

1. Mint a `clh_...` API token from the ClawHub web UI.
2. Add the repository secret:
   - **Settings → Secrets and variables → Actions → Secrets → New repository secret**
   - Name: `CLAWHUB_TOKEN`
   - Value: your `clh_...` token
3. Enable the publisher variable:
   - **Settings → Secrets and variables → Actions → Variables → New repository variable**
   - Name: `ENABLE_CLAWHUB`
   - Value: `true`

CLI equivalent via `gh`:

```bash
gh secret set CLAWHUB_TOKEN --repo jatkeshave/skills
gh variable set ENABLE_CLAWHUB --body true --repo jatkeshave/skills
```

Notes: Both `publish-clawhub` and `publish-tessl` resolve each skill version using the shared helper [`scripts/get-skill-version.py`](../scripts/get-skill-version.py). It reads `metadata.version` from `SKILL.md` and falls back to `inputs.release_tag` (or `github.ref_name`, stripping any leading `v`), defaulting to `0.1.0` if neither is valid SemVer. ClawHub runs `clawhub skill publish "$dir" --version "$ver"` and skips unchanged content; bump SemVer for new releases.

### Tessl (`https://tessl.io`)

1. Create a Tessl API token in your Tessl account settings.
2. Add the repository secret and enable the variable:

```bash
gh secret set TESSL_TOKEN --repo jatkeshave/skills
gh variable set ENABLE_TESSL --body true --repo jatkeshave/skills
```

The workflow uses `tesslio/setup-tessl@v2` when `ENABLE_TESSL=true`.

### Manual `workflow_dispatch` Trigger

Run registry publishing manually without cutting a new release:

```bash
gh workflow run publish-registries.yml \
  --repo jatkeshave/skills \
  -f publish_clawhub=true \
  -f publish_tessl=false
```

You can also trigger it from **Actions → Publish to Registries → Run workflow** using the `publish_clawhub` and `publish_tessl` checkboxes.

## Tier 3: One-Time Manual Launch Submissions & Community Directories

Submit `https://github.com/jatkeshave/skills` after your first tagged release (`v0.1.0` or `v1.0.0`).

> Note: `https://agentskills.io` hosts the open specification only and is not a skill submission directory.

### Web Submission Directories

| Directory | Submission URL | Requirements / Notes |
| --- | --- | --- |
| **Google Antigravity Agent Marketplace** | `https://antigravity.google` | Plugin Interest/Submission Form. Free editorial and security review. Note: the marketplace submission expects a root `plugin.json` manifest (this repo keeps `.antigravity-plugin/plugin.json` to avoid collisions with other plugin managers; add/package root `plugin.json` only if required at submission time). |
| **AgenticSkills** | `https://agenticskills.io/submit` | Public GitHub repo, valid `agentskills.io` `SKILL.md`, `README.md`, clear license (`MIT`). |
| **SkillsDirectory** | `https://skillsdirectory.com` | Public GitHub repo with `SKILL.md` and `README.md`. Submissions are automatically graded for prompt injection and security. |
| **Skills.rest** | `https://skills.rest` | Public GitHub repo with valid `SKILL.md` and `README.md`. |
| **Claude Marketplaces** | `https://claudemarketplaces.com` | Public GitHub repo with `.claude-plugin/marketplace.json` and `README.md`. |
| **SkillHub** | `https://skillhub.club` | Web form pointing to the GitHub repo or skill folder (reviewed). `@skill-hub/cli` also supports `skillhub publish`. |
| **Smithery** | `https://smithery.ai/skills/new` | Standard skill directory (`SKILL.md` with `name`, `description`, `tags`) and a Smithery namespace. Prefer web submission while `@smithery/cli` flags evolve. |
| **Claude Official Directory** | Claude Developer Portal (`https://claude.ai`) | Requires a paid Claude developer account and Anthropic review. Submit only when distributing officially through Anthropic's portal. |

### Community Catalog PR Targets

| Repository / Site | What to Submit | Requirements / Path |
| --- | --- | --- |
| **`davila7/claude-code-templates`** (`https://aitmpl.com`) | PR adding individual skills | Place each skill at `cli-tool/components/skills/<category>/<skill-name>/SKILL.md` with `description` starting with `Use when`. Reviewed and scanned before merge. |
| **`ComposioHQ/awesome-claude-skills`** | PR adding a README link | One concise entry linking to `https://github.com/jatkeshave/skills` (or an individual skill). |
| **`heilcheng/awesome-agent-skills`** | PR adding a README link | One concise entry matching the repository's list format. |

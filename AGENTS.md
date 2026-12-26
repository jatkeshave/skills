# AGENTS.md

Follow these rules when you work in this repository.

## Repository Layout

Keep one flat `skills/` directory at the repository root.

```text
skills/
  <skill-name>/
    SKILL.md
    scripts/
    references/
    assets/
```

1. Put each skill at `skills/<skill-name>/SKILL.md`.
2. Do not put a `SKILL.md` file at the repository root.
3. Do not nest skills inside category subdirectories under `skills/`.
4. Do not add symlinks for skill directories.
5. Do not copy a skill into `.claude/`, `.cursor/`, or `.agents/`.
6. Do not add a bare `plugin.json` file at the repository root.
7. Keep client manifests in `.agents/`, `.antigravity-plugin/`, `.claude-plugin/`, and `.cursor-plugin/`.
8. Keep `gemini-extension.json` and `opencode.json` at the repository root.
9. Put bulky documentation in `references/`.
10. Put static templates and schemas in `assets/`.
11. Put executable helper files in `scripts/`.
12. Keep `SKILL.md` under 500 lines.

## Frontmatter Rules

Use only the six `agentskills.io` top-level keys in `SKILL.md` frontmatter:

- `name` (required): 1 to 64 characters. Use lowercase `a-z`, `0-9`, and `-`. Do not use leading `-`, trailing `-`, or `--`. Match the parent directory name.
- `description` (required): 1 to 1024 characters. Start with `Use when`. State what the skill does and when to load it.
- `license` (optional): SPDX identifier, such as `MIT`.
- `compatibility` (optional): Maximum 500 characters. List required runtimes, tools, or network access.
- `metadata` (optional): Map of string keys to string values. Put `version`, `author`, `category`, and `tags` here.
- `allowed-tools` (optional): Experimental space-separated list of pre-approved tools. Omit it unless required.

Rules for frontmatter values:

1. Do not add vendor-specific top-level keys such as `disable-model-invocation` or `argument-hint`.
2. Format `metadata.version` as SemVer, for example `"0.1.0"`.
3. Quote every string value under `metadata`.
4. Do not use `allowed-tools` as a security boundary. It only suppresses permission prompts.

## Writing Rules (Strict ASD-STE100)

Write every `SKILL.md` file and every rule file in Strict ASD-STE100 style.

1. Use active voice.
2. Put one instruction in each sentence.
3. Keep instruction sentences at 20 words or fewer.
4. Keep description sentences at 25 words or fewer.
5. Do not use semicolons. Write two sentences instead.
6. Do not use phrasal verbs such as `spin up`, `set up`, or `kick off`.
7. Use verbs instead of noun forms. Write `analyze the log`, not `perform an analysis of the log`.
8. Do not use marketing adjectives such as `seamless`, `robust`, `powerful`, or `effortless`.
9. Use one term for each concept across a file. Do not rotate synonyms.
10. Keep noun stacks to three words or fewer.
11. Use numbered or bulleted lists for three or more steps.
12. Keep hedge words such as `may` or `could` when uncertainty matters.
13. Keep paragraphs to one topic and six sentences or fewer.

Check every new or changed `SKILL.md` file and rule file with the linter:

```bash
python3 scripts/vendor/ste-lint.py --baseline 0 skills/<skill-name>/SKILL.md
python3 scripts/vendor/ste-lint.py --baseline 0 AGENTS.md
```

Fix every hard violation before you commit. Exit code must be `0`.

## Skill TDD Workflow

Test each new or changed skill against realistic agent scenarios.

1. Write three test prompts that match the target task.
2. Run the prompts without the skill to record baseline failures.
3. Create the skill scaffold:

   ```bash
   python3 scripts/new-skill.py <skill-name> --description "Use when ..." --category "<category>"
   ```

4. Write minimal instructions in `SKILL.md` to fix each baseline failure.
5. Run the same prompts with the skill loaded.
6. Check that the agent follows each instruction and passes each test.
7. Run one negative prompt to check that the skill does not trigger on unrelated tasks.

## Bundled Scripts

Call every bundled script through an explicit interpreter.

1. Call Python scripts with `python3 scripts/<file>.py`.
2. Call shell scripts with `bash scripts/<file>.sh`.
3. Do not depend on file execute permissions or shebang paths alone.
4. Link bundled files with relative paths such as `./scripts/<file>.py` and `./references/<file>.md`.
5. Use Python standard library modules for repository tooling scripts.

## Pre-Commit Checks

Run these commands before you commit changes:

```bash
python3 scripts/sync-catalog.py
python3 scripts/validate-skills.py
```

1. Run `python3 scripts/sync-catalog.py` to refresh `catalog.json`, `README.md`, and all marketplace manifests.
2. Run `python3 scripts/validate-skills.py` to check frontmatter, relative links, manifests, and STE-100 lint rules.
3. Check that `python3 scripts/sync-catalog.py --check` exits with code `0`.
4. Do not commit generated `_site/` or `results.sarif` files.
5. Use Conventional Commits such as `feat:`, `fix:`, `docs:`, and `chore:` in commit messages.

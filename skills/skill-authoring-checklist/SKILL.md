---
name: skill-authoring-checklist
description: "Use when creating, reviewing, or updating a portable agentskills.io SKILL.md file so it passes cross-agent validation and Strict ASD-STE100 checks."
license: MIT
metadata:
  version: "0.1.0"
  author: "Keshav Jat"
  category: "developer-tools"
  tags: "skills,agentskills,ste100,authoring"
---

# Skill Authoring Checklist

Use this checklist to write portable agent skills that work across AI coding agents.

## Directory Layout

1. Place each skill at `skills/<skill-name>/SKILL.md`.
2. Keep the `skills/` directory flat with one level only.
3. Do not place a `SKILL.md` file at the repository root.
4. Do not add symlinks or duplicate copies of `SKILL.md`.
5. Put executable helpers in `scripts/`, reference docs in `references/`, and static files in `assets/`.

## Frontmatter Rules

Only use the six open `agentskills.io` frontmatter fields:

- `name`: Required. Use 1 to 64 lowercase letters, digits, or single hyphens. Match the parent directory name.
- `description`: Required. Use 1 to 1024 characters. Start with `Use when` to state the trigger clearly.
- `license`: Optional. Use an SPDX identifier such as `MIT`.
- `compatibility`: Optional. Use at most 500 characters for runtime requirements.
- `metadata`: Optional. Use a flat map of string keys to string values. Put `version`, `author`, `category`, and `tags` here.
- `allowed-tools`: Optional. Omit this field unless you need pre-approved tool access.

Format `metadata.version` as SemVer (`MAJOR.MINOR.PATCH`).

Do not add client-specific frontmatter keys such as `context` or `argument-hint`. Strict validators reject unknown keys.

## Writing Style (Strict ASD-STE100)

Apply these rules to every `SKILL.md` file:

1. Use active voice and name the actor.
2. Write at most 20 words per instruction and 25 words per description.
3. Put one instruction in each sentence.
4. Do not use semicolons, phrasal verbs, or marketing adjectives.
5. Use the verb form instead of a noun form (write `analyze`, not `perform an analysis`).
6. Keep one word for one meaning across the whole file.
7. Keep hedges such as `may` or `could` when uncertainty is part of the fact.
8. Keep the `SKILL.md` body under 500 lines. Move longer details to `references/`.

## Links and Scripts

1. Use relative links such as `./references/guide.md` for bundled files.
2. Keep every linked file inside the same skill directory.
3. Call bundled scripts through an interpreter such as `python3 scripts/check.py` or `bash scripts/run.sh`.
4. Do not hardcode machine-specific absolute paths inside skill instructions.

## Test Before You Commit

1. Record how an agent behaves on a representative task before you add the skill.
2. Write the minimal `SKILL.md` that closes the observed gap.
3. Run `python3 scripts/vendor/ste-lint.py --baseline 0 skills/<skill-name>/SKILL.md`.
4. Run `python3 scripts/sync-catalog.py`.
5. Run `python3 scripts/validate-skills.py`.
6. Fix every error before you open a pull request.

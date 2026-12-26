<!-- markdownlint-disable-file MD041 -->

## Summary

<!-- Describe what this pull request adds, changes, or fixes. -->

## Related Issue

<!-- Link any related issue, for example: Closes #12 -->

## Checklist

- [ ] PR title follows Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, etc.) for Release Please.
- [ ] New or updated skills live at `skills/<skill-name>/SKILL.md` with no root `SKILL.md` or symlinks.
- [ ] Frontmatter conforms to the `agentskills.io` 6-key layout (`name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`), with `version`, `author`, `category`, and `tags` inside `metadata`.
- [ ] Prose follows Strict ASD-STE100 and passes `python3 scripts/vendor/ste-lint.py --baseline 0 skills/<skill-name>/SKILL.md` with zero hard violations.
- [ ] Skill TDD scenarios completed (baseline test before writing, verification pass after writing).
- [ ] `python3 scripts/validate-skills.py` passes locally.
- [ ] `python3 scripts/sync-catalog.py` was run and `python3 scripts/sync-catalog.py --check` passes.

## Validation Notes

<!-- Paste relevant validation output or test scenario results. -->

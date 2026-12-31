## Summary

Brief description of what this PR does.

## Type of Change

- [ ] New agent
- [ ] New skill
- [ ] New hook or rule
- [ ] Bug fix
- [ ] Documentation improvement
- [ ] Other:

## Changes

-
-
-

## Checklist

- [ ] I've tested this in a Google Antigravity (AGY) session (and ran `npm run doctor && npm test`)
- [ ] New agents include the Collaboration Protocol section and AGY frontmatter (`name`, `description`, `subagent`, `mainAgent`, `tools`)
- [ ] New skills use the subdirectory format (`skills/<name>/SKILL.md`) with AGY frontmatter (`name`, `description`)
- [ ] Reference docs and generated catalogs are updated (`npm run catalogs`, `skills-index.json`, `hooks-reference`, `rules-reference`)
- [ ] Lifecycle guards live in the zero-dependency Node hook router (`hooks/agy-hook-router.mjs` + `hooks/lib/guards.mjs`)
- [ ] No hardcoded paths or platform-specific assumptions

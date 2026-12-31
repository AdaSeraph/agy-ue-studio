# AGENTS.local.md Template

Copy this file to the project root as `AGENTS.local.md` for personal overrides.
This file is gitignored and will not be committed.

```markdown
# Personal Preferences

## Workflow Preferences
- Always run tests after code changes
- Keep responses concise and cite exact file paths
- Explain architectural decisions briefly

## Local Environment
- Node.js command: node (>= 20)
- Python command: python3 (or python / py)
- Shell: Git Bash on Windows, bash/zsh on macOS/Linux
- IDE: Google Antigravity (AGY)

## Personal Shortcuts
- When I say "review", run /code-review on the last changed files
- When I say "status", show git status + sprint progress
```

## Setup

1. Copy this template to your project root: `cp studio/docs/AGENTS-local-template.md AGENTS.local.md`
2. Edit to match your preferences
3. Verify `AGENTS.local.md` is in `.gitignore` (per-machine config overrides belong in `project.local.yaml`, also gitignored)

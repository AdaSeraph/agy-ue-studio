---
name: test-setup
description: "Scaffold the Unreal test framework and CI — Automation Spec test module, tests/ index, GitHub Actions workflow. Once, before the first sprint."
---

> **AGY Skill Meta** — Arguments: `[force]` | Portability: `studio` | Source model hint: `sonnet` | Source tool scope: `Read, Glob, Grep, Write, Agent, Bash(bash "*/.claude/skills/test-setup/../../hooks/yaml-helper.sh" resolve_config *)`

!`bash "${CLAUDE_SKILL_DIR}/../../hooks/yaml-helper.sh" resolve_config --keys automation,workflow,qa.level`

**Automation mode**: Resolve `modes.automation` (`project.local.yaml` →
`project.yaml` → default `collaborative`). Every `ask_question` call and
every file write follows `studio/docs/automation-modes.md`
(collaborative asks always · guided major-only · autonomous logs and proceeds;
`automation_always_ask` categories always prompt).

# Test Setup

This skill scaffolds the automated testing infrastructure for the project.
It confirms the Unreal configuration, scaffolds the Automation Spec test module,
creates the standard directory layout, and wires up CI/CD so tests run on every
push.

Run this once during the Technical Setup phase, before any implementation
begins. A test framework installed at sprint start costs 30 minutes.
A test framework installed at sprint four costs 3 sprints.

**Output:** `Source/<Module>Tests/` test module + `tests/` index + `.github/workflows/tests.yml`

> **Why two trees.** UnrealBuildTool compiles only modules under `Source/` (and
> `Plugins/*/Source/`), so C++ Automation tests **must** live in a module —
> `Source/<Module>Tests/Private/Unit/<System>/` and `.../Integration/<System>/`,
> the evidence locations named in `studio/docs/coding-standards.md`. `tests/`
> keeps only what is not compiled: the README and the smoke list. A `.cpp`
> written under `tests/` is never built — silently inert.

---

## Phase 1: Detect Engine and Existing State

**Read `references/1-detect.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Phase 2: Present Plan

**Read `references/2-plan.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Phase 3: Create Directory Structure

**Read `references/3-directories.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Phase 4: Create CI/CD Workflow

**Read `references/4-ci.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Phase 5: Create Smoke Test Seed

**Read `references/5-smoke-seed.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Phase 6: Post-Setup Summary

**Read `references/6-summary.md` now and follow it** — this phase's steps are in that file, not here. Read it again if the conversation was compacted or resumed during this phase.

## Agent handoff

**Owner: `qa-tester`** — routing authority `studio/docs/workflow-skill-map.md`.

This command runs in the session that invoked it. When it ends with findings or
a document, offer once:

> "Hand this to `qa-tester` to write the first tests in the new module?"

On yes, spawn `qa-tester` via `invoke_subagent` with the output (or its path) and the user's
answers. On no, or when nothing was found, end without spawning. Inside an agent
that has no `invoke_subagent` tool, end the report with `Next: qa-tester — write the first tests in the new module` instead.
Either way the report's last line names what happened:
`Handoff: qa-tester spawned | declined | named | not needed`.

## Collaborative Protocol

- **Never overwrite existing test files** — only create files that are missing.
  If a test runner file exists, leave it as-is.
- **Always ask before creating files** — Phase 2 requires explicit approval.
- **Engine detection is non-negotiable** — if the engine is not configured,
  stop and redirect to `/setup-engine`. Do not guess.
- **`force` flag skips the "already exists" early-exit but never overwrites.**
  It means "create any missing files even if the directory already exists."
- For Unreal CI, the runner must be **self-hosted** (Windows) with the editor
  installed and `UE_ROOT` set. Do not attempt to install the engine from the
  workflow. A **source-built** engine is not fetchable in CI at all — document how
  the runner's engine is provisioned rather than trying to automate it.

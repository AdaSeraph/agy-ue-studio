# Active Hooks

Hooks are configured in `hooks.json` and executed natively through
`hooks/agy-hook-router.mjs` (backed by zero-dependency `hooks/lib/guards.mjs`
and `hooks/lib/project-config.mjs`). No bash, `jq`, or Python runtime is
required for any core lifecycle hook.

| Event | Matcher | Handler | Action |
| ----- | ------- | ------- | ------ |
| `SessionStart` | — | `session-start` | Injects plugin version and component counts, git branch, `project.yaml` / `project.local.yaml` schema validation, Epic MCP / `ue-mcp` / `AnimLoco` readiness checks, doc/stage drift, and a bounded `production/session-state/active.md` checkpoint preview (with branch-mismatch warning). |
| `PreInvocation` | — | `pre-invocation` | On `invocationNum === 0`, reminds the session to check `production/session-state/active.md` if present. |
| `PreToolUse` | `run_command` | `pre-command` | Hard-denies shell writes/deletes to `.uasset`/`.umap` and `~/.gemini/config/config.json`; enforces AnimLoco isolated ports `8011..8029` (default `8017`, never `8000`; forbids duplicates and abbreviated flags) and safe build/kill flags; validates staged data JSON and runs tier-aware GDD/code/TODO checks on `git commit`; confirms protected-branch pushes (`main`, `master`, `release/*`), force pushes, `--no-verify`, `git tag`, `git merge`, `gh release`, `butler push`, `steamcmd +run_app_build`, and destructive resets/cleans. |
| `PreToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | `pre-write` | Hard-denies edits to `.uasset`/`.umap`, `~/.gemini/config/config.json`, and high-confidence secret token leaks; confirms writes to secret filenames (allowing `.env.example`/`.sample`/`.template`); enforces never-overwrite files (`EPIC.md`, etc.), `project.yaml` / `project.local.yaml` enum & lock checks (via `studio/config-schema.json`), `prototypes/` boundary & header checks, localization string freeze, and append-only checks on `design/registry/entities.yaml` and `docs/architecture/tr-registry.yaml`. |
| `PreToolUse` | `read_file\|view_file` | `pre-read` | Hard-denies `~/.gemini/config/config.json`; confirms reads of secret filenames (allowing `.env.example`/`.sample`/`.template`); refuses unbounded whole-file reads of large docs (> `features.read_guard_kb`, default 40 KB) under `design/`, `docs/architecture/`, and `production/session-state/`, returning markdown heading line numbers so the retry reads a single section. |
| `PostToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | `post-write` | Validates JSON syntax (UTF-8 BOM aware) under `(assets\|Content)/**/Data/*.json`, warns on non-lowercase filenames under `assets/*` (never `Content/*`), advises running `/skill-test static <name>` after `skills/<name>/` edits, and appends audit entries to `PLUGIN_DATA/logs/hooks.jsonl`. |
| `Stop` | — | `stop` | Archives content-hash-deduped `production/session-state/active.md` and git status/diff summaries to `production/session-logs/session-log.md` (when `features.session_state` is enabled), writes audit record, and allows stop. |

## Shell Twins & Manual Pre-Checks

Skills that write guarded files can also invoke the standalone shell helpers directly:

- `bash scripts/studio/write-guard.sh check <path>` — config schema, never-overwrite, prototype boundary, localization freeze, and git/release checks (reads `studio/config-schema.json`).
- `bash scripts/studio/read-guard.sh check <path>` — large-doc heading index check.
- `bash scripts/studio/registry.sh compare <old> <new>` / `validate <path>` — append-only registry verification.
- `node cli/agy-ue-studio.mjs config validate` — validates `project.yaml` and `project.local.yaml`.

## Events Considered and Deliberately Not Added

AGY `hooks.json` registers only the five lifecycle events listed above (`SessionStart`, `PreInvocation`, `PreToolUse`, `PostToolUse`, `Stop`).

- **Legacy shell lifecycle scripts** (removed in `v1.1.0`): all active safety and context checks were absorbed into `hooks/lib/guards.mjs` and `hooks/agy-hook-router.mjs`. Host-specific toast notifications, compaction logs, and remote update checks to the upstream repository were dropped (`scripts/hot-update.mjs` handles updates for `AdaSeraph/agy-ue-studio`).
- **Silent input rewriting**: hooks deny or ask with an explicit reason instead of silently mutating commands or files.
- **Continuous config injection**: config is resolved on demand via `node cli/agy-ue-studio.mjs config resolve --keys ...` so every invocation sees fresh values without bloating every turn.

Hook reference documentation: `studio/docs/hooks-reference/`
Hook input schema documentation: `studio/docs/hooks-reference/hook-input-schemas.md`

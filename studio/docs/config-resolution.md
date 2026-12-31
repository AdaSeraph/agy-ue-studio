# Config Resolution

How a skill or script learns its effective settings. **One unified CLI command, zero prose chain.**

## The Command

Skills resolve project settings via the native zero-dependency Node.js CLI (`cli/agy-ue-studio.mjs`, backed by `hooks/lib/project-config.mjs` and `studio/config-schema.json`):

```bash
# Resolve specific keys as key=value lines (always exits 0)
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode,automation

# Resolve with provenance annotations or JSON output
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode --verbose
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode --json

# Resolve a per-system workflow override
node cli/agy-ue-studio.mjs config resolve --keys workflow --system combat

# Read a single dotted key with fallback default
node cli/agy-ue-studio.mjs config get platform.cert_tier --default steam

# Validate project.yaml and project.local.yaml (exits 1 on errors)
node cli/agy-ue-studio.mjs config validate

# Resolve the project code root (e.g., Source/)
node cli/agy-ue-studio.mjs config code-root
```

When invoked from a different working directory, pass `--project <dir>` or invoke the installed launcher `agy-ue-studio config resolve ...`.

## Output Format

Default text mode emits compact `key=value` lines (plus `notes=...` when warnings or validation issues occur):

```text
rigor=standard
workflow=standard
review_mode=lean
automation=guided
docs.density=balanced
```

With `--verbose`, each line includes its provenance in parentheses:

```text
review_mode=lean (rigor:standard)
automation=guided (project.local.yaml)
workflow=standard (project.yaml)
```

With `--json`, the command emits `{ ok, projectRoot, values, sources, notes, lines }`.

## Resolution Chain

| Step | Source | Applies to |
| --- | --- | --- |
| 1 | `project.local.yaml` | Only keys listed in `locallyOverridable` inside `studio/config-schema.json` (e.g., `modes.review_mode`, `modes.automation`, `modes.automation_always_ask`, `team.size`, `testing.strict.*`, `performance.enforce`, `features.*`) |
| 2 | `project.yaml` | All keys |
| 3 | Legacy plain-text mirror | `modes.review_mode` → `production/review-mode.txt`; `project.stage` → `production/stage.txt` |
| 4 | **`modes.rigor` expansion** | The six knobs `rigor` fronts: `modes.workflow`, `docs.density`, `qa.level`, `modes.story_granularity`, `modes.review_mode`, `team.size` |
| 5 | Documented default | `defaults` / `featureDefaults` / `alwaysAskDefault` in `studio/config-schema.json` |

An **enum-invalid value does not win** — resolution skips past it and reports the rejected value in `notes`.

## Local Scope Protection

- `studio/config-schema.json` is the single source of truth shared by **Node** (`hooks/lib/project-config.mjs`, `hooks/lib/guards.mjs`, `cli/agy-ue-studio.mjs`, `mcp/agy-ue-studio-mcp.mjs`) and **shell helpers** (`scripts/studio/config-set.sh`, `scripts/studio/write-guard.sh`).
- Keys listed under `notLocal` (such as `modes.rigor`, `modes.workflow`, `docs.density`, `qa.level`, `testing.strict`, and `platform.cert_tier`) are ignored if hand-written into `project.local.yaml`, and a warning is emitted on `notes`.
- File metadata keys (`schema_version`, `framework.*`) are exempt via `localExemptExact` / `localExemptPrefixes`.

## Defaults & Rigor Expansion

| Knob | Default |
| --- | --- |
| `modes.automation` | `collaborative` |
| `modes.rigor` | `minimal` |
| `modes.automation_always_ask` | `scope_changes`, `file_deletions`, `schema_changes` |

The six knobs fronted by `modes.rigor` have no terminal default; they expand from `rigorPresets` in `studio/config-schema.json`:

| `modes.rigor` | `modes.workflow` | `docs.density` | `qa.level` | `modes.story_granularity` | `modes.review_mode` | `team.size` |
| --- | --- | --- | --- | --- | --- | --- |
| `minimal` (default) | `minimal` | `terse` | `minimal` | `coarse` | `solo` | `individual` |
| `standard` | `standard` | `balanced` | `standard` | `balanced` | `lean` | `individual` |
| `full` | `full` | `thorough` | `full` | `fine` | `full` | `studio` |

## Derived Keys (Named Only)

Pass any of these keys in `--keys` to compute derived summaries:

- `gate_level` — effective testing gate strictness per story type
- `engine_values` — `engine.name`, `engine.version`, `engine.language` with fallback to `studio/docs/technical-preferences.md`
- `specialists` — primary and domain specialist agents from `engine.name` and `specialists.*`
- `review_gate` — whether skill-level and phase-gate director panels run at the resolved `review_mode`
- `input_methods` — derived input methods from `platform.*`
- `perf_budgets` — `performance.*` budgets from `project.yaml` only

## Failure Modes

`config resolve` always exits `0` and emits a complete block, recording degradations in `notes`:

- `project.yaml` absent or empty → falls through to legacy mirrors and defaults
- Tab indentation or duplicate YAML keys → reported with line numbers (`config validate` exits `1`)
- CRLF line endings or UTF-8 BOM → handled transparently
- `project.local.yaml` without a base `project.yaml` → reported as an orphan local override error in `config validate`
- Locked key in `project.local.yaml` → ignored and reported in `notes`
- Wrong shape (list where scalar belongs) → ignored and falls through to default

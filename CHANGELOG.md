# Changelog

All notable changes to **AGY UE Studio** are documented here.

## [1.1.0] - 2026-12-31

### Added
- Merged upstream `ec31413` Snapshot v4 distillation methodology (`1.2.0+ue.7`):
  - **AnimLoco MCP Plugin**: added `clean_room_toolset.py` (`AnimLocoCleanRoomTools`), raising `@toolset_registry.tool_call` count from 131 to **151** across **16 modules / 18 registered classes** (`149` per-module unique, `148` globally unique).
  - **`tools/anim-build/`**: synced Snapshot v4 builders, recipes, `export_raw_gaspals_ragdoll.py`, `test_clean_hub_p0_gates.py`, `test_m1_wrappers_and_cli.py`, and new `animloco_cli.py` subcommands (`export-raw`, `import-raw`, `build-clean-hub`, `audit-clean-hub`, `report-final`) with `--force`, `--params`, and `--mode snapshot-v4`.
  - **`docs/P0_TRACEABILITY_MATRIX.md`**: added and converted to AGY paths and terminology.
- **Native Zero-Dependency Config Stack**: added `studio/config-schema.json` and `hooks/lib/project-config.mjs` (shared by Node runtime and `scripts/studio/`), plus `cli/agy-ue-studio.mjs config resolve|get|validate|code-root`.
- **Built-in MCP Server (`mcp/agy-ue-studio-mcp.mjs`)**: added tool #20 `studio_animloco_cli` (safe subprocess wrapper enforcing isolated ports `8011..8029`, default `8017`, never `8000`), upgraded `studio_animloco_catalog` & `studio_search` (`className`/`qualifiedName` + v2 AST schema), upgraded `studio_read_project_config`, and expanded `runDoctorCheck()` to 10 checks.
- **Full 8-Catalog AST Generator**: expanded `scripts/generate-catalogs.mjs` to regenerate all 8 `studio/catalog/*.json` files via Python `ast` (fixing dual-class collapse in `gasp_core_toolset.py` and undecorated `extract_single_skeleton` inclusion in `skeleton_assets_toolset.py`).
- **Node Test Suite**: added 81 new tests covering `config` CLI, `studio_animloco_cli` (incl. `-port`), `clean_room_toolset`, every absorbed hook guard, strict Option B port/flag/env/URL enforcement (incl. IPv6 `--url` and `+=` env append denial), command-substitution recursion (incl. backtick `# ` & nested `` \` `` stripping, backtick binary writes, `$(...)` `# ... \n` comments, POSIX `\\\n` empty-string continuation folding incl. `x\\\n#`, trailing `\\\n`, and `\\\n` before `{`/`case`, source-order `$(...)`/`` `...` ``/`<(...)`/`>(...)`/bare `(...)`/background `&` (preserving `>&`/`<&`)/pipeline (`|`/`|&`) subshell & `bash -c` child-process scope tracking, fail-closed compound/conditional/malformed env-clearing isolation, and `case` / `time case` / `coproc case` / function-definition `case` incl. `;;`/`;&`/`;;&`/`)`/`esac` pipeline flushing and non-identifier/leading-`=` bash function names in `$(...)`), quoted vs. unquoted, glued-word, `>|`, and spaced `<>`/`3<>` binary redirects (preserving `->`), per-group safe-stop (incl. quoted delimiters, ANSI-C `$'...'` decoding, `-v`/`--in*..--inverse`, trailing `*`, NUL/newline/CR rejection, bracket/POSIX-class/escape target obfuscation, fail-closed Thompson NFA ERE target matcher on state/length/depth/quantifier/step-budget caps, fail-closed wrapper/substitution/subshell nesting depth limit incl. `splitDepth` propagation across `bash -c`/`eval` and direct `evaluateGitPushAndActions` overflow, and `env`/`nice`/`sudo`/`stdbuf`/`xargs`/`timeout`/`exec`/`command`/`builtin`/control-keyword wrapper skipping incl. GNU long-opt abbreviations, `strtod` timeout durations with leading ASCII whitespace, and GNU `env -S` in-place splitting, POSIX double-quote backslash preservation for `\_`/`\c`, leading env options, and token-aware git push/commit/reset/clean/checkout/tag checks incl. `-n` clusters, `--no-veri`/`--no-verif` abbreviations, CLI/env-var `core.hooksPath` overrides with R14/R15 monotonic fail-closed in-shell taint (`declare -x`/`typeset -x`/`local`/`readonly` incl. `-p` assignment/`set -a`/`set + -a`/`export -n`/`unset`/invalid-flag guards cannot clear already-exported taint; direct per-command `env -i`/`-u` on `git`/`bash -c` still allows), normalized `..`/magic/linear-time repo-wide glob (`**/*.*`, dotfiles, `?*`/`*?`, negated & broad bracket/POSIX classes, wildmatch `\`-escaped `[...]` normalization, dual Windows + POSIX wildmatch-escape `/..` views, `:(icase)` mirroring, and bracket-aware `/` splitting)/exclude `checkout` pathspecs (retiring redundant regex so dotfiles/`./<file>`/`..` stay allowed), and `-m --no-verify`), linear-time trailing-whitespace trimming, strict `isReadBounded` bounds, `git push -uof`/`-uf`, `doctor --strict=0`, and doc/catalog edge cases (97/97 passing; baseline v1.0.0 had 16 tests).

### Changed
- **3-way merged** 6 R4 agents (`als-blueprint-architect`, `als-gasp-blueprint-architect`, `als-reconstruction-engineer`, `anim-blueprint-architect`, `gasp-blueprint-architect`, `ue-animation-specialist`) and 14 updated skill directories (27 files) preserving AGY frontmatter, `invoke_subagent`, and `rules/AGENTS.md`.
- **Full AGY de-legacy conversion**:
  - Renamed 5 legacy-named files: `design/CLAUDE.md` → `design/AGENTS.md`, `docs/CLAUDE.md` → `docs/AGENTS.md`, `skills/setup-engine/references/4-claude-md-stack.md` → `skills/setup-engine/references/4-agents-md-stack.md`, `studio/docs/CLAUDE-local-template.md` → `studio/docs/AGENTS-local-template.md`, `studio-tests/CLAUDE.md` → `studio-tests/AGENTS.md`.
  - Converted all 172 skills (`AGY Skill Meta`, `yaml-helper.sh` → `cli config`, `lyra-bootstrap/templates/`, `studio-doctor/`), all 34 `scripts/studio/*` helpers, first-party `tools/`, `design/`, `docs/`, `studio/docs/`, `studio-tests/` (synced `catalog.yaml` to 172 skills / 52 agents and aligned frontmatter/tool assertions), and `.github/` (`CODEOWNERS`, issue/PR templates, widened `ci.yml` `bash -n`, staged all catalogs in `auto-package.yml`).
  - Parameterized hardcoded Windows repo paths in `tools/anim-build/` via `Path(__file__).resolve()`.
  - Aligned agent memory path convention to `production/agent-memory/**` and added `AGENTS.local.md` and `production/session-logs/` to `.gitignore`.
  - Updated `rules/AGENTS.md` (folded unique `Source/CLAUDE.md` guidance, < 24 KB), `plugin.json` (`1.1.0`), `package.json` (`1.1.0`), `project.yaml` (`1.2.0+ue.7`), `studio/docs/skills-index.json`, `studio/docs/workflow-skill-map.md`, `tools/mcp/README.md`, and `tools/mcp/tests/test-setup-mcp.sh` (4-channel UE 5.8+ fixture incl. `animloco`).
  - Excluded `.agents/` in `scripts/package.mjs` and `.gitignore`.

### Removed
- Absorbed active guard logic from legacy bash hooks into `hooks/lib/guards.mjs` and `hooks/agy-hook-router.mjs`, then deleted `hooks/legacy-bash/` (19 scripts), `studio/catalog/legacy-hooks.json`, and `studio/statusline.sh`.

## [1.0.0] - 2026-12-23

### Added
- Full conversion of `Claude-Code-Game-Studios` (`1.2.0+ue.6`) into a native Google Antigravity plugin (`agy-ue-studio`).
- **52 role agents** (`agents/*.md`) converted with native AGY frontmatter (`subagent: true`, `mainAgent: false`, mapped tools, runtime adaptation notes).
- **172 skills** (`skills/*/SKILL.md`): 169 migrated (84 workflows + 85 UE5/architecture/MCP knowledge skills, including full `lyra-bootstrap` templates and references) + 3 AGY-native operational skills (`agy-studio-cli`, `studio-hot-update`, `blueprint-reader`).
- **Rules**: Always-on `rules/AGENTS.md` (under AGY's 24 KB limit) + all 13 detailed domain rule files preserved under `studio/rules/`.
- **Native Lifecycle Hooks** (`hooks.json` + zero-dependency cross-platform `hooks/agy-hook-router.mjs` + `hooks/lib/guards.mjs`) implementing strict camelCase protojson contracts across `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, and `Stop`, plus all 19 preserved legacy bash hooks under `hooks/legacy-bash/`.
- **Unified Cross-Platform CLI** (`cli/agy-ue-studio.mjs`, `bin/agy-ue-studio`, `bin/agy-ue-studio.cmd`).
- **Built-in Stdio MCP Server** (`mcp/agy-ue-studio-mcp.mjs`) exposing 19 real tools, 6 resources, and 4 prompts, supporting both NDJSON and Content-Length framing, plus live Streamable-HTTP proxy to running Unreal Engine MCP endpoints.
- **Full Tool Suites & Opt-in UE Plugins** (source-only): `tools/mcp`, `tools/anim-build`, `tools/anim-dump`, `tools/als-reconstruction`, `tools/blueprint-reader`, `tools/scenario-unreal`, `tools/ue-ecosystem`, `tools/ue-specifiers`, `tools/unrealxu`, `tools/unreal-plugins` (`AnimLoco`, `BlueprintDumpTool`, `VibeUE`), and `tools/migration`.
- **AST-extracted AnimLoco Catalog**: 15 toolsets, 130 tools indexed in `studio/catalog/animloco-tools.json`.
- **CI/CD, Release, Hot-Update & Auto-Push/Package**:
  - `.github/workflows/ci.yml` (Ubuntu + Windows matrix)
  - `.github/workflows/release.yml` (tag & manual GitHub Release builder)
  - `.github/workflows/hot-update.yml` (rolling `update-feed` branch publisher)
  - `.github/workflows/auto-package.yml` (full-auto build/package + `[release]` auto-tag/release)
  - `scripts/package.mjs`, `scripts/hot-update.mjs`, `scripts/auto-push-package.mjs`, `scripts/install.ps1`, `scripts/install.sh`, `scripts/ship.ps1`, `scripts/ship.sh`.
- MIT `LICENSE`, `THIRD_PARTY_NOTICES.md`, bilingual `README.md` / `README.en.md`.

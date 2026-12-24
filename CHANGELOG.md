# Changelog

All notable changes to **AGY UE Studio** are documented here.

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

<div align="center">

<img src="assets/logo.svg" alt="AGY UE Studio Logo" width="128" height="128" />

# AGY UE Studio

**Full Unreal Engine 5 game development studio converted into a native Google Antigravity (AGY) plugin**

[![CI](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml)
[![Release](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml)
[![Hot-Update](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Node >= 20](https://img.shields.io/badge/Node-%3E%3D20-green.svg)](package.json)

[中文文档](README.md) · [CLI Guide (中文)](cli/README.md) · [Changelog](CHANGELOG.md) · [Third-Party Notices](THIRD_PARTY_NOTICES.md) · [Security](SECURITY.md)

</div>

## Overview

`agy-ue-studio` converts the entire `Claude-Code-Game-Studios` (`1.2.0+ue.7`, `ec31413`) ecosystem into a cross-platform, zero-dependency **Google Antigravity (AGY)** plugin (`v1.1.0`):

- **52 role agents** (`agents/*.md`) with AGY subagent frontmatter and mapped native tools
- **172 skills** (`skills/*/SKILL.md`): 169 migrated + 3 AGY-native operational skills (`agy-studio-cli`, `studio-hot-update`, `blueprint-reader`)
- **87 command routes** (`studio/catalog/workflows.json`: 84 studio workflows + 3 AGY-native operational skills)
- **Always-on `rules/AGENTS.md`** (< 24 KB cap) + **13 full domain rules** (`studio/rules/*.md`, incl. `production/agent-memory/**`)
- **Native AGY lifecycle hooks** (`hooks.json` + `hooks/agy-hook-router.mjs` + `hooks/lib/{guards,project-config}.mjs`) with all active safety, commit, push, read, write, registry, asset, and session guards absorbed natively (zero bash/`jq`/Python required)
- **Canonical config schema** (`studio/config-schema.json`) shared by Node (`cli config`, MCP, hooks) and `scripts/studio/*.sh`
- **Built-in stdio MCP server** (`mcp/agy-ue-studio-mcp.mjs`) exposing **20 tools** (incl. `studio_animloco_cli`), **6 resources**, **4 prompts**, and an optional live Streamable-HTTP Unreal MCP proxy
- **8 Unreal MCP channels** & **151 AST-extracted AnimLoco `@tool_call` decorators** across **16 modules / 18 classes** (`149` per-module unique, `148` global unique, incl. `clean_room_toolset`)
- **11 source-only UE tool suites** (`tools/`), including opt-in `AnimLoco`, `BlueprintDumpTool`, `VibeUE`, `ALSAgentBridge`, and updated Snapshot v4 `animloco_cli.py` subcommands (`export-raw`, `import-raw`, `build-clean-hub`, `audit-clean-hub`, `report-final`, `--force`, `snapshot-v4`)
- **Unified CLI** (`cli/agy-ue-studio.mjs`, incl. `config resolve|get|validate|code-root`)
- **GitHub CI, Release, Rolling Hot-Update & Full-Auto Package/Ship workflows**

## Quick Install

```bash
git clone https://github.com/AdaSeraph/agy-ue-studio.git ~/.gemini/config/plugins/agy-ue-studio
```

Or install verified release archives:

```powershell
# Windows
irm https://raw.githubusercontent.com/AdaSeraph/agy-ue-studio/main/scripts/install.ps1 | iex
```

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/AdaSeraph/agy-ue-studio/main/scripts/install.sh | bash
```

## Verify, Update & Ship

> For the complete step-by-step end-to-end CLI workflow guide, per-command trigger matrix, and exhaustive zero-omission mapping tables (covering all 172 skills, 52 agents, 87 workflows, 20 built-in MCP tools, 8 MCP channels, 151 AnimLoco decorators, 1 + 13 rules, and 7 hooks), see **[`cli/README.md`](cli/README.md)** (Chinese).

```bash
# Health check & tests
npm run doctor
npm test

# Hot-update (SHA-256 verified, auto backup & rollback)
node cli/agy-ue-studio.mjs update --check
node cli/agy-ue-studio.mjs update --channel stable
node cli/agy-ue-studio.mjs update --rollback

# Package & full-auto ship
npm run package
npm run ship -- --bump patch --dry-run
npm run ship -- --bump patch
```

## Feedback & Issues

Real-world feedback helps keep `agy-ue-studio` improving! If you run into a bug, hit a UE5 / AnimLoco compatibility quirk, spot a doc gap, or have workflow suggestions or feature ideas, please open an issue so we can adjust and iterate.

- **Issues**: [GitHub Issues](https://github.com/AdaSeraph/agy-ue-studio/issues) · [Choose an issue template](https://github.com/AdaSeraph/agy-ue-studio/issues/new/choose)
- **Templates**: [Bug Report](.github/ISSUE_TEMPLATE/bug_report.md) · [Feature Request](.github/ISSUE_TEMPLATE/feature_request.md)
- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md)

When filing an issue, including the following context speeds up triage:

- Plugin version (`node cli/agy-ue-studio.mjs version`), OS, and shell
- Unreal Engine version (when related to UE MCP or AnimLoco)
- Output of `node cli/agy-ue-studio.mjs doctor --strict`
- Minimal reproduction steps, affected skill/agent/CLI command, and error logs (please omit secrets and private project assets)

## License

Released under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream MIT and Apache-2.0 attributions.

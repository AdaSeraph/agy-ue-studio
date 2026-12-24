<div align="center">

<img src="assets/logo.svg" alt="AGY UE Studio Logo" width="128" height="128" />

# AGY UE Studio

**Full Unreal Engine 5 game development studio converted into a native Google Antigravity (AGY) plugin**

[![CI](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml)
[![Release](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml)
[![Hot-Update](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Node >= 20](https://img.shields.io/badge/Node-%3E%3D20-green.svg)](package.json)

[中文文档](README.md) · [Changelog](CHANGELOG.md) · [Third-Party Notices](THIRD_PARTY_NOTICES.md) · [Security](SECURITY.md)

</div>

## Overview

`agy-ue-studio` converts the entire `Claude-Code-Game-Studios` (`1.2.0+ue.6`) ecosystem into a cross-platform, zero-dependency **Google Antigravity (AGY)** plugin:

- **52 role agents** (`agents/*.md`) with AGY subagent frontmatter and mapped native tools
- **172 skills** (`skills/*/SKILL.md`): 169 migrated + 3 AGY-native operational skills (`agy-studio-cli`, `studio-hot-update`, `blueprint-reader`)
- **84 workflow routes** (`studio/catalog/workflows.json`)
- **Always-on `rules/AGENTS.md`** (< 24 KB cap) + **13 full domain rules** (`studio/rules/*.md`)
- **Native AGY lifecycle hooks** (`hooks.json` + `hooks/agy-hook-router.mjs`) + **19 preserved legacy bash hooks** (`hooks/legacy-bash/`)
- **Built-in stdio MCP server** (`mcp/agy-ue-studio-mcp.mjs`) exposing **19 tools**, **6 resources**, **4 prompts**, and an optional live Streamable-HTTP Unreal MCP proxy
- **8 Unreal MCP channels** & **130 AST-extracted AnimLoco tools** (`T0`–`T7`)
- **11 source-only UE tool suites** (`tools/`), including opt-in `AnimLoco`, `BlueprintDumpTool`, `VibeUE`, and `ALSAgentBridge`
- **Unified CLI** (`cli/agy-ue-studio.mjs`)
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

## License

Released under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream MIT and Apache-2.0 attributions.

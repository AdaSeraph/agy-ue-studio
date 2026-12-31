# Setup Requirements

AGY UE Studio is designed around a **zero-dependency Node.js runtime**. Core CLI commands, the built-in stdio MCP server, YAML config resolution, and all native lifecycle hooks run with Node.js alone — no external npm packages, no `jq`, and no bash required for hook enforcement.

## Required

| Tool | Purpose | Install |
| ---- | ------- | ------- |
| **Google Antigravity (AGY)** | Host IDE / agent runtime loading `plugin.json`, `rules/AGENTS.md`, `agents/`, `skills/`, `hooks.json`, and `mcp_config.json` | Install Google Antigravity for your OS |
| **Node.js >= 20** (recommended: 22) | Runs `cli/agy-ue-studio.mjs`, `mcp/agy-ue-studio-mcp.mjs`, `hooks/agy-hook-router.mjs`, `hooks/lib/project-config.mjs`, `scripts/generate-catalogs.mjs`, and `scripts/package.mjs` | [nodejs.org](https://nodejs.org/) |
| **Git** | Version control, branch management, and `hot-update` workflows | [git-scm.com](https://git-scm.com/) |

## Optional (Feature-Specific)

| Tool | Used By | Purpose |
| ---- | ------- | ------- |
| **Python 3** (>= 3.10) | `tools/anim-build/`, `scripts/generate-catalogs.mjs` (AST extractor for `animloco-tools.json`), `tools/unreal-plugins/AnimLoco/` | Required only when running AnimLoco CLI builders, Python tests, or regenerating `animloco-tools.json` |
| **Bash** | `scripts/studio/*.sh`, `tools/mcp/setup-mcp.sh`, `skills/studio-doctor/*.sh` | Built into macOS/Linux; provided by **Git for Windows** on Windows |
| **Unreal Engine 5.4–5.8** | Live editor automation, `AnimLoco`, `VibeUE`, `BlueprintDumpTool` | Optional — all offline skills, agents, docs, and `blueprint-reader` work without a live editor |

## Platform Notes

### Windows
- Install **Git for Windows** to provide `bash` if you use `scripts/studio/*.sh` or `tools/mcp/setup-mcp.sh`.
- All core hooks execute `node hooks/agy-hook-router.mjs <event>` directly and work cleanly on Windows, macOS, and Linux.
- Launchers are provided at both `bin/agy-ue-studio` (POSIX) and `bin/agy-ue-studio.cmd` (Windows).

### macOS / Linux
- Node.js 22, Git, Bash, and Python 3 are sufficient for the full studio, catalog regeneration, testing, and packaging pipelines.

## Verifying Your Setup

Run these commands from the plugin/project root:

```bash
node --version                              # Required: >= 20 (recommended: 22)
git --version                               # Required
python3 --version                           # Optional (Python 3 for AnimLoco & AST catalogs)
bash --version                              # Optional (for scripts/studio/*.sh)

node cli/agy-ue-studio.mjs doctor --strict  # Full 10-check plugin health audit
npm test                                    # Runs test:cli, test:hooks, and test:mcp
```

## What Happens Without Optional Tools

| Missing Tool | Effect |
| ---- | ---- |
| **Python 3** | All CLI, MCP, config, and hook guards continue working normally. Only `animloco_cli.py`, Python tests, and AST regeneration of `studio/catalog/animloco-tools.json` require Python 3. |
| **Bash** | All core AGY hooks, CLI `config` resolution, and MCP tools continue working normally. Standalone `scripts/studio/*.sh` helpers and `tools/mcp/setup-mcp.sh` require Bash. |
| **Unreal Editor** | Offline workflows, code review, architecture design, GDD authoring, and `tools/blueprint-reader` work normally. Live MCP calls (`epic`, `ue-mcp`, `vibeue`, `animloco`) require a running editor. |

## Local Preferences & Overrides

- **Personal prose preferences**: copy `studio/docs/AGENTS-local-template.md` to `AGENTS.local.md` (gitignored).
- **Personal config overrides**: place locally overridable keys (such as `modes.review_mode` or `features.read_guard`) in `project.local.yaml` (gitignored). See `studio/docs/config-resolution.md` and `studio/config-schema.json`.
- **Studio rule budget**: always-on `rules/AGENTS.md` is enforced strictly at `<= 24,000` bytes by `npm run doctor`.
- **Skill listing**: AGY UE Studio ships **172 skills** (84 workflows + 85 UE5/architecture/MCP knowledge skills + 3 AGY-native operational skills) and **52 role agents**.

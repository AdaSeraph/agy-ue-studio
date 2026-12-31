---
name: agy-studio-cli
description: "Operate the unified AGY UE Studio CLI (status, doctor, list, search, route, mcp setup/serve, animloco, blueprint-read, package, ship). Use when inspecting the plugin, querying studio catalogs, or delegating to UE tooling."
---

> **AGY Skill Meta** — Arguments: `[command] [args...]` | Portability: `universal` | Version: `1.1.0` | Risk: `caution`

# AGY Studio CLI

Use the cross-platform zero-dependency CLI at `cli/agy-ue-studio.mjs` (or `agy-ue-studio` if linked on `PATH`):

```bash
node cli/agy-ue-studio.mjs status
node cli/agy-ue-studio.mjs doctor --strict
node cli/agy-ue-studio.mjs list agents
node cli/agy-ue-studio.mjs list skills --filter gas
node cli/agy-ue-studio.mjs list mcp-channels
node cli/agy-ue-studio.mjs list animloco-tools
node cli/agy-ue-studio.mjs search motion-matching
node cli/agy-ue-studio.mjs route /dev-story
node cli/agy-ue-studio.mjs mcp setup status
node cli/agy-ue-studio.mjs animloco --help
node cli/agy-ue-studio.mjs blueprint-read --help
```

## Verification Checklist

- [ ] `node cli/agy-ue-studio.mjs doctor --strict` exits `0`
- [ ] For mutating MCP setups (`mcp setup`), always show `--dry-run` and obtain user approval before `--yes`
- [ ] For AnimLoco commands, verify isolated port in `8011..8029` (default `8017`, never `8000`) and `/Game/_AnimBuild/` write scope

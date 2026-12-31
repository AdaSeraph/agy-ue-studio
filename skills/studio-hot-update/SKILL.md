---
name: studio-hot-update
description: "Check, apply, verify, or roll back AGY UE Studio hot-updates from GitHub Releases (stable) or the rolling update-feed branch (canary). Triggers on hot update, upgrade plugin, rollback plugin, 热更新, 升级插件, 回滚插件."
---

> **AGY Skill Meta** — Arguments: `[--check | --dry-run | --rollback] [--channel stable|canary]` | Portability: `universal` | Version: `1.1.0` | Risk: `caution`

# Studio Hot-Update Flow

`scripts/hot-update.mjs` provides atomic, SHA-256-verified hot updates with automatic backup and rollback on `doctor --strict` failure.

## Commands

```bash
# Check latest stable GitHub Release
node cli/agy-ue-studio.mjs update --check

# Check rolling canary update-feed branch
node cli/agy-ue-studio.mjs update --check --channel canary

# Dry-run update plan
node cli/agy-ue-studio.mjs update --dry-run

# Apply verified update (backs up current plugin and verifies doctor --strict)
node cli/agy-ue-studio.mjs update --channel stable

# Pin a specific release tag
node cli/agy-ue-studio.mjs update --ref v1.0.0

# Roll back to the latest backup
node cli/agy-ue-studio.mjs update --rollback
```

## Safety Guarantees

1. Downloads archive to a temporary staging directory before touching live files.
2. Verifies archive SHA-256 digest against `update-feed.json` / `SHA256SUMS.txt`.
3. Preserves local overrides (`project.local.yaml`, `.mcp.json`, `PLUGIN_DATA`).
4. Runs `node cli/agy-ue-studio.mjs doctor --strict` after swap and automatically rolls back on failure.

---
name: blueprint-reader
description: "Read Unreal Engine BlueprintUE links and Blueprint clipboard text offline as connected graphs using the bundled @ibrews/blueprint-reader CLI. Triggers on read blueprint text, parse BlueprintUE, 离线蓝图解析."
---

> **AGY Skill Meta** — Arguments: `[url | file | --stdin]` | Portability: `universal` | Version: `1.1.0` | Risk: `safe`

# Blueprint Reader (Offline Graph Parser)

This skill wraps the bundled MIT-licensed tool under `tools/blueprint-reader/` (reference docs at `tools/blueprint-reader/SKILL.md` and `tools/blueprint-reader/README.md`).

## Usage

First install its dependencies locally if `tools/blueprint-reader/node_modules` is absent:

```bash
cd tools/blueprint-reader && npm ci
```

Then run via the unified CLI:

```bash
node cli/agy-ue-studio.mjs blueprint-read --help
```

Read `tools/blueprint-reader/SKILL.md` for full graph inspection workflows, node filtering, and parity checks.

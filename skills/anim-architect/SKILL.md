---
name: anim-architect
description: "Coordinate cross-architecture AnimLoco work, physical isolation, and the full compile/dependency/PIE matrix. Triggers on AnimLoco, architecture routing, or animation acceptance. 中文触发：动画总控、三架构、蒸馏验收、AnimLoco。"
---

> **AGY Skill Meta** — Arguments: `[locomotion|combat-combo] <architecture request>` | Portability: `studio` | Source model hint: `sonnet` | Version: `2.0.0` | Risk: `caution` | Source tool scope: `Read, Glob, Grep, Bash, Agent`

# AnimLoco animation architect

Use this studio skill to coordinate the AnimLoco MCP toolsets and the Unreal animation specialists. It keeps generated assets under `/Game/_AnimBuild/`, preserves the project’s movement and asset contracts, and produces evidence that another engineer can review.

## Activation

- **Mandatory** when creating or rebuilding GASP, ALS, or ALS-GASP locomotion through AnimLoco.
- **Mandatory** when adding combat montage slots, combo notifies, or `BPC_CombatComboManager` to an existing AnimBP.
- Trigger when a task asks for a same-position architecture switch, traversal chooser, linked overlay layer, or PIE animation proof.
- **Not applicable** to importing or authoring source animation assets without an architecture change. Route those tasks through the asset-pipeline owner.

## Operating modes

Route architecture-specific work to exactly one isolated lane before authoring.

- GASP requests load `gasp-architect` and reach `gasp-blueprint-architect`.
- ALS requests load `als-architect` and reach `als-blueprint-architect`.
- ALS-GASP requests load `als-gasp-architect` and reach `als-gasp-blueprint-architect`.
- This skill owns the shared intake, semantic recipe, compile, dependency, cold-boot, and paired PIE gates.

### `locomotion`

1. Read the project context, `/anim-architect` contract, and the relevant reference under `references/`.
2. Census the skeleton and source sequences with the T0/T1 tools before creating assets.
3. Select the movement backend and pose-selection strategy. Record whether the authority is CMC, Mover, or root-motion montage.
4. Build in dependency order from skeleton and asset roles through movement, chooser/PoseSearch, AnimGraph, layering, traversal, and verification.
5. Keep generated assets under `/Game/_AnimBuild/<architecture>/` and use live guarded writes. A dry run is diagnostic and never the deliverable.
6. Compile every generated Blueprint and save the T7 report. A missing editor result is `UNTESTED`, never `PASS`.

### `combat-combo`

1. Validate the supplied combo JSON and animation skeleton before writing assets.
2. Call `ensure_combat_animgraph_slots` for each target architecture. Preserve PoseHistory and the existing locomotion chain.
3. Call `build_combat_combo_assets` to create Montages, notify windows, combo data, and the reusable component wiring.
4. Verify full-body and upper-body slot groups separately, root-motion policy, cancel windows, and transition back to locomotion.
5. Run PIE regression and hand off the evidence to the owner agent.

## Verification checklist

- [ ] The target project and editor port are identified from the current session.
- [ ] Source assets are separated from generated assets, and no finished target AnimBP was copied into the sandbox.
- [ ] Every mutating AnimLoco call has a preceding dry run and a path under `/Game/_AnimBuild/`.
- [ ] Chooser and traversal context structs use authored property names and tolerate Blueprint UserDefinedStruct fields.
- [ ] AnimGraph chains contain native engine nodes and the combat slots are placed before foot/leg IK where required.
- [ ] Each generated Blueprint reports zero errors and the verification report records warnings or untested checks.
- [ ] Combo Montages expose input-buffer, early-cancel, and hit-trace notify windows with explicit slot groups.
- [ ] PIE evidence names the map, architecture, input sequence, and result.
- [ ] T7 rejects private AnimBuild runtime parents and `AnimGraphNode_AnimBuild*` under `/Game/_AnimBuild/**`.
- [ ] Cross-species pairing manifests use semantic domains and contain no hard-coded bone or package paths.

## Agent handoff

The owner is `anim-blueprint-architect`. Spawn it for implementation and graph review. Route native AnimGraph and montage questions to `ue-animation-specialist`, Blueprint graph questions to `ue-blueprint-specialist`, and gameplay or replication rules to their respective owners. Include the contract, changed asset paths, compile output, PIE report path, and unresolved `UNTESTED` items in the handoff.

## Related

- `CONTRACT.md` — input, output, write boundaries, and failure states.
- `references/locomotion.md` — staged GASP, ALS, and ALS-GASP construction.
- `references/combat-combo.md` — slot, montage, notify, and cancel-window conventions.
- `references/validation.md` — compile, graph, and PIE acceptance evidence.

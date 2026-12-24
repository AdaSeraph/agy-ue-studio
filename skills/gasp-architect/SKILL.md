---
name: gasp-architect
description: "Build native GASP Motion Matching, PoseSearch, warping, traversal, and verification workflows. Triggers on GASP, Motion Matching, PoseSearch, traversal, or 运动匹配/GASP/攀爬 requests."
---

> **AGY Skill Meta** — Arguments: `<GASP architecture request>` | Portability: `studio` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `caution` | Source tool scope: `Read, Glob, Grep, Bash, Skill, Agent`

# GASP blueprint architect

This workflow owns the GASP lane. It keeps Motion Matching and traversal authoring isolated from ALS state-machine work while sharing only the generic AnimLoco editor tools.

## Activation

- **Mandatory** for a GASP character, PoseSearch schema/database, Chooser, trajectory, warping, or traversal graph.
- Trigger when a request names Motion Matching, PoseHistory, BlendStack, OffsetRootBone, StrideWarping, OrientationWarping, or GASP traversal.
- **Not applicable** to an ALS-only state machine or an ALS-GASP linked overlay. Route those to the matching architecture skill.

## Workflow

1. Profile the skeleton geometrically and record semantic propulsion and aim domains.
2. Resolve clips by capability queries such as `@clip(role=loop, gait=run)` rather than package paths.
3. Build native Engine `Character`/`AnimInstance` assets under `/Game/_AnimBuild/<architecture>/`.
4. Require a real trajectory node, populated PoseSearch data, Chooser selection, PoseHistory, warping, IK, and traversal action graph.
5. Run compile, dependency firewall, cold-boot, and paired PIE checks. Missing runtime evidence remains an explicit failure.

## Verification Checklist

- [ ] Generated character and AnimInstance parents resolve to Engine-native classes.
- [ ] PoseSearch databases contain at least one pose and the trajectory is connected to the graph.
- [ ] Chooser, PoseHistory, BlendStack, warping, and traversal nodes are present in the graph audit.
- [ ] No `AnimGraphNode_AnimBuild*` node or private runtime parent appears under `/Game/_AnimBuild/`.
- [ ] The verification report contains compile, dependency, cold-boot, and PIE result fields.

## Agent handoff

The owner is `gasp-blueprint-architect`. Spawn it via `invoke_subagent` for GASP Motion Matching implementation and graph review. Route native AnimGraph/PoseSearch questions to `ue-animation-specialist` and Blueprint graph questions to `ue-blueprint-specialist`. Include the semantic recipe, pairing manifest, changed asset paths, compile output, dependency audit, cold-boot log audit, and PIE report path in the handoff.

## Related

- `CONTRACT.md`
- `references/gasp-topology.md`
- `/anim-architect`

---
name: als-architect
description: "Build native ALS locomotion state machines, curves, BlendSpaces, overlays, IK, camera, and action extensions. Triggers on ALS, Slide, foot lock, TurnInPlace, or ALS/滑铲/脚锁 requests."
---

> **AGY Skill Meta** — Arguments: `<ALS architecture request>` | Portability: `studio` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `caution` | Source tool scope: `Read, Glob, Grep, Bash, Skill, Agent`

# ALS blueprint architect

This workflow owns the ALS lane. It provides native state-machine construction and curve-driven locomotion without borrowing GASP Motion Matching nodes.

## Activation

- **Mandatory** for ALS state machines, BlendSpaces, TurnInPlace, foot locking, pelvis offset, overlay states, or camera behavior.
- Trigger for an ALS-native action extension such as Slide, Roll, Mantle, or Ragdoll transitions.
- **Not applicable** to a GASP Motion Matching base or an ALS-GASP linked overlay. Route those to the matching architecture skill.

## Workflow

1. Profile the rig and classify clips from motion, with names used only as a cross-check.
2. Bake ALS curves and sync markers into generated sequence copies under `/Game/_AnimBuild/als/`.
3. Build native Grounded, InAir, Mantle, Ragdoll, Conduit, and StateAlias graphs with explicit transition ASTs.
4. Add six-direction BlendSpaces, TurnInPlace/RotateInPlace, foot lock and pelvis IK, overlays, and camera logic.
5. Inject extensions incrementally, compile, and run the full verification matrix.

## Verification Checklist

- [ ] Required ALS curves and left/right sync markers are present on generated sequences.
- [ ] Grounded, InAir, Mantle, and Ragdoll state machines have real states and transitions.
- [ ] Slide is a native state and transition extension with an authored clip capability.
- [ ] Overlay states use distinct authored clips and preserve leg isolation where requested.
- [ ] Generated parents are Engine-native and no custom AnimBuild graph node is referenced.

## Agent handoff

The owner is `als-blueprint-architect`. Spawn it via `invoke_subagent` for ALS state-machine, curve, BlendSpace, overlay, IK, and extension implementation and review. Route native AnimGraph/transition-math questions to `ue-animation-specialist` and Blueprint graph questions to `ue-blueprint-specialist`. Include the semantic recipe, pairing manifest, changed asset paths, curve/marker report, compile output, dependency audit, cold-boot log audit, and PIE report path in the handoff.

## Related

- `CONTRACT.md`
- `references/als-state-machine.md`
- `/anim-architect`

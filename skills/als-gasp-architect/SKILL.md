---
name: als-gasp-architect
description: "Build the native ALS-GASP hybrid with a GASP Motion Matching base, linked overlay layers, weapon aim poses, and strict leg isolation. Triggers on ALS-GASP, hybrid overlay, linked layer, or ALS-GASP/混合层 requests."
---

> **AGY Skill Meta** — Arguments: `<ALS-GASP hybrid request>` | Portability: `studio` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `caution` | Source tool scope: `Read, Glob, Grep, Bash, Skill, Agent`

# ALS-GASP hybrid architect

This workflow owns the hybrid lane. GASP supplies locomotion and traversal. A native AnimLayerInterface and linked overlay AnimInstance supply weapon and aim presentation.

## Activation

- **Mandatory** for ALS-GASP, GASP base plus ALS overlay, linked animation layers, weapon aim poses, or AO sweep requests.
- Trigger when leg isolation, `ALI_OverlayBase`, `ALI_OverlayPose`, or per-weapon Relaxed/Ready/Aiming states are requested.
- **Not applicable** to an ALS-only BlendSpace state machine or a GASP-only character.

## Workflow

1. Build and verify the GASP base first. Keep its Motion Matching and warping chain intact.
2. Author a native `AnimLayerInterface`, linked overlay AnimInstance, and per-weapon pose assets.
3. Use `LayeredBoneBlend` with `Layering_Legs = 0` and native TwoBoneIK for left-hand grip.
4. Validate overlay and aim sweeps independently from locomotion, then run paired PIE and dependency checks.

## Verification Checklist

- [ ] The base uses real PoseSearch Motion Matching and traversal nodes.
- [ ] Overlay assets inherit from Engine `AnimInstance` and implement the native layer interface.
- [ ] Leg isolation is zero and the weapon hand IK path is wired to the overlay graph.
- [ ] Every requested weapon exposes Relaxed, Ready, and Aiming poses with authored AO sweeps.
- [ ] No ALS BlendSpace-only substitute or `AnimGraphNode_AnimBuildLayering` appears in the hybrid graph.

## Agent handoff

The owner is `als-gasp-blueprint-architect`. Spawn it via `invoke_subagent` for ALS-GASP hybrid Motion Matching base, linked overlay layers, weapon aim poses, and strict leg-isolation implementation and review. Route native AnimGraph/layering questions to `ue-animation-specialist` and Blueprint graph questions to `ue-blueprint-specialist`. Include the semantic recipe, pairing manifest, changed asset paths, leg-isolation check, compile output, dependency audit, cold-boot log audit, and PIE report path in the handoff.

## Related

- `CONTRACT.md`
- `references/hybrid-layering.md`
- `/anim-architect`

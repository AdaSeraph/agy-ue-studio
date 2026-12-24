---
name: ue-als-gasp-hybrid-architecture
description: "Engine-neutral guidance for the ALS-GASP hybrid boundary between Motion Matching locomotion and native linked overlay layers. Triggers on hybrid animation, linked layers, weapon overlays, or leg isolation. 中文触发：ALS-GASP、混合动画、链接层、武器覆盖。"
---

> **AGY Skill Meta** — Arguments: `<hybrid architecture question>` | Portability: `universal` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `safe` | Source tool scope: `Read, Glob, Grep`

# ALS-GASP hybrid architecture

Keep the GASP base responsible for trajectory, Motion Matching, warping, and traversal. Keep overlay pose and aim presentation in a native linked layer with a declared interface.

## Activation

- Mandatory when a GASP base must accept ALS-style weapon or aim overlays.
- Trigger when a task mentions linked layers, `LayeredBoneBlend`, `Layering_Legs`, or per-weapon aim states.
- Not applicable to an ALS-only state machine or a GASP-only locomotion graph.

## Principles

- Blend only the semantic overlay domain. Lower-body isolation is an explicit value and a graph invariant.
- Use native interface and AnimInstance classes. Runtime gameplay classes do not replace editor-authored graph data.
- Verify the base and overlay independently before paired runtime comparison.

## Verification Checklist

- [ ] Base graph contains native Motion Matching and traversal nodes.
- [ ] Linked overlay implements the native animation layer interface.
- [ ] Leg blend weight is zero where strict isolation is required.
- [ ] Weapon grip uses native IK and authored aim poses.
- [ ] Dependency audit finds no private runtime parent or custom layering node.

## Related

- `references/layer-boundary.md`

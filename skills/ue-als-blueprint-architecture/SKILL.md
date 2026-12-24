---
name: ue-als-blueprint-architecture
description: "Engine-neutral guidance for native ALS Blueprint state machines, curves, BlendSpaces, overlays, IK, and action extensions. Triggers on ALS architecture, Slide, TurnInPlace, or state-machine animation. 中文触发：ALS、滑铲、状态机、脚锁。"
---

> **AGY Skill Meta** — Arguments: `<ALS architecture question>` | Portability: `universal` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `safe` | Source tool scope: `Read, Glob, Grep`

# Native ALS Blueprint architecture

Use the project’s native `AnimInstance`, `AnimLayerInterface`, `BlendSpace`, and state-machine assets. Resolve skeleton roles from geometry and motion so a rig does not depend on names such as `foot_l`.

## Activation

- Mandatory when an ALS state machine, curve bake, overlay, foot lock, or action extension is designed.
- Trigger when a locomotion graph needs a native Slide state or transition AST.
- Not applicable to GASP Motion Matching data or engine-specific editor authoring APIs.

## Principles

- Keep propulsion, stance, overlay, and aim as explicit domains.
- Treat curves and sync markers as authored data with a deterministic source-to-copy manifest.
- Make every transition condition inspectable and testable. Empty graphs and implicit fallback poses are invalid.

## Verification Checklist

- [ ] Curves and sync markers are present on the generated sequence copies.
- [ ] State machines contain states and connected transitions.
- [ ] Slide and other extensions have authored clips and completion/interrupt conditions.
- [ ] IK inputs resolve through semantic rig slots.
- [ ] The graph compiles on the pinned engine.

## Related

- `references/curve-contract.md`

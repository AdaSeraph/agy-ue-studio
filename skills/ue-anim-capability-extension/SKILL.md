---
name: ue-anim-capability-extension
description: "Extend native animation architecture with new capabilities such as Slide, Roll, traversal, and aim while preserving graph ownership and semantic clip queries. Triggers on animation extensions, Slide injection, curve baking, or capability queries. 中文触发：动作扩展、滑铲注入、曲线烘焙、能力查询。"
---

> **AGY Skill Meta** — Arguments: `<animation capability extension>` | Portability: `universal` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `safe` | Source tool scope: `Read, Glob, Grep`

# Native animation capability extension

Add a capability through the architecture that owns locomotion. Select clips by semantic role and gait, then author graph nodes, transitions, curves, notifies, and verification evidence together.

## Activation

- Mandatory when adding Slide, Roll, Mantle, traversal, aim sweep, or a new overlay capability.
- Trigger when a request asks for an incremental state-machine or Chooser/MotionWarping injection.
- Not applicable to a gameplay-only ability with no animation presentation.

## Principles

- Extend a real graph and preserve its return path to locomotion.
- Treat clip selection as a capability query rather than a package path.
- Keep compile, dependency, and runtime gates distinct. A static contract is not runtime evidence.

## Verification Checklist

- [ ] The requested capability has a classified clip set and deterministic pairing manifest.
- [ ] The graph contains a real state/node and connected entry/exit logic.
- [ ] Curves, markers, montages, or warp targets are authored where required.
- [ ] Generated assets use Engine-native parents and no custom runtime node.
- [ ] The verification report records all gates and unresolved evidence explicitly.

## Related

- `references/extension-protocol.md`

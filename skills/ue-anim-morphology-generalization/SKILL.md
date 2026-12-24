---
name: ue-anim-morphology-generalization
description: "Generalize animation tooling across biped, quadruped or multileg, and limbless aquatic morphology from geometry and motion. Triggers on species-agnostic rigs, semantic bones, dog/fish packs, or morphology classification. 中文触发：跨物种、双足、四足、无足鱼、骨骼泛化。"
---

> **AGY Skill Meta** — Arguments: `<morphology question>` | Portability: `universal` | Source model hint: `sonnet` | Version: `1.0.0` | Risk: `safe` | Source tool scope: `Read, Glob, Grep`

# Animation morphology generalization

Infer functional chains from parent hierarchy, reference-pose geometry, and sampled motion. Names can improve confidence but cannot be the only source of truth.

## Activation

- Mandatory when a builder must support more than one skeletal naming convention or species.
- Trigger for biped/quadruped/multileg/aquatic-limbless classification or semantic propulsion and overlay domains.
- Not applicable when a task is intentionally limited to a single authored skeleton and names are part of its public contract.

## Principles

- Derive root, body, spine, limb chains, contacts, and tail from geometry.
- Represent semantic slots as queries such as `@propulsion.limb[*].tip`, `@overlay.root`, and `@aim.head`.
- Keep the output deterministic, include confidence and notes, and preserve disagreements for review.

## Verification Checklist

- [ ] Non-standard names produce the same semantic roles as named fixtures.
- [ ] Biped, quadruped/multileg, and limbless profiles have distinct morphology labels.
- [ ] Propulsion and overlay/aim domains are present in the profile.
- [ ] Pairing manifests are deterministic under stable input ordering.
- [ ] No output contains a hard-coded `foot_l` slot.

## Related

- `references/morphology-fixtures.md`

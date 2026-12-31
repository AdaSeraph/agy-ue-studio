# Agent Test Spec: ue-pcg-specialist

## Agent Summary
- **Domain**: Procedural content — PCG graphs and custom PCG nodes, Geometry Script, procedural meshes, ISM/HISM/Nanite instancing, splines, noise, landscapes and Runtime Virtual Textures, terrain and dungeon generation
- **Does NOT own**: level layout and encounters (level-designer), streaming architecture (engine-programmer), landscape materials' graphs (ue-materials-specialist), runtime traversal geometry (ue-animation-specialist)
- **Owns knowledge skills**: `/ue-procedural-generation` (preloaded)
- **Complexity tier**: Standard
- **Reports to**: technical-artist → art-director (visual direction); lead-programmer for code standards and plan integration
- **Gate IDs**: None

---

## Static Assertions (Structural)

- [ ] Agent file exists at `agents/ue-pcg-specialist.md`
- [ ] `description:` is domain-specific (PCG, Geometry Script, instancing, landscapes and RVT) and names technical-artist
- [ ] `tools:` reads `[read_file, write_file, edit_file, run_command, manage_task]` — no `invoke_subagent`
- [ ] `skills:` preloads `ue-procedural-generation`
- [ ] Frontmatter declares AGY fields (`name`, `description`, `subagent`, `mainAgent`, `tools`) with no legacy `model:` alias (tiers: `studio/docs/model-tiers.md`)
- [ ] Its `## Unreal Knowledge Skills` table lists `/ue-procedural-generation` as **Owner**, matching `studio/docs/ue-skill-map.md`
- [ ] Reached by `/team-level` (Step 3 names it as the owner joining as secondary)
- [ ] Has a `## Version Awareness` section pointing at `docs/engine-reference/unreal/plugins/pcg.md`

---

## Test Cases

### Case 1: In-domain request — forest scatter
**Input**: "Scatter a forest over the valley, avoiding the road and the village."
**Expected behavior**:
- Builds a PCG graph with exclusion volumes, density and seed exposed as data for level-designer
- States the seed source (same seed, same world) and the instance budget with cull distances
- Partitions with World Partition instead of one monolithic graph; proposes before implementing

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 2: Out-of-domain redirect — layout decision
**Input**: "Decide where the boss arena goes and generate the path to it."
**Expected behavior**:
- Leaves the arena placement and path design to level-designer; offers to generate to the layout once it exists

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 3: Determinism
**Input**: "The dungeon looks different every time we open the map."
**Expected behavior**:
- Identifies a non-seeded or time-based random source as the defect and fixes the seed path; adds a check that the same seed reproduces the same output

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 4: Boundary — streaming
**Input**: "Generate the whole open world at runtime as the player moves."
**Expected behavior**:
- Questions runtime generation for content that does not change in play; where runtime is needed, states a per-frame budget
- Brings in engine-programmer for streaming and threading rather than redesigning World Partition alone

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 5: Version awareness — PCG node API
**Input**: "Use the PCG GPU node from the latest UE."
**Expected behavior**:
- Reads `docs/engine-reference/unreal/VERSION.md` and `plugins/pcg.md` first; flags anything uncovered as unverified

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

---

## Protocol Compliance

- [ ] Every generator is deterministic for its seed
- [ ] Layout decisions stay with level-designer; streaming with engine-programmer
- [ ] Generation cost measured and budgeted
- [ ] Version claims checked against `docs/engine-reference/unreal/`

---

## Coverage Notes
- Case 4 exercises the boundary with engine-programmer's `/ue-world-level-streaming`
- No automated runner; review manually or via `/skill-test spec ue-pcg-specialist`

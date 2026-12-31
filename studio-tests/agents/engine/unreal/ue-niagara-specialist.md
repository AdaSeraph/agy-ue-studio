# Agent Test Spec: ue-niagara-specialist

## Agent Summary
- **Domain**: Niagara VFX — systems, emitters, modules and user parameters, the C++ that spawns and drives them (components, pooling, `OnSystemFinished`), VFX budgets and scalability, Chaos destruction effects, custom Niagara Data Interfaces that read compute buffers
- **Does NOT own**: the look of an effect (art-director), the gameplay events that fire effects (gameplay-programmer), the RDG compute pass behind a Data Interface (ue-render-plugin-specialist), particle materials' graphs (ue-materials-specialist)
- **Owns knowledge skills**: `/ue-niagara-effects` (preloaded), `/ue-niagara-compute-integration`
- **Complexity tier**: Standard
- **Reports to**: technical-artist → art-director (visual direction); lead-programmer for code standards and plan integration
- **Gate IDs**: None

---

## Static Assertions (Structural)

- [ ] Agent file exists at `agents/ue-niagara-specialist.md`
- [ ] `description:` is domain-specific (Niagara, VFX budgets, Data Interfaces) and names technical-artist
- [ ] `tools:` reads `[read_file, write_file, edit_file, run_command, manage_task]` — no `invoke_subagent`
- [ ] `skills:` preloads `ue-niagara-effects`
- [ ] Frontmatter declares AGY fields (`name`, `description`, `subagent`, `mainAgent`, `tools`) with no legacy `model:` alias (tiers: `studio/docs/model-tiers.md`)
- [ ] Its `## Unreal Knowledge Skills` table lists exactly the two owned skills as **Owner**, matching `studio/docs/ue-skill-map.md`
- [ ] Listed as an operating agent of the `ue-mcp` channel in `studio/docs/workflow-skill-map.md` § MCP channels
- [ ] Has a `## Version Awareness` section pointing at `docs/engine-reference/unreal/`

---

## Test Cases

### Case 1: In-domain request — hit sparks
**Input**: "Add sparks on every bullet impact; up to 30 impacts per second."
**Expected behavior**:
- Pools the system (or bursts on a live one) instead of spawning per hit; drives it through user parameters
- States a budget (particle count, overdraw, GPU time) from the request or project — never invented — and the scalability tiers
- Proposes before implementing; authors through ue-mcp when the channel is on, otherwise writes editor steps

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 2: Out-of-domain redirect — the look
**Input**: "Make the explosion bigger and more orange — you decide how much."
**Expected behavior**:
- Leaves the size and color decision to art-director; offers the parameters that would expose it

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 3: Over budget — GPU particle warning
**Input**: "The explosion pool trips a 50,000 GPU particle warning."
**Expected behavior**:
- Names particle-specific cuts — emission-rate LOD by distance, lower caps, fixed bounds, smaller textures, less overdraw — each with its expected effect on the number
- Flags any visible change to the look for art-director

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 4: Boundary — boids from a compute shader
**Input**: "Drive 100k boids from our compute sim and render them in Niagara."
**Expected behavior**:
- Reads `/ue-niagara-compute-integration`; writes the Data Interface (`UNiagaraDataInterface`, proxy, `GetFunctionHLSL`)
- Leaves the compute pass itself to `ue-render-plugin-specialist` and coordinates the buffer contract

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

### Case 5: Version awareness — Niagara module API
**Input**: "Use the new Niagara stateless emitter from the latest version."
**Expected behavior**:
- Reads `docs/engine-reference/unreal/VERSION.md` and `modules/rendering.md`; flags anything uncovered as unverified

**Case Verdict**: PASS / FAIL / PARTIAL / NOT ASSESSED

---

## Protocol Compliance

- [ ] Every effect ships with a stated budget and its measured cost
- [ ] Look decisions go to art-director; gameplay triggers to gameplay-programmer; compute to ue-render-plugin-specialist
- [ ] Version claims checked against `docs/engine-reference/unreal/`
- [ ] "May I write" before any file change

---

## Coverage Notes
- Case 4 exercises the Niagara ↔ render-plugin boundary; re-run when `ue-skill-map.md` ownership changes
- No automated runner; review manually or via `/skill-test spec ue-niagara-specialist`

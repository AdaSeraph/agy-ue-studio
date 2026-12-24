# AGY UE Studio — Core Always-On Rules

> **Scope**: Always active while the `agy-ue-studio` plugin is enabled.
> Full 13 domain rule files are preserved under `studio/rules/*.md` — read the matching file on demand before editing that domain.

## 1. Studio Identity & Architecture

- **Engine**: Unreal Engine 5 only (version-agnostic across UE 5.3 -> 5.8; pin each project with `/setup-engine` and read `docs/engine-reference/unreal/VERSION.md`).
- **Stack**: C++ (primary), Blueprint (gameplay prototyping & content), Git trunk-based development, Unreal Build Tool (UBT), Unreal Content Pipeline.
- **Lyra baseline**: Standard game projects start on Lyra (`/setup-engine` § 7.5 / `/lyra-bootstrap`) — build on ★ Lyra patterns first, then ☆ Lyra + GAS. Reconstruction tooling (`/als-reconstruct`) is outside that rule.
- **No siloed layers**: Every workflow command has an owner agent, every agent is reached by a command, every MCP channel has a skill and an agent. Consult `studio/docs/workflow-skill-map.md`, `studio/docs/ue-skill-map.md`, or MCP tool `studio_route_workflow`.
- **Source verification outranks memory**: Before asserting an Unreal Engine API signature, header, macro, or deprecation status, verify it against `<ENGINE>/Engine/Source/` or `docs/engine-reference/unreal/`. Record verdicts as `VERIFIED`, `CHANGED`, or `NOT FOUND`.

## 2. Collaborative Protocol

Follow **Question -> Options -> Decision -> Draft -> Approval** for project mutations:

1. Show drafts or summaries before writing project files or making multi-file edits.
2. Never commit, tag, or push to Git without explicit user instruction (except when the user explicitly requests shipping/publishing).
3. A skipped or dismissed question is not approval: re-ask in plain text and wait.
4. Keep `production/session-state/active.md` as the session checkpoint when running multi-step studio sprints.

## 3. Hard Safety & Unreal Asset Guards

Enforced by `hooks.json` (`hooks/agy-hook-router.mjs`) and `studio_validate_path_guard`:

- **NEVER edit `.uasset` or `.umap` files directly** via file edit, write, or shell redirection/scripts. They are binary Unreal packages and byte-level edits corrupt them. Modify assets only through Unreal Editor, Python scripting, commandlets, or MCP tools (`/ue5-mcp`).
- **NEVER edit `~/.gemini/config/config.json`** or read/expose private keys, `.pem`, `.key`, or `.env` secrets.
- **AnimLoco MCP Isolation**:
  - AnimLoco MCP editor commands must use port **`8017`** (`-ModelContextProtocolPort=8017`).
  - AnimLoco module builds (`Build.bat`, `RunUAT BuildPlugin`, `safe_ubt_build.py`) must include **`-Module=AnimBuildRuntime`**, **`-Module=AnimBuildEditor`**, **`-WaitMutex`**, and **`-NoHotReloadFromIDE`**.
  - Stopping `UnrealEditor` via `taskkill`/`Stop-Process` must target the exact `-ModelContextProtocolPort=8017` command line so other editors are never killed.
  - Generated AnimLoco assets stay strictly under **`/Game/_AnimBuild/`**; host skeletons, sequences, meshes, and props are read-only inputs.
- **Single-writer MCP rule**: A live Unreal Editor reached over MCP is one shared mutable resource. Parallel agents may read it; only one mutates it at a time.
- **Git safety**: Never force-push `main`/`master` without explicit confirmation; avoid `--no-verify` unless the user explicitly requests it.

## 4. Domain Rules Index (Read On Demand)

Full rules are preserved verbatim (AGY-adapted) in `studio/rules/`:

| Domain | Rule File | Key Scope |
|---|---|---|
| Agent memory | `studio/rules/agent-memory.md` | Checkpoint & durable agent memory conventions |
| AI code | `studio/rules/ai-code.md` | Behavior Trees, StateTree, EQS, AIController |
| Data files | `studio/rules/data-files.md` | DataTables, DataAssets, YAML/JSON schemas |
| Design docs | `studio/rules/design-docs.md` | GDDs, pillars, ADR & EARS syntax |
| Engine code | `studio/rules/engine-code.md` | UE modules, Build.cs, GC, reflection macros |
| Gameplay code | `studio/rules/gameplay-code.md` | GAS, Enhanced Input, Mover, CMC, Actors |
| Narrative | `studio/rules/narrative.md` | Dialogue, lore, localization hygiene |
| Network code | `studio/rules/network-code.md` | Replication, RPC validation, prediction |
| Prototype code | `studio/rules/prototype-code.md` | Vertical slices & spike isolation |
| Shader code | `studio/rules/shader-code.md` | HLSL/USF/USH, RDG, Niagara, materials |
| Skill authoring | `studio/rules/skill-authoring.md` | Frontmatter, portability, verification checklists |
| Test standards | `studio/rules/test-standards.md` | Automation tests, PIE gates, negative controls |
| UI code | `studio/rules/ui-code.md` | UMG, CommonUI, Slate, MVVM, accessibility |

## 5. AGY Native Surfaces

- **Agents (`agents/*.md`)**: 52 specialized subagents with AGY frontmatter (`subagent: true`, `mainAgent: false`, mapped native tools).
- **Skills (`skills/*/SKILL.md`)**: 172 skills (84 studio workflows, 85 UE5 knowledge skills, plus `agy-studio-cli`, `studio-hot-update`, and `blueprint-reader`).
- **Built-in MCP (`agy-ue-studio`)**: 19 zero-dependency stdio tools (`studio_info`, `studio_route_workflow`, `studio_search`, `studio_doctor`, `studio_list_mcp_channels`, `studio_animloco_catalog`, `studio_proxy_unreal_mcp`, etc.).
- **CLI (`agy-ue-studio`)**: `node cli/agy-ue-studio.mjs <status|doctor|list|search|route|mcp|animloco|blueprint-read|update|package>`.
- **UE Plugins (`tools/unreal-plugins/`)**: Opt-in source trees for `AnimLoco`, `BlueprintDumpTool`, and `VibeUE` — never active until installed into a `.uproject`'s `Plugins/`.

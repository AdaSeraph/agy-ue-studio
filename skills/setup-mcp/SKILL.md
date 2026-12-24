---
name: setup-mcp
description: "Install or check the studio's Unreal MCP channels from inside Claude Code: picks the set for the pinned engine, shows the plan, installs after one approval. Triggers on set up MCP, install MCP, connect Claude to the editor, MCP status. 中文触发：安装 MCP/配置 MCP/连接编辑器/MCP 状态/一键装 MCP。"
---

> **AGY Skill Meta** — Arguments: `[status | install [--with-anim-dump] [--ue 5.N] | <channel> | remove <channel>]` | Portability: `studio` | Source model hint: `sonnet` | Source tool scope: `Read, Glob, Grep, AskUserQuestion, Agent, Bash(bash tools/mcp/setup-mcp.sh *), Bash(bash tools/mcp/install-studio-mcp.sh *), Bash(bash tools/mcp/tests/test-setup-mcp.sh)`

# /setup-mcp — install the studio's MCP channels

The in-session front end of `tools/mcp/setup-mcp.sh` and its one-command form
`tools/mcp/install-studio-mcp.sh`. The script does the work and asks before every write; this
command reads the project, shows the user the script's own dry-run plan, takes **one** approval
for that plan, then runs it with `--yes`. It never edits a project file itself.

Channels (rows in `studio/docs/workflow-skill-map.md` § MCP channels):

| Channel | What it installs | Engine |
|---|---|---|
| `epic` | Epic's `ModelContextProtocol` server: plugins, auto-start, `.mcp.json` entry | 5.8+ |
| `ue-mcp` | ue-mcp, pinned, feedback off | 5.4–5.8 |
| `vibeue` | VibeUE toolsets on Epic's server (after `epic`) | 5.8+ |
| `blueprint-dump` | BlueprintDumpTool (`DumpAnimBP`, `DumpBP`) | 5.4–5.8 |
| `anim-dump` | chongdashu/unreal-mcp pinned + the studio's dump tools (after `blueprint-dump`; needs git, uv) | 5.4–5.8, UNTESTED until its smoke check |

`install` picks: **5.8+ → epic, vibeue, blueprint-dump**; **5.4–5.7 → ue-mcp, blueprint-dump**;
`--with-anim-dump` appends anim-dump.

## Phase 0: Parse arguments

| Invocation | Mode |
|---|---|
| `/setup-mcp` or `/setup-mcp status` | **Status only** — Phase 1, then stop |
| `/setup-mcp install [flags]` | **Install the per-engine set** — `install-studio-mcp.sh [flags]` |
| `/setup-mcp <channel> [flags]` | **One channel** — `setup-mcp.sh <channel> [flags]` |
| `/setup-mcp remove <channel>` | **Remove** — `setup-mcp.sh remove <channel>` |

Accepted flags, passed through unchanged: `--with-anim-dump`, `--channels a,b`, `--ue 5.N`,
`--port <n>`, `--proxy`, `--engine <root>`, `--version <x.y.z>`, `--host-dir <dir>`,
`--project <path>`. Anything else, or a channel not in the table, prints this usage and stops.
**Never pass `--yes` from the arguments**: only Phase 3's approval adds it.

## Phase 1: Status (read-only)

Run `bash tools/mcp/setup-mcp.sh status` and show its output. Read from it:

- **No `.uproject`** → stop: "No Unreal project yet — run `/setup-engine` first." Result
  `NOT ASSESSED (no project)`.
- **`node: not found`** → stop: install Node 20+ first. Result `NOT ASSESSED (no Node.js)`.
- **`engine: unknown`** and mode is `install` without `--ue` → ask the user which 5.N the project
  uses (a source build has no version in its `.uproject`); do not guess one.
- An **editor running** warning in the later plan means plugin changes load only after a restart;
  say so before asking.

Status mode ends here with `Result: STATUS — nothing changed.`

## Phase 2: Plan (dry run)

Run the chosen command with `--dry-run` and show the output **unabridged** — it names every file
the real run would write (`.uproject`, `Saved/Config/...ini`, `.mcp.json`, `Plugins/...`, and for
anim-dump the clone in `.studio-mcp/`). Then summarise in one table: channel → files → network
needed (ue-mcp: npm; anim-dump: GitHub clone).

If the dry run's summary says `would not complete` for a channel, or exits 2, show why and stop
before Phase 3: the real run would fail the same way.

## Phase 3: Approval

Ask once with `ask_question`:

- `[A] Install as planned` — the plan from Phase 2, exactly
- `[B] Cancel — change nothing`

A skipped or dismissed question is not an answer (rules/AGENTS.md): act on nothing, re-ask in plain
text and wait. On `[B]`, end with `Result: CANCELLED — nothing changed.`

## Phase 4: Run

Run the same command as Phase 2 with `--yes` in place of `--dry-run`, and nothing else changed.
Show the output. Do not retry a failed step automatically; a re-run is the user's decision.

## Phase 5: Report

Quote the script's last `Result:` line verbatim, then the verdict:

| Script result | Verdict |
|---|---|
| `Result: DONE` (all channels) | **DONE** |
| `Result: PARTLY DONE` / a channel `NOT DONE or PARTLY DONE` | **PARTLY DONE** — name each skipped or failed step |
| `Result: NOT DONE` | **NOT DONE** — name each failure |
| no `Result:` line, or the script did not run | **NOT ASSESSED** — say what stopped it |

Then the steps the script cannot do, in order:

1. Build the editor target — `/ue-build` (the plugins compile there).
2. Restart the editor; restart Claude Code or run `/mcp` and approve each new server.
3. One read-only call per server: Epic `list_toolsets`; ue-mcp `project(get_status)`; anim-dump
   `dump_anim_bp` on one AnimBP and `tools/anim-dump/INSTALL.md` step 6 — until that passes,
   anim-dump is **UNTESTED**.
4. Record the channels and their state in `production/session-state/active.md`.

`.mcp.json` and `.studio-mcp/` are gitignored; `Plugins/...` and the `.uproject` entries are
project files — the script's `status` lists them under *git*; committing them is the user's call.

## Agent handoff

**Owner: `tools-programmer`** — routing authority `studio/docs/workflow-skill-map.md`.

This command runs in the session that invoked it. When the install ends `DONE` or
`PARTLY DONE`, offer once:

> "Hand this to `tools-programmer` to build, connect and smoke-check the new channels?"

On yes, spawn `tools-programmer` via `invoke_subagent` with the script output and the Phase 5 steps. On
no, or for status / cancel / remove, end without spawning. Inside an agent that has no `Agent`
tool, end the report with `Next: tools-programmer — build, connect and smoke-check the channels`
instead. Either way the report's last line names what happened:
`Handoff: tools-programmer spawned | declined | named | not needed`.

## Collaborative Protocol

1. **Read first** — status and the dry run before any question
2. **One approval for one plan** — the plan shown is the plan run; a changed flag means a new
   dry run and a new approval
3. **`--yes` only after `[A]`** — it is the script's approval switch, and it comes from the user
4. **No hand edits** — if the script cannot do a step, report it; do not edit the `.uproject`,
   the ini or `.mcp.json` yourself
5. **Nothing goes upstream** — the anim-dump clone is local; never push or open issues against it
   (coordination rule 7)

## Verification Checklist

- [ ] Status ran before any plan; a missing project or Node stopped the run as NOT ASSESSED
- [ ] The dry-run output was shown in full before the approval question
- [ ] `--yes` was passed only after `[A]`, on exactly the planned command
- [ ] The report quotes the script's `Result:` line and maps it to one verdict
- [ ] anim-dump, if installed, is reported UNTESTED until INSTALL.md step 6 passes
- [ ] The last line is the `Handoff:` line

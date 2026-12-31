#!/usr/bin/env bash
# compat-inventory.sh — inventory AGY runtime surface and detect legacy/portability constructs.
#
# OBSERVATIONS, NEVER VERDICTS (AGENTS.md, "Helpers emit observations").
# Scans AGY-native paths (skills/, agents/, rules/AGENTS.md, studio/rules/, studio/docs/,
# hooks/, hooks.json, mcp_config.json) and reports mechanism usage and any legacy
# constructs that would hurt portability. Always exits 0 once it has run.
#
# Usage: bash scripts/studio/compat-inventory.sh [--skill <name> | --agent <name>] [project-root]

set -u

SKILL_FILTER=""
AGENT_FILTER=""
ROOT_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --skill|--agent)
      [ $# -ge 2 ] || { echo "compat-inventory: $1 needs a value" >&2; exit 2; }
      if [ "$1" = "--skill" ]; then SKILL_FILTER="$2"; else AGENT_FILTER="$2"; fi
      shift 2 ;;
    --skill=*) SKILL_FILTER="${1#--skill=}"; shift ;;
    --agent=*) AGENT_FILTER="${1#--agent=}"; shift ;;
    -h|--help) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) ROOT_ARG="$1"; shift ;;
  esac
done

if [ -n "$SKILL_FILTER" ] && [ -n "$AGENT_FILTER" ]; then
  echo "compat-inventory: give --skill or --agent, not both" >&2
  exit 2
fi

if [ -n "$ROOT_ARG" ]; then
  ROOT="$ROOT_ARG"
else
  cd "$(dirname "$0")/../.." || { echo "compat-inventory: cannot reach repo root" >&2; exit 1; }
  ROOT="$(pwd -W 2>/dev/null || pwd)"
fi

if [ ! -d "$ROOT/skills" ] && [ ! -d "$ROOT/agents" ]; then
  echo "compat-inventory: neither skills/ nor agents/ found under $ROOT" >&2
  exit 1
fi

PYBIN=""
for candidate in python3 python py; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info[0] == 3 else 1)' >/dev/null 2>&1; then
      PYBIN="$candidate"; break
    fi
  fi
done
if [ -z "$PYBIN" ]; then
  echo "compat-inventory: no python 3 interpreter found" >&2
  exit 1
fi

"$PYBIN" - "$ROOT" "$SKILL_FILTER" "$AGENT_FILTER" <<'PYEOF'
import collections
import json
import os
import re
import sys

root, skill_filter, agent_filter = sys.argv[1], sys.argv[2], sys.argv[3]

def md_files(d):
    out = []
    if not os.path.isdir(d):
        return out
    for dp, dns, fns in os.walk(d):
        dns[:] = sorted(x for x in dns if x not in ("node_modules", "__pycache__", ".git"))
        for fn in sorted(fns):
            if fn.endswith(".md"):
                out.append(os.path.join(dp, fn))
    return out

def rel(p):
    return os.path.relpath(p, root).replace("\\", "/")

skill_dir = os.path.join(root, "skills")
agent_dir = os.path.join(root, "agents")
rules_dir = os.path.join(root, "studio", "rules")
docs_dir = os.path.join(root, "studio", "docs")
hooks_dir = os.path.join(root, "hooks")

skills = sorted(d for d in os.listdir(skill_dir) if os.path.isfile(os.path.join(skill_dir, d, "SKILL.md"))) if os.path.isdir(skill_dir) else []
agents = sorted(fn[:-3] for fn in os.listdir(agent_dir) if fn.endswith(".md")) if os.path.isdir(agent_dir) else []

skill_files = []
if agent_filter:
    target_agent = os.path.join(agent_dir, agent_filter + ".md")
    if not os.path.isfile(target_agent):
        print(f"NOT FOUND: agent {agent_filter} is not a file in agents/")
        sys.exit(0)
    files_to_scan = [target_agent]
elif skill_filter:
    sd = os.path.join(skill_dir, skill_filter)
    if not os.path.isdir(sd):
        print(f"NOT FOUND: skill {skill_filter} is not a folder in skills/")
        sys.exit(0)
    skill_files = md_files(sd)
    files_to_scan = list(skill_files)
else:
    skill_files = md_files(skill_dir)
    agent_files = [os.path.join(agent_dir, a + ".md") for a in agents]
    inst_files = [p for p in (os.path.join(root, "AGENTS.md"), os.path.join(root, "rules", "AGENTS.md")) if os.path.isfile(p)]
    rule_files = md_files(rules_dir)
    doc_files = md_files(docs_dir)
    hook_files = [os.path.join(hooks_dir, "agy-hook-router.mjs")] if os.path.isfile(os.path.join(hooks_dir, "agy-hook-router.mjs")) else []
    cfg_files = [p for p in (os.path.join(root, "hooks.json"), os.path.join(root, "mcp_config.json")) if os.path.isfile(p)]
    files_to_scan = skill_files + agent_files + inst_files + rule_files + doc_files + hook_files + cfg_files

PATTERNS = [
    ("agy-tools", "invoke_subagent", re.compile(r"\binvoke_subagent\b")),
    ("agy-tools", "ask_question", re.compile(r"\bask_question\b")),
    ("agy-tools", "search_web", re.compile(r"\bsearch_web\b")),
    ("agy-tools", "read_url_content", re.compile(r"\bread_url_content\b")),
    ("agy-paths", "rules/AGENTS.md", re.compile(r"\brules/AGENTS\.md\b")),
    ("agy-paths", "cli/agy-ue-studio.mjs", re.compile(r"cli/agy-ue-studio\.mjs")),
    ("agy-paths", "scripts/studio/", re.compile(r"scripts/studio/")),
    ("agy-paths", "studio/config-schema.json", re.compile(r"studio/config-schema\.json")),
    ("legacy", "dot-legacy-dir", re.compile(r"\.cl" + r"aude(?:/|\\|\b)")),
    ("legacy", "legacy-instruction-file", re.compile(r"\bCL" + r"AUDE(?:\.local)?\.md\b")),
    ("legacy", "legacy-env-var", re.compile(r"\bCL" + r"AUDE_[A-Z_]+")),
    ("legacy", "legacy-inline-shell", re.compile(r"!" + r"`[^`\n]+`")),
    ("legacy", "legacy-subagent-key", re.compile(r"\bsubagent_" + r"type\b")),
    ("legacy", "legacy-tool-name", re.compile(r"\b(?:AskUser" + r"Question|Todo" + r"Write|Web" + r"Search|Web" + r"Fetch|Notebook" + r"Edit)\b")),
]

counts = collections.defaultdict(lambda: [0, set()])
hits = []
files_with_hits = set()
total_hit_lines = 0

for path in files_to_scan:
    if not os.path.isfile(path):
        continue
    raw = open(path, "rb").read()
    if b"\x00" in raw[:4096]:
        continue
    rp = rel(path)
    lines = raw.decode("utf-8", errors="replace").splitlines()
    for ln, line in enumerate(lines, 1):
        line_hit = False
        for feat, name, pat in PATTERNS:
            if pat.search(line):
                counts[(feat, name)][0] += 1
                counts[(feat, name)][1].add(rp)
                hits.append((feat, name, rp, ln))
                line_hit = True
        if line_hit:
            total_hit_lines += 1
            files_with_hits.add(rp)

print(f"ROOT: {root}")
print(f"FILES: skills={len(skills)} skill_files={len(skill_files)} agents={len(agents)} scanned={len(files_to_scan)}")
print(f"FOUND_LINES: {total_hit_lines} in {len(files_with_hits)} of {len(files_to_scan)} files read")
for feat, name, _ in PATTERNS:
    h, fs = counts[(feat, name)]
    print(f"COUNT: {feat} {name} files={len(fs)} hits={h}")
if skill_filter or agent_filter:
    for feat, name, rp, ln in hits:
        print(f"FOUND: {feat} {name} {rp}:{ln}")
PYEOF

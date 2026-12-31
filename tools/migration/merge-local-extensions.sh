#!/usr/bin/env bash
#
# merge-local-extensions.sh — bring a project's LOCAL additions (skills, legacy
# commands, agents, rules, reference files) into this AGY UE Studio tree.
#
# WHY THIS EXISTS
#
# A project forked from an older studio template (e.g. E:/Projects/MyGame) carries
# things the framework never shipped: its own skills, legacy `commands/*.md`
# slash commands, agents, rules, and the reference files some imported `/ue-*`
# skills point at. Copying the new framework over such a project silently drops
# them; copying the old directory back over the new one silently reverts the
# upgrade. This script does neither: it classifies every item, copies ONLY what
# the framework does not already have, and writes a report naming every
# decision it could not make for you.
#
# OBSERVATIONS, NEVER VERDICTS (AGENTS.md § Context Management). It never
# overwrites a file, never deletes one, and always exits 0 after a run. Anything
# that needs judgement — a locally modified upstream file, a command whose name
# collides with a skill — is REPORTED, not resolved.
#
# USAGE (run from the root of the upgraded tree, in Git Bash on Windows):
#
#   bash tools/migration/merge-local-extensions.sh --from <old>            # dry run: report only
#   bash tools/migration/merge-local-extensions.sh --from <old> --apply    # copy local-only items
#
#   <old> is the old project root, its config directory (or set LEGACY_CONFIG_DIR),
#   or a backup directory holding skills/, agents/, rules/, or commands/
#
#   --report <path>   where to write the report
#                     (default: production/migration/local-extensions-report.md)
#
# After --apply, integrate each copied skill into dispatch with the checklist
# in studio/docs/ue-skill-map.md § "Adding a new Unreal knowledge skill".

set -u
export LC_ALL=C

FROM=""
APPLY=0
REPORT="production/migration/local-extensions-report.md"

while [ $# -gt 0 ]; do
  case "$1" in
    --from)   FROM="${2:-}"; shift 2 ;;
    --apply)  APPLY=1; shift ;;
    --report) REPORT="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

if [ -z "$FROM" ]; then
  echo "usage: $0 --from <old project root or backup dir> [--apply] [--report <path>]" >&2
  exit 2
fi

# Normalise Windows paths (E:\Projects\x -> /e/Projects/x) for Git Bash.
case "$FROM" in
  [A-Za-z]:\\*|[A-Za-z]:/*)
    drive=$(printf '%s' "$FROM" | cut -c1 | tr 'A-Z' 'a-z')
    rest=$(printf '%s' "$FROM" | cut -c3- | tr '\\' '/')
    FROM="/$drive$rest" ;;
esac

if [ -n "${LEGACY_CONFIG_DIR:-}" ] && [ -d "$FROM/$LEGACY_CONFIG_DIR" ]; then
  OLD_ROOT="$FROM"; OLD="$FROM/$LEGACY_CONFIG_DIR"
elif [ -d "$FROM/skills" ] || [ -d "$FROM/agents" ] || [ -d "$FROM/commands" ]; then
  OLD_ROOT="$FROM"; OLD="$FROM"
else
  echo "no skills/, agents/, or commands/ found under: $FROM (set LEGACY_CONFIG_DIR if nested)" >&2
  exit 2
fi

if [ ! -f "studio/docs/ue-skill-map.md" ]; then
  echo "run this from the root of the upgraded AGY UE Studio tree" >&2
  exit 2
fi

NEW="."

# Items upstream shipped once and has since retired. This is the one ENUMERATED
# set in the script: history cannot be derived from the current tree. Extend it
# when a future release retires something. Everything else is derived.
# (ue-rendering-specialist: folded into technical-artist, which owns the render
# pipeline in this edition.)
RETIRED_SKILLS="create-epics-stories design-systems"
RETIRED_AGENTS="godot-specialist godot-gdscript-specialist godot-csharp-specialist godot-shader-specialist godot-gdextension-specialist unity-specialist unity-ui-specialist unity-shader-specialist unity-dots-specialist unity-addressables-specialist ue-rendering-specialist"

is_in() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }

# Derived from the tree: what the imported /ue-* skills say is missing.
EXPECTED_SKILLS=$(grep -rhoE 'ue-[a-z0-9-]+[`*]{0,2} \*\(not in this studio' "$NEW/skills"/ue-*/SKILL.md 2>/dev/null \
  | sed -E 's/[`*]{0,2} \*\(not in this studio//' | sort -u | tr '\n' ' ')
EXPECTED_SKILLS="$EXPECTED_SKILLS $(grep -oE 'Also expected but absent: `[a-z0-9-]+`' "studio/docs/ue-skill-map.md" | sed -E 's/.*`([a-z0-9-]+)`/\1/' | tr '\n' ' ')"

mkdir -p "$(dirname "$REPORT")"
TMP="$REPORT.tmp"
: > "$TMP"
out() { printf '%s\n' "$*" >> "$TMP"; }

COPIED=0; PLANNED=0; SAME=0; DIFFERS=0; RETIRED=0; CONFLICT=0; GAPFILL=0

copy_new() {  # copy_new <src> <dst>  — never overwrites
  if [ -e "$2" ]; then return 1; fi
  if [ "$APPLY" = 1 ]; then
    mkdir -p "$(dirname "$2")" && cp -R "$1" "$2" && COPIED=$((COPIED+1))
  else
    PLANNED=$((PLANNED+1))
  fi
  return 0
}

MODE_WORD="would copy"; [ "$APPLY" = 1 ] && MODE_WORD="copied"

HEAD="# Local extensions merge report

- From: \`$OLD\`
- Into: \`$(pwd)\`
- Mode: $([ "$APPLY" = 1 ] && echo '**apply** (local-only items copied; nothing overwritten)' || echo '**dry run** (nothing copied — re-run with `--apply`)')
- Date: $(date +%Y-%m-%d)

Observations only. Every row names what was found and what was (or would be)
done; rows marked **decide** need a person.
"

# ---------------------------------------------------------------- skills ----
out "## Skills (\`skills/\`)"
out ""
out "| Skill | Status | Action |"
out "|---|---|---|"
if [ -d "$OLD/skills" ]; then
  for d in "$OLD/skills"/*/; do
    d=${d%/}
    [ -f "$d/SKILL.md" ] || continue
    name=$(basename "$d")
    if [ -d "$NEW/skills/$name" ]; then
      if diff -rq "$d" "$NEW/skills/$name" >/dev/null 2>&1; then
        SAME=$((SAME+1)); out "| \`$name\` | identical to the framework | none |"
      else
        # Fill gaps: files the old copy has that the new one lacks (e.g. references/*.md).
        filled=""
        while IFS= read -r f; do
          rel=${f#"$d/"}
          if [ ! -e "$NEW/skills/$name/$rel" ]; then
            copy_new "$f" "$NEW/skills/$name/$rel" && { filled="$filled \`$rel\`"; GAPFILL=$((GAPFILL+1)); }
          fi
        done < <(find "$d" -type f)
        DIFFERS=$((DIFFERS+1))
        note="**decide** — framework version kept; review local edits with \`diff -u $NEW/skills/$name/SKILL.md $d/SKILL.md\`"
        [ -n "$filled" ] && note="$note; $MODE_WORD missing files:$filled (then remove the matching *(not shipped …)* markers)"
        out "| \`$name\` | differs from the framework | $note |"
      fi
    elif is_in "$name" "$RETIRED_SKILLS"; then
      RETIRED=$((RETIRED+1)); out "| \`$name\` | retired upstream | not copied — superseded in this release |"
    else
      tag="local-only"
      is_in "$name" "$EXPECTED_SKILLS" && tag="local-only — **expected** (an imported /ue-* skill points at it)"
      if copy_new "$d" "$NEW/skills/$name"; then
        out "| \`$name\` | $tag | $MODE_WORD → \`$NEW/skills/$name/\`; **integrate**: ue-skill-map.md checklist |"
      fi
    fi
  done
else
  out "| — | no \`skills/\` directory in the old tree | NOT CHECKED |"
fi
out ""

# Expected skills the old tree did NOT have either.
missing_expected=""
for s in $EXPECTED_SKILLS; do
  [ -d "$NEW/skills/$s" ] || [ -d "$OLD/skills/$s" ] || missing_expected="$missing_expected \`$s\`"
done
if [ -n "$missing_expected" ]; then
  out "> **Still missing after this merge:**$missing_expected — the imported"
  out "> skills point at them, and neither tree has them. Their pointers stay marked"
  out "> *(not in this studio …)*."
  out ""
fi

# ------------------------------------------------------- legacy commands ----
out "## Legacy commands (\`commands/\`) → skills"
out ""
out "AGY serves slash commands from \`skills/<name>/SKILL.md\`."
out "Each legacy command becomes a skill; nested \`commands/a/b.md\` becomes \`a-b\`."
out ""
out "| Command | Skill | Action |"
out "|---|---|---|"
if [ -d "$OLD/commands" ]; then
  while IFS= read -r f; do
    rel=${f#"$OLD/commands/"}
    name=$(printf '%s' "${rel%.md}" | tr '/' '-')
    if grep -qF "Converted from legacy commands/$rel " "$NEW/skills/$name/SKILL.md" 2>/dev/null; then
      out "| \`/${rel%.md}\` | \`$name\` | already converted by an earlier run — none |"
      continue
    fi
    if [ -e "$NEW/skills/$name" ]; then
      CONFLICT=$((CONFLICT+1))
      out "| \`/${rel%.md}\` | \`$name\` | **decide** — a skill with this name already exists; not converted |"
      continue
    fi
    fm=""; body="$(cat "$f")"
    if head -1 "$f" | grep -q '^---[[:space:]]*$'; then
      fm=$(awk 'NR==1{next} /^---[[:space:]]*$/{exit} {print}' "$f")
      body=$(awk 'BEGIN{n=0} /^---[[:space:]]*$/ && n<2 {n++; next} n>=2 {print}' "$f")
    fi
    get() { printf '%s\n' "$fm" | grep -m1 -E "^$1:" | sed -E "s/^$1:[[:space:]]*//"; }
    desc=$(get description)
    [ -z "$desc" ] && desc="\"$(printf '%s\n' "$body" | grep -m1 -vE '^[[:space:]]*(#|$)' | cut -c1-200 | sed 's/"/'"'"'/g')\""
    if [ "$APPLY" = 1 ]; then
      mkdir -p "$NEW/skills/$name"
      {
        echo "---"
        echo "name: $name"
        echo "description: $desc"
        echo "---"
        echo ""
        echo "<!-- Converted from legacy commands/$rel by tools/migration/merge-local-extensions.sh. -->"
        echo ""
        printf '%s\n' "$body"
      } > "$NEW/skills/$name/SKILL.md"
      COPIED=$((COPIED+1))
    else
      PLANNED=$((PLANNED+1))
    fi
    out "| \`/${rel%.md}\` | \`$name\` | $MODE_WORD as \`$NEW/skills/$name/SKILL.md\`; **integrate**: assign an owner, add phases/verdict or \`category: knowledge\` |"
  done < <(find "$OLD/commands" -type f -name '*.md' | sort)
else
  out "| — | — | no \`commands/\` directory in the old tree |"
fi
out ""

# ------------------------------------------------- agents, rules, hooks ----
section() {  # section <kind> <ext> <retired-list>
  kind="$1"; ext="$2"; retired="$3"
  out "## ${kind^} (\`$kind/\`)"
  out ""
  out "| Item | Status | Action |"
  out "|---|---|---|"
  if [ ! -d "$OLD/$kind" ]; then out "| — | no \`$kind/\` directory in the old tree | NOT CHECKED |"; out ""; return; fi
  found=0
  for f in "$OLD/$kind"/*"$ext"; do
    [ -f "$f" ] || continue; found=1
    base=$(basename "$f"); name=${base%"$ext"}
    dst_dir="$NEW/$kind"; [ "$kind" = rules ] && dst_dir="$NEW/studio/rules"
    if [ -f "$dst_dir/$base" ]; then
      if cmp -s "$f" "$dst_dir/$base"; then SAME=$((SAME+1)); out "| \`$base\` | identical | none |"
      else DIFFERS=$((DIFFERS+1)); out "| \`$base\` | differs from the framework | **decide** — framework version kept; \`diff -u $dst_dir/$base $f\` |"; fi
    elif [ -n "$retired" ] && is_in "$name" "$retired"; then
      RETIRED=$((RETIRED+1)); out "| \`$base\` | retired upstream (Unreal-only studio) | not copied |"
    elif [ "$kind" = hooks ]; then
      copy_new "$f" "$dst_dir/$base" && out "| \`$base\` | local-only | $MODE_WORD; **decide** — inert until wired in \`hooks.json\` |"
    else
      copy_new "$f" "$dst_dir/$base" && out "| \`$base\` | local-only | $MODE_WORD; **integrate** — place it in the hierarchy (agent-roster.md / rules-reference.md) |"
    fi
  done
  [ "$found" = 0 ] && out "| — | none found | — |"
  out ""
}
section agents .md "$RETIRED_AGENTS"
section rules .md ""
section hooks "" ""

# -------------------------------------------------------------- settings ----
out "## Settings and project context"
out ""
if [ -f "$OLD/settings.json" ]; then
  extra=$(grep -oE '"command"[[:space:]]*:[[:space:]]*"[^"]*"' "$OLD/settings.json" | sort -u \
          | while IFS= read -r c; do grep -qF "$c" "$NEW/hooks.json" || echo "$c"; done)
  if [ -n "$extra" ]; then
    out "- **decide** — hook commands in the old \`settings.json\` that the new one does not wire:"
    printf '%s\n' "$extra" | sed 's/^/  - `/; s/$/`/' >> "$TMP"
  else
    out "- \`settings.json\`: every old hook command is wired in the new file."
  fi
else
  out "- \`settings.json\`: NOT CHECKED — none in the old tree."
fi
if [ -f "$OLD/settings.local.json" ]; then
  out "- **migrate manually** — legacy \`settings.local.json\` found in \`$OLD/\` (not copied to AGY target). Move personal studio overrides to \`project.local.yaml\` and personal agent instructions to \`AGENTS.local.md\` (both gitignored)."
fi
if [ -d "$OLD/agent-memory" ]; then
  if copy_new "$OLD/agent-memory" "$NEW/production/agent-memory"; then
    out "- \`agent-memory/\` (per-agent working notes, gitignored) — $MODE_WORD back into \`production/agent-memory/\`."
  else
    out "- \`agent-memory/\` — already present in \`production/agent-memory/\`; left as is (merge by hand if both matter)."
  fi
fi
if [ -d "$OLD_ROOT/.agents" ]; then
  out "- \`.agents/\` found (e.g. \`ue-project-context.md\`) — project context the \`/ue-*\` skills read first. Keep it in the project root."
  if [ "$OLD_ROOT" != "$(pwd)" ] && [ ! -d ".agents" ]; then
    copy_new "$OLD_ROOT/.agents" ".agents" && out "  - $MODE_WORD → \`.agents/\`"
  fi
else
  out "- \`.agents/\`: none — the \`/ue-*\` skills fall back to \`project.yaml\` + the pinned engine reference."
fi
if [ -f "$OLD_ROOT/AGENTS.md" ] && [ "$OLD_ROOT" != "$(pwd)" ] && ! cmp -s "$OLD_ROOT/AGENTS.md" AGENTS.md; then
  out "- **decide** — \`AGENTS.md\` differs; carry project-specific lines into \`AGENTS.local.md\` (gitignored) or \`AGENTS.md\`: \`diff -u AGENTS.md $OLD_ROOT/AGENTS.md\`"
fi
out ""

# --------------------------------------------------------------- summary ----
{
  printf '%s\n' "$HEAD"
  echo "## Summary"
  echo ""
  echo "| | Count |"
  echo "|---|---:|"
  echo "| Local-only items $([ "$APPLY" = 1 ] && echo copied || echo 'to copy') | $([ "$APPLY" = 1 ] && echo $COPIED || echo $PLANNED) |"
  echo "| Missing files filled into existing skills | $GAPFILL |"
  echo "| Identical to the framework | $SAME |"
  echo "| Differ from the framework (framework kept — decide) | $DIFFERS |"
  echo "| Retired upstream (not copied) | $RETIRED |"
  echo "| Name conflicts (not converted — decide) | $CONFLICT |"
  echo ""
  echo "Next: for every row marked **integrate**, follow"
  echo "\`studio/docs/ue-skill-map.md\` § *Adding a new Unreal knowledge skill* (or, for"
  echo "a workflow command, give it phases, a verdict and a \`catalog.yaml\` entry), then"
  echo "run \`/skill-test static all\`."
  echo ""
} > "$REPORT"
cat "$TMP" >> "$REPORT"
rm -f "$TMP"

echo "report: $REPORT"
echo "local-only $([ "$APPLY" = 1 ] && echo "copied: $COPIED" || echo "to copy: $PLANNED (dry run — add --apply)") · gaps filled: $GAPFILL · differ: $DIFFERS · retired: $RETIRED · conflicts: $CONFLICT"
exit 0

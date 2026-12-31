# Complexity Tiers (AGY Runtime)

In AGY UE Studio, **neither skills nor agents pin vendor-specific model IDs or tier aliases** in YAML frontmatter:

- `skills/*/SKILL.md` frontmatter declares `{name, description}`.
- `agents/*.md` frontmatter declares `{name, description, subagent, mainAgent, tools}`.

The active Google Antigravity (AGY) session model executes every skill and spawned subagent using the tools granted in `agents/*.md`.

## Historical Task-Complexity Categories

For planning, triage, and review depth, the studio still groups work into three conceptual complexity bands:

| Complexity Band | Scope | Typical Work |
| --------------- | ----- | ------------ |
| **Lightweight** | Fast lookups and formatting | Read-only status checks, stage detection, scope checks, sprint status summaries |
| **Standard** | Focused authoring and implementation | Individual system GDDs, code stories, domain reviews, specialist consultation, CI/build tasks |
| **Deep Synthesis** | Cross-system, high-stakes judgment | Phase gates (`/gate-check`), multi-document reviews (`/architecture-review`, `/review-all-gdds`), director-level sign-offs (`creative-director`, `producer`, `technical-director`, `lead-programmer`, `technical-artist`) |

## Operational Guidance

1. Do **not** add `model:` keys to `skills/*/SKILL.md` or `agents/*.md` — `npm run doctor` validates AGY-clean frontmatter strictly.
2. When choosing review depth, rely on `modes.rigor`, `modes.workflow`, and `modes.review_mode` in `project.yaml` (resolved via `node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode`).
3. Keep specialist subagent briefs focused and pass exact file paths rather than duplicating large documents inline.

# Local Override Files Template

AGY UE Studio separates personal preferences from committed studio defaults using two gitignored files at the project root:

1. **`project.local.yaml`** — machine- and developer-specific YAML config overrides (validated against `studio/config-schema.json`).
2. **`AGENTS.local.md`** — personal prose preferences and shortcuts (see `studio/docs/AGENTS-local-template.md`).

> Hook registrations (`hooks.json`) and built-in MCP registration (`mcp_config.json`) are managed by the plugin itself and should not be duplicated into per-developer files.

## Example `project.local.yaml`

```yaml
schema_version: 1

modes:
  review_mode: solo     # locally overridable (see studio/config-schema.json)

features:
  read_guard: on        # set to off to disable bounded-read checks locally
  read_guard_kb: 40
  session_state: on
```

Keys locked at the team level (for example `modes.rigor`, `modes.workflow`, `testing.strict`, and `platform.cert_tier`) are listed under `notLocal` in `studio/config-schema.json`. The native hook router and `cli/agy-ue-studio.mjs config resolve` ignore locked keys in `project.local.yaml` and emit a warning.

## Verifying Local Overrides

```bash
# Inspect effective values and which file supplied each key
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode,features.read_guard --verbose

# Validate both project.yaml and project.local.yaml
node cli/agy-ue-studio.mjs config validate
```

## Updating Local Preferences Safely

Use `/settings --local <key>=<value>` or:

```bash
bash scripts/studio/config-set.sh --local modes.review_mode solo --dry-run
```

Confirm both `project.local.yaml` and `AGENTS.local.md` remain listed in `.gitignore`.

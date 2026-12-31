# Hook Input/Output Schemas (AGY Native)

This documents the camelCase protojson payloads exchanged between Google Antigravity (AGY) and `hooks/agy-hook-router.mjs` (registered in `hooks.json`).

**Contract rules:**
- `hooks/agy-hook-router.mjs <mode>` reads a single JSON object from `stdin`.
- It **always exits `0`** and writes a single camelCase JSON object on `stdout` so hook errors never deadlock the agent loop.
- To block a `PreToolUse` call, emit `{"decision":"deny","reason":"..."}` with exit code `0`.
- To prompt the user before proceeding, emit `{"decision":"ask","reason":"..."}` (or `"force_ask"` for critical operations such as force-pushing `main`/`master`).

## Supported Modes (`hooks.json`)

| Mode | AGY Event | Matcher | Stdin Fields Used | Output Shape |
| ---- | --------- | ------- | ----------------- | ------------ |
| `session-start` | `SessionStart` | — | `workspacePaths`, `cwd`, `conversationId` | `{ injectSteps: [{ systemMessage: { systemMessage } }] }` |
| `pre-invocation` | `PreInvocation` | — | `invocationNum`, `workspacePaths`, `cwd` | `{ injectSteps: [...] }` (only on `invocationNum === 0` when `active.md` exists) or `{}` |
| `pre-command` | `PreToolUse` | `run_command` | `toolCall.args`, `workspacePaths`, `cwd`, `conversationId` | `{ decision: "allow" \| "ask" \| "force_ask" \| "deny", reason? }` |
| `pre-write` | `PreToolUse` | `write_file\|edit_file` | `toolCall.name`, `toolCall.args`, `workspacePaths`, `cwd`, `agentType`, `conversationId` | `{ decision: "allow" \| "ask" \| "deny", reason? }` |
| `pre-read` | `PreToolUse` | `read_file` | `toolCall.args`, `workspacePaths`, `cwd`, `conversationId` | `{ decision: "allow" \| "ask" \| "deny", reason? }` |
| `post-write` | `PostToolUse` | `write_file\|edit_file` | `toolCall.args`, `workspacePaths`, `cwd`, `error`, `conversationId` | `{ injectSteps: [{ systemMessage: { systemMessage } }] }` or `{}` |
| `stop` | `Stop` | — | `workspacePaths`, `cwd`, `conversationId` | `{ decision: "allow" }` |

## `PreToolUse` Examples

### `pre-command` (`run_command`)

```json
{
  "conversationId": "conv-123",
  "workspacePaths": ["/path/to/project"],
  "toolCall": {
    "name": "run_command",
    "args": {
      "CommandLine": "git commit -m 'feat: add health component'"
    }
  }
}
```

### `pre-write` (`write_file` / `edit_file`)

```json
{
  "conversationId": "conv-123",
  "workspacePaths": ["/path/to/project"],
  "agentType": "gameplay-programmer",
  "toolCall": {
    "name": "write_file",
    "args": {
      "TargetFile": "Source/Game/Private/HealthComponent.cpp",
      "CodeContent": "#include \"HealthComponent.h\"\n..."
    }
  }
}
```

`hooks/lib/guards.mjs` extracts paths across common camelCase and snake_case field aliases (`TargetFile`, `file_path`, `AbsolutePath`, `path`), and handles `Edit` diffs via `TargetContent`/`ReplacementContent` (or `old_string`/`new_string`).

### `pre-read` (`read_file`)

```json
{
  "conversationId": "conv-123",
  "workspacePaths": ["/path/to/project"],
  "toolCall": {
    "name": "read_file",
    "args": {
      "AbsolutePath": "design/gdd/combat-system.md",
      "StartLine": 1,
      "EndLine": 120
    }
  }
}
```

If neither line range (`StartLine`/`EndLine`) nor `offset`/`limit` is provided on a document larger than `features.read_guard_kb` (default 40 KB) under `design/`, `docs/architecture/`, or `production/session-state/`, `pre-read` denies the unbounded read with a markdown heading line-number index.

## `PostToolUse` Example (`post-write`)

```json
{
  "injectSteps": [
    {
      "systemMessage": {
        "systemMessage": "[AGY UE Studio] Asset names must be lowercase: assets/textures/Hero.png"
      }
    }
  ]
}
```

## Audit Logging

When `PLUGIN_DATA` is set in the environment, `hooks/agy-hook-router.mjs` appends best-effort JSONL audit records to `$PLUGIN_DATA/logs/hooks.jsonl`. Logging failures are silently swallowed so hooks never disrupt tool execution.

## Notes

- All path normalization converts Windows `\` separators to `/` before matching workspace-relative prefixes.
- Core hook execution requires only **Node.js >= 20** (no `bash`, `jq`, or `python`).
- Config constants and rigor presets are loaded from `studio/config-schema.json` via `hooks/lib/project-config.mjs`.

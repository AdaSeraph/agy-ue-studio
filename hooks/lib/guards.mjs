/**
 * Shared guard logic for AGY UE Studio hooks, MCP validation tool, and tests.
 * Pure, deterministic, zero external dependencies.
 */

const BINARY_UE_ASSET_RE = /\.(uasset|umap)$/i;
const PROTECTED_CONFIG_RE = /(^|[\\/])\.gemini[\\/]config[\\/]config\.json$/i;
const SECRET_FILE_RE = /(^|[\\/])(\.env(\.[a-z0-9_-]+)?|id_rsa|id_ed25519|.*\.(pem|key|pfx|p12))$/i;
const SAFE_ENV_EXAMPLE_RE = /\.env\.(example|sample|template)$/i;

const BINARY_SHELL_WRITE_RE =
  /(?:>|>>|Set-Content|Out-File|Add-Content|sed\s+-i|perl\s+-pi|rm\s+-|del\s+|Remove-Item|truncate)\s+[^;|&]*\.(uasset|umap)(?=["'\s;|&]|$)/i;
const FORCE_PUSH_MAIN_RE =
  /\bgit\s+push\b.*(?:--force(?!-with-lease)|-f\b).*\b(?:main|master)\b|\bgit\s+push\b.*\b(?:main|master)\b.*(?:--force(?!-with-lease)|-f\b)/i;
const FORCE_PUSH_ANY_RE = /\bgit\s+push\b.*(?:--force-with-lease|--force|-f\b)/i;
const NO_VERIFY_COMMIT_RE = /\bgit\s+(?:commit|push)\b.*--no-verify\b/i;
const GIT_DESTRUCTIVE_RESET_RE = /\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f[a-z]*d|checkout\s+--\s+\.)/i;
const UNREAL_BUILD_RE = /(?:Build\.bat|RunUAT(?:\.bat|\.sh)?\s+BuildPlugin|safe_ubt_build\.py)/i;
const ANIMLOCO_STOP_RE =
  /(?:UnrealEditor.*(?:taskkill|Stop-Process)|(?:taskkill|Stop-Process).*UnrealEditor)/i;
const MCP_PORT_RE = /ModelContextProtocolPort=([0-9]+)/i;
const SECRET_LEAK_RE =
  /(?:ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)/;

/**
 * Evaluate a shell command before execution.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string }.
 */
export function evaluateCommand(command) {
  const cmd = String(command || '').trim();
  if (!cmd) return { decision: 'allow' };

  // 1. Direct binary .uasset / .umap shell manipulation
  if (BINARY_SHELL_WRITE_RE.test(cmd)) {
    return {
      decision: 'deny',
      rule: 'ue-binary-asset-shell-guard',
      reason:
        'Blocked direct shell modification/deletion of binary .uasset/.umap Unreal package. Use Unreal Editor, Python scripting, commandlets, or MCP tools (/ue5-mcp).',
    };
  }

  // 2. Protected AGY config.json mutation
  if (
    PROTECTED_CONFIG_RE.test(cmd) &&
    /(?:>|>>|Set-Content|Out-File|Add-Content|sed\s+-i|WriteAllText|open\([^)]*['"]w)/i.test(cmd)
  ) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-guard',
      reason: 'Blocked shell write to ~/.gemini/config/config.json.',
    };
  }

  // 3. AnimLoco MCP port isolation (only applies when ModelContextProtocolPort is explicitly specified for AnimLoco commands)
  const portMatch = cmd.match(MCP_PORT_RE);
  if (portMatch) {
    const port = portMatch[1];
    const mentionsAnimLoco = /animloco|anim-build|AnimBuild/i.test(cmd);
    if (mentionsAnimLoco && port !== '8017') {
      return {
        decision: 'deny',
        rule: 'animloco-port-isolation',
        reason: `AnimLoco MCP guard blocked command: AnimLoco editor commands must use port 8017 (found ${port}).`,
      };
    }
  }

  // 4. AnimLoco module-scoped build flags
  if (UNREAL_BUILD_RE.test(cmd) && /AnimBuild|AnimLoco/i.test(cmd)) {
    const requiredFlags = [
      '-Module=AnimBuildRuntime',
      '-Module=AnimBuildEditor',
      '-WaitMutex',
      '-NoHotReloadFromIDE',
    ];
    for (const flag of requiredFlags) {
      if (!cmd.includes(flag)) {
        return {
          decision: 'deny',
          rule: 'animloco-build-flags',
          reason: `AnimLoco MCP guard blocked build: must include ${flag} to avoid full engine relink or race conditions.`,
        };
      }
    }
  }

  // 5. Safe UnrealEditor termination guard
  if (ANIMLOCO_STOP_RE.test(cmd) && !cmd.includes('ModelContextProtocolPort=8017')) {
    return {
      decision: 'deny',
      rule: 'animloco-safe-stop',
      reason:
        'AnimLoco MCP guard blocked broad UnrealEditor kill: stop only by matching the exact -ModelContextProtocolPort=8017 command line.',
    };
  }

  // 6. Git safety guards
  if (FORCE_PUSH_MAIN_RE.test(cmd)) {
    return {
      decision: 'force_ask',
      rule: 'git-force-push-main',
      reason: 'Force-pushing to main/master is destructive and requires explicit confirmation.',
    };
  }
  if (FORCE_PUSH_ANY_RE.test(cmd)) {
    return {
      decision: 'ask',
      rule: 'git-force-push',
      reason: 'Force-push rewrites remote history. Confirm before proceeding.',
    };
  }
  if (NO_VERIFY_COMMIT_RE.test(cmd)) {
    return {
      decision: 'ask',
      rule: 'git-no-verify',
      reason: 'Command bypasses Git verification hooks (--no-verify). Confirm before proceeding.',
    };
  }
  if (GIT_DESTRUCTIVE_RESET_RE.test(cmd)) {
    return {
      decision: 'ask',
      rule: 'git-destructive-reset',
      reason: 'Command discards uncommitted local changes. Confirm before proceeding.',
    };
  }

  return { decision: 'allow' };
}

/**
 * Evaluate a file write/edit operation.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string }.
 */
export function evaluateWritePath(filePath, content = '') {
  const fp = String(filePath || '');
  if (!fp) return { decision: 'allow' };

  if (BINARY_UE_ASSET_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'ue-binary-asset-write-guard',
      reason:
        'Blocked direct edit to binary Unreal package (.uasset/.umap). Modify it through Unreal Editor, Python scripting, commandlets, or MCP tools (/ue5-mcp).',
    };
  }

  if (PROTECTED_CONFIG_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-guard',
      reason: 'Blocked direct edit to ~/.gemini/config/config.json.',
    };
  }

  if (SECRET_FILE_RE.test(fp) && !SAFE_ENV_EXAMPLE_RE.test(fp)) {
    return {
      decision: 'ask',
      rule: 'sensitive-file-write-guard',
      reason: 'Target file may contain secrets or credentials. Confirm before writing.',
    };
  }

  if (content && SECRET_LEAK_RE.test(String(content))) {
    return {
      decision: 'deny',
      rule: 'secret-content-guard',
      reason: 'Detected a high-confidence API key, token, or private key in file content.',
    };
  }

  return { decision: 'allow' };
}

/**
 * Evaluate a file read operation.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string }.
 */
export function evaluateReadPath(filePath) {
  const fp = String(filePath || '');
  if (!fp) return { decision: 'allow' };

  if (PROTECTED_CONFIG_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-read-guard',
      reason: 'Blocked direct read of ~/.gemini/config/config.json.',
    };
  }

  if (SECRET_FILE_RE.test(fp) && !SAFE_ENV_EXAMPLE_RE.test(fp)) {
    return {
      decision: 'ask',
      rule: 'sensitive-file-read-guard',
      reason: 'Target file may hold credentials or private keys. Confirm before reading.',
    };
  }

  return { decision: 'allow' };
}

/**
 * Extract target file path from AGY tool call args across possible casing variants.
 */
export function extractFilePath(args = {}) {
  return (
    args.Path ||
    args.path ||
    args.TargetFile ||
    args.targetFile ||
    args.file_path ||
    args.filePath ||
    ''
  );
}

/**
 * Extract shell command from AGY run_command args.
 */
export function extractCommand(args = {}) {
  return args.CommandLine || args.commandLine || args.command || '';
}

/**
 * Extract content written by write_file / edit_file.
 */
export function extractWriteContent(args = {}) {
  const parts = [];
  if (args.Content) parts.push(String(args.Content));
  if (args.Replacement) parts.push(String(args.Replacement));
  if (Array.isArray(args.Edits)) {
    for (const e of args.Edits) {
      if (e && e.Replacement) parts.push(String(e.Replacement));
    }
  }
  return parts.join('\n');
}

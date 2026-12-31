#!/usr/bin/env node
/**
 * Cross-platform native Antigravity (AGY) lifecycle hook router for agy-ue-studio.
 *
 * Strictly emits camelCase protojson on stdout and exits 0 so hook errors never
 * accidentally deadlock the agent loop. To block a PreToolUse call, emit
 * {"decision":"deny","reason":"..."} with exit code 0.
 *
 * Usage: node hooks/agy-hook-router.mjs <mode>
 * Modes: session-start | pre-invocation | stop | pre-command | pre-write | pre-read | post-write
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  archiveSessionOnStop,
  buildSessionStartContext,
  evaluateCommand,
  evaluatePostWrite,
  evaluateReadPath,
  evaluateWritePath,
  extractCommand,
  extractFilePath,
  extractWriteContent,
  isReadBounded,
} from './lib/guards.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function readStdinJson() {
  try {
    const raw = fs.readFileSync(0, 'utf8').trim();
    if (!raw) return {};
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

function appendAuditLog(entry) {
  try {
    const dataDir = process.env.PLUGIN_DATA;
    if (!dataDir) return;
    const logDir = path.join(dataDir, 'logs');
    fs.mkdirSync(logDir, { recursive: true });
    const logFile = path.join(logDir, 'hooks.jsonl');
    fs.appendFileSync(logFile, `${JSON.stringify({ ts: new Date().toISOString(), ...entry })}\n`, 'utf8');
  } catch {
    // Audit logging is best-effort and must never fail a hook.
  }
}

function resolveWorkspaceRoot(payload) {
  if (Array.isArray(payload.workspacePaths) && payload.workspacePaths[0]) {
    return payload.workspacePaths[0];
  }
  return payload.cwd || '';
}

function findWorkspaceProjectSummary(workspacePaths = []) {
  const notes = [];
  for (const ws of workspacePaths) {
    if (!ws || !fs.existsSync(ws)) continue;
    try {
      const entries = fs.readdirSync(ws);
      const uprojects = entries.filter((e) => e.endsWith('.uproject'));
      if (uprojects.length > 0) {
        notes.push(`UE project: ${uprojects.join(', ')}`);
      }
      if (entries.includes('project.yaml')) {
        notes.push('studio config: project.yaml detected');
      }
      const activeMd = path.join(ws, 'production', 'session-state', 'active.md');
      if (fs.existsSync(activeMd)) {
        notes.push('session checkpoint: production/session-state/active.md present');
      }
    } catch {
      // Ignore unreadable workspace directories
    }
  }
  return notes;
}

function readPluginVersion() {
  try {
    const pj = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'plugin.json'), 'utf8'));
    return pj.version || '1.1.0';
  } catch {
    return '1.1.0';
  }
}

function handleSessionStart(payload) {
  const version = readPluginVersion();
  const wsList = payload.workspacePaths || (payload.cwd ? [payload.cwd] : []);
  const primaryWs = wsList[0] || '';
  const wsNotes = findWorkspaceProjectSummary(wsList);
  const ctxLines = primaryWs ? buildSessionStartContext(primaryWs, { pluginRoot: PLUGIN_ROOT }) : [];

  const msgParts = [
    `[AGY UE Studio v${version}] Active — 52 role agents, 172 skills (84 workflows + 85 UE5 knowledge + 3 AGY ops), 13 rules, built-in MCP server (agy-ue-studio), and native safety guards enabled.`,
  ];
  if (wsNotes.length > 0) {
    msgParts.push(`Detected: ${wsNotes.join(' | ')}.`);
  }
  if (ctxLines.length > 0) {
    msgParts.push(`Context: ${ctxLines.join(' | ')}`);
  }
  msgParts.push(
    'Hard guards: no direct .uasset/.umap edits; AnimLoco MCP isolated to ports 8011..8029 (default 8017, never 8000) & /Game/_AnimBuild/.',
  );

  appendAuditLog({
    event: 'SessionStart',
    conversationId: payload.conversationId || '',
    version,
    wsNotes,
    contextCount: ctxLines.length,
  });

  return {
    injectSteps: [
      {
        systemMessage: {
          systemMessage: msgParts.join(' '),
        },
      },
    ],
  };
}

function handlePreInvocation(payload) {
  // Strictly debounce: only emit lightweight context on invocation 0 when checkpoint exists.
  if (typeof payload.invocationNum === 'number' && payload.invocationNum !== 0) {
    return {};
  }
  const ws = resolveWorkspaceRoot(payload);
  if (ws) {
    const activeMd = path.join(ws, 'production', 'session-state', 'active.md');
    if (fs.existsSync(activeMd)) {
      return {
        injectSteps: [
          {
            systemMessage: {
              systemMessage:
                '[AGY UE Studio] Checkpoint detected at production/session-state/active.md — read it if resuming a multi-step studio sprint.',
            },
          },
        ],
        terminationBehavior: '',
      };
    }
  }
  return {};
}

function handleStop(payload) {
  const ws = resolveWorkspaceRoot(payload);
  const archiveRes = ws ? archiveSessionOnStop(ws) : { archived: false, skipped: 'no-workspace' };
  appendAuditLog({
    event: 'Stop',
    conversationId: payload.conversationId || '',
    terminationReason: payload.terminationReason || '',
    fullyIdle: Boolean(payload.fullyIdle),
    continuationActive: Boolean(payload.continuationActive),
    sessionArchive: archiveRes,
  });
  // Never trap the loop — let turns end cleanly.
  return { decision: 'allow' };
}

function handlePreCommand(payload) {
  const args = (payload.toolCall && payload.toolCall.args) || {};
  const cmd = extractCommand(args);
  const cwd = args.Cwd || args.cwd || resolveWorkspaceRoot(payload) || null;
  const verdict = evaluateCommand(cmd, { cwd });
  if (verdict.decision !== 'allow' || verdict.warnings?.length) {
    appendAuditLog({
      event: 'PreToolUse:run_command',
      decision: verdict.decision,
      rule: verdict.rule,
      conversationId: payload.conversationId || '',
    });
    return verdict.reason
      ? { decision: verdict.decision, reason: verdict.reason }
      : { decision: verdict.decision };
  }
  return { decision: 'allow' };
}

function handlePreWrite(payload) {
  const args = (payload.toolCall && payload.toolCall.args) || {};
  const fp = extractFilePath(args);
  const content = extractWriteContent(args);
  const cwd = resolveWorkspaceRoot(payload) || null;
  const toolName = (payload.toolCall && payload.toolCall.name) || 'Write';
  const verdict = evaluateWritePath(fp, content, {
    cwd,
    tool: toolName,
    append: Boolean(args.Append ?? args.append),
    oldString: args.TargetContent ?? args.old_string ?? args.oldString,
    newString: args.ReplacementContent ?? args.new_string ?? args.newString ?? args.Replacement,
    agentType: payload.agentType || payload.agent_type || '',
  });
  if (verdict.decision !== 'allow' || verdict.warnings?.length) {
    appendAuditLog({
      event: 'PreToolUse:write',
      decision: verdict.decision,
      rule: verdict.rule,
      path: fp,
      conversationId: payload.conversationId || '',
    });
    return verdict.reason
      ? { decision: verdict.decision, reason: verdict.reason }
      : { decision: verdict.decision };
  }
  return { decision: 'allow' };
}

function handlePreRead(payload) {
  const args = (payload.toolCall && payload.toolCall.args) || {};
  const fp = extractFilePath(args);
  const cwd = resolveWorkspaceRoot(payload) || null;
  const verdict = evaluateReadPath(fp, {
    cwd,
    bounded: isReadBounded(args),
  });
  if (verdict.decision !== 'allow') {
    appendAuditLog({
      event: 'PreToolUse:read',
      decision: verdict.decision,
      rule: verdict.rule,
      path: fp,
      conversationId: payload.conversationId || '',
    });
    return {
      decision: verdict.decision,
      reason: verdict.reason,
    };
  }
  return { decision: 'allow' };
}

function handlePostWrite(payload) {
  const args = (payload.toolCall && payload.toolCall.args) || {};
  const fp = extractFilePath(args);
  const cwd = resolveWorkspaceRoot(payload) || null;
  const check = evaluatePostWrite(fp, { cwd });
  appendAuditLog({
    event: 'PostToolUse:write',
    path: fp,
    error: payload.error || '',
    checkOk: check.ok,
    errorsCount: check.errors.length,
    warningsCount: check.warnings.length,
    conversationId: payload.conversationId || '',
  });
  if (check.messages.length > 0) {
    return {
      injectSteps: [
        {
          systemMessage: {
            systemMessage: `[AGY UE Studio] ${check.messages.join(' | ')}`,
          },
        },
      ],
    };
  }
  return {};
}

const mode = process.argv[2] || '';
const payload = readStdinJson();

let result = {};
switch (mode) {
  case 'session-start':
    result = handleSessionStart(payload);
    break;
  case 'pre-invocation':
    result = handlePreInvocation(payload);
    break;
  case 'stop':
    result = handleStop(payload);
    break;
  case 'pre-command':
    result = handlePreCommand(payload);
    break;
  case 'pre-write':
    result = handlePreWrite(payload);
    break;
  case 'pre-read':
    result = handlePreRead(payload);
    break;
  case 'post-write':
    result = handlePostWrite(payload);
    break;
  default:
    result = {};
}

process.stdout.write(`${JSON.stringify(result)}\n`);
process.exit(0);

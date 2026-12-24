import assert from 'node:assert/strict';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const ROUTER = path.join(ROOT, 'hooks', 'agy-hook-router.mjs');

function runHook(mode, payload) {
  const res = spawnSync(process.execPath, [ROUTER, mode], {
    cwd: ROOT,
    input: JSON.stringify(payload),
    encoding: 'utf8',
  });
  assert.equal(res.status, 0, `hook exited non-zero: ${res.stderr}`);
  return JSON.parse(res.stdout.trim());
}

test('SessionStart emits valid camelCase injectSteps', () => {
  const out = runHook('session-start', { conversationId: 't1', workspacePaths: [ROOT] });
  assert.ok(Array.isArray(out.injectSteps));
  assert.equal(typeof out.injectSteps[0].systemMessage.systemMessage, 'string');
});

test('PreInvocation debounces invocationNum > 0', () => {
  const out = runHook('pre-invocation', { invocationNum: 2, workspacePaths: [ROOT] });
  assert.deepEqual(out, {});
});

test('Stop allows clean completion', () => {
  const out = runHook('stop', { terminationReason: 'NO_TOOL_CALL', continuationActive: false });
  assert.equal(out.decision, 'allow');
});

test('PreToolUse write_file denies direct .uasset/.umap edits', () => {
  const out = runHook('pre-write', { toolCall: { args: { Path: 'D:/Game/Content/BP_Hero.uasset' } } });
  assert.equal(out.decision, 'deny');
  assert.match(out.reason, /\.uasset/);

  const ok = runHook('pre-write', { toolCall: { args: { Path: 'D:/Game/Source/Hero.cpp', Content: 'int x = 1;' } } });
  assert.equal(ok.decision, 'allow');
});

test('PreToolUse write_file denies secret content and config.json edits', () => {
  const secret = runHook('pre-write', {
    toolCall: { args: { Path: 'D:/Game/test.txt', Content: 'token=ghp_1234567890abcdefghijklmnop' } },
  });
  assert.equal(secret.decision, 'deny');

  const cfg = runHook('pre-write', {
    toolCall: { args: { Path: 'C:/Users/me/.gemini/config/config.json', Content: '{}' } },
  });
  assert.equal(cfg.decision, 'deny');
});

test('PreToolUse run_command enforces AnimLoco port 8017 and build flags', () => {
  const badPort = runHook('pre-command', {
    toolCall: { args: { CommandLine: 'python tools/anim-build/animloco_cli.py editor start -ModelContextProtocolPort=9000' } },
  });
  assert.equal(badPort.decision, 'deny');

  const badBuild = runHook('pre-command', {
    toolCall: { args: { CommandLine: 'Build.bat AnimLocoTarget -Module=AnimBuildRuntime' } },
  });
  assert.equal(badBuild.decision, 'deny');

  const goodBuild = runHook('pre-command', {
    toolCall: {
      args: {
        CommandLine:
          'Build.bat AnimLocoTarget -Module=AnimBuildRuntime -Module=AnimBuildEditor -WaitMutex -NoHotReloadFromIDE',
      },
    },
  });
  assert.equal(goodBuild.decision, 'allow');

  const badKill = runHook('pre-command', {
    toolCall: { args: { CommandLine: 'taskkill /IM UnrealEditor.exe /F' } },
  });
  assert.equal(badKill.decision, 'deny');
});

test('PreToolUse run_command guards force push and binary shell writes', () => {
  const fp = runHook('pre-command', { toolCall: { args: { CommandLine: 'git push --force origin main' } } });
  assert.equal(fp.decision, 'force_ask');

  const bin = runHook('pre-command', { toolCall: { args: { CommandLine: 'echo x > Content/Test.umap' } } });
  assert.equal(bin.decision, 'deny');
});

test('PreToolUse read_file blocks config.json and asks on .env', () => {
  const cfg = runHook('pre-read', { toolCall: { args: { Path: 'C:/Users/me/.gemini/config/config.json' } } });
  assert.equal(cfg.decision, 'deny');

  const env = runHook('pre-read', { toolCall: { args: { Path: 'D:/Game/.env' } } });
  assert.equal(env.decision, 'ask');

  const example = runHook('pre-read', { toolCall: { args: { Path: 'D:/Game/.env.example' } } });
  assert.equal(example.decision, 'allow');
});

test('PostToolUse write_file returns valid empty protojson object', () => {
  const out = runHook('post-write', { toolCall: { args: { Path: 'D:/Game/Source/Hero.cpp' } } });
  assert.deepEqual(out, {});
});

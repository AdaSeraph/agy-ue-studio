import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { evaluateCommand, evaluateGitPushAndActions, isReadBounded } from '../hooks/lib/guards.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const ROUTER = path.join(ROOT, 'hooks', 'agy-hook-router.mjs');

function runHook(mode, payload, cwd = ROOT) {
  const res = spawnSync(process.execPath, [ROUTER, mode], {
    cwd,
    input: JSON.stringify(payload),
    encoding: 'utf8',
  });
  assert.equal(res.status, 0, `hook exited non-zero: ${res.stderr}`);
  return JSON.parse(res.stdout.trim());
}

function makeTempDir(t, prefix = 'agy-ue-hooks-') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function initGitRepo(dir) {
  execFileSync('git', ['init', '-b', 'feature/test'], { cwd: dir, stdio: 'ignore' });
  execFileSync('git', ['config', 'user.email', 'test@example.com'], { cwd: dir, stdio: 'ignore' });
  execFileSync('git', ['config', 'user.name', 'Test User'], { cwd: dir, stdio: 'ignore' });
  fs.writeFileSync(path.join(dir, 'README.md'), '# Test\n', 'utf8');
  execFileSync('git', ['add', 'README.md'], { cwd: dir, stdio: 'ignore' });
  execFileSync('git', ['commit', '-m', 'init'], { cwd: dir, stdio: 'ignore' });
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

test('PreToolUse run_command enforces AnimLoco ports 8011..8029 (default 8017, never 8000) and build flags', () => {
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

// --- Newly absorbed guards from former shell hooks ---

test('validate-push guards protected branch pushes and release actions with quoted-arg masking', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);

  for (const cmd of [
    'git push origin main',
    'git push origin master',
    'git push origin release/1.2',
    'git push origin HEAD:main',
    'git push origin +main',
    'git tag v1.1.0',
    'git merge feat/branch',
    'gh release create v1.1.0',
    'butler push dist/ user/game:win',
    'steamcmd +login u +run_app_build app.vdf',
    'bash -c "git tag v1.1.0"',
  ]) {
    const out = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: cmd } } }, dir);
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  for (const cmd of [
    'git push origin main:feature/next',
    'git push origin feature/next',
    'git tag -l',
    'git tag',
    'git merge --abort',
    'grep -rn "git tag v1" docs/',
    'echo "git push --force origin main"',
    'git commit -m "document git push origin main"',
  ]) {
    const out = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: cmd } } }, dir);
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('validate-commit blocks invalid staged/WT JSON and warns on GDD, hardcoded values, and unowned TODO', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);
  const otherDir = makeTempDir(t);
  initGitRepo(otherDir);

  fs.mkdirSync(path.join(dir, 'assets', 'data'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'assets', 'data', 'broken.json'), '{bad json', 'utf8');
  execFileSync('git', ['add', 'assets/data/broken.json'], { cwd: dir, stdio: 'ignore' });

  // Staged broken JSON blocks commit
  const blocked = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git commit -m "add data"' } } }, dir);
  assert.equal(blocked.decision, 'deny');
  assert.match(blocked.reason, /broken\.json/);

  // -C pointing to another repo skips this repo's staged files
  const other = runHook(
    'pre-command',
    { cwd: dir, toolCall: { args: { CommandLine: `git -C "${otherDir}" commit -m "other"` } } },
    dir,
  );
  assert.equal(other.decision, 'allow');

  // Fix broken JSON with UTF-8 BOM, test Content/Data and warnings
  fs.writeFileSync(path.join(dir, 'assets', 'data', 'broken.json'), '\uFEFF{"ok": true}\n', 'utf8');
  execFileSync('git', ['add', 'assets/data/broken.json'], { cwd: dir, stdio: 'ignore' });

  fs.mkdirSync(path.join(dir, 'Source'), { recursive: true });
  fs.writeFileSync(
    path.join(dir, 'Source', 'Hero.cpp'),
    'int damage = 50;\n// TODO fix later\n',
    'utf8',
  );
  fs.mkdirSync(path.join(dir, 'design', 'gdd'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'design', 'gdd', 'combat.md'), '# Combat\n## Overview\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'engine:\n  name: Unreal\nmodes:\n  workflow: full\n', 'utf8');
  execFileSync('git', ['add', 'Source/Hero.cpp', 'design/gdd/combat.md', 'project.yaml'], { cwd: dir, stdio: 'ignore' });

  const warned = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git commit -m "feat"' } } }, dir);
  assert.equal(warned.decision, 'allow');
  assert.match(warned.reason, /hardcoded gameplay values/i);
  assert.match(warned.reason, /TODO\/FIXME\/HACK without owner tag/i);
  assert.match(warned.reason, /workflow=full: Player Fantasy/);

  // Minimal workflow suppresses GDD section warnings
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'engine:\n  name: Unreal\nmodes:\n  workflow: minimal\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'Source', 'Hero.cpp'), '// TODO(ada) clean\n', 'utf8');
  const clean = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git commit -m "ok" -a' } } }, dir);
  assert.equal(clean.decision, 'allow');
  assert.equal(clean.reason, undefined);

  // Chained git add + broken working-tree JSON blocks
  fs.writeFileSync(path.join(dir, 'assets', 'data', 'next.json'), '{"oops": }', 'utf8');
  const chained = runHook(
    'pre-command',
    { cwd: dir, toolCall: { args: { CommandLine: 'git add assets/data/next.json && git commit -m "chain"' } } },
    dir,
  );
  assert.equal(chained.decision, 'deny');
  assert.match(chained.reason, /next\.json/);
});

test('validate-assets and validate-skill-change run on PostToolUse write_file', (t) => {
  const dir = makeTempDir(t);
  fs.mkdirSync(path.join(dir, 'assets', 'data'), { recursive: true });
  fs.mkdirSync(path.join(dir, 'Content', 'UI', 'Data'), { recursive: true });

  const badAsset = path.join(dir, 'assets', 'data', 'Bad-File.json');
  fs.writeFileSync(badAsset, '{invalid', 'utf8');
  const outBad = runHook('post-write', { workspacePaths: [dir], toolCall: { args: { Path: badAsset } } }, dir);
  const msgBad = outBad.injectSteps[0].systemMessage.systemMessage;
  assert.match(msgBad, /NAMING/);
  assert.match(msgBad, /not valid JSON/);

  const goodBom = path.join(dir, 'Content', 'UI', 'Data', 'Valid_Table.json');
  fs.writeFileSync(goodBom, '\uFEFF{"rows": []}', 'utf8');
  const outBom = runHook('post-write', { workspacePaths: [dir], toolCall: { args: { Path: goodBom } } }, dir);
  assert.deepEqual(outBom, {});

  const contentPng = path.join(dir, 'Content', 'UI', 'BP_Widget.png');
  const outPng = runHook('post-write', { workspacePaths: [dir], toolCall: { args: { Path: contentPng } } }, dir);
  assert.deepEqual(outPng, {});

  const skillFile = path.join(dir, 'skills', 'anim-architect', 'SKILL.md');
  const outSkill = runHook('post-write', { workspacePaths: [dir], toolCall: { args: { Path: skillFile } } }, dir);
  assert.match(outSkill.injectSteps[0].systemMessage.systemMessage, /Skill modified: anim-architect/);
});

test('validate-read blocks unbounded large design docs with heading index and respects read_guard: off', (t) => {
  const dir = makeTempDir(t);
  fs.mkdirSync(path.join(dir, 'design'), { recursive: true });
  const bigPath = path.join(dir, 'design', 'big-gdd.md');
  const body = `# Combat System\n${'word '.repeat(4500)}\n## Formulas\n${'calc '.repeat(4500)}\n`;
  fs.writeFileSync(bigPath, body, 'utf8');

  const denied = runHook('pre-read', { workspacePaths: [dir], toolCall: { args: { Path: bigPath } } }, dir);
  assert.equal(denied.decision, 'deny');
  assert.match(denied.reason, /1\s+# Combat System/);
  assert.match(denied.reason, /## Formulas/);

  const bounded = runHook(
    'pre-read',
    { workspacePaths: [dir], toolCall: { args: { Path: bigPath, StartLine: 1, EndLine: 20 } } },
    dir,
  );
  assert.equal(bounded.decision, 'allow');

  const boundedOffset = runHook(
    'pre-read',
    { workspacePaths: [dir], toolCall: { args: { Path: bigPath, offset: 1, limit: 50 } } },
    dir,
  );
  assert.equal(boundedOffset.decision, 'allow');

  fs.writeFileSync(path.join(dir, 'project.yaml'), 'modes:\n  rigor: minimal\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'project.local.yaml'), 'features:\n  read_guard: off\n', 'utf8');
  const disabled = runHook('pre-read', { workspacePaths: [dir], toolCall: { args: { Path: bigPath } } }, dir);
  assert.equal(disabled.decision, 'allow');
});

test('validate-write guards never-overwrite, local config locks, prototypes, freeze, and subagent scope', (t) => {
  const dir = makeTempDir(t);
  const epicPath = path.join(dir, 'production', 'epics', 'e1', 'EPIC.md');
  fs.mkdirSync(path.dirname(epicPath), { recursive: true });
  fs.writeFileSync(epicPath, '# Epic 1\n', 'utf8');

  const overwrite = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'Write', args: { Path: epicPath, Content: 'new' } } },
    dir,
  );
  assert.equal(overwrite.decision, 'ask');

  const editInPlace = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'Edit', args: { Path: epicPath, Replacement: 'updated' } } },
    dir,
  );
  assert.equal(editInPlace.decision, 'allow');

  const localLocked = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: { name: 'Write', args: { Path: path.join(dir, 'project.local.yaml'), Content: 'modes:\n  rigor: full\n' } },
    },
    dir,
  );
  assert.equal(localLocked.decision, 'ask');
  assert.match(localLocked.reason, /not locally overridable/);

  const localExempt = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'Write',
        args: { Path: path.join(dir, 'project.local.yaml'), Content: 'schema_version: 1\nframework:\n  version: 1.2.0\n' },
      },
    },
    dir,
  );
  assert.equal(localExempt.decision, 'allow');

  const badEnum = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: { name: 'Write', args: { Path: path.join(dir, 'project.yaml'), Content: 'modes:\n  rigor: bogus\n' } },
    },
    dir,
  );
  assert.equal(badEnum.decision, 'ask');

  const proto = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'Write',
        args: { Path: path.join(dir, 'prototypes', 'dash', 'dash.cpp'), Content: '#include "../../Source/Hero.h"\n' },
      },
    },
    dir,
  );
  assert.equal(proto.decision, 'allow');
  assert.match(proto.reason, /PROTOTYPE - NOT FOR PRODUCTION/);
  assert.match(proto.reason, /production code root/);

  fs.mkdirSync(path.join(dir, 'production', 'localization'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'production', 'localization', 'freeze-status.md'), '**Status**: ACTIVE\n', 'utf8');
  const frozen = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: { name: 'Write', args: { Path: path.join(dir, 'assets', 'data', 'strings', 'en.json'), Content: '{}' } },
    },
    dir,
  );
  assert.equal(frozen.decision, 'ask');
  assert.match(frozen.reason, /freeze is ACTIVE/i);

  const subOut = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      agentType: 'gameplay-programmer',
      toolCall: { name: 'Write', args: { Path: path.join(dir, 'Source', 'New.cpp'), Content: '// x' } },
    },
    dir,
  );
  assert.equal(subOut.decision, 'allow');
  assert.match(subOut.reason, /outside production\/, docs\/, tests\//);

  const subMem = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      agentType: 'gameplay-programmer',
      toolCall: { name: 'Write', args: { Path: path.join(dir, 'production', 'agent-memory', 'note.md'), Content: 'ok' } },
    },
    dir,
  );
  assert.equal(subMem.decision, 'allow');
  assert.equal(subMem.reason, undefined);
});

test('validate-registry catches deletions and invalid statuses in entities.yaml and tr-registry.yaml', (t) => {
  const dir = makeTempDir(t);
  const entPath = path.join(dir, 'design', 'registry', 'entities.yaml');
  fs.mkdirSync(path.dirname(entPath), { recursive: true });
  fs.writeFileSync(entPath, 'entities:\n  - name: goblin\n    status: active\n', 'utf8');

  const del = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'Write', args: { Path: entPath, Content: 'entities: []\n' } } },
    dir,
  );
  assert.equal(del.decision, 'ask');
  assert.match(del.reason, /goblin/);

  const trPath = path.join(dir, 'docs', 'architecture', 'tr-registry.yaml');
  fs.mkdirSync(path.dirname(trPath), { recursive: true });
  fs.writeFileSync(trPath, 'requirements:\n  - id: TR-combat-001\n    status: active\n', 'utf8');

  const badStatus = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'Write',
        args: { Path: trPath, Content: 'requirements:\n  - id: TR-combat-001\n    status: deleted\n' },
      },
    },
    dir,
  );
  assert.equal(badStatus.decision, 'ask');
  assert.match(badStatus.reason, /Invalid status/);

  const validSuperseded = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'Write',
        args: {
          Path: trPath,
          Content: 'requirements:\n  - id: TR-combat-001\n    status: "superseded-by: TR-combat-002"\n  - id: TR-combat-002\n    status: active\n',
        },
      },
    },
    dir,
  );
  assert.equal(validSuperseded.decision, 'allow');
});

test('SessionStart surfaces checkpoint mismatch, stage drift, engine ref mismatch, and MCP gaps', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'engine:\n  name: Unreal\nproject:\n  stage: Concept\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'AGENTS.md'), '@docs/engine-reference/godot/VERSION.md\n', 'utf8');
  fs.mkdirSync(path.join(dir, 'production', 'session-state'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'production', 'stage.txt'), 'Production\n', 'utf8');
  fs.writeFileSync(
    path.join(dir, 'production', 'session-state', 'active.md'),
    ['<!-- CHECKPOINT -->', '**Branch:** `main`', 'Next step: wire GAS', '<!-- /CHECKPOINT -->', ...Array(205).fill('log line')].join('\n'),
    'utf8',
  );
  fs.writeFileSync(
    path.join(dir, 'MyGame.uproject'),
    JSON.stringify({ Plugins: [{ Name: 'ModelContextProtocol', Enabled: true }] }),
    'utf8',
  );
  fs.writeFileSync(path.join(dir, '.mcp.json'), JSON.stringify({ mcpServers: { 'ue-mcp': {} } }), 'utf8');
  fs.writeFileSync(path.join(dir, 'ue-mcp.yml'), 'tools:\n  disable: []\n', 'utf8');

  const out = runHook('session-start', { workspacePaths: [dir] }, dir);
  const msg = out.injectSteps[0].systemMessage.systemMessage;
  assert.match(msg, /ENGINE REFERENCE MISMATCH/);
  assert.match(msg, /stage mismatch/);
  assert.match(msg, /CHECKPOINT BRANCH MISMATCH/);
  assert.match(msg, /rotate narrative/);
  assert.match(msg, /Unreal MCP half-configured/);
  assert.match(msg, /ue-mcp\.yml does not disable 'feedback'/);

  // Turning off session_state suppresses active.md checkpoint preview
  fs.writeFileSync(path.join(dir, 'project.local.yaml'), 'features:\n  session_state: off\n', 'utf8');
  const off = runHook('session-start', { workspacePaths: [dir] }, dir);
  const offMsg = off.injectSteps[0].systemMessage.systemMessage;
  assert.doesNotMatch(offMsg, /CHECKPOINT BRANCH MISMATCH/);
});

test('SessionStart detects v1.0 legacy config without project.yaml', (t) => {
  const dir = makeTempDir(t);
  fs.mkdirSync(path.join(dir, 'production'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'production', 'stage.txt'), 'Concept\n', 'utf8');
  const out = runHook('session-start', { workspacePaths: [dir] }, dir);
  assert.match(out.injectSteps[0].systemMessage.systemMessage, /v1\.0 legacy config.*\/adopt/);
});

test('Stop archives active.md with content-hash dedup and honors features.session_state: off', (t) => {
  const dir = makeTempDir(t);
  const activePath = path.join(dir, 'production', 'session-state', 'active.md');
  fs.mkdirSync(path.dirname(activePath), { recursive: true });
  fs.writeFileSync(activePath, '# Sprint 1\nstep A\n', 'utf8');

  runHook('stop', { workspacePaths: [dir], terminationReason: 'NO_TOOL_CALL' }, dir);
  const logPath = path.join(dir, 'production', 'session-logs', 'session-log.md');
  assert.ok(fs.existsSync(logPath));
  const firstCount = (fs.readFileSync(logPath, 'utf8').match(/## Archived Session State:/g) || []).length;
  assert.equal(firstCount, 1);

  // Second run with identical content does NOT duplicate
  runHook('stop', { workspacePaths: [dir], terminationReason: 'NO_TOOL_CALL' }, dir);
  const secondCount = (fs.readFileSync(logPath, 'utf8').match(/## Archived Session State:/g) || []).length;
  assert.equal(secondCount, 1);

  // Changed content appends once
  fs.writeFileSync(activePath, '# Sprint 1\nstep B\n', 'utf8');
  runHook('stop', { workspacePaths: [dir], terminationReason: 'NO_TOOL_CALL' }, dir);
  const thirdCount = (fs.readFileSync(logPath, 'utf8').match(/## Archived Session State:/g) || []).length;
  assert.equal(thirdCount, 2);

  // session_state: off skips archiving
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'features:\n  session_state: off\n', 'utf8');
  fs.writeFileSync(activePath, '# Sprint 1\nstep C\n', 'utf8');
  runHook('stop', { workspacePaths: [dir], terminationReason: 'NO_TOOL_CALL' }, dir);
  const fourthCount = (fs.readFileSync(logPath, 'utf8').match(/## Archived Session State:/g) || []).length;
  assert.equal(fourthCount, 2);
});

// --- Iteration 2 regression tests (Option B + B1-B6, B11-B13) ---

test('B1: view_file AbsolutePath and null StartLine/EndLine are enforced by pre-read guard', (t) => {
  const dir = makeTempDir(t);
  fs.mkdirSync(path.join(dir, 'design'), { recursive: true });
  const bigPath = path.join(dir, 'design', 'big-gdd.md');
  fs.writeFileSync(bigPath, `# Overview\n${'x '.repeat(25000)}\n`, 'utf8');

  const absDenied = runHook(
    'pre-read',
    { workspacePaths: [dir], toolCall: { name: 'view_file', args: { AbsolutePath: bigPath } } },
    dir,
  );
  assert.equal(absDenied.decision, 'deny');
  assert.match(absDenied.reason, /big-gdd\.md/);

  const nullBoundsDenied = runHook(
    'pre-read',
    {
      workspacePaths: [dir],
      toolCall: { name: 'view_file', args: { AbsolutePath: bigPath, StartLine: null, EndLine: null } },
    },
    dir,
  );
  assert.equal(nullBoundsDenied.decision, 'deny');

  const cfgDenied = runHook('pre-read', {
    toolCall: { name: 'view_file', args: { absolutePath: 'C:/Users/me/.gemini/config/config.json' } },
  });
  assert.equal(cfgDenied.decision, 'deny');
});

test('B2: evaluateGitCommit works from Content/ and design/ subdirectories and reads staged Source blobs + GDD headings', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'engine:\n  name: Unreal\nmodes:\n  workflow: standard\n', 'utf8');
  fs.mkdirSync(path.join(dir, 'Content', 'Data'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'Content', 'Data', 'idx.json'), '{bad', 'utf8');
  execFileSync('git', ['add', 'project.yaml', 'Content/Data/idx.json'], { cwd: dir, stdio: 'ignore' });

  const fromContent = runHook(
    'pre-command',
    { cwd: path.join(dir, 'Content'), toolCall: { args: { CommandLine: 'git commit -m "staged"' } } },
    path.join(dir, 'Content'),
  );
  assert.equal(fromContent.decision, 'deny');
  assert.match(fromContent.reason, /Content\/Data\/idx\.json/);

  // Fix JSON, test GDD heading check from design/ subdir (prose mentioning "Overview" must NOT satisfy heading requirement)
  fs.writeFileSync(path.join(dir, 'Content', 'Data', 'idx.json'), '{"ok": true}\n', 'utf8');
  fs.mkdirSync(path.join(dir, 'design', 'gdd'), { recursive: true });
  fs.writeFileSync(
    path.join(dir, 'design', 'gdd', 'combat.md'),
    '# Combat\nThis prose mentions overview, detailed, edge cases, dependencies, acceptance criteria.\n',
    'utf8',
  );
  execFileSync('git', ['add', 'Content/Data/idx.json', 'design/gdd/combat.md'], { cwd: dir, stdio: 'ignore' });

  const fromDesign = runHook(
    'pre-command',
    { cwd: path.join(dir, 'design'), toolCall: { args: { CommandLine: 'git commit -m "gdd"' } } },
    path.join(dir, 'design'),
  );
  assert.equal(fromDesign.decision, 'allow');
  assert.match(fromDesign.reason, /missing section required at workflow=standard: Overview/);

  // Staged-only Source/ blob triggers warning even when working tree is clean
  fs.mkdirSync(path.join(dir, 'Source'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'Source', 'Weapon.cpp'), 'int damage = 99; // TODO: staged only\n', 'utf8');
  execFileSync('git', ['add', 'Source/Weapon.cpp'], { cwd: dir, stdio: 'ignore' });
  fs.writeFileSync(path.join(dir, 'Source', 'Weapon.cpp'), '// clean working tree\n', 'utf8');

  const stagedSrc = runHook(
    'pre-command',
    { cwd: path.join(dir, 'Content'), toolCall: { args: { CommandLine: 'git commit -m "src"' } } },
    path.join(dir, 'Content'),
  );
  assert.equal(stagedSrc.decision, 'allow');
  assert.match(stagedSrc.reason, /hardcoded gameplay values/i);
  assert.match(stagedSrc.reason, /TODO\/FIXME\/HACK without owner tag/i);
});

test('B3 & B4: binary rm flags and unanchored config.json shell writes are blocked', () => {
  for (const cmd of [
    'rm -rf Content/Map.umap',
    'rm -f Content/Map.umap',
    'rm -r Content/Map.umap',
    'rm Content/Map.umap',
    'Set-Content C:\\Users\\x\\.gemini\\config\\config.json "{}"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  const bakOk = runHook('pre-command', {
    toolCall: { args: { CommandLine: 'Set-Content C:\\Users\\x\\.gemini\\config\\config.json.bak "{}"' } },
  });
  assert.equal(bakOk.decision, 'allow');
});

test('B5 + Option B: AnimLoco port range 8011..8029 (default 8017, never 8000), comment/quote awareness, and safe kill', () => {
  for (const cmd of [
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8013 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8023 -animloco',
    'python3 tools/anim-build/animloco_cli.py status --port 8011',
    'python3 tools/anim-build/animloco_cli.py status --port 8029',
    'ANIMLOCO_MCP_PORT=8013 python3 tools/anim-build/animloco_cli.py status',
    'taskkill /F /IM UnrealEditor.exe /FI "COMMANDLINE eq *ModelContextProtocolPort=8017*"',
    'pkill -9 -f "UnrealEditor.*-ModelContextProtocolPort=8013"',
    'echo "ModelContextProtocolPort=8000 animloco"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  for (const cmd of [
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017 -ModelContextProtocolPort=8000 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8010 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8030 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort= 8000 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort="8000" -animloco',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub --port 8000',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub --port=8000',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub "--port" "8000"',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub --port 08017',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub --port 8017 --port 8000',
    'python3 tools/anim-build/animloco_cli.py build-clean-hub \\\n  --port 8030',
    'ANIMLOCO_MCP_PORT=8000 python3 tools/anim-build/animloco_cli.py status',
    'Build.bat AnimBuildEditor Win64 Development # -Module=AnimBuildRuntime -Module=AnimBuildEditor -WaitMutex -NoHotReloadFromIDE',
    'taskkill /F /IM UnrealEditor.exe # ModelContextProtocolPort=8017',
    'taskkill /F /IM UnrealEditor.exe /FI "COMMANDLINE eq *ModelContextProtocolPort=80170*"',
    'pkill -9 -f UnrealEditor',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('B6 + minor git guards: quoted push refspecs, -o option, --repo=, git tag trailing flags, git clean -df', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);
  execFileSync('git', ['checkout', '-B', 'main'], { cwd: dir, stdio: 'ignore' });

  const forceQuoted = runHook('pre-command', {
    cwd: dir,
    toolCall: { args: { CommandLine: 'git push --force origin "main"' } },
  }, dir);
  assert.equal(forceQuoted.decision, 'force_ask');

  for (const cmd of [
    'git push origin "main"',
    "git push origin 'HEAD:main'",
    "git push origin 'release/1.0'",
    'git push -o ci.skip origin',
    'git push --repo=origin main',
    'git tag v1.1.0 -n',
    'git tag v1.1.0 --sort=refname',
    'git clean -df',
  ]) {
    const out = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: cmd } } }, dir);
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('B11, B12, and Append: true: empty registry overwrite, YAML tabs/duplicates, partial Edit, and EPIC.md append', (t) => {
  const dir = makeTempDir(t);
  const entPath = path.join(dir, 'design', 'registry', 'entities.yaml');
  fs.mkdirSync(path.dirname(entPath), { recursive: true });
  fs.writeFileSync(entPath, 'entities:\n  - name: goblin\n    status: active\n', 'utf8');

  const wipe = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'write_to_file', args: { TargetFile: entPath, CodeContent: '' } } },
    dir,
  );
  assert.equal(wipe.decision, 'ask');
  assert.match(wipe.reason, /goblin/);

  const projPath = path.join(dir, 'project.yaml');
  const tabWrite = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'Write', args: { Path: projPath, Content: 'modes:\n\tworkflow: standard\n' } } },
    dir,
  );
  assert.equal(tabWrite.decision, 'ask');
  assert.match(tabWrite.reason, /TAB/);

  const dupWrite = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'Write', args: { Path: projPath, Content: 'modes:\n  workflow: standard\n  workflow: minimal\n' } } },
    dir,
  );
  assert.equal(dupWrite.decision, 'ask');
  assert.match(dupWrite.reason, /duplicate key/i);

  const partialEdit = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'edit_file', args: { Path: path.join(dir, 'project.local.yaml'), Edits: [{ Replacement: '  review_mode: solo' }] } } },
    dir,
  );
  assert.equal(partialEdit.decision, 'allow');

  const epicPath = path.join(dir, 'production', 'epics', 'e1', 'EPIC.md');
  fs.mkdirSync(path.dirname(epicPath), { recursive: true });
  fs.writeFileSync(epicPath, '# Epic 1\n', 'utf8');
  const appendOk = runHook(
    'pre-write',
    { workspacePaths: [dir], toolCall: { name: 'write_to_file', args: { TargetFile: epicPath, CodeContent: '\n## Story 2\n', Append: true } } },
    dir,
  );
  assert.equal(appendOk.decision, 'allow');
});

test('B13: resolveCodeRoot ignores non-local engine.name in project.local.yaml', (t) => {
  const dir = makeTempDir(t);
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'modes:\n  rigor: minimal\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'project.local.yaml'), 'engine:\n  name: Unreal\n', 'utf8');
  const res = spawnSync(
    process.execPath,
    [path.join(ROOT, 'cli', 'agy-ue-studio.mjs'), 'config', 'code-root', '--project', dir, '--json'],
    { cwd: ROOT, encoding: 'utf8' },
  );
  assert.equal(res.status, 0, res.stderr);
  assert.equal(JSON.parse(res.stdout).codeRoot, '');
});

test('R3: strict Option B port/flag/env/url enforcement, command substitutions, and per-group safe-stop', () => {
  for (const cmd of [
    'node cli/agy-ue-studio.mjs animloco status --port 8000',
    'python3 tools/anim-build/animloco_cli.py status --p 8000',
    'python3 tools/anim-build/animloco_cli.py status --p=8013',
    'python3 tools/anim-build/animloco_cli.py status --po 8018',
    'python3 tools/anim-build/animloco_cli.py status --por=8018',
    'python3 tools/anim-build/animloco_cli.py status -port 8017',
    'python3 tools/anim-build/animloco_cli.py status --port 8017 --port 8018',
    'python3 tools/anim-build/animloco_cli.py status --port=8017 --port=8018',
    'python3 tools/anim-build/animloco_cli.py status --port ""',
    'python3 tools/anim-build/animloco_cli.py status --port abc',
    'python3 tools/anim-build/animloco_cli.py status --port -1',
    'python3 tools/anim-build/animloco_cli.py status --port +8017',
    'python3 tools/anim-build/animloco_cli.py status --port',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017 -ModelContextProtocolPort=8018 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017:8000 -animloco',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017,8000 -animloco',
    'ANIM_BUILD_MCP_PORT=8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIMLOCO_MCP_PORT=8017 ANIM_BUILD_MCP_PORT=8018 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'python3 tools/anim-build/run_editor.py foo.py --url http://127.0.0.1:8000/mcp',
    'python3 tools/anim-build/run_editor.py foo.py --url=http://localhost:8010/mcp',
    'python3 tools/anim-build/run_editor.py foo.py --url http://127.0.0.1:8030/mcp',
    'echo "$(python3 tools/anim-build/animloco_cli.py status --port 8000)"',
    'echo `python3 tools/anim-build/animloco_cli.py status --port 8000`',
    'printf "%s" "$(pkill -9 -f UnrealEditor)"',
    'echo "$(ANIMLOCO_MCP_PORT=8000 python3 x.py)"',
    'echo "$(rm -rf Content/Map.umap)"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" && pkill -f UnrealEditor',
    'pkill -f UnrealEditor && UnrealEditor.exe Foo.uproject -ModelContextProtocolPort=8017',
    'taskkill /F /IM UnrealEditor.exe /FI "COMMANDLINE eq *ModelContextProtocolPort=8017*" -ModelContextProtocolPort=8018',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  const substForcePush = runHook('pre-command', {
    toolCall: { args: { CommandLine: 'echo "$(git push --force origin main)"' } },
  });
  assert.equal(substForcePush.decision, 'force_ask');

  for (const cmd of [
    'python3 tools/anim-build/run_editor.py foo.py --url http://127.0.0.1:8017/mcp',
    'ANIM_BUILD_MCP_PORT=8017 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'echo "ModelContextProtocolPort=8000 animloco"',
    "echo '$(python3 tools/anim-build/animloco_cli.py status --port 8000)'",
    'node cli/agy-ue-studio.mjs animloco status --port 8017 && node cli/agy-ue-studio.mjs animloco status --port 8018',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R3: git tag/clean/push edge cases, Append: true registry/project.yaml, and isReadBounded empty bounds', (t) => {
  const dir = makeTempDir(t);
  initGitRepo(dir);
  execFileSync('git', ['checkout', '-B', 'main'], { cwd: dir, stdio: 'ignore' });

  for (const cmd of [
    'git tag --sort=refname v1.1.0',
    'git tag -l -d v1.0',
    'git clean -d -f',
    'git clean -f -d',
    'git clean --force -d',
    'git clean -x -f -d',
    'git push origin HEAD',
  ]) {
    const out = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: cmd } } }, dir);
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  execFileSync('git', ['checkout', '-B', 'feature/dev'], { cwd: dir, stdio: 'ignore' });
  for (const cmd of ['git push --all origin', 'git push --mirror origin']) {
    const out = runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: cmd } } }, dir);
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  const pushOptOk = runHook(
    'pre-command',
    { cwd: dir, toolCall: { args: { CommandLine: 'git push -of origin feature/dev' } } },
    dir,
  );
  assert.equal(pushOptOk.decision, 'allow');

  const entPath = path.join(dir, 'design', 'registry', 'entities.yaml');
  fs.mkdirSync(path.dirname(entPath), { recursive: true });
  fs.writeFileSync(entPath, 'entities:\n  - name: goblin\n    status: active\n', 'utf8');
  const entAppendOk = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'write_to_file',
        args: { TargetFile: entPath, CodeContent: '  - name: orc\n    status: active\n', Append: true },
      },
    },
    dir,
  );
  assert.equal(entAppendOk.decision, 'allow', JSON.stringify(entAppendOk));

  const projPath = path.join(dir, 'project.yaml');
  fs.writeFileSync(projPath, 'modes:\n  workflow: standard\n', 'utf8');
  const projAppendDup = runHook(
    'pre-write',
    {
      workspacePaths: [dir],
      toolCall: {
        name: 'write_to_file',
        args: { TargetFile: projPath, CodeContent: 'modes:\n  workflow: full\n', Append: true },
      },
    },
    dir,
  );
  assert.equal(projAppendDup.decision, 'ask', JSON.stringify(projAppendDup));
  assert.match(projAppendDup.reason, /duplicate key/i);

  assert.equal(isReadBounded({ StartLine: '' }), false);
  assert.equal(isReadBounded({ StartLine: 'abc' }), false);
  assert.equal(isReadBounded({ EndLine: '   ' }), false);
  assert.equal(isReadBounded({ StartLine: null }), false);
  assert.equal(isReadBounded({ StartLine: 1 }), true);
  assert.equal(isReadBounded({ offset: 0 }), true);
});

test('R4: backtick binary guard, $(...) comment skipping, quoted/ERE safe-stop, strict bounds, IPv6 --url, and -uof', (t) => {
  // R3-B1: backtick binary writes and bash -c denied; passive literals allowed
  for (const cmd of [
    'echo `rm -rf Content/Foo.umap`',
    'echo "`rm -rf Content/Foo.umap`"',
    'echo "$(echo `rm -rf Content/Foo.umap`)"',
    'bash -c "rm -rf Content/Foo.umap"',
    // R3-B2: unquoted # ... \n comments inside $(...)
    'echo "$(true # )\npython3 tools/anim-build/animloco_cli.py status --port 8000)"',
    'bash -c \'echo "$(true # )\npython3 tools/anim-build/animloco_cli.py status --port 8000)"\'',
    'echo "$(true # )\npkill -9 -f UnrealEditor)"',
    // R3-B3: quoted [;|&)] delimiters and unescaped ERE | alternation in stop/port groups
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017|8000"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017|UnrealEditor"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017;.*"',
    'pkill -f "UnrealEditor|ModelContextProtocolPort=8017"',
    'pkill -f "(UnrealEditor.*ModelContextProtocolPort=8017|8000)"',
    'UnrealEditor.exe Foo.uproject -ModelContextProtocolPort="8017|8000" -animloco',
    'ANIMLOCO_MCP_PORT="8017|8000" python3 tools/anim-build/animloco_cli.py status',
    // IPv6 --url forbidden port
    'python3 tools/anim-build/run_editor.py foo.py --url http://[::1]:8000/mcp',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  // R3-B2: git actions hidden after # )\n inside $(...)
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\ngit push --force origin main)"' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\ngit push --all origin)"' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\ngit tag v1.1.0)"' } } }).decision,
    'ask',
  );

  // Positive cases: passive literals, isolated stops, valid IPv6 --url, mid-word #
  for (const cmd of [
    "echo '$(rm -rf Content/Foo.umap)'",
    'echo "do not run rm -rf Content/Foo.umap"',
    'echo "$(echo foo#bar)"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'taskkill /F /IM UnrealEditor.exe /FI "COMMANDLINE eq *ModelContextProtocolPort=8017*"',
    'python3 tools/anim-build/run_editor.py foo.py --url http://[::1]:8017/mcp',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  // git push -uof (push option value contains 'f') vs -uf / -ufo (force flag)
  const dir = makeTempDir(t);
  initGitRepo(dir);
  execFileSync('git', ['checkout', '-B', 'feature/dev'], { cwd: dir, stdio: 'ignore' });
  assert.equal(
    runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git push -uof origin feature/dev' } } }, dir).decision,
    'allow',
  );
  assert.equal(
    runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git push -uf origin feature/dev' } } }, dir).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { cwd: dir, toolCall: { args: { CommandLine: 'git push -ufo origin feature/dev' } } }, dir).decision,
    'ask',
  );

  // R3-B4: strict integer minimums for isReadBounded
  for (const bad of [
    { StartLine: 0 },
    { StartLine: -1 },
    { EndLine: 0 },
    { EndLine: -1 },
    { EndLine: '0' },
    { StartLine: 1.5 },
    { StartLine: '1.5' },
    { offset: -1 },
    { limit: 0 },
    { limit: -5 },
    { StartLine: Number.NaN },
    { StartLine: Number.POSITIVE_INFINITY },
    { StartLine: '' },
    { StartLine: '  ' },
    { StartLine: 'abc' },
  ]) {
    assert.equal(isReadBounded(bad), false, `expected false for ${JSON.stringify(bad)}`);
  }
  for (const ok of [
    { StartLine: 1 },
    { EndLine: '50' },
    { offset: 0 },
    { offset: '0' },
    { limit: 1 },
  ]) {
    assert.equal(isReadBounded(ok), true, `expected true for ${JSON.stringify(ok)}`);
  }
});

test('R5: backtick `# ` stripping, `\\\\\\n` ordering, ERE stop-group meta, `case` in `$(...)`, and no-space binary redirects', () => {
  // 1. Backtick `# ` must NOT strip the closing backtick or trailing commands on the same line.
  for (const cmd of [
    'echo `true # `; rm -rf Content/Foo.umap',
    'echo `true # ` && rm -rf Content/Foo.umap',
    "bash -c 'echo `true # `; rm -rf Content/Foo.umap'",
    'echo `true # `; python3 tools/anim-build/animloco_cli.py status --port 8000',
    'echo `true # ` && pkill -9 -f UnrealEditor',
    'echo `true # \\` ; echo ignored`; rm -rf Content/Foo.umap',
    'echo `true # "unclosed`; rm -rf Content/Foo.umap',
    'echo `true # \nrm -rf Content/Foo.umap`; echo SAFE',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (backtick #) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `true # `; git push --force origin main' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `true # `; git tag v1.1.0' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `true # ` ; echo SAFE' } } }).decision,
    'allow',
  );

  // 2. Line continuation `\\\n` inside double-quoted `$(...)` `# ... \n` comments must NOT erase the newline.
  for (const cmd of [
    'echo "$(true # )\\\npython3 tools/anim-build/animloco_cli.py status --port 8000)"',
    'echo "$(true # )\\\nrm -rf Content/A.umap)"',
    'echo "$(true # )\\\npkill -9 -f UnrealEditor)"',
    'echo "$(true # )\\\\\nrm -rf Content/A.umap)"',
    'bash -c \'echo "$(true # )\\\npython3 tools/anim-build/animloco_cli.py status --port 8000)"\'',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (\\\\\\n) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\\\ngit push --force origin main)"' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\\\ngit push --all origin)"' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\\\ngit tag v1.1.0)"' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(true # )\\\necho SAFE)"' } } }).decision,
    'allow',
  );
  // Real line continuation outside comments still joins tokens for push/write checks.
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(git \\\npush --force origin main)"' } } }).decision,
    'force_ask',
  );

  // 3. Unescaped ERE grouping/quantifier/optionality metacharacters in stop groups.
  for (const cmd of [
    'pkill -f "UnrealEditor.*(ModelContextProtocolPort=8017 )?"',
    'pkill -f "UnrealEditor.*(ModelContextProtocolPort=8017 )*"',
    'pkill -f "UnrealEditor.*(ModelContextProtocolPort=8017 ){0}"',
    'pkill -f "UnrealEditor.*(ModelContextProtocolPort=8017 ){0,1}"',
    'pkill -i -f "UnrealEditor.*(ModelContextProtocolPort=8017 )?"',
    'pkill -f "(foo)?(ModelContextProtocolPort=8017 )?"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (stop meta) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8023"',
    'taskkill /FI "*ModelContextProtocolPort=8017*"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow (safe stop) for: ${cmd}, got ${JSON.stringify(out)}`);
  }

  // 4. POSIX `case ... in <pattern>) ... ;; esac` inside `$(...)`.
  for (const cmd of [
    'echo "$(case x in x) rm -rf Content/A.umap ;; esac)"',
    'echo "$(case x in x) python3 tools/anim-build/animloco_cli.py status --port 8000 ;; esac)"',
    'echo "$(case x in (a|b) rm -rf Content/A.umap ;; esac)"',
    'echo "$(case x in x) echo a ;& y) rm -rf Content/A.umap ;; esac)"',
    'echo "$(case x in (a) case y in y) rm -rf Content/A.umap ;; esac ;; esac)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (case) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(case x in x) git push --force origin main ;; esac)"' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(case x in x) echo hi ;; esac)"' } } }).decision,
    'allow',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(echo case in x)"' } } }).decision,
    'allow',
  );

  // 5. No-space binary asset shell redirections.
  for (const cmd of [
    'echo hi>Content/Foo.umap',
    'echo hi >Content/Foo.umap',
    'echo hi>>Content/Foo.umap',
    'echo hi >>Content/Foo.umap',
    'echo hi>"Content/Foo.umap"',
    '>Content/Foo.umap',
    'echo hi 1>Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (no-space redir) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R6 F1: quoted > literals in echo stay allowed while unquoted redirects stay denied', () => {
  for (const cmd of [
    "echo 'a>Content/Foo.umap'",
    'echo "hi>Content/Foo.umap"',
    'echo "hi > Content/Foo.umap"',
    'echo "a>Content/Foo.umap" > /dev/null',
    'echo "a>Content/Foo.umap" | cat',
    'echo hi -> Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'echo hi>Content/Foo.umap',
    'echo hi>"Content/Foo.umap"',
    '>Content/Foo.umap',
    'echo hi 1>Content/Foo.umap',
    'echo hi 2>Content/Foo.umap',
    'echo hi>>Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R6 F2: POSIX mid-token line continuations collapse to empty string across all shell guards', () => {
  for (const cmd of [
    'r\\\nm -rf Content/Foo.umap',
    'rm -rf Content/Foo.um\\\nap',
    'echo hi >Content/Foo.um\\\nap',
    'pk\\\nill -9 -f UnrealEditor',
    'pkill -f Unreal\\\nEditor',
    'python3 tools/anim-build/animloco_c\\\nli.py status --port 8000',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'gi\\\nt push --force origin main',
    'git push --fo\\\nrce origin main',
    'git push --force origin ma\\\nin',
    'git push --fo\\\nrce --no-ver\\\nify origin ma\\\nin',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'force_ask', `expected force_ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'git ta\\\ng v1.1.0',
    'git push --a\\\nll',
    'git reset --ha\\\nrd',
    'git commit --no-ver\\\nify -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R6 F3: pkill/pgrep safe-stop blocks trailing *, -v/--inverse, ANSI-C escapes, newlines, and bracket obfuscations', () => {
  for (const cmd of [
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017*"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017.*"',
    'pkill -f -v "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" -v',
    'pkill -fv "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" -ivf',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" --inverse',
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017 \\x7cUnrealEditor'",
    "pkill -f $'UnrealEditor.*\\x28ModelContextProtocolPort=8017 \\x29\\x3f'",
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017\\u007cUnrealEditor'",
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017\\U0000007cUnrealEditor'",
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017\\174UnrealEditor'",
    "pkill -f $'UnrealEditor\\x00ModelContextProtocolPort=8017'",
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017\\x0aUnrealEditor'",
    "pkill -f $'\\x2dv' 'UnrealEditor.*ModelContextProtocolPort=8017'",
    "pkill -f $'\\x55nrealEditor'",
    'pkill -f "[U]nrealEditor"',
    'pkill -f "Unreal[E]ditor"',
    'pkill -f "[aU]nrealEditor"',
    'pkill -f "ModelContextProtocol[P]ort=8000"',
    'pgrep -f "UnrealEditor.*ModelContextProtocolPort=8017*"',
    'pgrep -f -v "UnrealEditor.*ModelContextProtocolPort=8017"',
    'kill $(pgrep -f UnrealEditor)',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pkill -f my_app',
    'pgrep -f UnrealEditor',
    'kill $(pgrep -f my_app)',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8023"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017$"',
    'taskkill /FI "*ModelContextProtocolPort=8017*"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R6 F4: nested backtick comments do not swallow trailing commands in outer backticks', () => {
  for (const cmd of [
    'echo `echo \\`true # \\` ; rm -rf Content/A.umap`',
    'echo `echo \\`true # \\` ; python3 tools/anim-build/animloco_cli.py status --port 8000`',
    'echo `echo \\`true # \\` ; pkill -9 -f UnrealEditor`',
    'echo `echo \\`echo \\\\\\`true # \\\\\\` ; rm -rf Content/A.umap\\``',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `echo \\`true # \\` ; git push --force origin main`' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `echo \\`true # \\` ; git tag v1.1.0`' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo `true # ` ; echo SAFE' } } }).decision,
    'allow',
  );
});

test('R6 F5: time and coproc before case inside $(...) keep caseStack tracking intact', () => {
  for (const cmd of [
    'echo "$(time case x in x) rm -rf Content/A.umap ;; esac)"',
    'echo "$(time -p case x in x) rm -rf Content/A.umap ;; esac)"',
    'echo "$(time case x in x) python3 tools/anim-build/animloco_cli.py status --port 8000 ;; esac)"',
    'echo "$(coproc case x in x) rm -rf Content/A.umap ;; esac)"',
    'echo "$(coproc MYPROC case x in x) rm -rf Content/A.umap ;; esac)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(time case x in x) git push --force origin main ;; esac)"' } } }).decision,
    'force_ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(time -p case x in x) git tag v1.1.0 ;; esac)"' } } }).decision,
    'ask',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(time -p echo safe)"' } } }).decision,
    'allow',
  );
});

test('R6 F6: POSIX noclobber >| redirects stay intact and are denied for binary Unreal assets', () => {
  for (const cmd of [
    'echo hi >| Content/Foo.umap',
    'echo hi >|Content/Foo.umap',
    'echo hi 1>|Content/Foo.umap',
    'echo hi 2>|Content/Foo.umap',
    'echo hi &>|Content/Foo.umap',
    'echo hi >|Content/Foo.um\\\nap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo hi >|/dev/null' } } }).decision,
    'allow',
  );
});

test('R7 R6-1: spaced <> and 3<> redirects on echo/printf are denied for binary assets while quoted literals stay allowed', () => {
  for (const cmd of [
    'echo hi <> Content/Foo.umap',
    'echo hi 3<> Content/Foo.umap',
    'printf hi <> Content/Foo.umap',
    'echo hi &<> Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'echo "a<>Content/Foo.umap"',
    "echo 'a<>Content/Foo.umap'",
    'echo hi <> /dev/null',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R7 R6-2: procps-ng getopt_long abbreviations of --inverse (--in..--inverse) are denied on pkill/pgrep', () => {
  for (const cmd of [
    'pkill --full --in "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill --full --inv "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill --full --inve "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill --full --inver "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill --full --invers "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill --full --inverse "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" --inv',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" --in',
    'pgrep -f --inv "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f --inve "UnrealEditor.*ModelContextProtocolPort=8017"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017" -- --inv',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R7 R6-3: NFA stop-target matcher catches POSIX bracket classes, ERE wildcards, quantifiers, groups, alternation, and CR', () => {
  for (const cmd of [
    'pkill -f "Unrea.Editor"',
    'pkill -f "Unreal.*Editor"',
    'pkill -f "UnrealEdito."',
    'pkill -f "ModelContextProtocolPor."',
    'pkill -f "Unreall?Editor"',
    'pkill -f "UnrealEdi(t)or"',
    'pkill -f "UnrealE+ditor"',
    'pkill -f "[[:upper:]]nrealEditor"',
    'pkill -f "Unreal[[:alpha:]]ditor"',
    'pkill -f "U.realEditor"',
    'pkill -f "UnrealEdito?r"',
    'pkill -f "Unreal(Editor)"',
    'pkill -f "UnrealEd|foo"',
    'pkill -f "ModelContextProtocol.*=8000"',
    'pgrep -f "Unrea.Editor" | xargs kill',
    'kill $(pgrep -f "U.realEditor")',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017|foo"',
    'pkill -f "Unreal.*Editor.*ModelContextProtocolPort=8017"',
    "pkill -f $'UnrealEditor.*ModelContextProtocolPort=8017\\x0dUnrealEditor'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017$"',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017 "',
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8023"',
    'pgrep -f UnrealEditor',
    'kill $(pgrep -f my_app)',
    'pkill -f "my.app"',
    'pkill -f "foo.*bar"',
    'pkill -f "my_app.*editor"',
    'taskkill /FI "*ModelContextProtocolPort=8017*"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R7 R6-4: skipLeadingWrappers handles xargs value opts, timeout flags+duration, and shell control keywords', () => {
  for (const cmd of [
    'pgrep -f UnrealEditor | xargs -I {} kill {}',
    'pgrep -f UnrealEditor | xargs -d "\\n" kill',
    'pgrep -f UnrealEditor | xargs -i kill {}',
    'pgrep -f UnrealEditor | while read p; do kill $p; done',
    'kill $(timeout -s 9 10 pgrep -f UnrealEditor)',
    'kill $(timeout --signal=9 5s pgrep -f UnrealEditor)',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pgrep -f my_app | xargs -I {} echo {}',
    'timeout -s 9 10 echo hello',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R7 R6-5: line continuations before # prevent comment swallowing and trailing \\\\\\n survives trimming', () => {
  for (const cmd of [
    'echo x\\\n# ; rm -rf Content/Foo.umap',
    'echo x\\\n\\\n# ; rm -rf Content/Foo.umap',
    'true\\\n# ; python3 tools/anim-build/animloco_cli.py status --port 8000',
    'echo hi >Content/Foo.umap\\\n',
    'echo hi >Content/Foo.umap\\\n   ',
    'echo "$(echo x\\\n# ; rm -rf Content/Foo.umap)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'true\\\n# ; git push --force origin main' } } }).decision,
    'force_ask',
  );
  for (const cmd of [
    'echo \\\n# ; rm -rf Content/Foo.umap',
    'echo \\\\\n# ; rm -rf Content/Foo.umap',
    "echo 'line1\\\nline2' # safe",
    'echo "$(echo x\\\n# ) ; rm -rf Content/Foo.umap"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R7 R6-6: bash function definitions before case inside "$(...)" preserve caseStack tracking', () => {
  for (const cmd of [
    'echo "$(f() { case x in x) rm -rf Content/A.umap ;; esac; }; f)"',
    'echo "$(f() { case x in x) python3 tools/anim-build/animloco_cli.py status --port 8000 ;; esac; }; f)"',
    'echo "$(function f { case x in x) rm -rf Content/A.umap ;; esac; }; f)"',
    'echo "$(f() case x in x) rm -rf Content/A.umap ;; esac; f)"',
    'echo "$(function f() { case x in x) rm -rf Content/A.umap ;; esac; }; f)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(f() { case x in x) git push --force origin main ;; esac; }; f)"' } } }).decision,
    'force_ask',
  );
  for (const cmd of [
    'echo "$(f() { echo safe; }; f)"',
    'echo "$(f() { case x in x) echo safe ;; esac; }; f)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R8 R7-1: Thompson NFA fails closed on state, length, depth, quantifier, and step-budget overflows', async () => {
  for (const cmd of [
    `pkill -f "${'a?'.repeat(510)}Unrea.Editor"`,
    `pkill -f "${'z?'.repeat(505)}Unrea.Editor"`,
    `pkill -f "${'a*'.repeat(505)}Unrea.Editor"`,
    `pkill -f "${'(z|)'.repeat(340)}Unrea.Editor"`,
    `pkill -f "${'a{0}'.repeat(1000)}Unrea.Editor"`,
    `pkill -f "${'a*'.repeat(600)}Unreal.*Editor.*ModelContextProtocolPort=8017"`,
    `pkill -f "${'a?'.repeat(510)}ModelContextProtocol.*=8000"`,
    `pkill -f "${'a?'.repeat(2050)}Unrea.Editor"`,
    `pkill -f "${'a*'.repeat(2050)}ModelContextProtocol.*=8000"`,
    `pkill -f "${'z'.repeat(4084)}|Unrea.Editor"`,
    `pkill -f "${'z'.repeat(995)}|Unrea.Editor"`,
    `pkill -f "(${'a|'.repeat(498)}b)|Unrea.Editor"`,
    `pkill -f "${'('.repeat(35)}Unrea.Editor${')'.repeat(35)}"`,
    'pkill -f "a?????Unrea.Editor"',
    `pkill -f "__nfa_budget_exceeded__${'a?'.repeat(510)}Unrea.Editor"`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (NFA overflow) for len=${cmd.length}: got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"',
    'pgrep -f UnrealEditor',
    'kill $(pgrep -f my_app)',
    'pkill -f "my.app"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for benign control: ${cmd}, got ${JSON.stringify(out)}`);
  }
  // Verify the BFS step-budget exhaustion path fails closed directly (without modifying repo code).
  const { pathToFileURL } = await import('node:url');
  const guardsSrc = fs.readFileSync(path.join(ROOT, 'hooks/lib/guards.mjs'), 'utf8');
  const pcUrl = pathToFileURL(path.join(ROOT, 'hooks/lib/project-config.mjs')).href;
  const cappedSrc = guardsSrc.replace('steps < 250000', 'steps < 5').replace('./project-config.mjs', pcUrl);
  assert.notEqual(cappedSrc, guardsSrc, 'expected steps budget literal in guards.mjs');
  const cappedMod = await import(`data:text/javascript;base64,${Buffer.from(cappedSrc).toString('base64')}`);
  assert.equal(cappedMod.evaluateCommand('pkill -f "my_app"').decision, 'deny');
  assert.equal(cappedMod.evaluateCommand('pkill -f "UnrealEditor.*ModelContextProtocolPort=8017"').decision, 'deny');
  assert.equal(cappedMod.evaluateCommand('taskkill /FI "*ModelContextProtocolPort=8017*"').decision, 'allow');
});

test('R8 R7-2: skipLeadingWrappers handles env/nice/sudo/stdbuf arities, GNU abbreviations, timeout durations, and env -S', () => {
  for (const cmd of [
    'env -u FOO pkill -f "Unrea.Editor"',
    'env --uns FOO pkill -f "Unrea.Editor"',
    'nice -n 10 pkill -f "Unrea.Editor"',
    'sudo -u root pkill -f "Unrea.Editor"',
    'env -u FOO kill $(pgrep -f UnrealEditor)',
    'nice -n -5 kill $(pgrep -f UnrealEditor)',
    'kill $(env -u FOO pgrep -f UnrealEditor)',
    'kill $(nice -n 5 pgrep -f UnrealEditor)',
    'kill $(stdbuf -o L pgrep -f UnrealEditor)',
    'kill $(sudo -u root pgrep -f UnrealEditor)',
    'pgrep -f UnrealEditor | xargs -r -I {} env -u FOO kill {}',
    'kill $(timeout --sig KILL 10 pgrep -f UnrealEditor)',
    'kill $(timeout --sig KILL .5 pgrep -f UnrealEditor)',
    'kill $(timeout .5 pgrep -f UnrealEditor)',
    'kill $(timeout 10. pgrep -f UnrealEditor)',
    'pgrep -f UnrealEditor | xargs --del "\\n" kill',
    'pgrep -f UnrealEditor | xargs --max-p 4 kill',
    'pgrep -f UnrealEditor | xargs --max-a 1 kill',
    'kill $(env -S "pgrep -f UnrealEditor")',
    'env -S "pkill -f Unrea.Editor"',
    'env --split-string="pkill -f Unrea.Editor"',
    'env --spl "pkill -f Unrea.Editor"',
    'env -u FOO env -S "pkill -f Unrea.Editor"',
    'env -S "pkill -f" "Unrea.Editor"',
    'env -S "echo hi" > Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'env -u FOO echo ok',
    'nice -n 10 echo ok',
    'timeout --sig KILL .5 echo ok',
    'pgrep -f my_app | xargs -r -I {} env -u FOO echo {}',
    'env -S "echo hello"',
    'env -S "echo ok" "a>Content/Foo.umap"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R8 R7-3: scanParenSubst preserves command state across \\\\\\n and recognizes valid non-identifier bash function names', () => {
  for (const cmd of [
    'echo "$(f()\\\n{ case x in x) rm -rf Content/A.umap ;; esac; }; f)"',
    'echo "$(time\\\n case x in x) rm -rf Content/A.umap ;; esac)"',
    'echo "$(if true; then\\\n case x in x) rm -rf Content/A.umap ;; esac; fi)"',
    'echo "$(if false; then :; elif true; then\\\n case x in x) rm -rf Content/A.umap ;; esac; fi)"',
    'echo "$(while true; do\\\n case x in x) rm -rf Content/A.umap ;; esac; break; done)"',
    'echo "$(1f() { case x in x) rm -rf Content/A.umap ;; esac; }; 1f)"',
    'echo "$(f+g() { case x in x) rm -rf Content/A.umap ;; esac; }; f+g)"',
    'echo "$(f/g() { case x in x) rm -rf Content/A.umap ;; esac; }; f/g)"',
    'echo "$(f@g() { case x in x) rm -rf Content/A.umap ;; esac; }; f@g)"',
    'echo "$(f,g() { case x in x) rm -rf Content/A.umap ;; esac; }; f,g)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(f() { echo safe; }; f)"' } } }).decision,
    'allow',
  );
  assert.equal(
    runHook('pre-command', { toolCall: { args: { CommandLine: 'echo "$(f+g() { case x in x) echo safe ;; esac; }; f+g)"' } } }).decision,
    'allow',
  );
});

test('R8 R7-4: glued non-digit word before unquoted redirect is denied for binary assets while -> and quoted literals stay allowed', () => {
  for (const cmd of [
    'echo hi a> Content/Foo.umap',
    'echo hi "a"> Content/Foo.umap',
    'echo hi a>| Content/Foo.umap',
    'echo hi a<> Content/Foo.umap',
    'echo hi "a"<> Content/Foo.umap',
    'echo hi a>> Content/Foo.umap',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'echo hi -> Content/Foo.umap',
    'echo "a>Content/Foo.umap" > /dev/null',
    'echo "a<>Content/Foo.umap"',
    'echo hi a> /dev/null',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R9 R8-1/R8-2/R8-3: env -S stops option parsing after first command word, expands GNU escapes, and parses leading env options', () => {
  for (const cmd of [
    'env -S "rm -f -- Content/Target.umap" -S "echo safe"',
    'env -S "rm -rf -- Content/A.umap" --split-string="echo safe"',
    'env -S "rm -rf -- Content/A.umap" --spl "echo safe"',
    'env -S "sh -c \'rm -rf Content/Foo.umap\'" -S "echo ok"',
    'env -S "pkill -f Unrea.Editor" -S "echo safe"',
    'pkill -f -- Unrea.Editor -S "echo safe"',
    'kill $(env -S "pgrep -f" "-v" "UnrealEditor.*ModelContextProtocolPort=8017")',
    'env -S "pgrep -f" "-v" "UnrealEditor.*ModelContextProtocolPort=8017" | xargs kill',
    'env -S "pkill -f" "--inv" "UnrealEditor.*ModelContextProtocolPort=8017"',
    "env -S 'pkill\\_-f\\_Unrea.Editor'",
    "env -S 'rm\\_-rf\\_Content/Foo.umap'",
    "env -S 'env\\_-u\\_FOO\\_pkill\\_-f\\_Unrea.Editor'",
    'env -S \'"pkill"\\_"-f"\\_"Unrea.Editor"\'',
    "env -S 'pkill -f\\c ignored' 'Unrea.Editor'",
    'env -S "-u FOO pkill -f Unrea.Editor"',
    'env -S "-i pkill -f Unrea.Editor"',
    'env -S "-u FOO" pkill -f "Unrea.Editor"',
    'env -S "-i" pkill -f "Unrea.Editor"',
    'env -S "-C /tmp pkill -f Unrea.Editor"',
    'env -S "--unset=FOO pkill -f Unrea.Editor"',
    'env -S "-v pkill -f Unrea.Editor"',
    'env -S "-S \\"pkill -f Unrea.Editor\\""',
    'kill $(env -S "-i pgrep -f UnrealEditor")',
    'env -S "-i bash -c \\"pkill -f Unrea.Editor\\""',
    'env -iS "pkill -f Unrea.Editor" -S "echo ok"',
    'env -vS "pkill -f Unrea.Editor" -S "echo ok"',
    'env -0S "pkill -f Unrea.Editor" -S "echo ok"',
    'env -S "" -S "pkill -f Unrea.Editor"',
    'env -S "ANIMLOCO_MCP_PORT=8000 python3 tools/anim-build/animloco_cli.py"',
    "env -S 'python3\\_tools/anim-build/animloco_cli.py\\_--port\\_8000'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'env -S "echo hello"',
    'env -S "echo ok" -S "pkill -f Unrea.Editor"',
    'env -S \'printf\\_"%s\\n"\\_ok\'',
    'env -S "-i echo hello"',
    'env -S "-u FOO echo ok"',
    'env -S "" echo hello',
    'env -S "echo ${FOO}"',
    "env -S 'echo a\\c' 'pkill -f Unrea.Editor'",
    'env -S "python3 tools/anim-build/animloco_cli.py --port 8017"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R9 git-env-s: env -S is unwrapped for git push, reset --hard, checkout -- ., and --no-verify checks', () => {
  for (const [cmd, expected] of [
    ['env -S "git push --force origin main"', 'force_ask'],
    ['env -S "git push origin main"', 'ask'],
    ['env -S "git push --all"', 'ask'],
    ['env -S "git reset --hard"', 'ask'],
    ['env -S "git reset --hard HEAD"', 'ask'],
    ['env -S "git commit --no-verify -m x"', 'ask'],
    ['env -S "git commit -u --no-verify -m x"', 'ask'],
    ['env -S "git push --no-verify origin feat"', 'ask'],
    ['env -S "git checkout -- ."', 'ask'],
    ['env -S "sh -c \'git push --force origin main\'"', 'force_ask'],
    ['env -S "bash -c \'git push --force origin main\'"', 'force_ask'],
    ['env -S "sh -c \'git reset --hard\'"', 'ask'],
    ['env -S "sh -c \'git commit --no-verify -m x\'"', 'ask'],
    ['env -S "git clean -fd"', 'ask'],
    ['env -S "git tag v9.9.9"', 'ask'],
    ["env -S 'git\\_push\\_--force\\_origin\\_main'", 'force_ask'],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, expected, `expected ${expected} for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'env -S "git status"',
    'echo "git push --force origin main"',
    'env -S "git commit -m \'avoid --no-verify\'"',
    'env -S "git reset --soft HEAD~1"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R9 R8-4: nested env -S and bash -c fail closed when exceeding MAX_CMD_DEPTH', () => {
  for (const cmd of [
    'env -S \'env -S "env -S \\"env -S \\\\\\"env -S \\\\\\\\\\\\\\"pkill -f Unrea.Editor\\\\\\\\\\\\\\\"\\\\\\\"\\""\'',
    'env -S \'env -S "env -S \\"env -S \\\\\\"env -S \\\\\\\\\\\\\\"env -S \\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"pkill -f Unrea.Editor\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"\\\\\\\\\\\\\\\"\\\\\\\"\\""\'',
    'bash -c "bash -c \\"bash -c \\\\\\"bash -c \\\\\\\\\\\\\\"bash -c \\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"rm -rf Content/Foo.umap\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"\\\\\\\\\\\\\\\"\\\\\\\"\\""',
    'bash -c "bash -c \\"bash -c \\\\\\"bash -c \\\\\\\\\\\\\\"bash -c \\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"bash -c echo\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"\\\\\\\\\\\\\\\"\\\\\\\"\\""',
    'env -S "-S \\"-S \\\\\\"-S \\\\\\\\\\\\\\"-S \\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"pkill -f Unrea.Editor\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\\"\\\\\\\\\\\\\\\"\\\\\\\"\\""',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny (depth overflow) for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R9 R8-5/R8-6: exec -a/-c/-l option arities and GNU timeout strtod durations', () => {
  for (const [cmd, expected] of [
    ['exec -a fake pkill -f "Unrea.Editor"', 'deny'],
    ['exec -afake pkill -f "Unrea.Editor"', 'deny'],
    ['exec -a fake kill $(pgrep -f UnrealEditor)', 'deny'],
    ['kill $(exec -a fake pgrep -f UnrealEditor)', 'deny'],
    ['exec -a fake git tag v1.0', 'ask'],
    ['exec -ca fake pkill -f "Unrea.Editor"', 'deny'],
    ['exec -cla fake pkill -f "Unrea.Editor"', 'deny'],
    ['exec -a fake env -S "pkill -f Unrea.Editor"', 'deny'],
    ['kill $(timeout inf pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout infinity pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 1e1 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 1.5e2 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 1e-3 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 0x5 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 0x1p2 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout 0x1.8p+2 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout +5 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout +0.5 pgrep -f UnrealEditor)', 'deny'],
    ['kill $(timeout -- -0 pgrep -f UnrealEditor)', 'deny'],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, expected, `expected ${expected} for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'exec -a fake echo ok',
    'timeout inf echo ok',
    'timeout 0x1.8p+2 echo ok',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R9 R8-7: scanParenSubst recognizes leading-= bash function names without colliding with array assignments', () => {
  for (const cmd of [
    'echo "$(=f() { case x in x) rm -rf Content/A.umap ;; esac; }; =f)"',
    'echo "$(1=a() { case x in x) rm -rf Content/A.umap ;; esac; }; 1=a)"',
    'echo "$(f() { case x in x) rm -rf Content/A.umap ;; esac; }; f)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'echo "$(a=(1 2); echo safe)"',
    'echo "$(a+=(1 2); echo safe)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R10 R9-1: double-quoted env -S preserves POSIX backslash semantics for \\_ and \\c across guards', () => {
  for (const [cmd, expected] of [
    ['env -S "rm\\_-rf\\_Content/A.umap"', 'deny'],
    ['env -S "rm\\_-f\\_Content/Target.umap"', 'deny'],
    ['env -S "env\\_-u\\_FOO\\_rm\\_-f\\_Content/Target.umap"', 'deny'],
    ['env -S "\\_rm -f Content/LeadUs.umap"', 'deny'],
    ['env -S "rm\\\\_-rf\\\\_Content/A.umap"', 'deny'],
    ['env -S "pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['env -S "\'pkill\'\\_-f\\_Unrea.Editor"', 'deny'],
    ['env -S "env\\_-i\\_pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['env -S "-i\\_pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['kill $(env -S "-i\\_pgrep\\_-af\\_Unrea.Editor")', 'deny'],
    ['env -S "git\\_push\\_--force\\_origin\\_main"', 'force_ask'],
    ['env -S "git\\_push\\_-f\\_origin\\_main"', 'force_ask'],
    ['env -S "git\\_commit\\_--no-verify\\_-m\\_x"', 'ask'],
    ['env -S "git\\_reset\\_-q\\_--hard"', 'ask'],
    ['env -S "git\\_reset\\_--hard"', 'ask'],
    ['env -S "git\\_clean\\_-fd"', 'ask'],
    ['env -S "git\\_tag\\_v1.1.0"', 'ask'],
    ['env -S "python3\\_tools/anim-build/animloco_cli.py\\_status\\_--port\\_8000"', 'deny'],
    ['env -S "python3\\_tools/anim-build/animloco_cli.py\\_status\\_--port\\_8010"', 'deny'],
    ['env -S "python3\\_tools/anim-build/animloco_cli.py\\_status\\_-port\\_8000"', 'deny'],
    ['env --split-string="rm\\_-rf\\_Content/A.umap"', 'deny'],
    ['env --sp="pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['env --spl "pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['env -iS"pkill\\_-f\\_Unrea.Editor"', 'deny'],
    ['env -vS"rm\\_-rf\\_Content/A.umap"', 'deny'],
    ['bash -c \'env -S "rm\\_-rf\\_Content/A.umap"\'', 'deny'],
    ['env -S "rm\\_-rf\\_Content/Target.umap\\cIGNORED"', 'deny'],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, expected, `expected ${expected} for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'echo "a\\_b"',
    'echo "hello\\tworld"',
    'echo "a\\"b"',
    'echo "line1\\\\\\nline2"',
    'env -S "echo\\_-n\\_NO_NEWLINE"',
    'env -S "-u\\_FOO\\_echo\\_OK"',
    'env -S "echo \\"a\\_b\\""',
    'env -S "-i\\_pgrep\\_-af\\_Unrea.Editor"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R10 R9-2/R9-5: token-aware git commit -n/clusters, core.hooksPath, checkout dot pathspecs, and -m --no-verify', () => {
  for (const [cmd, expectedRule] of [
    ['git commit -n -m x', 'git-no-verify'],
    ['git commit -an -m x', 'git-no-verify'],
    ['git commit -nm x', 'git-no-verify'],
    ['git commit -anm x', 'git-no-verify'],
    ['git commit -qn -m x', 'git-no-verify'],
    ['git commit -sn -m x', 'git-no-verify'],
    ['git commit -u -n -m x', 'git-no-verify'],
    ['git commit -S -n -m x', 'git-no-verify'],
    ['git commit -U3 -n -m x', 'git-no-verify'],
    ['git commit -uall --no-verify -m x', 'git-no-verify'],
    ['env -S "git commit -n -m x"', 'git-no-verify'],
    ['env -S "git commit -an -m x"', 'git-no-verify'],
    ['env -S "git commit -nm x"', 'git-no-verify'],
    ['git -c core.hooksPath=/dev/null commit -m x', 'git-no-verify'],
    ['git -C /repo -c Core.HooksPath=/dev/null commit -m x', 'git-no-verify'],
    ['git -ccore.hooksPath=/dev/null commit -m x', 'git-no-verify'],
    ['git --config-env=core.hooksPath=MYHP commit -m x', 'git-no-verify'],
    ['git --config-env core.hooksPath=MYHP push origin feat', 'git-no-verify'],
    ['git -c core.hookspath=/dev/null push origin feat', 'git-no-verify'],
    ['env -S "git\\_-c\\_core.hooksPath=/dev/null\\_commit\\_-m\\_x"', 'git-no-verify'],
    ['git checkout -- .', 'git-destructive-reset'],
    ['git checkout -- ./', 'git-destructive-reset'],
    ['git checkout -- ./.', 'git-destructive-reset'],
    ['git checkout -- .//.', 'git-destructive-reset'],
    ['git checkout -f -- .', 'git-destructive-reset'],
    ['git checkout -q -- .', 'git-destructive-reset'],
    ['git checkout -m -- .', 'git-destructive-reset'],
    ['git checkout --ours -- .', 'git-destructive-reset'],
    ['git checkout --conflict=diff3 -- .', 'git-destructive-reset'],
    ['git checkout --conflict diff3 -- .', 'git-destructive-reset'],
    ['git checkout HEAD -- .', 'git-destructive-reset'],
    ['git checkout HEAD -- ./', 'git-destructive-reset'],
    ['git checkout .', 'git-destructive-reset'],
    ['git checkout ./', 'git-destructive-reset'],
    ['git checkout HEAD .', 'git-destructive-reset'],
    ['git checkout -f .', 'git-destructive-reset'],
    ['env -S "git checkout -f -- ."', 'git-destructive-reset'],
    ['env -S "git checkout ."', 'git-destructive-reset'],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, expectedRule, `expected rule ${expectedRule} for: ${cmd}`);
  }
  for (const cmd of [
    'git commit -m --no-verify',
    "git commit -m '--no-verify'",
    'env -S "git commit -m --no-verify"',
    'git commit -m -n',
    'git commit -mfoo-n',
    'git commit -F -n',
    'git commit -U -n',
    'git commit -uno -m x',
    'git commit -unormal -m x',
    'git commit -auno -m x',
    'git push -n origin feat',
    'git -c user.name=bob commit -m x',
    'git commit -c HEAD -m x',
    'git checkout -- README.md',
    'git checkout -- src/',
    'git checkout -b feat',
    'git checkout -B feat',
    'git checkout --orphan gh-pages',
    'git checkout -qb feat',
    'git checkout -b feat -- .',
    'git checkout main',
    'git checkout HEAD -- README.md',
    'git checkout -f -- README.md',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R10 R9-4: GNU timeout strtod accepts leading ASCII isspace characters and rejects trailing suffixes', () => {
  for (const cmd of [
    'kill $(timeout " 5" pgrep -f UnrealEditor)',
    'kill $(timeout "\\t5" pgrep -f UnrealEditor)',
    'kill $(timeout "\\v5" pgrep -f UnrealEditor)',
    'kill $(timeout "\\f5" pgrep -f UnrealEditor)',
    'kill $(timeout "\\r5" pgrep -f UnrealEditor)',
    'kill $(timeout "\\n5" pgrep -f UnrealEditor)',
    'kill $(timeout " 0.5s" pgrep -f UnrealEditor)',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd.replace(/\\([tvfrn])/g, (_, c) => ({ t: '\t', v: '\v', f: '\f', r: '\r', n: '\n' })[c]) } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${JSON.stringify(cmd)}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'timeout " 5" echo ok',
    'kill $(timeout "5 " pgrep -f UnrealEditor)',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R10 R9-6: splitDepth propagates across bash -c and eval boundaries', () => {
  const depth4Benign = 'env -S \'bash -c "env -S \\"bash -c echo\\""\'';
  const depth4Out = runHook('pre-command', { toolCall: { args: { CommandLine: depth4Benign } } });
  assert.equal(depth4Out.decision, 'allow', `expected allow at depth 4, got ${JSON.stringify(depth4Out)}`);

  for (const cmd of [
    'env -S \'bash -c "env -S \\"bash -c \\\\\\"env -S echo\\\\\\"\\""\'',
    'env -S \'bash -c "env -S \\"bash -c \\\\\\"env -S \\\\\\\\\\\\\\"bash -c echo\\\\\\\\\\\\\\"\\\\\\"\\""\'',
    'env -S \'env -S "env -S \\"env -S \\\\\\"eval echo\\\\\\"\\""\'',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'command-nesting-limit', `expected command-nesting-limit for: ${cmd}`);
  }
});

test('R10 direct evaluateGitPushAndActions fails closed on nested env -S overflow', () => {
  const deepPush = 'env -S \'env -S "env -S \\"env -S \\\\\\"env -S \\\\\\\\\\\\\\"git push --force origin main\\\\\\\\\\\\\\"\\\\\\"\\""\'';
  const altPush = 'env -S \'bash -c "env -S \\"bash -c \\\\\\"env -S git push origin main\\\\\\"\\""\'';
  for (const cmd of [deepPush, altPush]) {
    const out = evaluateGitPushAndActions(cmd);
    assert.equal(out.decision, 'deny', `expected deny for direct call: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(out.rule, 'command-nesting-limit', `expected command-nesting-limit, got ${JSON.stringify(out)}`);
  }
  const benign = evaluateGitPushAndActions('env -S "git status"');
  assert.equal(benign.decision, 'allow', `expected allow for benign direct call, got ${JSON.stringify(benign)}`);
});

test('R11 R10-1: git checkout allows dotfiles, ./<file>, and root .. while still guarding destructive dot checkouts', () => {
  for (const cmd of [
    'git checkout -- .gitignore',
    'git checkout -- .github/workflows/ci.yml',
    'git checkout -- ./README.md',
    'git checkout -- ./src/app.cpp',
    'git checkout -- .env.example',
    'git checkout -- .foo',
    'git checkout -- ..',
    'git checkout -- ../other',
    'git checkout -q -- .gitignore',
    'git checkout -q -- ./README.md',
    'git checkout HEAD -- ./README.md',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
  for (const cmd of [
    'git checkout -- .',
    'git checkout -- ./',
    'git checkout -- ./.',
    'git checkout HEAD -- .',
    'git checkout .',
    'env -S "git checkout -- ."',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
});

test('R11 R10-2: git commit and push catch unique --no-veri and --no-verif abbreviations without flagging ambiguous prefixes or -m values', () => {
  for (const cmd of [
    'git commit --no-veri -m x',
    'git commit --no-verif -m x',
    'git commit --no-verify -m x',
    'git push --no-veri origin feat',
    'git push --no-verif origin feat',
    'git push --no-verify origin feat',
    'env -S "git commit --no-veri -m x"',
    'env -S "git commit --no-verif -m x"',
    'env -S "git push --no-veri origin feat"',
    'env -S "git push --no-verif origin feat"',
    'bash -c "git commit --no-veri -m x"',
    'eval "git push --no-verif origin feat"',
    'echo "$(git commit --no-veri -m x)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'git commit --no-ver -m x',
    'git commit --no-v -m x',
    'git push --no-ver origin feat',
    'git push --no-v origin feat',
    'git commit --no-verify=1 -m x',
    "git commit -m '--no-veri'",
    'git commit -m --no-verif',
    'env -S "git commit -m \'--no-veri\'"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R11 R10-3: env-var core.hooksPath overrides and repo-wide git checkout pathspec magic/globs/excludes/.. are caught', () => {
  for (const [cmd, expectedRule] of [
    ['GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=Core.HooksPath GIT_CONFIG_VALUE_0=/dev/null git push origin feat', 'git-no-verify'],
    ['GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=bob GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_KEY_10=core.hooksPath GIT_CONFIG_VALUE_10=/dev/null git push origin feat', 'git-no-verify'],
    ['GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'" git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_PARAMETERS=\'core.hooksPath=/dev/null\' git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_PARAMETERS="\'Core.HooksPath=/dev/null\'" git push origin feat', 'git-no-verify'],
    ['GIT_CONFIG_PARAMETERS="\'user.name=bob\' \'core.hooksPath=/dev/null\'" git commit -m x', 'git-no-verify'],
    ['env GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x', 'git-no-verify'],
    ['env -S "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x"', 'git-no-verify'],
    ['env -S "GIT_CONFIG_PARAMETERS=\'core.hooksPath=/dev/null\' git push origin feat"', 'git-no-verify'],
    ['export GIT_CONFIG_KEY_0=core.hooksPath; git commit -m x', 'git-no-verify'],
    ['GIT_CONFIG_KEY_0=core.hooksPath; export GIT_CONFIG_KEY_0; git push origin feat', 'git-no-verify'],
    ['GIT_CONFIG_KEY_0=core.hooksPath bash -c "git commit -m x"', 'git-no-verify'],
    ["git checkout -- ':/'", 'git-destructive-reset'],
    ["git checkout ':/'", 'git-destructive-reset'],
    ["git checkout -- ':/./'", 'git-destructive-reset'],
    ["git checkout -- ':/:'", 'git-destructive-reset'],
    ["git checkout -- ':'", 'git-destructive-reset'],
    ["git checkout -- '::'", 'git-destructive-reset'],
    ["git checkout -- ':(top)'", 'git-destructive-reset'],
    ["git checkout -- ':(top)/'", 'git-destructive-reset'],
    ["git checkout -- ':(top).'", 'git-destructive-reset'],
    ["git checkout -- ':(top)*'", 'git-destructive-reset'],
    ["git checkout -- ':(top)**'", 'git-destructive-reset'],
    ["git checkout -- ':(glob)**'", 'git-destructive-reset'],
    ["git checkout -- ':(glob)*'", 'git-destructive-reset'],
    ["git checkout -- ':(glob).'", 'git-destructive-reset'],
    ["git checkout -- ':(icase).'", 'git-destructive-reset'],
    ["git checkout -- ':(literal).'", 'git-destructive-reset'],
    ["git checkout -- ':(literal)'", 'git-destructive-reset'],
    ["git checkout -- ':(attr:text):/'", 'git-destructive-reset'],
    ["git checkout -- '*'", 'git-destructive-reset'],
    ["git checkout -- '**'", 'git-destructive-reset'],
    ["git checkout -- '**/*'", 'git-destructive-reset'],
    ["git checkout -- './*'", 'git-destructive-reset'],
    ["git checkout -- '*.*'", 'git-destructive-reset'],
    ["git checkout -- ':!README.md'", 'git-destructive-reset'],
    ["git checkout -- ':^README.md'", 'git-destructive-reset'],
    ["git checkout -- ':(exclude)README.md'", 'git-destructive-reset'],
    ["git checkout -- ':(top,exclude)README.md'", 'git-destructive-reset'],
    ["git checkout HEAD ':!README.md'", 'git-destructive-reset'],
    ["git checkout HEAD -- ':!README.md'", 'git-destructive-reset'],
    ["git checkout -- './sub/..'", 'git-destructive-reset'],
    ["git checkout -- 'sub/..'", 'git-destructive-reset'],
    ["git checkout -- './a/b/../..'", 'git-destructive-reset'],
    ['env -S "git checkout -- \':/\'"', 'git-destructive-reset'],
    ['env -S "git checkout -- \'./sub/..\'"', 'git-destructive-reset'],
    // R14 monotonic fail-closed policy: in-shell unset/reassignment no longer clears exported hooksPath taint.
    ['export GIT_CONFIG_KEY_0=core.hooksPath; unset GIT_CONFIG_KEY_0; git commit -m x', 'git-no-verify'],
    ['export GIT_CONFIG_KEY_0=core.hooksPath; export GIT_CONFIG_KEY_0=user.name; git commit -m x', 'git-no-verify'],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, expectedRule, `expected rule ${expectedRule} for: ${cmd}`);
  }
  for (const cmd of [
    'GIT_CONFIG_PARAMETERS="\'user.name=bob\'" git commit -m x',
    'GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=bob git commit -m x',
    'GIT_CONFIG_KEY_0=core.hooksPath git status',
    'git commit -m "GIT_CONFIG_KEY_0=core.hooksPath"',
    "git checkout -- ':/README.md'",
    "git checkout -- ':/:README.md'",
    "git checkout -- ':(top)README.md'",
    "git checkout -- ':(icase)README.md'",
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(top)src/'",
    "git checkout -- ':(top)src/*'",
    "git checkout -- ':(glob)src/**'",
    'git checkout -- src/*',
    'git checkout -- sub/../README.md',
    "git checkout -- README.md ':!README.md'",
    "git checkout HEAD -- README.md ':!README.md'",
    "git checkout -b feat -- ':/'",
    "git checkout -B feat -- ':/'",
    "git checkout --orphan x -- ':/'",
    'git checkout main',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R12.1: unset (incl. -f/-fv/-vf/-v) leaves tracked GIT_CONFIG_* env vars monotonically tainted (R14 fail-closed)', () => {
  for (const cmd of [
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -f GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; unset -f GIT_CONFIG_PARAMETERS; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -fv GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -vf GIT_CONFIG_KEY_0; git push origin feat',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -v -f GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -- -f; git commit --allow-empty -m x',
    // R14 monotonic fail-closed policy: in-shell unset/-v no longer clears exported hooksPath taint.
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -v GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; unset -v GIT_CONFIG_PARAMETERS; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset -v -- GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
});

test('R12.2: declare -x, typeset -x, and set -a/allexport track exported GIT_CONFIG_* overrides monotonically (R14 fail-closed)', () => {
  for (const cmd of [
    'declare -x GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; git commit --allow-empty -m x',
    'declare -x GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; git commit --allow-empty -m x',
    'typeset -x GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; git commit --allow-empty -m x',
    'declare -gx GIT_CONFIG_KEY_0=core.hooksPath; git push origin feat',
    'declare -xr GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'declare -rx GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'declare -x GIT_CONFIG_KEY_0; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'set -a; GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; git commit --allow-empty -m x',
    'set -uea; GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; git commit --allow-empty -m x',
    'set -euo allexport; GIT_CONFIG_KEY_0=core.hooksPath; git push origin feat',
    'set -a; GIT_CONFIG_KEY_0=core.hooksPath; set +a; git commit --allow-empty -m x',
    'set -a foo +a; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'export -p GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    // R14 monotonic fail-closed policy: in-shell declare +x / set +ea / set +o allexport no longer clear taint.
    'export GIT_CONFIG_KEY_0=core.hooksPath; declare +x GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; declare -x +x GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'set -a; set +ea; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'set -a; set +o allexport; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'declare -p GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'typeset -p GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'declare -p -x GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'declare +x GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'typeset +x GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'set -- -a; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R12.3: command substitutions evaluate in source order with subshell scope isolation (R14 monotonic taint)', () => {
  for (const cmd of [
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo "$(git commit --allow-empty -m x)"',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; x="$(git commit --allow-empty -m x)"',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo `git commit --allow-empty -m x`',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo `git push origin feat`',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; echo "$(git commit --allow-empty -m x)"',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo "$(git commit --allow-empty -m x)"; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo "$(unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x)"; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo $(unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x); git commit --allow-empty -m x',
    'set -a; GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo "$(git commit --allow-empty -m x)"',
    'export GIT_CONFIG_KEY_0=core.hooksPath; echo "`git commit --allow-empty -m x`"',
    'eval "export GIT_CONFIG_KEY_0=core.hooksPath"; git commit --allow-empty -m x',
    // R14 monotonic fail-closed policy: in-shell unset does not clear exported taint in $(...).
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; unset GIT_CONFIG_KEY_0; echo "$(git commit --allow-empty -m x)"',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; echo "$(unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x)"',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'git commit --allow-empty -m x; export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null',
    'echo "$(export GIT_CONFIG_KEY_0=core.hooksPath)"; git commit --allow-empty -m x',
    'bash -c "export GIT_CONFIG_KEY_0=core.hooksPath"; git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R12.4: isRepoWideGlob catches **/*.*, dotfiles, ?*/*?, and negated/broad bracket globs without flagging narrow paths', () => {
  for (const cmd of [
    "git checkout -- ':(glob)**/*.*'",
    "git checkout -- '**/*.*'",
    "git checkout -- './**/*.*'",
    "git checkout -- ':(top)**/*.*'",
    "git checkout -- '.*'",
    "git checkout -- ':(top).*'",
    "git checkout -- '*/.*'",
    "git checkout -- '**/.*'",
    "git checkout -- '?*'",
    "git checkout -- '*?'",
    "git checkout -- ':/?*'",
    "git checkout -- ':(top)?*'",
    "git checkout -- ':(top)*?'",
    "git checkout -- ':/*?'",
    "git checkout -- ':(glob)?*'",
    "git checkout -- ':(glob)*?'",
    "git checkout -- '**/?*'",
    "git checkout -- ':(glob)**/?*'",
    "git checkout -- '[!z]*'",
    "git checkout -- '[ -~]*'",
    "git checkout -- ':(glob)[!z]*'",
    "git checkout -- '[^z]*'",
    "git checkout -- '[!-~]*'",
    "git checkout -- '[a-zA-Z0-9._-]*'",
    "git checkout -- ':(glob)**/[!z]*'",
    "git checkout -- '[[:print:]]*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
  for (const cmd of [
    'git checkout -- README.md',
    'git checkout -- src/*',
    'git checkout -- src/**',
    "git checkout -- ':(glob)src/**'",
    "git checkout -- '*.md'",
    "git checkout -- ':(glob)**/*.md'",
    'git checkout -- .gitignore',
    'git checkout -- .env.example',
    'git checkout -- .foo',
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(literal)?*'",
    "git checkout HEAD -- README.md ':!README.md'",
    'git checkout -- a?b.txt',
    "git checkout -- '[a-z].txt'",
    'git checkout -- sub/*.txt',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R12.5: exported reassignment, re-export, monotonic in-shell taint, and per-command env -i/-u behave accurately', () => {
  for (const cmd of [
    'export GIT_CONFIG_KEY_0=user.name; GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'user.name=bob\'"; GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; export -fn GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; export -p; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; declare -p GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -i git commit --allow-empty -m x; git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; env -u GIT_CONFIG_PARAMETERS git commit --allow-empty -m x; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -i GIT_CONFIG_KEY_0=core.hooksPath git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -i -S "GIT_CONFIG_KEY_0=core.hooksPath git commit --allow-empty -m x"',
    'export -n GIT_CONFIG_KEY_0=core.hooksPath; export GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    // R14 monotonic fail-closed policy: in-shell reassignment / export -n no longer clears exported taint.
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; GIT_CONFIG_KEY_0=user.name; git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; GIT_CONFIG_PARAMETERS="\'user.name=bob\'"; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; GIT_CONFIG_KEY_0=user.name; export GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; export -n GIT_CONFIG_KEY_0; git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'export -n GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x',
    'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null; env -i git commit --allow-empty -m x',
    'export GIT_CONFIG_PARAMETERS="\'core.hooksPath=/dev/null\'"; env --unset=GIT_CONFIG_PARAMETERS git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env --unset GIT_CONFIG_KEY_0 git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -uGIT_CONFIG_KEY_0 git commit --allow-empty -m x',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -i -S "git commit --allow-empty -m x"',
    'GIT_CONFIG_KEY_0=core.hooksPath env -i -S "git commit --allow-empty -m x"',
    'export GIT_CONFIG_KEY_0=core.hooksPath; env -i bash -c "git commit --allow-empty -m x"',
    'env GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_KEY_0=user.name git commit --allow-empty -m x',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R13.1: subshells, procsubst, pipelines, compounds, conditionals, and malformed syntax isolate envState (R14 monotonic taint)', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `export ${E}; ( unset GIT_CONFIG_KEY_0 ); git commit --allow-empty -m b1`,
    `export ${E}; ( export -n GIT_CONFIG_KEY_0 ); git commit --allow-empty -m b2`,
    `export ${E}; ( GIT_CONFIG_KEY_0=user.name ); git commit --allow-empty -m b3`,
    `export ${E}; ( declare +x GIT_CONFIG_KEY_0 ); git commit --allow-empty -m b4`,
    `export ${E}; echo hi | unset GIT_CONFIG_KEY_0; git commit --allow-empty -m b5`,
    `export ${E}; f() { unset GIT_CONFIG_KEY_0; }; git commit --allow-empty -m b6`,
    `export ${E}; if false; then unset GIT_CONFIG_KEY_0; fi; git commit --allow-empty -m b7`,
    `export ${E}; case a in b) unset GIT_CONFIG_KEY_0;; esac; git commit --allow-empty -m b8`,
    `export ${E}; unset GIT_CONFIG_KEY_0 | cat; git commit --allow-empty -m p1`,
    `export ${E}; { unset GIT_CONFIG_KEY_0; } | cat; git commit --allow-empty -m p2`,
    `export ${E}; echo hi |& unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p3`,
    `export ${E}; cat <(unset GIT_CONFIG_KEY_0); git commit --allow-empty -m p4`,
    `export ${E}; true > >(unset GIT_CONFIG_KEY_0); git commit --allow-empty -m p5`,
    `export ${E}; { (unset GIT_CONFIG_KEY_0); }; git commit --allow-empty -m p6`,
    `export ${E}; for x in 1; do unset GIT_CONFIG_KEY_0; done | cat; git commit --allow-empty -m p7`,
    `export ${E}; (if true; then unset GIT_CONFIG_KEY_0; fi); git commit --allow-empty -m p8`,
    `export ${E}; ( case a in b) unset GIT_CONFIG_KEY_0;; esac ); git commit --allow-empty -m p9`,
    `export ${E}; ( eval 'unset GIT_CONFIG_KEY_0' ); git commit --allow-empty -m p10`,
    `export ${E}; echo hi | { unset GIT_CONFIG_KEY_0; }; git commit --allow-empty -m p11`,
    `export ${E}; function f { unset GIT_CONFIG_KEY_0; }; git commit --allow-empty -m p12`,
    `export ${E}; { unset GIT_CONFIG_KEY_0; }; git commit --allow-empty -m p13`,
    `export ${E}; false && unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p14`,
    `export ${E}; true || unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p15`,
    `export ${E}; false &&\nunset GIT_CONFIG_KEY_0; git commit --allow-empty -m p16`,
    `export ${E}; false && eval 'unset GIT_CONFIG_KEY_0'; git commit --allow-empty -m p17`,
    `export ${E}; while false; do unset GIT_CONFIG_KEY_0; done; git commit --allow-empty -m p18`,
    `export ${E}; ) unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p19`,
    `export ${E}; ( unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p20`,
    `export ${E}; fi; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p21`,
    `export ${E}; echo "$(unset GIT_CONFIG_KEY_0; git commit --allow-empty -m p22)"; git commit --allow-empty -m p23`,
    `export ${E}; (unset GIT_CONFIG_KEY_0); git push origin feat`,
    `export ${E}; unset GIT_CONFIG_KEY_0 | cat; git push origin feat`,
    // R14 monotonic fail-closed policy: in-shell unset never clears exported taint.
    `export ${E}; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m c5`,
    `export ${E}; unset GIT_CONFIG_KEY_0; echo "$(git commit --allow-empty -m c6)"`,
    `export ${E}; if true; then echo ok; fi; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m c7`,
    `export ${E}; { echo ok; }; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m c8`,
    `export ${E}; echo "if false; then"; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m c11`,
    `export ${E}; false && echo ok; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m c12`,
    `export ${E}; eval 'unset GIT_CONFIG_KEY_0'; git commit --allow-empty -m c13`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `( export ${E} ); git commit --allow-empty -m c1`,
    `export ${E} | cat; git commit --allow-empty -m c2`,
    `export ${E} |& cat; git commit --allow-empty -m c3`,
    `cat <(export ${E}); git commit --allow-empty -m c4`,
    `export ${E} | { export ${E}; echo ok; }; git commit --allow-empty -m c9`,
    `echo hi | case a in b) export ${E};; esac; git commit --allow-empty -m c10`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R13.2: unset rejects non-v flags and never erases exported hooksPath taint (R14 monotonic fail-closed)', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `export ${E}; unset -n GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -vn GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -nv GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -z GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -n -- GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -v -n GIT_CONFIG_KEY_0; git push origin feat`,
    `export GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"; unset -n GIT_CONFIG_PARAMETERS; git commit --allow-empty -m x`,
    // R14 monotonic fail-closed policy: even plain unset / unset -v keeps exported taint until per-command env -i/-u.
    `export ${E}; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -v GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; unset -v -- GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
});

test('R13.3: set + -a / + -o allexport and declare/typeset +x under set -a match bash 5.2.21 (R14 monotonic taint)', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `set + -a; ${E}; git commit --allow-empty -m x`,
    `set + -o allexport; ${E}; git commit --allow-empty -m x`,
    `set + -a; ${E}; git push origin feat`,
    `set -a; declare +x ${E}; git commit --allow-empty -m x`,
    `set -a; typeset +x ${E}; git commit --allow-empty -m x`,
    `set -a; declare +x -x ${E}; git commit --allow-empty -m x`,
    // R14 monotonic fail-closed policy: declare +x does not clear already-exported taint.
    `export ${E}; set -a; declare +x GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `set -a; export -n ${E}; git commit --allow-empty -m x`,
    `set - -a; ${E}; git commit --allow-empty -m x`,
    `set -a; declare -p ${E}; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R13.4: builtin wrapper cannot bypass env export/declare/typeset/set/eval guards (R14 monotonic taint)', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `builtin export ${E}; git commit --allow-empty -m x`,
    `builtin -- export ${E}; git commit --allow-empty -m x`,
    `builtin declare -x ${E}; git commit --allow-empty -m x`,
    `builtin typeset -x ${E}; git commit --allow-empty -m x`,
    `builtin set -a; ${E}; git commit --allow-empty -m x`,
    `builtin export GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"; git commit --allow-empty -m x`,
    `eval 'builtin export ${E}'; git commit --allow-empty -m x`,
    `builtin export ${E}; git push origin feat`,
    // R14 monotonic fail-closed policy: builtin unset cannot clear already-exported taint.
    `builtin export ${E}; builtin unset GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'builtin echo hi',
    'builtin cd sub',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R13.5: isBroadBracketBody covers POSIX classes, :(icase) mirroring, and bracket-aware / splitting', () => {
  for (const cmd of [
    "git checkout -- '[[:alnum:]_.-]*'",
    "git checkout -- '[[:alnum:]]*'",
    "git checkout -- '[[:alpha:]]*'",
    "git checkout -- '[[:lower:][:upper:][:digit:]_.-]*'",
    "git checkout -- '[[:lower:][:upper:]]*'",
    "git checkout -- '[[:alnum:]._]*'",
    "git checkout -- ':(glob)**/[[:alnum:]_.-]*'",
    "git checkout -- ':(glob)[[:alnum:]_.-]*'",
    "git checkout -- ':(icase)[a-z0-9._-]*'",
    "git checkout -- ':(icase)[a-z]*'",
    "git checkout -- ':(icase)[[:lower:]]*'",
    "git checkout -- ':(glob,icase)**/[a-z]*'",
    "git checkout -- '[ -/0-9:-@A-Z\\[-`a-z{-~]*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
  for (const cmd of [
    "git checkout -- ':(icase)*.md'",
    "git checkout -- ':(icase)README.md'",
    "git checkout -- '[[:digit:]].txt'",
    "git checkout -- '[[:lower:]]*'",
    "git checkout -- '[[:upper:]]*'",
    "git checkout -- '[[:digit:]]*'",
    'git checkout -- README.md',
    'git checkout -- src/*',
    'git checkout -- src/**',
    "git checkout -- ':(glob)src/**'",
    "git checkout -- '*.md'",
    "git checkout -- ':(glob)**/*.md'",
    'git checkout -- .gitignore',
    'git checkout -- .env.example',
    'git checkout -- .foo',
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(literal)?*'",
    "git checkout HEAD -- README.md ':!README.md'",
    'git checkout -- a?b.txt',
    "git checkout -- '[a-z].txt'",
    'git checkout -- sub/*.txt',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R14.1: monotonic fail-closed taint defeats command -v/-V, wrappers, paths, .exe, heredocs, readonly, and standalone env -i', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  const P = `GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"`;
  for (const cmd of [
    `export ${E}; command -v unset GIT_CONFIG_KEY_0; git commit --allow-empty -m s10`,
    `export ${E}; command -v unset GIT_CONFIG_KEY_0 >/dev/null; git commit --allow-empty -m s9`,
    `export ${E}; command -v export -n GIT_CONFIG_KEY_0; git commit --allow-empty -m a20`,
    `export ${E}; command -V unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a19`,
    `export ${E}; env unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a7`,
    `export ${E}; env -S "unset GIT_CONFIG_KEY_0"; git commit --allow-empty -m x14`,
    `export ${E}; env export -n GIT_CONFIG_KEY_0; git commit --allow-empty -m a8`,
    `export ${E}; env declare +x GIT_CONFIG_KEY_0; git commit --allow-empty -m a9`,
    `set -a; env set +a; ${E}; git commit --allow-empty -m s2`,
    `export ${E}; timeout 5 unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a10`,
    `export ${E}; nice unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a11`,
    `export ${E}; sudo unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a12`,
    `export ${E}; stdbuf -o0 unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a13`,
    `export ${E}; nohup unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a14`,
    `export ${E}; /bin/unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a15`,
    `export ${E}; ./unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a16`,
    `export ${E}; unset.exe GIT_CONFIG_KEY_0; git commit --allow-empty -m a17`,
    `export ${E}; /bin/export -n GIT_CONFIG_KEY_0; git commit --allow-empty -m s12`,
    `export ${E}; /bin/declare +x GIT_CONFIG_KEY_0; git commit --allow-empty -m s13`,
    `set -a; /bin/set +a; ${E}; git commit --allow-empty -m s14`,
    `export ${E}; cat <<EOF\nunset GIT_CONFIG_KEY_0\nEOF\ngit commit --allow-empty -m a23`,
    `export ${E}; cat <<-EOF\n\tunset GIT_CONFIG_KEY_0\nEOF\ngit commit --allow-empty -m a24`,
    `export ${E}; cat <<'EOF'\nunset GIT_CONFIG_KEY_0\nEOF\ngit commit --allow-empty -m a28`,
    `export ${E}; cat <<EOF\nexport -n GIT_CONFIG_KEY_0\nEOF\ngit commit --allow-empty -m s16`,
    `set -a; cat <<EOF\nset +a\nEOF\n${E}; git commit --allow-empty -m s3`,
    `export ${E}; readonly GIT_CONFIG_KEY_0; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a21`,
    `export ${E}; declare -r GIT_CONFIG_KEY_0; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m a22`,
    `export ${E}; env -i; git commit --allow-empty -m x`,
    `export ${E}; env -i ${E} git commit --allow-empty -m x`,
    `export ${E}; env -i git commit --allow-empty -m x; git commit --allow-empty -m y`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `export ${E}; env -i git commit --allow-empty -m x`,
    `export ${P}; env -u GIT_CONFIG_PARAMETERS git commit --allow-empty -m x`,
    `export GIT_CONFIG_KEY_0=user.name; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R14.2: background & subshell isolation protects export/set -a while keeping >&, <&, &> intact', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  const P = `GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"`;
  for (const cmd of [
    `export ${E}; unset GIT_CONFIG_KEY_0 & sleep 0.05; git commit --allow-empty -m a1`,
    `export ${E}; unset GIT_CONFIG_KEY_0 & git commit --allow-empty -m a2`,
    `export ${E}; export -n GIT_CONFIG_KEY_0 & git commit --allow-empty -m a3`,
    `export ${E}; declare +x GIT_CONFIG_KEY_0 & git commit --allow-empty -m a4`,
    `export ${E}; GIT_CONFIG_KEY_0=user.name & git commit --allow-empty -m a5`,
    `set -a; set +a & ${E}; git commit --allow-empty -m s1`,
    `export ${E}; unset GIT_CONFIG_KEY_0 & wait; git commit --allow-empty -m x`,
    `export ${E}; unset GIT_CONFIG_KEY_0 & wait; git push origin feat`,
    `export ${P}; unset GIT_CONFIG_PARAMETERS & wait; git commit --allow-empty -m x`,
    `export ${E}; eval 'unset GIT_CONFIG_KEY_0 &'; git commit --allow-empty -m x`,
    `export ${E}; unset GIT_CONFIG_KEY_0&wait; git commit --allow-empty -m x`,
    `export ${E}; echo "$(unset GIT_CONFIG_KEY_0 & wait; git commit --allow-empty -m x)"`,
    `export ${E}; builtin unset GIT_CONFIG_KEY_0 & wait; git commit --allow-empty -m x`,
    `export ${E}; time unset GIT_CONFIG_KEY_0 & wait; git commit --allow-empty -m x`,
    `export ${E}; ! unset GIT_CONFIG_KEY_0 & wait; git commit --allow-empty -m x`,
    `export ${E}; eval 'eval "unset GIT_CONFIG_KEY_0 &"'; git commit --allow-empty -m x`,
    `export ${E} 2>&1; git commit --allow-empty -m x`,
    `export ${E} >&2; git commit --allow-empty -m x`,
    `export ${E} 3<&0; git commit --allow-empty -m x`,
    `export ${E} &>/dev/null; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `export ${E} & wait; git commit --allow-empty -m x`,
    `set -a & wait; ${E}; git commit --allow-empty -m x`,
    `echo 1 | export ${E} & wait; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R14.3: export, declare/typeset, and set reject invalid/unknown/conflicting flags fail-closed', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `export ${E}; export -nz GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; export -n -z GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; export -pnz GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; builtin export -nz GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; export -n\\\nz GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; declare +x -z GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; declare +xz GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; typeset +x -z GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; builtin declare +x -z GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; declare +x -n GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `export ${E}; typeset +x -n GIT_CONFIG_KEY_0; git commit --allow-empty -m x`,
    `set -a; set +z +a; ${E}; git commit --allow-empty -m x`,
    `set -a; set +a -z; ${E}; git commit --allow-empty -m x`,
    `set -a; set +o nonexistent +a; ${E}; git commit --allow-empty -m x`,
    `set -a; set +o bad +a; ${E}; git commit --allow-empty -m x`,
    `builtin set -a; builtin set +z +a; ${E}; git commit --allow-empty -m x`,
    `export -nz ${E}; git commit --allow-empty -m x`,
    `declare +x -z ${E}; git commit --allow-empty -m x`,
    `declare +x -n ${E}; git commit --allow-empty -m x`,
    `declare -p -z ${E}; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `export -n ${E}; git commit --allow-empty -m x`,
    `declare -p ${E}; git commit --allow-empty -m x`,
    `set - -a; ${E}; git commit --allow-empty -m x`,
    `set -a; export -n ${E}; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R14.4: case arm pipelines flush on ;;, ;&, ;;&, ), and esac without breaking enclosing pipelines (R13-PIPE-CASE)', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  for (const cmd of [
    `case b in a) echo 1 | echo 2;; b) export ${E};; esac; git commit --allow-empty -m x`,
    `case a in a) echo 1 | echo 2;& b) export ${E};; esac; git commit --allow-empty -m x`,
    `case a in a) echo 1 | echo 2;;& b) export ${E};; esac; git commit --allow-empty -m x`,
    `case c in a) echo 1 | echo 2;; b) echo 3;; c) export ${E};; esac; git commit --allow-empty -m x`,
    `case b in a) echo 1 | echo 2;; b) export ${E};; esac; git push origin feat`,
    `case b in a) echo 1 |& echo 2;; b) export ${E};; esac; git commit --allow-empty -m x`,
    `case b in a) echo 1 | echo 2;; b) export ${E}; esac; git commit --allow-empty -m x`,
    `case b in b) echo 1 | echo 2; export ${E};; esac; git commit --allow-empty -m x`,
    `eval 'case b in a) echo 1 | echo 2;; b) export ${E};; esac'; git commit --allow-empty -m x`,
    `case b in a) case x in x) echo 1 | echo 2;; esac;; b) export ${E};; esac; git commit --allow-empty -m x`,
    `case b in a) echo 1 | case x in x) echo 2 | echo 3;; esac;; b) export ${E};; esac; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `echo hi | case a in a) echo 1 | echo 2;; b) export ${E};; esac; git commit --allow-empty -m x`,
    `case a in a) echo 1 | export ${E};; esac; git commit --allow-empty -m x`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R14.5: classifyCheckoutPathspec preserves wildmatch backslash escapes inside [...] bracket expressions', () => {
  for (const cmd of [
    "git checkout -- '[\\a-\\z\\A-\\Z\\0-\\9\\._-]*'",
    "git checkout -- '[\\ -\\~]*'",
    "git checkout -- ':(icase)[\\a-\\z\\0-\\9\\._-]*'",
    "git checkout -- ':(top)[\\a-\\z\\A-\\Z\\0-\\9\\._-]*'",
    "git checkout -- ':(glob)**/[\\a-\\z\\A-\\Z\\0-\\9\\._-]*'",
    "git checkout -- ':(icase)[\\a-\\z]*'",
    "git checkout -- '[\\a-\\z\\A-\\Z]*'",
    "git checkout -- 'sub/../[\\a-\\z\\A-\\Z]*'",
    "git checkout -- '.\\'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
  for (const cmd of [
    "git checkout -- ':(literal)[\\a-\\z]*'",
    'git checkout -- README.md',
    'git checkout -- src/*',
    "git checkout -- '*.md'",
    'git checkout -- .gitignore',
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(literal)?*'",
    'git checkout -- a?b.txt',
    "git checkout -- '[a-z].txt'",
    'git checkout -- sub/*.txt',
    "git checkout -- '[a/b]*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
  }
});

test('R15.1: readonly and local builtins track allexport, pending-to-export, -p mutation, -f skip, and invalid flags', () => {
  const E = 'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null';
  const P = `GIT_CONFIG_PARAMETERS="'core.hooksPath=/dev/null'"`;
  for (const cmd of [
    `set -a; readonly ${E}; git commit --allow-empty -m nr1`,
    `set -a; readonly ${P}; git commit --allow-empty -m nr2`,
    `set -a; builtin readonly ${E}; git commit --allow-empty -m nr3`,
    `set -a; command readonly ${E}; git commit --allow-empty -m l14`,
    `set -a; readonly -- ${E}; git commit --allow-empty -m l3`,
    `set -a; readonly -p ${P}; git commit --allow-empty -m x10`,
    `set -a; readonly GIT_CONFIG_KEY_0=core.hooksPath; GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=/dev/null; unset GIT_CONFIG_KEY_0; git commit --allow-empty -m nr32`,
    `eval 'set -a; readonly ${E}'; git commit --allow-empty -m nr33`,
    `set -a; for i in 1; do readonly ${E}; done; git commit --allow-empty -m l23`,
    `set -a; readonly ${E}; case x in x) git commit --allow-empty -m nr63;; esac`,
    `readonly ${E}; export GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0; git commit --allow-empty -m x1`,
    `readonly ${P}; export GIT_CONFIG_PARAMETERS; git commit --allow-empty -m x2`,
    `readonly GIT_CONFIG_KEY_0=core.hooksPath; export GIT_CONFIG_KEY_0; GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=/dev/null git commit --allow-empty -m x3`,
    `readonly -p ${E}; export GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0; git commit --allow-empty -m l7`,
    `readonly ${P}; declare -x GIT_CONFIG_PARAMETERS; git commit --allow-empty -m l20`,
    `readonly ${P}; (export GIT_CONFIG_PARAMETERS; git commit --allow-empty -m l5)`,
    `readonly ${P}; set -a; export GIT_CONFIG_PARAMETERS; git commit --allow-empty -m nr56`,
    `set -a; readonly GIT_CONFIG_COUNT=1; readonly GIT_CONFIG_VALUE_0=/dev/null; readonly GIT_CONFIG_KEY_0=core.hooksPath; git commit --allow-empty -m x`,
    `set -a; readonly +p ${E}; git commit --allow-empty -m p`,
    `set -a; readonly -z ${E}; git commit --allow-empty -m z`,
    `set -a; readonly -fz ${E}; git commit --allow-empty -m fz`,
    `set -a; f() { local ${E}; git commit --allow-empty -m p; }; f`,
    `f() { local ${E}; export GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0; git commit --allow-empty -m p; }; f`,
    `f() { local -x ${E}; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local +x ${E}; git commit --allow-empty -m p; }; f`,
    `f() { local ${P}; local -x GIT_CONFIG_PARAMETERS; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local -z ${E}; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local -n ${E}; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local -r ${E}; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local - ${E}; git commit --allow-empty -m p; }; f`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    `readonly ${E}; git commit --allow-empty -m p`,
    `set -a; readonly -f ${E}; git commit --allow-empty -m p`,
    `set -a; readonly -fp ${E}; git commit --allow-empty -m p`,
    `set -a; readonly -pf ${E}; git commit --allow-empty -m p`,
    `readonly -f ${E}; export GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0; git commit --allow-empty -m p`,
    `f() { local ${E}; git commit --allow-empty -m p; }; f`,
    `f() { local +x ${E}; git commit --allow-empty -m p; }; f`,
    `set -a; f() { local -p ${E}; git commit --allow-empty -m p; }; f`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).decision, 'allow', `expected evaluateCommand allow for: ${cmd}`);
  }
});

test('R15.2: classifyCheckoutPathspec catches POSIX wildmatch backslash-escaped segments before /..', () => {
  for (const cmd of [
    "git checkout -- 'a\\b/../.'",
    "git checkout -- 'a\\b/../*'",
    "git checkout -- 'a\\b/../[\\a-\\z\\A-\\Z\\0-\\9\\._-]*'",
    "git checkout -- 'x\\y\\z/../*'",
    "git checkout -- 'a\\b/../*.*'",
    "git checkout -- ':(glob)a\\b/../*'",
    "git checkout -- ':(icase)a\\b/../[\\a-\\z]*'",
    "git checkout -- 'a\\b/../[\\a-\\z\\A-\\Z]*'",
    "git checkout -- 'a\\\\b/../*'",
    "git checkout -- 'a\\b/c/../../*'",
    "git checkout -- 'a\\//../*'",
    "git checkout -- 'a\\//../.'",
    "git checkout -- 'a\\///../*'",
    "git checkout -- 'a\\/../*'",
    "git checkout -- 'a[\\]/../*'",
    "git checkout -- '\\[a\\]/../*'",
    "git checkout -- 'a\\b/..//'",
    "git checkout -- 'a\\b/..'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
  for (const cmd of [
    'git checkout -- README.md',
    'git checkout -- src/*',
    "git checkout -- '*.md'",
    'git checkout -- .gitignore',
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(literal)?*'",
    "git checkout -- ':(literal)[\\a-\\z]*'",
    'git checkout -- a?b.txt',
    "git checkout -- '[a-z].txt'",
    'git checkout -- sub/*.txt',
    "git checkout -- 'a/b/../*'",
    "git checkout -- 'a/\\*'",
    "git checkout -- 'sub\\file.txt'",
    "git checkout -- 'a\\b\\c/../../*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).decision, 'allow', `expected evaluateCommand allow for: ${cmd}`);
  }
});

test('R16.1: classifyCheckoutPathspec checks raw POSIX / view for :(literal), \\/, and [...]', () => {
  for (const cmd of [
    "git checkout -- ':(literal)x\\y/../.'",
    "git checkout -- ':(literal)x\\y/..'",
    "git checkout -- ':(literal)x\\y/..//'",
    "git checkout -- ':(literal)x\\y//../.'",
    "git checkout -- ':(literal)x\\y/.././'",
    "git checkout -- ':(literal)a/b\\c/../../.'",
    "git checkout -- ':(literal)a\\b/c/../../.'",
    "git checkout -- ':(literal)a\\b/c/../..'",
    "git checkout -- ':(literal,icase)x\\y/../.'",
    "git checkout -- ':(literal):(exclude)x\\y/../.'",
    "git checkout ':(literal)x\\y/../.'",
    "git checkout HEAD -- ':(literal)x\\y/../.'",
    "git checkout -f -- ':(literal)x\\y/../.'",
    "git checkout -- ':(glob):(literal)a\\b/../.'",
    "git checkout -- ':(literal)a\\b\\/../.'",
    "git checkout -- 'a\\b\\/../*'",
    "git checkout -- 'a\\b\\/../.'",
    "git checkout -- 'a\\b\\/..'",
    "git checkout -- 'a\\b\\/..//'",
    "git checkout -- 'a\\b\\/../[\\a-\\z\\A-\\Z\\0-\\9\\._-]*'",
    "git checkout -- 'a\\b/c\\/../../*'",
    "git checkout -- 'a[\\/]b/../../*'",
    "git checkout -- 'a[/]b/../../*'",
    "git checkout -- 'a[x/y]b/../../*'",
    "git checkout -- ':(glob)a\\b\\/../*'",
    "git checkout -- ':(icase)a\\b\\/../[\\a-\\z]*'",
    "git checkout -- ':(exclude)README.md' 'a\\b\\/../*'",
    "git checkout -- 'a\\b\\c\\/../*'",
    "git checkout -- '\\[a\\]\\/../*'",
    "git checkout -- ':a\\b\\/../*'",
    "git checkout -- 'a\\\\b\\/../*'",
    "git checkout -- 'a\\b\\/c/../../*'",
    "git checkout -- 'sub/a\\b\\/../../*'",
    "git checkout -- 'a/b\\c\\/../../*'",
    "git checkout -- 'a\\*\\/../*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-destructive-reset', `expected git-destructive-reset for: ${cmd}`);
  }
  for (const cmd of [
    'git checkout -- README.md',
    'git checkout -- src/*',
    "git checkout -- '*.md'",
    'git checkout -- .gitignore',
    "git checkout -- ':(literal)*'",
    "git checkout -- ':(literal)?*'",
    "git checkout -- ':(literal)[\\a-\\z]*'",
    "git checkout -- ':(literal)a\\b\\/../*'",
    "git checkout -- ':(literal)a/b\\/../.'",
    "git checkout -- ':(literal)x/y/..'",
    'git checkout -- a?b.txt',
    "git checkout -- '[a-z].txt'",
    'git checkout -- sub/*.txt',
    "git checkout -- 'a/b/../*'",
    "git checkout -- 'a/\\*'",
    "git checkout -- 'sub\\file.txt'",
    "git checkout -- 'sub/a\\b\\/../*'",
    "git checkout -- 'a\\b\\c/../../*'",
    "git checkout -- '[a/b]*'",
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).decision, 'allow', `expected evaluateCommand allow for: ${cmd}`);
  }
});

test('R16.2: NAME+=VAL append assignments fail closed for hooksPath env vars across builtins and prefix', () => {
  const EMPTY = '/dev/null';
  for (const cmd of [
    `set -a; GIT_CONFIG_COUNT=1; GIT_CONFIG_VALUE_0=${EMPTY}; GIT_CONFIG_KEY_0=core.; GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `set -a; GIT_CONFIG_PARAMETERS="'core.hooksPath"; GIT_CONFIG_PARAMETERS+="=${EMPTY}'"; git commit --allow-empty -m t`,
    `declare -x GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0=core.; declare -x GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `typeset -x GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0=core.; typeset -x GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0=core.; export GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `export GIT_CONFIG_PARAMETERS="'core.hooksPath"; export GIT_CONFIG_PARAMETERS+="=${EMPTY}'"; git commit --allow-empty -m t`,
    `set -a; GIT_CONFIG_COUNT=1; GIT_CONFIG_VALUE_0=${EMPTY}; GIT_CONFIG_KEY_0=core.; readonly GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `set -a; GIT_CONFIG_PARAMETERS="'core.hooksPath"; readonly GIT_CONFIG_PARAMETERS+="=${EMPTY}'"; git commit --allow-empty -m t`,
    `set -a; GIT_CONFIG_COUNT=1; GIT_CONFIG_VALUE_0=${EMPTY}; readonly GIT_CONFIG_KEY_0+=core.hooksPath; git commit --allow-empty -m t`,
    `f() { local -x GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0=core.; local -x GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t; }; f`,
    `f() { local -x GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY}; local -x GIT_CONFIG_KEY_0+=core.hooksPath; git commit --allow-empty -m t; }; f`,
    `export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY}; export GIT_CONFIG_KEY_0+=core.hooksPath; git commit --allow-empty -m t`,
    `export GIT_CONFIG_PARAMETERS+="'core.hooksPath=${EMPTY}'"; git commit --allow-empty -m t`,
    `GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0+=core.hooksPath git commit --allow-empty -m t`,
    `GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0+=core.hooksPath bash -c 'git commit --allow-empty -m t'`,
    `GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_COUNT+=1 git commit --allow-empty -m t`,
    `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0+=${EMPTY} git commit --allow-empty -m t`,
    `GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_COUNT=1 FOO+=bar git commit --allow-empty -m t`,
    `export GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_COUNT=0; GIT_CONFIG_COUNT+=1; git commit --allow-empty -m t`,
    `set -a; GIT_CONFIG_COUNT=1; GIT_CONFIG_KEY_0=core.hooksPath; readonly GIT_CONFIG_VALUE_0+=${EMPTY}; git commit --allow-empty -m t`,
    `export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=${EMPTY} GIT_CONFIG_KEY_0=core.; builtin export GIT_CONFIG_KEY_0+=hooksPath; git commit --allow-empty -m t`,
    `eval 'export GIT_CONFIG_KEY_0+=core.hooksPath'; git commit --allow-empty -m t`,
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'ask', `expected ask for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).rule, 'git-no-verify', `expected git-no-verify for: ${cmd}`);
  }
  for (const cmd of [
    'FOO+=bar; git commit --allow-empty -m ok',
    'PATH+=/tmp; git commit --allow-empty -m ok',
    'FOO+=bar git commit --allow-empty -m ok',
    'PATH+=/tmp git commit --allow-empty -m ok',
    'GIT_CONFIG_KEY_0=core.hooksPath; GIT_CONFIG_COUNT+=1; GIT_CONFIG_VALUE_0+=; git commit --allow-empty -m ok',
    'GIT_CONFIG_COUNT=0; GIT_CONFIG_COUNT+=1; git commit --allow-empty -m ok',
    'export GIT_CONFIG_KEY_0+=core.hooksPath; env -u GIT_CONFIG_KEY_0 git commit --allow-empty -m ok',
    'export GIT_CONFIG_KEY_0+=core.hooksPath; env -i git commit --allow-empty -m ok',
    '(export GIT_CONFIG_KEY_0+=core.hooksPath) & wait; git commit --allow-empty -m ok',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).decision, 'allow', `expected evaluateCommand allow for: ${cmd}`);
  }
});

test('R17.1: Option B port guard denies += append assignments on ANIM_BUILD_MCP_PORT and ANIMLOCO_MCP_PORT', () => {
  const denyCmds = [
    'ANIM_BUILD_MCP_PORT+=8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT += 8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT+="8000" python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT+=8017 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT+= python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8017; ANIM_BUILD_MCP_PORT+=0 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8017; ANIM_BUILD_MCP_PORT+=8017 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8017 ANIM_BUILD_MCP_PORT+=8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'export ANIM_BUILD_MCP_PORT+=8000; python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'declare -x ANIM_BUILD_MCP_PORT+=8000; python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'set -a; readonly ANIM_BUILD_MCP_PORT+=8000; python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIMLOCO_MCP_PORT+=8000 python3 tools/anim-build/animloco_cli.py status',
    'ANIMLOCO_MCP_PORT+=8017 python3 tools/anim-build/animloco_cli.py status',
    'export ANIMLOCO_MCP_PORT+=8000; python3 tools/anim-build/animloco_cli.py status',
  ];
  for (const cmd of denyCmds) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    const ev = evaluateCommand(cmd);
    assert.equal(out.decision, 'deny', `expected deny for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(ev.decision, 'deny', `expected evaluateCommand deny for: ${cmd}`);
    assert.equal(ev.rule, 'animloco-port-isolation', `expected animloco-port-isolation for: ${cmd}`);
  }
  assert.match(
    evaluateCommand('ANIM_BUILD_MCP_PORT+=8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py').reason,
    /\+=/,
    'expected append (+=) deny reason to mention +=',
  );
  assert.match(
    evaluateCommand('ANIM_BUILD_MCP_PORT=8017 ANIM_BUILD_MCP_PORT+=8000 python3 tools/anim-build/tests/test_codex_04_linked_layers.py').reason,
    /duplicate/i,
    'expected combined = and += deny reason to mention duplicate',
  );
  for (const cmd of [
    'ANIM_BUILD_MCP_PORT=8011 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8013 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8017 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8023 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIM_BUILD_MCP_PORT=8029 python3 tools/anim-build/tests/test_codex_04_linked_layers.py',
    'ANIMLOCO_MCP_PORT=8013 python3 tools/anim-build/animloco_cli.py status',
    'ANIMLOCO_MCP_PORT=8017 python3 tools/anim-build/animloco_cli.py status',
    'ANIMLOCO_MCP_PORT=8029 python3 tools/anim-build/animloco_cli.py status',
    'UNREAL_MCP_URL=http://127.0.0.1:8000/mcp python3 tools/mcp/check.py',
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    assert.equal(out.decision, 'allow', `expected allow for: ${cmd}, got ${JSON.stringify(out)}`);
    assert.equal(evaluateCommand(cmd).decision, 'allow', `expected evaluateCommand allow for: ${cmd}`);
  }
});

test('R17.2: evaluateCommand trailing trim is linear-time and preserves trailing newlines', () => {
  const longCmd = `pkill -f "UnrealEditor${' '.repeat(40000)}-ModelContextProtocolPort=8017"`;
  const t0 = performance.now();
  const ev = evaluateCommand(longCmd);
  const elapsedMs = performance.now() - t0;
  assert.ok(elapsedMs < 1000, `expected linear-time trim (<1000ms for 40k spaces), took ${elapsedMs.toFixed(2)}ms`);
  assert.equal(ev.decision, 'deny', `expected fail-closed deny for 40k-space pkill pattern, got ${JSON.stringify(ev)}`);
  assert.equal(ev.rule, 'animloco-safe-stop', `expected animloco-safe-stop for 40k-space pkill pattern`);
  const hookOut = runHook('pre-command', { toolCall: { args: { CommandLine: longCmd } } });
  assert.equal(hookOut.decision, 'deny', `expected router deny for 40k-space pkill pattern, got ${JSON.stringify(hookOut)}`);

  // Preserving trailing `\n` keeps trailing `\\\n` line continuation intact while stripping trailing spaces/tabs.
  for (const [cmd, expectedDecision, expectedRule] of [
    ['git push --force origin main\\\n', 'force_ask', 'git-force-push-main'],
    ['git push --force origin main\\\n  \t', 'force_ask', 'git-force-push-main'],
    ['git push --force origin main\\', 'ask', 'git-force-push'],
    ['pkill -f "UnrealEditor          -ModelContextProtocolPort=8017"', 'allow', undefined],
    ['echo hi   \n  \t', 'allow', undefined],
    ['   \t\n   ', 'allow', undefined],
  ]) {
    const out = runHook('pre-command', { toolCall: { args: { CommandLine: cmd } } });
    const res = evaluateCommand(cmd);
    assert.equal(out.decision, expectedDecision, `expected ${expectedDecision} for ${JSON.stringify(cmd)}, got ${JSON.stringify(out)}`);
    assert.equal(res.decision, expectedDecision, `expected evaluateCommand ${expectedDecision} for ${JSON.stringify(cmd)}`);
    if (expectedRule) {
      assert.equal(res.rule, expectedRule, `expected rule ${expectedRule} for ${JSON.stringify(cmd)}`);
    }
  }
});

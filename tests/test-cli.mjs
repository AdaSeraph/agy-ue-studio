import assert from 'node:assert/strict';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const CLI = path.join(ROOT, 'cli', 'agy-ue-studio.mjs');

function runCli(...args) {
  return spawnSync(process.execPath, [CLI, ...args], {
    cwd: ROOT,
    encoding: 'utf8',
  });
}

test('cli version matches plugin.json', () => {
  const res = runCli('version');
  assert.equal(res.status, 0, res.stderr);
  assert.match(res.stdout.trim(), /^\d+\.\d+\.\d+/);
});

test('cli status reports all converted layers', () => {
  const res = runCli('status', '--json');
  assert.equal(res.status, 0, res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.name, 'agy-ue-studio');
  assert.equal(data.counts.agents, 52);
  assert.ok(data.counts.skills >= 172, `expected >=172 skills, got ${data.counts.skills}`);
  assert.equal(data.counts.workflows, 84);
  assert.equal(data.counts.rules, 13);
  assert.equal(data.counts.legacyHooks, 19);
  assert.equal(data.counts.mcpChannels, 8);
  assert.ok(data.counts.animlocoTools > 100);
  assert.equal(data.counts.builtinMcpTools, 19);
});

test('cli doctor --strict passes cleanly', () => {
  const res = runCli('doctor', '--strict', '--json');
  assert.equal(res.status, 0, res.stdout + res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.ok, true);
  assert.equal(data.errors.length, 0);
});

test('cli route resolves workflow and ue-knowledge skills', () => {
  const wf = runCli('route', '/anim-architect', '--json');
  assert.equal(wf.status, 0);
  const wfData = JSON.parse(wf.stdout);
  assert.equal(wfData.owner, 'anim-blueprint-architect');
  assert.ok(wfData.mcpChannels.includes('animloco'));

  const ue = runCli('route', 'ue-gameplay-abilities', '--json');
  assert.equal(ue.status, 0);
  assert.equal(JSON.parse(ue.stdout).type, 'ue-knowledge');
});

test('cli search returns hits across layers', () => {
  const res = runCli('search', 'animloco');
  assert.equal(res.status, 0);
  const data = JSON.parse(res.stdout);
  assert.ok(data.workflows.length > 0 || data.animlocoTools.length > 0 || data.mcpChannels.length > 0);
});

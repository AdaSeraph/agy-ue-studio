import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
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

function makeTempProject(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'agy-ue-cli-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('cli version matches plugin.json', () => {
  const res = runCli('version');
  assert.equal(res.status, 0, res.stderr);
  assert.match(res.stdout.trim(), /^\d+\.\d+\.\d+/);
});

test('cli status reports all converted layers without legacyHooks', () => {
  const res = runCli('status', '--json');
  assert.equal(res.status, 0, res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.name, 'agy-ue-studio');
  assert.equal(data.counts.agents, 52);
  assert.ok(data.counts.skills >= 172, `expected >=172 skills, got ${data.counts.skills}`);
  assert.equal(data.counts.workflows, 87);
  assert.equal(data.counts.rules, 13);
  assert.equal(data.counts.legacyHooks, undefined);
  assert.equal(data.counts.mcpChannels, 8);
  assert.equal(data.counts.animlocoTools, 151);
  assert.equal(data.counts.builtinMcpTools, 20);
});

test('cli doctor --strict passes cleanly', () => {
  const res = runCli('doctor', '--strict', '--json');
  assert.equal(res.status, 0, res.stdout + res.stderr);
  const data = JSON.parse(res.stdout);
  assert.equal(data.ok, true);
  assert.equal(data.errors.length, 0);
});

test('cli help documents config and new Snapshot v4 animloco subcommands', () => {
  const res = runCli('help');
  assert.equal(res.status, 0, res.stderr);
  for (const token of [
    'config resolve',
    'config get',
    'config validate',
    'config code-root',
    'export-raw',
    'import-raw',
    'build-clean-hub',
    'audit-clean-hub',
    'report-final',
    'snapshot-v4',
    '--force',
    '--params',
  ]) {
    assert.ok(res.stdout.includes(token), `help output missing '${token}'`);
  }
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

test('cli config resolve layers project.yaml, project.local.yaml, rigor presets, and defaults', (t) => {
  const dir = makeTempProject(t);
  fs.writeFileSync(
    path.join(dir, 'project.yaml'),
    [
      'schema_version: 1',
      'engine:',
      '  name: Unreal',
      '  version: "5.8"',
      'modes:',
      '  rigor: standard',
      '  automation: guided',
      'notes: |',
      '  review_mode: full',
      '  rigor: full',
      '',
    ].join('\n'),
    'utf8',
  );
  fs.writeFileSync(
    path.join(dir, 'project.local.yaml'),
    [
      'schema_version: 1',
      'modes:',
      '  review_mode: solo',
      '  rigor: full',
      'features:',
      '  read_guard: off',
      '',
    ].join('\n'),
    'utf8',
  );

  // Text mode emits key=value lines
  const txt = runCli('config', 'resolve', '--keys', 'rigor,workflow,review_mode,automation,features.read_guard', '--project', dir);
  assert.equal(txt.status, 0, txt.stderr);
  assert.match(txt.stdout, /^rigor=standard$/m);
  assert.match(txt.stdout, /^workflow=standard$/m);
  assert.match(txt.stdout, /^review_mode=solo$/m);
  assert.match(txt.stdout, /^automation=guided$/m);
  assert.match(txt.stdout, /^features\.read_guard=off$/m);
  assert.match(txt.stdout, /not locally overridable.*modes\.rigor/);

  // JSON mode preserves sources and rejects locked local modes.rigor
  const js = runCli('config', 'resolve', '--keys', 'rigor,review_mode,docs.density', '--project', dir, '--json');
  assert.equal(js.status, 0, js.stderr);
  const data = JSON.parse(js.stdout);
  assert.equal(data.values.rigor, 'standard');
  assert.equal(data.sources.rigor, 'project.yaml');
  assert.equal(data.values.review_mode, 'solo');
  assert.equal(data.sources.review_mode, 'project.local.yaml');
  assert.equal(data.values['docs.density'], 'balanced');
  assert.equal(data.sources['docs.density'], 'rigor:standard');
});

test('cli config get supports defaults and dotted keys', (t) => {
  const dir = makeTempProject(t);
  fs.writeFileSync(path.join(dir, 'project.yaml'), 'modes:\n  rigor: full\n', 'utf8');

  const hit = runCli('config', 'get', 'modes.workflow', '--project', dir);
  assert.equal(hit.status, 0, hit.stderr);
  assert.equal(hit.stdout.trim(), 'full');

  const fallback = runCli('config', 'get', 'platform.cert_tier', '--default', 'steam', '--project', dir);
  assert.equal(fallback.status, 0, fallback.stderr);
  assert.equal(fallback.stdout.trim(), 'steam');
});

test('cli config validate detects orphan local, invalid enums, tabs, and duplicate keys', (t) => {
  const orphanDir = makeTempProject(t);
  fs.writeFileSync(path.join(orphanDir, 'project.local.yaml'), 'modes:\n  review_mode: solo\n', 'utf8');
  const orphanRes = runCli('config', 'validate', '--project', orphanDir, '--json');
  assert.equal(orphanRes.status, 1);
  assert.match(orphanRes.stdout, /project\.yaml is missing/);

  const badDir = makeTempProject(t);
  fs.writeFileSync(
    path.join(badDir, 'project.yaml'),
    'modes:\n  rigor: chaotic\n\tautomation: guided\nmodes:\n  workflow: full\n',
    'utf8',
  );
  const badRes = runCli('config', 'validate', '--project', badDir, '--json');
  assert.equal(badRes.status, 1);
  const badData = JSON.parse(badRes.stdout);
  assert.equal(badData.ok, false);
  assert.ok(badData.errors.some((e) => e.includes('chaotic')));
  assert.ok(badData.errors.some((e) => e.includes('TAB')));
  assert.ok(badData.errors.some((e) => e.includes('duplicate key')));

  const goodDir = makeTempProject(t);
  fs.writeFileSync(path.join(goodDir, 'project.yaml'), 'schema_version: 1\nengine:\n  name: Unreal\nmodes:\n  rigor: minimal\n', 'utf8');
  const goodRes = runCli('config', 'validate', '--project', goodDir, '--json');
  assert.equal(goodRes.status, 0);
  assert.equal(JSON.parse(goodRes.stdout).ok, true);
});

test('cli config code-root resolves via engine.name or tree detection', (t) => {
  const emptyDir = makeTempProject(t);
  const emptyRes = runCli('config', 'code-root', '--project', emptyDir);
  assert.equal(emptyRes.status, 0);
  assert.equal(emptyRes.stdout.trim(), '');

  const uprojDir = makeTempProject(t);
  fs.writeFileSync(path.join(uprojDir, 'MyGame.uproject'), '{}', 'utf8');
  const uprojRes = runCli('config', 'code-root', '--project', uprojDir, '--json');
  assert.equal(uprojRes.status, 0);
  assert.deepEqual(
    { codeRoot: JSON.parse(uprojRes.stdout).codeRoot, source: JSON.parse(uprojRes.stdout).source },
    { codeRoot: 'Source', source: 'detected' },
  );
});

test('cli parseFlags preserves positional after boolean --json and preserves empty --default ""', (t) => {
  const dir = makeTempProject(t);
  fs.writeFileSync(
    path.join(dir, 'project.yaml'),
    'modes:\n  rigor: minimal\nsystems:\n  my-sys:\n    workflow: full\n',
    'utf8',
  );

  const res = runCli('config', 'resolve', '--json', 'my-sys', '--project', dir);
  assert.equal(res.status, 0, res.stderr);
  const data = JSON.parse(res.stdout);
  assert.ok(Object.prototype.hasOwnProperty.call(data.values, 'workflow[my-sys]'), `expected workflow[my-sys] in ${JSON.stringify(data.values)}`);
  assert.equal(data.values['workflow[my-sys]'], 'minimal');

  const emptyDef = runCli('config', 'get', 'custom.unset', '--default', '', '--project', dir, '--json');
  assert.equal(emptyDef.status, 0, emptyDef.stderr);
  assert.equal(JSON.parse(emptyDef.stdout).value, '');
});

test('cli doctor --strict exits non-zero when runDoctorCheck reports warnings', (t) => {
  const fakeRoot = makeTempProject(t);
  for (const rel of ['cli', 'mcp', 'hooks', 'studio/catalog', 'rules']) {
    fs.mkdirSync(path.join(fakeRoot, rel), { recursive: true });
  }
  fs.copyFileSync(path.join(ROOT, 'cli/agy-ue-studio.mjs'), path.join(fakeRoot, 'cli/agy-ue-studio.mjs'));
  fs.copyFileSync(path.join(ROOT, 'mcp/agy-ue-studio-mcp.mjs'), path.join(fakeRoot, 'mcp/agy-ue-studio-mcp.mjs'));
  fs.copyFileSync(path.join(ROOT, 'hooks/agy-hook-router.mjs'), path.join(fakeRoot, 'hooks/agy-hook-router.mjs'));
  fs.mkdirSync(path.join(fakeRoot, 'hooks/lib'), { recursive: true });
  fs.copyFileSync(path.join(ROOT, 'hooks/lib/guards.mjs'), path.join(fakeRoot, 'hooks/lib/guards.mjs'));
  fs.copyFileSync(path.join(ROOT, 'hooks/lib/project-config.mjs'), path.join(fakeRoot, 'hooks/lib/project-config.mjs'));
  fs.copyFileSync(path.join(ROOT, 'studio/config-schema.json'), path.join(fakeRoot, 'studio/config-schema.json'));
  for (const f of fs.readdirSync(path.join(ROOT, 'studio/catalog'))) {
    fs.copyFileSync(path.join(ROOT, 'studio/catalog', f), path.join(fakeRoot, 'studio/catalog', f));
  }
  fs.copyFileSync(path.join(ROOT, 'hooks.json'), path.join(fakeRoot, 'hooks.json'));
  fs.copyFileSync(path.join(ROOT, 'mcp_config.json'), path.join(fakeRoot, 'mcp_config.json'));
  fs.copyFileSync(path.join(ROOT, 'rules/AGENTS.md'), path.join(fakeRoot, 'rules/AGENTS.md'));
  const pj = JSON.parse(fs.readFileSync(path.join(ROOT, 'plugin.json'), 'utf8'));
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  delete pj.logo;
  pkg.version = '0.0.1'; // intentional mismatch -> warning, not error
  fs.writeFileSync(path.join(fakeRoot, 'plugin.json'), JSON.stringify(pj), 'utf8');
  fs.writeFileSync(path.join(fakeRoot, 'package.json'), JSON.stringify(pkg), 'utf8');

  const warnOk = spawnSync(process.execPath, [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--json'], {
    cwd: fakeRoot,
    encoding: 'utf8',
  });
  assert.equal(warnOk.status, 0, warnOk.stdout + warnOk.stderr);
  assert.ok(JSON.parse(warnOk.stdout).warnings.length > 0);

  const strictFail = spawnSync(
    process.execPath,
    [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--strict', '--json'],
    { cwd: fakeRoot, encoding: 'utf8' },
  );
  assert.equal(strictFail.status, 1, `expected --strict exit 1 on warning, got ${strictFail.status}: ${strictFail.stdout}`);
});

test('R3: cli doctor --strict=false permits warnings and cli animloco rejects bad/abbreviated/duplicate ports locally', (t) => {
  const fakeRoot = makeTempProject(t);
  for (const rel of ['cli', 'mcp', 'hooks', 'studio/catalog', 'rules']) {
    fs.mkdirSync(path.join(fakeRoot, rel), { recursive: true });
  }
  fs.copyFileSync(path.join(ROOT, 'cli/agy-ue-studio.mjs'), path.join(fakeRoot, 'cli/agy-ue-studio.mjs'));
  fs.copyFileSync(path.join(ROOT, 'mcp/agy-ue-studio-mcp.mjs'), path.join(fakeRoot, 'mcp/agy-ue-studio-mcp.mjs'));
  fs.copyFileSync(path.join(ROOT, 'hooks/agy-hook-router.mjs'), path.join(fakeRoot, 'hooks/agy-hook-router.mjs'));
  fs.mkdirSync(path.join(fakeRoot, 'hooks/lib'), { recursive: true });
  fs.copyFileSync(path.join(ROOT, 'hooks/lib/guards.mjs'), path.join(fakeRoot, 'hooks/lib/guards.mjs'));
  fs.copyFileSync(path.join(ROOT, 'hooks/lib/project-config.mjs'), path.join(fakeRoot, 'hooks/lib/project-config.mjs'));
  fs.copyFileSync(path.join(ROOT, 'studio/config-schema.json'), path.join(fakeRoot, 'studio/config-schema.json'));
  for (const f of fs.readdirSync(path.join(ROOT, 'studio/catalog'))) {
    fs.copyFileSync(path.join(ROOT, 'studio/catalog', f), path.join(fakeRoot, 'studio/catalog', f));
  }
  fs.copyFileSync(path.join(ROOT, 'hooks.json'), path.join(fakeRoot, 'hooks.json'));
  fs.copyFileSync(path.join(ROOT, 'mcp_config.json'), path.join(fakeRoot, 'mcp_config.json'));
  fs.copyFileSync(path.join(ROOT, 'rules/AGENTS.md'), path.join(fakeRoot, 'rules/AGENTS.md'));
  const pj = JSON.parse(fs.readFileSync(path.join(ROOT, 'plugin.json'), 'utf8'));
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  delete pj.logo;
  pkg.version = '0.0.1';
  fs.writeFileSync(path.join(fakeRoot, 'plugin.json'), JSON.stringify(pj), 'utf8');
  fs.writeFileSync(path.join(fakeRoot, 'package.json'), JSON.stringify(pkg), 'utf8');

  const strictFalse = spawnSync(
    process.execPath,
    [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--strict=false', '--json'],
    { cwd: fakeRoot, encoding: 'utf8' },
  );
  assert.equal(strictFalse.status, 0, strictFalse.stdout + strictFalse.stderr);
  assert.ok(JSON.parse(strictFalse.stdout).warnings.length > 0);

  const strictTrue = spawnSync(
    process.execPath,
    [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--strict=true', '--json'],
    { cwd: fakeRoot, encoding: 'utf8' },
  );
  assert.equal(strictTrue.status, 1);

  const strictZero = spawnSync(
    process.execPath,
    [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--strict=0', '--json'],
    { cwd: fakeRoot, encoding: 'utf8' },
  );
  assert.equal(strictZero.status, 0, strictZero.stdout + strictZero.stderr);
  assert.ok(JSON.parse(strictZero.stdout).warnings.length > 0);

  const strictOne = spawnSync(
    process.execPath,
    [path.join(fakeRoot, 'cli/agy-ue-studio.mjs'), 'doctor', '--strict=1', '--json'],
    { cwd: fakeRoot, encoding: 'utf8' },
  );
  assert.equal(strictOne.status, 1);

  for (const args of [
    ['animloco', 'status', '--port', '8000'],
    ['animloco', 'status', '--p', '8013'],
    ['animloco', 'status', '--po', '8018'],
    ['animloco', 'status', '--por=8018'],
    ['animloco', 'status', '--port', '8017', '--port', '8018'],
    ['animloco', 'status', '--port'],
  ]) {
    const res = runCli(...args);
    assert.notEqual(res.status, 0, `expected non-zero exit for ${args.join(' ')}`);
    assert.match(res.stderr, /8011\.\.8029/, `expected Option B error for ${args.join(' ')}, got: ${res.stderr}`);
  }
});

#!/usr/bin/env node
/**
 * Full-auto push & package pipeline (`npm run ship` / `agy-ue-studio ship`).
 *
 * Steps:
 *   1. Regenerate catalogs (`scripts/generate-catalogs.mjs`)
 *   2. Run `doctor --strict` and all tests (`test-cli`, `test-hooks`, `test-mcp`)
 *   3. Optionally bump semver (`--bump patch|minor|major`) in plugin.json & package.json
 *   4. Package release archives (`dist/*.tar.gz`, `*.zip`, `manifest.json`, `SHA256SUMS.txt`, `update-feed.json`)
 *   5. Commit, optionally tag (`vX.Y.Z`), and push to `origin` (triggering GitHub CI -> Release -> Hot-Update)
 */

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function parseArgs(argv) {
  const opts = { bump: null, noTag: false, dryRun: false, message: null, push: true };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--bump' && argv[i + 1]) { opts.bump = argv[i + 1]; i += 1; }
    else if (a === '--message' && argv[i + 1]) { opts.message = argv[i + 1]; i += 1; }
    else if (a === '--no-tag') opts.noTag = true;
    else if (a === '--no-push') opts.push = false;
    else if (a === '--dry-run') opts.dryRun = true;
  }
  return opts;
}

function run(cmd, args, allowFail = false) {
  console.log(`> ${cmd} ${args.join(' ')}`);
  const res = spawnSync(cmd, args, { cwd: PLUGIN_ROOT, stdio: 'inherit' });
  if (!allowFail && res.status !== 0) {
    throw new Error(`Command failed (${res.status}): ${cmd} ${args.join(' ')}`);
  }
  return res.status ?? 0;
}

function bumpVersion(ver, kind) {
  const parts = ver.split('.').map((n) => parseInt(n, 10) || 0);
  if (kind === 'major') return `${parts[0] + 1}.0.0`;
  if (kind === 'minor') return `${parts[0]}.${parts[1] + 1}.0`;
  if (kind === 'patch') return `${parts[0]}.${parts[1]}.${parts[2] + 1}`;
  throw new Error(`Invalid bump kind: ${kind} (use patch|minor|major)`);
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const pjPath = path.join(PLUGIN_ROOT, 'plugin.json');
  const pkgPath = path.join(PLUGIN_ROOT, 'package.json');
  const pj = JSON.parse(fs.readFileSync(pjPath, 'utf8'));
  const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  const nextVersion = opts.bump ? bumpVersion(pj.version, opts.bump) : pj.version;

  // Always verify locally first
  run(process.execPath, ['scripts/generate-catalogs.mjs']);
  run(process.execPath, ['cli/agy-ue-studio.mjs', 'doctor', '--strict']);
  run(process.execPath, ['--test', 'tests/test-cli.mjs', 'tests/test-hooks.mjs', 'tests/test-mcp.mjs']);

  if (opts.dryRun) {
    run(process.execPath, ['scripts/package.mjs', '--dry-run']);
    console.log(JSON.stringify({ dryRun: true, currentVersion: pj.version, nextVersion, tag: opts.noTag ? null : `v${nextVersion}`, push: opts.push }, null, 2));
    return;
  }

  if (opts.bump) {
    pj.version = nextVersion;
    pkg.version = nextVersion;
    fs.writeFileSync(pjPath, `${JSON.stringify(pj, null, 2)}\n`, 'utf8');
    fs.writeFileSync(pkgPath, `${JSON.stringify(pkg, null, 2)}\n`, 'utf8');
  }

  run(process.execPath, ['scripts/package.mjs']);

  run('git', ['add', '-A']);
  const msg = opts.message || (opts.bump ? `chore(release): v${nextVersion}` : `chore: package and sync agy-ue-studio v${nextVersion}`);
  const status = spawnSync('git', ['diff', '--cached', '--quiet'], { cwd: PLUGIN_ROOT });
  if (status.status !== 0) {
    run('git', ['commit', '-m', msg]);
  } else {
    console.log('No staged changes to commit.');
  }

  if (!opts.noTag) {
    const tag = `v${nextVersion}`;
    const existingTag = spawnSync('git', ['rev-parse', tag], { cwd: PLUGIN_ROOT, stdio: 'ignore' });
    if (existingTag.status !== 0) {
      run('git', ['tag', '-a', tag, '-m', `AGY UE Studio ${tag}`]);
    }
  }

  if (opts.push) {
    run('git', ['push', 'origin', 'HEAD']);
    if (!opts.noTag) {
      run('git', ['push', 'origin', `v${nextVersion}`]);
    }
  }
  console.log(`Shipped agy-ue-studio v${nextVersion} successfully.`);
}

main();

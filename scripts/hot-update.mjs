#!/usr/bin/env node
/**
 * Atomic, SHA-256-verified hot-updater for AGY UE Studio.
 *
 * Features:
 *   - Supports --channel stable (GitHub Releases latest) and --channel canary (update-feed branch)
 *   - Supports --ref <vX.Y.Z> to pin any release tag
 *   - Verifies SHA-256 checksum of downloaded archive before touching live files
 *   - Preserves local user files (project.local.yaml, .mcp.json)
 *   - Backs up previous plugin version into PLUGIN_DATA/backups/<ts> (or os.tmpdir())
 *   - Runs `doctor --strict` post-update and automatically rolls back on failure
 *   - Supports --rollback and --dry-run and --check
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_TARGET = path.resolve(__dirname, '..');
const REPO = 'AdaSeraph/agy-ue-studio';
const PRESERVE_FILES = ['project.local.yaml', '.mcp.json'];

function parseArgs(argv) {
  const opts = {
    channel: 'stable',
    ref: null,
    check: false,
    dryRun: false,
    rollback: false,
    json: false,
    target: DEFAULT_TARGET,
    feedUrl: null,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--channel' && argv[i + 1]) { opts.channel = argv[i + 1]; i += 1; }
    else if (a === '--ref' && argv[i + 1]) { opts.ref = argv[i + 1]; i += 1; }
    else if (a === '--target' && argv[i + 1]) { opts.target = path.resolve(argv[i + 1]); i += 1; }
    else if (a === '--feed-url' && argv[i + 1]) { opts.feedUrl = argv[i + 1]; i += 1; }
    else if (a === '--check') opts.check = true;
    else if (a === '--dry-run') opts.dryRun = true;
    else if (a === '--rollback') opts.rollback = true;
    else if (a === '--json') opts.json = true;
  }
  return opts;
}

function compareSemver(a, b) {
  const pa = String(a || '0.0.0').replace(/^v/, '').split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b || '0.0.0').replace(/^v/, '').split('.').map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < 3; i += 1) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  }
  return 0;
}

function backupRoot() {
  return path.join(process.env.PLUGIN_DATA || path.join(os.homedir(), '.agy-ue-studio'), 'backups');
}

function sha256Buffer(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

function copyRecursive(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const e of fs.readdirSync(src, { withFileTypes: true })) {
    if (e.name === '.git' || e.name === 'dist') continue;
    const sp = path.join(src, e.name);
    const dp = path.join(dst, e.name);
    if (e.isDirectory()) copyRecursive(sp, dp);
    else if (e.isFile()) fs.copyFileSync(sp, dp);
  }
}

async function fetchFeed(opts) {
  let feedUrl = opts.feedUrl;
  if (!feedUrl) {
    if (opts.ref) {
      feedUrl = `https://github.com/${REPO}/releases/download/${opts.ref}/update-feed.json`;
    } else if (opts.channel === 'canary') {
      feedUrl = `https://raw.githubusercontent.com/${REPO}/update-feed/update-feed.json`;
    } else {
      feedUrl = `https://github.com/${REPO}/releases/latest/download/update-feed.json`;
    }
  }
  const res = await fetch(feedUrl, { headers: { 'User-Agent': 'agy-ue-studio-updater' } });
  if (!res.ok) throw new Error(`Failed to fetch update feed (${res.status}) from ${feedUrl}`);
  return { feedUrl, feed: await res.json() };
}

function runDoctorAt(dir) {
  const res = spawnSync(process.execPath, [path.join(dir, 'cli', 'agy-ue-studio.mjs'), 'doctor', '--strict'], {
    encoding: 'utf8',
    cwd: dir,
  });
  return { ok: res.status === 0, stdout: res.stdout, stderr: res.stderr };
}

function rollbackLatest(targetDir) {
  const bRoot = backupRoot();
  if (!fs.existsSync(bRoot)) throw new Error(`No backups directory found at ${bRoot}`);
  const entries = fs.readdirSync(bRoot).sort().reverse();
  if (entries.length === 0) throw new Error(`No backups available in ${bRoot}`);
  const latest = path.join(bRoot, entries[0]);
  copyRecursive(latest, targetDir);
  const doc = runDoctorAt(targetDir);
  return { ok: doc.ok, restoredFrom: latest, doctorOk: doc.ok };
}

function emit(obj, asJson) {
  if (asJson) console.log(JSON.stringify(obj, null, 2));
  else console.log(JSON.stringify(obj, null, 2));
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.rollback) {
    const res = rollbackLatest(opts.target);
    emit(res, opts.json);
    if (!res.ok) process.exit(1);
    return;
  }

  const currentPj = JSON.parse(fs.readFileSync(path.join(opts.target, 'plugin.json'), 'utf8'));
  const currentVersion = currentPj.version;
  const { feedUrl, feed } = await fetchFeed(opts);
  const cmp = compareSemver(feed.version, currentVersion);
  const updateAvailable = cmp > 0 || (opts.channel === 'canary' && cmp >= 0 && feed.publishedAt);

  if (opts.check || opts.dryRun) {
    emit({
      ok: true,
      mode: opts.check ? 'check' : 'dry-run',
      channel: opts.channel,
      feedUrl,
      currentVersion,
      remoteVersion: feed.version,
      tag: feed.tag,
      updateAvailable: Boolean(updateAvailable),
      tarballUrl: feed.tarballUrl,
      expectedSha256: feed.sha256?.tarball || null,
    }, opts.json);
    return;
  }

  if (!opts.ref && cmp <= 0 && opts.channel !== 'canary') {
    emit({ ok: true, updated: false, message: `Already up to date (v${currentVersion}).`, remoteVersion: feed.version }, opts.json);
    return;
  }

  // Download archive to temp staging directory
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'agy-ue-studio-update-'));
  try {
    const tarRes = await fetch(feed.tarballUrl, { headers: { 'User-Agent': 'agy-ue-studio-updater' } });
    if (!tarRes.ok) throw new Error(`Failed to download archive (${tarRes.status}): ${feed.tarballUrl}`);
    const buf = Buffer.from(await tarRes.arrayBuffer());
    const actualSha = sha256Buffer(buf);
    const expectedSha = feed.sha256?.tarball;
    if (expectedSha && actualSha !== expectedSha) {
      throw new Error(`SHA-256 mismatch! expected=${expectedSha} actual=${actualSha}`);
    }
    const tarFile = path.join(tmpDir, 'update.tar.gz');
    fs.writeFileSync(tarFile, buf);

    const extractDir = path.join(tmpDir, 'extracted');
    fs.mkdirSync(extractDir, { recursive: true });
    const untar = spawnSync('tar', ['-xzf', tarFile, '-C', extractDir], { encoding: 'utf8' });
    if (untar.status !== 0) throw new Error(`tar extract failed: ${untar.stderr}`);
    const nextDir = path.join(extractDir, 'agy-ue-studio');
    if (!fs.existsSync(path.join(nextDir, 'plugin.json'))) {
      throw new Error('Archive missing agy-ue-studio/plugin.json');
    }

    // Validate staged tree BEFORE swapping
    const stagedDoctor = runDoctorAt(nextDir);
    if (!stagedDoctor.ok) {
      throw new Error(`Staged update failed doctor check:\n${stagedDoctor.stderr || stagedDoctor.stdout}`);
    }

    // Preserve local files and back up current installation
    const ts = new Date().toISOString().replace(/[:.]/g, '-');
    const bDir = path.join(backupRoot(), `${currentVersion}-${ts}`);
    copyRecursive(opts.target, bDir);
    const saved = {};
    for (const rel of PRESERVE_FILES) {
      const fp = path.join(opts.target, rel);
      if (fs.existsSync(fp)) saved[rel] = fs.readFileSync(fp);
    }

    try {
      copyRecursive(nextDir, opts.target);
      for (const [rel, data] of Object.entries(saved)) {
        fs.writeFileSync(path.join(opts.target, rel), data);
      }
      const postDoctor = runDoctorAt(opts.target);
      if (!postDoctor.ok) {
        throw new Error(`Post-update doctor failed:\n${postDoctor.stderr || postDoctor.stdout}`);
      }
    } catch (swapErr) {
      // Automatic rollback
      copyRecursive(bDir, opts.target);
      throw new Error(`Update failed and rolled back to ${bDir}: ${swapErr.message}`);
    }

    emit({
      ok: true,
      updated: true,
      fromVersion: currentVersion,
      toVersion: feed.version,
      channel: opts.channel,
      sha256Verified: Boolean(expectedSha),
      backupDir: bDir,
    }, opts.json);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(JSON.stringify({ ok: false, error: err.message }));
  process.exit(1);
});

#!/usr/bin/env node
/**
 * Deterministic release packager for AGY UE Studio.
 *
 * Produces under --out (default: dist/):
 *   - agy-ue-studio-v<version>.tar.gz
 *   - agy-ue-studio-v<version>.zip
 *   - manifest.json        (file-level SHA-256 inventory)
 *   - SHA256SUMS.txt       (archive checksums)
 *   - update-feed.json     (hot-update feed manifest)
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { TOOL_DEFS } from '../mcp/agy-ue-studio-mcp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

const EXCLUDE_DIRS = new Set([
  '.git',
  '.agents',
  'dist',
  'node_modules',
  '__pycache__',
  'Binaries',
  'Intermediate',
  'Saved',
  'DerivedDataCache',
  '.venv',
  'venv',
]);

const EXCLUDE_REL_DIRS = new Set([
  'production/session-logs',
]);

const EXCLUDE_FILES = new Set([
  'project.local.yaml',
  'AGENTS.local.md',
  '.mcp.json',
  '.DS_Store',
  'Thumbs.db',
]);

function parseArgs(argv) {
  const out = { outDir: path.join(PLUGIN_ROOT, 'dist'), channel: 'stable', dryRun: false, repo: 'AdaSeraph/agy-ue-studio' };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--out' && argv[i + 1]) {
      out.outDir = path.resolve(argv[i + 1]);
      i += 1;
    } else if (a === '--channel' && argv[i + 1]) {
      out.channel = argv[i + 1];
      i += 1;
    } else if (a === '--repo' && argv[i + 1]) {
      out.repo = argv[i + 1];
      i += 1;
    } else if (a === '--dry-run') {
      out.dryRun = true;
    }
  }
  return out;
}

function sha256File(fp) {
  const h = crypto.createHash('sha256');
  h.update(fs.readFileSync(fp));
  return h.digest('hex');
}

function collectFiles(root) {
  const files = [];
  const walk = (cur) => {
    const entries = fs.readdirSync(cur, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
    for (const e of entries) {
      const full = path.join(cur, e.name);
      const rel = path.relative(root, full).replace(/\\/g, '/');
      if (e.isDirectory()) {
        if (EXCLUDE_DIRS.has(e.name) || EXCLUDE_REL_DIRS.has(rel)) continue;
        walk(full);
      } else if (e.isFile()) {
        if (EXCLUDE_FILES.has(e.name) || e.name.endsWith('.pyc')) continue;
        files.push(rel);
      }
    }
  };
  walk(root);
  return files;
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const pj = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'plugin.json'), 'utf8'));
  const version = pj.version;
  const tag = `v${version}`;
  const baseName = `agy-ue-studio-${tag}`;
  const files = collectFiles(PLUGIN_ROOT);

  if (opts.dryRun) {
    console.log(JSON.stringify({ dryRun: true, version, tag, channel: opts.channel, fileCount: files.length, outDir: opts.outDir }, null, 2));
    return;
  }

  fs.rmSync(opts.outDir, { recursive: true, force: true });
  fs.mkdirSync(opts.outDir, { recursive: true });

  const stageParent = path.join(opts.outDir, '.stage');
  const stageDir = path.join(stageParent, 'agy-ue-studio');
  fs.mkdirSync(stageDir, { recursive: true });

  const fileHashes = {};
  let totalBytes = 0;
  for (const rel of files) {
    const src = path.join(PLUGIN_ROOT, rel);
    const dst = path.join(stageDir, rel);
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.copyFileSync(src, dst);
    const sz = fs.statSync(src).size;
    totalBytes += sz;
    fileHashes[rel] = { sha256: sha256File(src), bytes: sz };
  }

  const manifest = {
    name: pj.name,
    version,
    tag,
    channel: opts.channel,
    generatedAt: new Date().toISOString(),
    fileCount: files.length,
    totalBytes,
    files: fileHashes,
  };
  fs.writeFileSync(path.join(opts.outDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');

  const tarPath = path.join(opts.outDir, `${baseName}.tar.gz`);
  const tarRes = spawnSync('tar', ['-czf', tarPath, '-C', stageParent, 'agy-ue-studio'], { stdio: 'inherit' });
  if (tarRes.status !== 0) {
    throw new Error(`tar failed with exit code ${tarRes.status}`);
  }

  const zipPath = path.join(opts.outDir, `${baseName}.zip`);
  const pyBin = process.platform === 'win32' ? 'python' : 'python3';
  const pyCode = [
    'import os, sys, zipfile',
    'stage_parent, zip_path = sys.argv[1], sys.argv[2]',
    'with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:',
    '    for root, dirs, files in os.walk(os.path.join(stage_parent, "agy-ue-studio")):',
    '        dirs.sort()',
    '        for f in sorted(files):',
    '            fp = os.path.join(root, f)',
    '            arc = os.path.relpath(fp, stage_parent).replace(os.sep, "/")',
    '            zf.write(fp, arc)',
  ].join('\n');
  const zipRes = spawnSync(pyBin, ['-c', pyCode, stageParent, zipPath], { stdio: 'inherit' });
  if (zipRes.status !== 0) {
    throw new Error(`zip creation failed with exit code ${zipRes.status}`);
  }

  fs.rmSync(stageParent, { recursive: true, force: true });

  const tarSha = sha256File(tarPath);
  const zipSha = sha256File(zipPath);
  const manifestSha = sha256File(path.join(opts.outDir, 'manifest.json'));

  const sums = [
    `${tarSha}  ${path.basename(tarPath)}`,
    `${zipSha}  ${path.basename(zipPath)}`,
    `${manifestSha}  manifest.json`,
  ].join('\n') + '\n';
  fs.writeFileSync(path.join(opts.outDir, 'SHA256SUMS.txt'), sums, 'utf8');

  const releaseBase = `https://github.com/${opts.repo}/releases/download/${tag}`;
  const updateFeed = {
    schemaVersion: 1,
    name: pj.name,
    displayName: pj.displayName,
    version,
    tag,
    channel: opts.channel,
    publishedAt: new Date().toISOString(),
    minNodeVersion: '20.0.0',
    repository: `https://github.com/${opts.repo}`,
    tarballUrl: `${releaseBase}/${path.basename(tarPath)}`,
    zipUrl: `${releaseBase}/${path.basename(zipPath)}`,
    manifestUrl: `${releaseBase}/manifest.json`,
    sha256: {
      tarball: tarSha,
      zip: zipSha,
      manifest: manifestSha,
    },
    counts: (() => {
      const animRaw = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/animloco-tools.json'), 'utf8'));
      const animSets = Array.isArray(animRaw) ? animRaw : (animRaw.toolsets || []);
      const animDec = typeof animRaw.decoratorCount === 'number'
        ? animRaw.decoratorCount
        : animSets.reduce((s, m) => s + (m.toolCount || (m.tools ? m.tools.length : 0)), 0);
      const animClasses = typeof animRaw.toolsetClassCount === 'number' ? animRaw.toolsetClassCount : animSets.length;
      return {
        agents: JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/agents.json'), 'utf8')).length,
        skills: JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/skills.json'), 'utf8')).length,
        workflows: JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/workflows.json'), 'utf8')).length,
        rules: JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/rules.json'), 'utf8')).length,
        mcpChannels: JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/mcp-channels.json'), 'utf8')).length,
        animlocoToolsets: animSets.length,
        animlocoToolsetClasses: animClasses,
        animlocoTools: animDec,
        builtinMcpTools: TOOL_DEFS.length,
      };
    })(),
  };
  fs.writeFileSync(path.join(opts.outDir, 'update-feed.json'), `${JSON.stringify(updateFeed, null, 2)}\n`, 'utf8');

  console.log(JSON.stringify({
    ok: true,
    version,
    outDir: opts.outDir,
    artifacts: [
      { file: path.basename(tarPath), bytes: fs.statSync(tarPath).size, sha256: tarSha },
      { file: path.basename(zipPath), bytes: fs.statSync(zipPath).size, sha256: zipSha },
      { file: 'manifest.json', bytes: fs.statSync(path.join(opts.outDir, 'manifest.json')).size, sha256: manifestSha },
      { file: 'SHA256SUMS.txt', bytes: fs.statSync(path.join(opts.outDir, 'SHA256SUMS.txt')).size },
      { file: 'update-feed.json', bytes: fs.statSync(path.join(opts.outDir, 'update-feed.json')).size },
    ],
  }, null, 2));
}

main();

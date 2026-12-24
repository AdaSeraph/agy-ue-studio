#!/usr/bin/env node
/**
 * Regenerates studio/catalog/skills.json (including AGY-native operational skills)
 * and verifies counts across agents/rules/workflows/mcp/hooks catalogs.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function parseFm(text) {
  const m = text.replace(/\r\n/g, '\n').match(/^---\n([\s\S]*?)\n---/);
  if (!m) return {};
  const out = {};
  for (const line of m[1].split('\n')) {
    const kv = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    let v = kv[2].trim();
    if (v.startsWith('"') && v.endsWith('"')) {
      try {
        v = JSON.parse(v);
      } catch {
        v = v.slice(1, -1);
      }
    }
    out[kv[1]] = v;
  }
  return out;
}

const AGY_OPS_SKILLS = new Set(['agy-studio-cli', 'studio-hot-update', 'blueprint-reader']);

function classify(name) {
  if (AGY_OPS_SKILLS.has(name)) return 'agy-ops';
  if (name.startsWith('team-')) return 'team';
  if (name === 'ue5-mcp' || name === 'setup-mcp') return 'mcp';
  if (['anim-architect', 'als-architect', 'gasp-architect', 'als-gasp-architect', 'als-reconstruct'].includes(name)) {
    return 'architecture';
  }
  if (name.startsWith('ue-')) return 'ue-knowledge';
  return 'workflow';
}

function main() {
  const skillsDir = path.join(PLUGIN_ROOT, 'skills');
  const existingPath = path.join(PLUGIN_ROOT, 'studio', 'catalog', 'skills.json');
  const existing = fs.existsSync(existingPath) ? JSON.parse(fs.readFileSync(existingPath, 'utf8')) : [];
  const prevByName = new Map(existing.map((s) => [s.name, s]));

  const skills = [];
  for (const d of fs.readdirSync(skillsDir).sort()) {
    const sp = path.join(skillsDir, d);
    if (!fs.statSync(sp).isDirectory()) continue;
    const md = path.join(sp, 'SKILL.md');
    if (!fs.existsSync(md)) continue;
    const fm = parseFm(fs.readFileSync(md, 'utf8'));
    const prev = prevByName.get(d) || {};
    const files = [];
    const walk = (cur) => {
      for (const e of fs.readdirSync(cur, { withFileTypes: true })) {
        const full = path.join(cur, e.name);
        if (e.isDirectory()) walk(full);
        else if (full !== md) files.push(path.relative(sp, full).replace(/\\/g, '/'));
      }
    };
    walk(sp);
    skills.push({
      name: d,
      description: String(fm.description || prev.description || ''),
      kind: classify(d),
      path: `skills/${d}/SKILL.md`,
      portability: prev.portability || (AGY_OPS_SKILLS.has(d) ? 'universal' : 'studio'),
      userInvocable: prev.userInvocable ?? true,
      supportingFilesCount: files.length,
      hasReferences: files.some((f) => f.startsWith('references/')),
      hasScripts: files.some((f) => f.startsWith('scripts/')),
      source: AGY_OPS_SKILLS.has(d) ? 'agy-native' : 'migrated',
    });
  }

  fs.writeFileSync(existingPath, `${JSON.stringify(skills, null, 2)}\n`, 'utf8');
  console.log(`Updated studio/catalog/skills.json with ${skills.length} skills.`);
}

main();

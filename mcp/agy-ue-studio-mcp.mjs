#!/usr/bin/env node
/**
 * AGY UE Studio — Zero-dependency Stdio MCP Server
 *
 * Implements MCP JSON-RPC 2.0 over stdio (supports both newline-delimited JSON
 * used by MCP 2024-11-05+/2025-03-26 stdio transport and Content-Length framing).
 *
 * Exposes:
 *   - 20 studio tools (catalog, routing, search, doctor, guard checks, UE plugin
 *     inspection, project config reader, AnimLoco catalog + safe CLI wrapper,
 *     hot-update check, UE MCP config generator, and optional live Streamable-HTTP
 *     Unreal MCP proxy)
 *   - 6 resources (studio://manifest, studio://catalog/*, studio://rules/agents)
 *   - 4 prompts (ue-studio-start, ue-feature-pipeline, ue-anim-architect, ue-studio-doctor)
 */

import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  evaluateCommand,
  evaluateReadPath,
  evaluateWritePath,
  isValidAnimLocoPort,
} from '../hooks/lib/guards.mjs';
import {
  resolveCodeRoot,
  resolveConfig,
  validateProjectConfig,
} from '../hooks/lib/project-config.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(process.env.PLUGIN_ROOT || path.resolve(__dirname, '..'));

const EXPECTED_CATALOGS = [
  'agents.json',
  'animloco-tools.json',
  'mcp-channels.json',
  'rules.json',
  'skills.json',
  'ue-skill-map.json',
  'vibeue-skills.json',
  'workflows.json',
];

const ANIMLOCO_CLI_SUBCOMMANDS = [
  'status',
  'export-raw',
  'import-raw',
  'build-clean-hub',
  'audit-clean-hub',
  'report-final',
  'verify',
  'reconstruct',
  'extend',
];

function readJson(relPath, fallback = null) {
  try {
    const full = path.join(PLUGIN_ROOT, relPath);
    return JSON.parse(fs.readFileSync(full, 'utf8'));
  } catch {
    return fallback;
  }
}

function readText(relPath, fallback = '') {
  try {
    const full = path.join(PLUGIN_ROOT, relPath);
    return fs.readFileSync(full, 'utf8');
  } catch {
    return fallback;
  }
}

function getManifest() {
  return readJson('plugin.json', { name: 'agy-ue-studio', version: '1.1.0' });
}

function loadCatalogs() {
  return {
    agents: readJson('studio/catalog/agents.json', []),
    skills: readJson('studio/catalog/skills.json', []),
    workflows: readJson('studio/catalog/workflows.json', []),
    mcpChannels: readJson('studio/catalog/mcp-channels.json', []),
    animlocoTools: readJson('studio/catalog/animloco-tools.json', []),
    ueSkillMap: readJson('studio/catalog/ue-skill-map.json', []),
    rules: readJson('studio/catalog/rules.json', []),
    vibeueSkills: readJson('studio/catalog/vibeue-skills.json', []),
  };
}

/**
 * Normalize either animloco-tools.json v1 (array of toolset modules) or
 * v2 (object with toolsetClassCount/decoratorCount/unique* counts & toolsets[]).
 */
function normalizeAnimlocoCatalog(raw) {
  const toolsets = Array.isArray(raw) ? raw : Array.isArray(raw?.toolsets) ? raw.toolsets : [];
  const decoratorCount =
    typeof raw?.decoratorCount === 'number'
      ? raw.decoratorCount
      : typeof raw?.totalTools === 'number'
        ? raw.totalTools
        : toolsets.reduce((sum, ts) => sum + (ts.toolCount || (ts.tools ? ts.tools.length : 0)), 0);

  let toolsetClassCount = typeof raw?.toolsetClassCount === 'number' ? raw.toolsetClassCount : 0;
  let uniquePerModuleCount = typeof raw?.uniquePerModuleCount === 'number' ? raw.uniquePerModuleCount : 0;
  let uniqueGlobalCount = typeof raw?.uniqueGlobalCount === 'number' ? raw.uniqueGlobalCount : 0;

  if (!toolsetClassCount || !uniquePerModuleCount || !uniqueGlobalCount) {
    const clsSet = new Set();
    const globalNames = new Set();
    let perModSum = 0;
    for (const ts of toolsets) {
      if (Array.isArray(ts.classes)) {
        for (const c of ts.classes) clsSet.add(c);
      }
      const modNames = new Set();
      for (const t of ts.tools || []) {
        if (t.className) clsSet.add(t.className);
        if (t.name) {
          modNames.add(t.name);
          globalNames.add(t.name);
        }
      }
      perModSum += modNames.size;
    }
    if (!toolsetClassCount) toolsetClassCount = clsSet.size || toolsets.length;
    if (!uniquePerModuleCount) uniquePerModuleCount = perModSum;
    if (!uniqueGlobalCount) uniqueGlobalCount = globalNames.size;
  }

  return {
    schemaVersion: Array.isArray(raw) ? 1 : raw?.schemaVersion || 2,
    toolsetCount: toolsets.length,
    toolsetClassCount,
    decoratorCount,
    totalTools: decoratorCount,
    uniquePerModuleCount,
    uniqueGlobalCount,
    toolsets,
  };
}

function safeResolveUnder(baseDir, relPath) {
  const resolved = path.resolve(baseDir, relPath);
  const rel = path.relative(baseDir, resolved);
  if (rel.startsWith('..') || path.isAbsolute(rel)) {
    throw new Error(`Path escapes allowed directory: ${relPath}`);
  }
  return resolved;
}

function parseFrontmatterSimple(text) {
  const m = text.replace(/\r\n/g, '\n').match(/^---\n([\s\S]*?)\n---/);
  if (!m) return null;
  const out = {};
  for (const line of m[1].split('\n')) {
    const kv = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    let val = kv[2].trim();
    if (val.startsWith('"') && val.endsWith('"')) {
      try {
        val = JSON.parse(val);
      } catch {
        val = val.slice(1, -1);
      }
    } else if (val.startsWith("'") && val.endsWith("'")) {
      val = val.slice(1, -1);
    } else if (val === 'true') {
      val = true;
    } else if (val === 'false') {
      val = false;
    }
    out[kv[1]] = val;
  }
  return out;
}

export function runDoctorCheck() {
  const errors = [];
  const warnings = [];
  const checks = [];

  const checkJson = (rel) => {
    const fp = path.join(PLUGIN_ROOT, rel);
    if (!fs.existsSync(fp)) {
      errors.push(`Missing required JSON file: ${rel}`);
      return null;
    }
    try {
      return JSON.parse(fs.readFileSync(fp, 'utf8'));
    } catch (err) {
      errors.push(`Invalid JSON in ${rel}: ${err.message}`);
      return null;
    }
  };

  // 1. Core manifests
  const pj = checkJson('plugin.json');
  const pkg = checkJson('package.json');
  const mcp = checkJson('mcp_config.json');
  const hooks = checkJson('hooks.json');
  const allowedManifestKeys = new Set([
    'name',
    'displayName',
    'version',
    'description',
    'logo',
    'suggestedPrompts',
    'author',
    'homepage',
    'repository',
    'disabled',
  ]);
  if (pj) {
    const unknown = Object.keys(pj).filter((k) => !allowedManifestKeys.has(k));
    if (unknown.length > 0) {
      warnings.push(`plugin.json has unknown top-level keys (ignored by AGY): ${unknown.join(', ')}`);
    }
    if (pj.logo && !fs.existsSync(path.join(PLUGIN_ROOT, pj.logo))) {
      errors.push(`plugin.json logo missing on disk: ${pj.logo}`);
    }
    if (pkg && pj.version !== pkg.version) {
      warnings.push(`Version mismatch: plugin.json (${pj.version}) != package.json (${pkg.version})`);
    }
    checks.push({ name: 'plugin.json', ok: true, version: pj.version });
  }

  // 2. rules/AGENTS.md size limit (24,000 bytes)
  const rulesPath = path.join(PLUGIN_ROOT, 'rules', 'AGENTS.md');
  if (!fs.existsSync(rulesPath)) {
    errors.push('Missing rules/AGENTS.md');
  } else {
    const sz = fs.statSync(rulesPath).size;
    if (sz > 24000) {
      errors.push(`rules/AGENTS.md exceeds 24,000 byte AGY cap (${sz} bytes)`);
    }
    checks.push({ name: 'rules/AGENTS.md', ok: sz <= 24000, bytes: sz, limit: 24000 });
  }

  // 3. Agents check
  const agentsDir = path.join(PLUGIN_ROOT, 'agents');
  let agentCount = 0;
  if (fs.existsSync(agentsDir)) {
    for (const f of fs.readdirSync(agentsDir).filter((x) => x.endsWith('.md')).sort()) {
      agentCount += 1;
      const stem = f.replace(/\.md$/, '');
      const txt = fs.readFileSync(path.join(agentsDir, f), 'utf8');
      const fm = parseFrontmatterSimple(txt);
      if (!fm) {
        errors.push(`Agent missing frontmatter: agents/${f}`);
        continue;
      }
      if (fm.name !== stem) errors.push(`Agent name mismatch in agents/${f}: ${fm.name} != ${stem}`);
      if (!fm.description) errors.push(`Agent missing description: agents/${f}`);
      if (fm.subagent !== true) warnings.push(`Agent ${f} missing subagent: true`);
    }
  }
  checks.push({ name: 'agents', ok: agentCount > 0, count: agentCount });

  // 4. Skills check
  const skillsDir = path.join(PLUGIN_ROOT, 'skills');
  let skillCount = 0;
  if (fs.existsSync(skillsDir)) {
    for (const d of fs.readdirSync(skillsDir).sort()) {
      const sp = path.join(skillsDir, d);
      if (!fs.statSync(sp).isDirectory()) continue;
      const md = path.join(sp, 'SKILL.md');
      if (!fs.existsSync(md)) {
        errors.push(`Skill directory missing SKILL.md: skills/${d}`);
        continue;
      }
      skillCount += 1;
      const txt = fs.readFileSync(md, 'utf8');
      const fm = parseFrontmatterSimple(txt);
      if (!fm) {
        errors.push(`Skill missing frontmatter: skills/${d}/SKILL.md`);
        continue;
      }
      if (fm.name !== d) errors.push(`Skill name mismatch: skills/${d}/SKILL.md has name=${fm.name}`);
      if (!fm.description) errors.push(`Skill missing description: skills/${d}/SKILL.md`);
    }
  }
  checks.push({ name: 'skills', ok: skillCount > 0, count: skillCount });

  // 5. Hooks check
  if (hooks) {
    const validEvents = new Set(['SessionStart', 'PreToolUse', 'PostToolUse', 'PreInvocation', 'PostInvocation', 'Stop']);
    let handlerCount = 0;
    for (const [hookName, cfg] of Object.entries(hooks)) {
      for (const [ev, list] of Object.entries(cfg)) {
        if (ev === 'enabled') continue;
        if (!validEvents.has(ev)) {
          errors.push(`hooks.json [${hookName}] uses unsupported event: ${ev}`);
          continue;
        }
        if (Array.isArray(list)) {
          for (const item of list) {
            if (ev === 'PreToolUse' || ev === 'PostToolUse') {
              if (!Array.isArray(item.hooks)) {
                errors.push(`hooks.json [${hookName}].${ev} entry must wrap handlers in "hooks" array`);
              } else {
                handlerCount += item.hooks.length;
              }
            } else {
              handlerCount += 1;
            }
          }
        }
      }
    }
    const routerOk = fs.existsSync(path.join(PLUGIN_ROOT, 'hooks', 'agy-hook-router.mjs'));
    if (!routerOk) errors.push('Missing hooks/agy-hook-router.mjs');
    checks.push({ name: 'hooks.json', ok: routerOk, handlers: handlerCount });
  }

  // 6. MCP server check
  if (mcp && mcp.mcpServers) {
    const servers = Object.keys(mcp.mcpServers);
    const serverScriptOk = fs.existsSync(path.join(PLUGIN_ROOT, 'mcp', 'agy-ue-studio-mcp.mjs'));
    if (!serverScriptOk) errors.push('Missing mcp/agy-ue-studio-mcp.mjs');
    checks.push({ name: 'mcp_config.json', ok: serverScriptOk && servers.length > 0, servers });
  }

  // 7. Native config schema & resolver check
  const cfgSchema = checkJson('studio/config-schema.json');
  const projCfgOk = fs.existsSync(path.join(PLUGIN_ROOT, 'hooks', 'lib', 'project-config.mjs'));
  if (!projCfgOk) errors.push('Missing hooks/lib/project-config.mjs');
  const schemaShapeOk = Boolean(
    cfgSchema && cfgSchema.enums && cfgSchema.locallyOverridable && cfgSchema.rigorPresets,
  );
  if (cfgSchema && !schemaShapeOk) {
    errors.push('studio/config-schema.json missing required keys (enums, locallyOverridable, rigorPresets)');
  }
  checks.push({ name: 'config-schema', ok: schemaShapeOk && projCfgOk });

  // 8. Catalogs existence & JSON validity (all 8 expected catalogs)
  let validCatalogs = 0;
  for (const fname of EXPECTED_CATALOGS) {
    const parsed = checkJson(`studio/catalog/${fname}`);
    if (parsed !== null) validCatalogs += 1;
  }
  checks.push({
    name: 'catalogs',
    ok: validCatalogs === EXPECTED_CATALOGS.length,
    count: validCatalogs,
    expected: EXPECTED_CATALOGS.length,
  });

  // 9. Deleted legacy files must NOT exist
  const legacyPaths = [
    'hooks/legacy-bash',
    'studio/catalog/legacy-hooks.json',
    'studio/statusline.sh',
  ];
  const lingeringLegacy = legacyPaths.filter((rel) => fs.existsSync(path.join(PLUGIN_ROOT, rel)));
  for (const rel of lingeringLegacy) {
    errors.push(`Legacy artifact must be removed: ${rel}`);
  }
  checks.push({ name: 'legacy-removed', ok: lingeringLegacy.length === 0, lingering: lingeringLegacy });

  // 10. Runtime entry points must have zero legacy dot-dir references
  const runtimeDirsStrict = ['cli', 'mcp', 'hooks', 'rules'];
  const claudeHitsStrict = [];
  const claudeHitsShell = [];
  const legacyDirToken = `${'.'}${'claude'}`;
  const legacyDirRe = new RegExp(`\\${legacyDirToken}(?:/|\\\\|\\b)`);
  const scanDir = (relDir, targetArr) => {
    const full = path.join(PLUGIN_ROOT, relDir);
    if (!fs.existsSync(full)) return;
    for (const entry of fs.readdirSync(full, { withFileTypes: true })) {
      const childRel = `${relDir}/${entry.name}`;
      if (entry.isDirectory()) {
        scanDir(childRel, targetArr);
      } else if (entry.isFile() && /\.(mjs|js|md|sh|json|awk)$/.test(entry.name)) {
        const txt = fs.readFileSync(path.join(PLUGIN_ROOT, childRel), 'utf8');
        if (legacyDirRe.test(txt)) targetArr.push(childRel);
      }
    }
  };
  for (const d of runtimeDirsStrict) scanDir(d, claudeHitsStrict);
  scanDir('scripts/studio', claudeHitsShell);
  for (const f of claudeHitsStrict) {
    errors.push(`Unexpected ${legacyDirToken}/ reference in runtime file: ${f}`);
  }
  for (const f of claudeHitsShell) {
    warnings.push(`Pending ${legacyDirToken}/ reference in scripts/studio/: ${f}`);
  }
  checks.push({
    name: 'runtime-no-claude-refs',
    ok: claudeHitsStrict.length === 0,
    strictHits: claudeHitsStrict.length,
    scriptWarnings: claudeHitsShell.length,
  });

  return {
    ok: errors.length === 0,
    pluginRoot: PLUGIN_ROOT,
    errors,
    warnings,
    checks,
  };
}

function redactObject(obj) {
  if (!obj || typeof obj !== 'object') return obj;
  const out = {};
  for (const [k, v] of Object.entries(obj)) {
    if ((k === 'env' || k === 'headers') && v && typeof v === 'object') {
      out[k] = Object.keys(v);
    } else if (v && typeof v === 'object' && !Array.isArray(v)) {
      out[k] = redactObject(v);
    } else {
      out[k] = v;
    }
  }
  return out;
}

async function proxyUnrealMcp({ url, method, params, timeoutMs = 8000 }) {
  const endpoint = url || process.env.UNREAL_MCP_URL || `http://127.0.0.1:${process.env.ANIMLOCO_MCP_PORT || '8000'}/mcp`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json, text/event-stream',
      },
      body: JSON.stringify({
        jsonrpc: '2.0',
        id: 1,
        method,
        params: params || {},
      }),
      signal: controller.signal,
    });
    const text = await res.text();
    let parsed = text;
    try {
      parsed = JSON.parse(text);
    } catch {
      // SSE or plain text response — return raw slice
      parsed = text.slice(0, 8000);
    }
    return {
      ok: res.ok,
      status: res.status,
      endpoint,
      response: parsed,
    };
  } catch (err) {
    return {
      ok: false,
      endpoint,
      error: `${err.name}: ${err.message}`,
      hint: 'Ensure Unreal Editor is running with ModelContextProtocol server enabled (e.g., port 8000 for Epic MCP or 8017 for AnimLoco).',
    };
  } finally {
    clearTimeout(timer);
  }
}

async function checkRemoteUpdate(channel = 'stable') {
  const pj = getManifest();
  const repo = 'AdaSeraph/agy-ue-studio';
  const url =
    channel === 'canary'
      ? `https://raw.githubusercontent.com/${repo}/update-feed/update-feed.json`
      : `https://api.github.com/repos/${repo}/releases/latest`;
  try {
    const controller = new AbortController();
    const t = setTimeout(() => controller.abort(), 8000);
    const res = await fetch(url, {
      headers: { 'User-Agent': `agy-ue-studio/${pj.version}`, Accept: 'application/json' },
      signal: controller.signal,
    });
    clearTimeout(t);
    if (!res.ok) {
      return { ok: false, currentVersion: pj.version, channel, status: res.status, url };
    }
    const data = await res.json();
    const latestVersion = (data.version || data.tag_name || '').replace(/^v/, '');
    return {
      ok: true,
      currentVersion: pj.version,
      latestVersion: latestVersion || null,
      updateAvailable: Boolean(latestVersion && latestVersion !== pj.version),
      channel,
      sourceUrl: url,
      publishedAt: data.publishedAt || data.published_at || null,
    };
  } catch (err) {
    return { ok: false, currentVersion: pj.version, channel, error: err.message, sourceUrl: url };
  }
}

const TOOL_DEFS = [
  {
    name: 'studio_info',
    description: 'Return AGY UE Studio plugin metadata, version, component counts, and bundled paths.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_list_agents',
    description: 'List or filter all 52 converted Unreal Engine 5 studio role agents.',
    inputSchema: {
      type: 'object',
      properties: {
        filter: { type: 'string', description: 'Optional case-insensitive substring filter on name or description.' },
        mcpChannel: { type: 'string', description: 'Optional filter by MCP channel (e.g., epic, animloco, ue-mcp).' },
      },
    },
  },
  {
    name: 'studio_get_agent',
    description: 'Read the full AGY definition markdown for a specific studio agent.',
    inputSchema: {
      type: 'object',
      properties: { name: { type: 'string', description: 'Agent name without .md (e.g., unreal-specialist).' } },
      required: ['name'],
    },
  },
  {
    name: 'studio_list_skills',
    description: 'List or filter all 172 studio skills by kind (workflow, ue-knowledge, architecture, team, mcp, agy-ops) or keyword.',
    inputSchema: {
      type: 'object',
      properties: {
        kind: { type: 'string', enum: ['workflow', 'ue-knowledge', 'architecture', 'team', 'mcp', 'agy-ops'] },
        filter: { type: 'string', description: 'Optional substring filter.' },
        limit: { type: 'integer', description: 'Max entries to return (default 200).' },
      },
    },
  },
  {
    name: 'studio_get_skill',
    description: 'Read a skill SKILL.md and list its bundled supporting files.',
    inputSchema: {
      type: 'object',
      properties: { name: { type: 'string', description: 'Skill folder name (e.g., anim-architect, ue-gameplay-abilities).' } },
      required: ['name'],
    },
  },
  {
    name: 'studio_route_workflow',
    description: 'Resolve owner agent, routed agents, tier, and MCP channels for any studio workflow command or /ue-* skill.',
    inputSchema: {
      type: 'object',
      properties: { command: { type: 'string', description: 'Command or skill name with or without leading slash.' } },
      required: ['command'],
    },
  },
  {
    name: 'studio_list_rules',
    description: 'List rules/AGENTS.md and all 13 detailed domain rule files under studio/rules/.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_get_rule',
    description: 'Read a domain rule file (e.g., gameplay-code, engine-code, AGENTS).',
    inputSchema: {
      type: 'object',
      properties: { name: { type: 'string', description: 'Rule name without .md, or AGENTS for rules/AGENTS.md.' } },
      required: ['name'],
    },
  },
  {
    name: 'studio_list_hooks',
    description: 'List active native AGY lifecycle hooks (hooks.json), router, guards, and config resolver.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_list_mcp_channels',
    description: 'List all 8 Unreal MCP channels, their setup commands, owning skills/agents, and VibeUE bundled skill count.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_animloco_catalog',
    description: 'Return the AST-extracted catalog of all AnimLoco Python MCP toolset modules, toolset classes, and @tool_call tools.',
    inputSchema: {
      type: 'object',
      properties: {
        module: { type: 'string', description: 'Optional toolset module substring filter (e.g., layering, chooser, clean_room, verify).' },
        className: { type: 'string', description: 'Optional UToolsetDefinition class name filter (e.g., AnimLocoCleanRoomTools, AnimLocoControlRigTools).' },
        tool: { type: 'string', description: 'Optional tool name or qualifiedName substring filter.' },
        query: { type: 'string', description: 'Optional substring filter matching module, className, tool name, or summary.' },
      },
    },
  },
  {
    name: 'studio_animloco_cli',
    description: 'Safe wrapper around tools/anim-build/animloco_cli.py supporting status, export-raw, import-raw, build-clean-hub, audit-clean-hub, report-final, verify, reconstruct, and extend. Enforces isolated port range 8011..8029 (default 8017; port 8000 is strictly forbidden).',
    inputSchema: {
      type: 'object',
      properties: {
        subcommand: {
          type: 'string',
          enum: ANIMLOCO_CLI_SUBCOMMANDS,
          description: 'animloco_cli.py subcommand to invoke.',
        },
        project: { type: 'string', description: 'Optional path to .uproject or project directory (--project).' },
        port: { type: 'integer', description: 'Optional AnimLoco MCP port in 8011..8029 (default 8017; port 8000 and out-of-range ports are rejected).' },
        source: { type: 'string', description: 'Optional export-raw --source (e.g., als, uefn, gaspals-overlays, gaspals-ragdoll).' },
        target: { type: 'string', description: 'Optional build-clean-hub --target (e.g., all, human, dog, fish, hub, widget).' },
        arch: { type: 'string', description: 'Optional build-clean-hub --arch (e.g., all, gasp, als, als-slide, als-gasp).' },
        mode: { type: 'string', description: 'Optional --mode value (e.g., snapshot-v4, full).' },
        params: {
          description: 'Optional --params JSON string or object.',
          oneOf: [{ type: 'string' }, { type: 'object' }],
        },
        force: { type: 'boolean', description: 'Pass --force.' },
        dryRun: { type: 'boolean', description: 'Pass --dry-run (plan without mutating).' },
        run: { type: 'boolean', description: 'Pass --run (for verify).' },
        requireColdBoot: { type: 'boolean', description: 'Pass --require-cold-boot.' },
        skipExisting: { type: 'boolean', description: 'Pass --skip-existing.' },
        allowNoAbParity: { type: 'boolean', description: 'Pass --allow-no-ab-parity.' },
        outPath: { type: 'string', description: 'Optional --out-path.' },
        outDir: { type: 'string', description: 'Optional --out-dir.' },
        stagingRoot: { type: 'string', description: 'Optional --staging-root.' },
        extraArgs: {
          type: 'array',
          items: { type: 'string' },
          description: 'Optional additional CLI flags (--port/--po*/-port flags are rejected here; use validated port field).',
        },
      },
      required: ['subcommand'],
    },
  },
  {
    name: 'studio_search',
    description: 'Unified keyword search across agents, skills, workflows, rules, MCP channels, AnimLoco tools, and VibeUE skills.',
    inputSchema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Search term.' },
        limit: { type: 'integer', description: 'Max hits per category (default 15).' },
      },
      required: ['query'],
    },
  },
  {
    name: 'studio_doctor',
    description: 'Run live structural health checks on the agy-ue-studio plugin (manifests, agents, skills, hooks, MCP, 24KB rules cap).',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_validate_path_guard',
    description: 'Test a file path or shell command against AGY UE Studio safety guards (.uasset/.umap, AnimLoco ports 8011..8029 default 8017, build flags, secrets).',
    inputSchema: {
      type: 'object',
      properties: {
        command: { type: 'string', description: 'Optional shell command to check.' },
        writePath: { type: 'string', description: 'Optional write/edit file path to check.' },
        readPath: { type: 'string', description: 'Optional read file path to check.' },
      },
    },
  },
  {
    name: 'studio_read_project_config',
    description: 'Safely inspect a workspace directory for *.uproject, project.yaml, and redacted .mcp.json.',
    inputSchema: {
      type: 'object',
      properties: { workspacePath: { type: 'string', description: 'Absolute path to the Unreal project workspace.' } },
      required: ['workspacePath'],
    },
  },
  {
    name: 'studio_inspect_ue_plugin_catalog',
    description: 'List bundled opt-in Unreal Engine plugins (AnimLoco, BlueprintDumpTool, VibeUE, ALSAgentBridge) and install commands.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_generate_ue_mcp_config',
    description: 'Generate ready-to-paste AGY mcp_config.json snippets for Epic UE 5.8+, ue-mcp, AnimLoco (ports 8011..8029, default 8017, never 8000), or anim-dump.',
    inputSchema: {
      type: 'object',
      properties: {
        channel: { type: 'string', enum: ['epic', 'ue-mcp', 'animloco', 'all'] },
        port: { type: 'integer', description: 'Optional HTTP port override for single-channel epic (default 8000) or animloco (8011..8029, default 8017, never 8000). Ignored when channel is "all".' },
      },
      required: ['channel'],
    },
  },
  {
    name: 'studio_proxy_unreal_mcp',
    description: 'Forward a JSON-RPC MCP request (e.g., tools/list, tools/call) to a running live Unreal Engine Streamable-HTTP MCP endpoint.',
    inputSchema: {
      type: 'object',
      properties: {
        url: { type: 'string', description: 'Target endpoint (default http://127.0.0.1:8000/mcp or UNREAL_MCP_URL).' },
        method: { type: 'string', description: 'JSON-RPC method (e.g., tools/list, tools/call, ping).' },
        params: { type: 'object', description: 'Optional JSON-RPC params object.' },
        timeoutMs: { type: 'integer', description: 'Timeout in ms (default 8000).' },
      },
      required: ['method'],
    },
  },
  {
    name: 'studio_check_update',
    description: 'Check GitHub Releases (stable) or the rolling update-feed branch (canary) for a newer agy-ue-studio version.',
    inputSchema: {
      type: 'object',
      properties: { channel: { type: 'string', enum: ['stable', 'canary'], description: 'Update channel (default stable).' } },
    },
  },
];

async function handleToolCall(name, args = {}) {
  const cat = loadCatalogs();
  const pj = getManifest();

  switch (name) {
    case 'studio_info': {
      const anim = normalizeAnimlocoCatalog(cat.animlocoTools);
      return {
        name: pj.name,
        displayName: pj.displayName,
        version: pj.version,
        pluginRoot: PLUGIN_ROOT,
        counts: {
          agents: cat.agents.length,
          skills: cat.skills.length,
          workflows: cat.workflows.length,
          rules: cat.rules.length,
          mcpChannels: cat.mcpChannels.length,
          animlocoToolsets: anim.toolsetCount,
          animlocoToolsetClasses: anim.toolsetClassCount,
          animlocoTools: anim.decoratorCount,
          animlocoDecoratorCount: anim.decoratorCount,
          animlocoUniquePerModule: anim.uniquePerModuleCount,
          animlocoUniqueGlobal: anim.uniqueGlobalCount,
          vibeueContentSkills: cat.vibeueSkills.length,
          builtinMcpTools: TOOL_DEFS.length,
        },
        repository: pj.repository,
      };
    }

    case 'studio_list_agents': {
      let list = cat.agents;
      if (args.filter) {
        const q = String(args.filter).toLowerCase();
        list = list.filter((a) => a.name.toLowerCase().includes(q) || a.description.toLowerCase().includes(q));
      }
      if (args.mcpChannel) {
        const ch = String(args.mcpChannel).toLowerCase();
        list = list.filter((a) => (a.mcpChannels || []).some((m) => m.toLowerCase() === ch));
      }
      return { total: list.length, agents: list };
    }

    case 'studio_get_agent': {
      const target = String(args.name || '').replace(/\.md$/, '');
      const fp = safeResolveUnder(path.join(PLUGIN_ROOT, 'agents'), `${target}.md`);
      if (!fs.existsSync(fp)) throw new Error(`Agent not found: ${target}`);
      return { name: target, path: `agents/${target}.md`, content: fs.readFileSync(fp, 'utf8') };
    }

    case 'studio_list_skills': {
      let list = cat.skills;
      if (args.kind) list = list.filter((s) => s.kind === args.kind);
      if (args.filter) {
        const q = String(args.filter).toLowerCase();
        list = list.filter((s) => s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q));
      }
      const limit = Number.isInteger(args.limit) && args.limit > 0 ? args.limit : 200;
      return { total: list.length, returned: Math.min(list.length, limit), skills: list.slice(0, limit) };
    }

    case 'studio_get_skill': {
      const target = String(args.name || '').replace(/^\//, '');
      const dir = safeResolveUnder(path.join(PLUGIN_ROOT, 'skills'), target);
      const md = path.join(dir, 'SKILL.md');
      if (!fs.existsSync(md)) throw new Error(`Skill not found: ${target}`);
      const supporting = [];
      const walk = (cur) => {
        for (const e of fs.readdirSync(cur, { withFileTypes: true })) {
          const full = path.join(cur, e.name);
          if (e.isDirectory()) walk(full);
          else if (full !== md) supporting.push(path.relative(dir, full).replace(/\\/g, '/'));
        }
      };
      walk(dir);
      return { name: target, path: `skills/${target}/SKILL.md`, supportingFiles: supporting.sort(), content: fs.readFileSync(md, 'utf8') };
    }

    case 'studio_route_workflow': {
      const cmd = String(args.command || '').replace(/^\//, '').trim();
      const wf = cat.workflows.find((w) => w.command === cmd);
      if (wf) return { type: 'workflow', ...wf };
      const ue = cat.ueSkillMap.find((u) => u.skill === cmd);
      if (ue) return { type: 'ue-knowledge', ...ue };
      const sk = cat.skills.find((s) => s.name === cmd);
      if (sk) return { type: 'skill', ...sk };
      return { found: false, command: cmd, suggestion: 'Try studio_search to locate matching workflow or skill.' };
    }

    case 'studio_list_rules': {
      const agentsMd = path.join(PLUGIN_ROOT, 'rules', 'AGENTS.md');
      return {
        alwaysOn: {
          path: 'rules/AGENTS.md',
          bytes: fs.existsSync(agentsMd) ? fs.statSync(agentsMd).size : 0,
          limitBytes: 24000,
        },
        domainRules: cat.rules,
      };
    }

    case 'studio_get_rule': {
      const rname = String(args.name || '').replace(/\.md$/, '');
      const fp =
        rname.toUpperCase() === 'AGENTS'
          ? path.join(PLUGIN_ROOT, 'rules', 'AGENTS.md')
          : safeResolveUnder(path.join(PLUGIN_ROOT, 'studio', 'rules'), `${rname}.md`);
      if (!fs.existsSync(fp)) throw new Error(`Rule not found: ${rname}`);
      return { name: rname, content: fs.readFileSync(fp, 'utf8') };
    }

    case 'studio_list_hooks':
      return {
        nativeHooks: readJson('hooks.json', {}),
        router: 'hooks/agy-hook-router.mjs',
        guards: 'hooks/lib/guards.mjs',
        configResolver: 'hooks/lib/project-config.mjs',
        configSchema: 'studio/config-schema.json',
      };

    case 'studio_list_mcp_channels':
      return {
        builtinServer: 'agy-ue-studio',
        channels: cat.mcpChannels,
        vibeueContentSkillsCount: cat.vibeueSkills.length,
        vibeueContentSkills: cat.vibeueSkills,
      };

    case 'studio_animloco_catalog': {
      const anim = normalizeAnimlocoCatalog(cat.animlocoTools);
      let list = anim.toolsets;
      if (args.module) {
        const q = String(args.module).toLowerCase();
        list = list.filter(
          (m) =>
            m.module.toLowerCase().includes(q) ||
            (m.summary || '').toLowerCase().includes(q),
        );
      }
      if (args.className) {
        const q = String(args.className).toLowerCase();
        list = list
          .map((m) => {
            const matchedTools = (m.tools || []).filter((t) =>
              (t.className || '').toLowerCase().includes(q),
            );
            if (matchedTools.length > 0) {
              const matchedClasses = Array.from(
                new Set(matchedTools.map((t) => t.className).filter(Boolean)),
              );
              return { ...m, classes: matchedClasses, toolCount: matchedTools.length, tools: matchedTools };
            }
            const matchedClasses = (m.classes || []).filter((c) => c.toLowerCase().includes(q));
            if (matchedClasses.length > 0) return { ...m, classes: matchedClasses, toolCount: 0, tools: [] };
            return null;
          })
          .filter(Boolean);
      }
      if (args.tool) {
        const q = String(args.tool).toLowerCase();
        list = list
          .map((m) => {
            const matchedTools = (m.tools || []).filter(
              (t) =>
                (t.name || '').toLowerCase().includes(q) ||
                (t.qualifiedName || '').toLowerCase().includes(q),
            );
            if (matchedTools.length > 0) {
              const matchedClasses = Array.from(
                new Set(matchedTools.map((t) => t.className).filter(Boolean)),
              );
              return { ...m, classes: matchedClasses, toolCount: matchedTools.length, tools: matchedTools };
            }
            return null;
          })
          .filter(Boolean);
      }
      if (args.query) {
        const q = String(args.query).toLowerCase();
        list = list
          .map((m) => {
            const moduleNameMatch = m.module.toLowerCase().includes(q);
            const classMatches = (m.classes || []).some((c) => c.toLowerCase().includes(q));
            if (classMatches && !moduleNameMatch) {
              const matchedTools = (m.tools || []).filter(
                (t) => (t.className || '').toLowerCase().includes(q),
              );
              if (matchedTools.length > 0) {
                const matchedClasses = Array.from(
                  new Set(matchedTools.map((t) => t.className).filter(Boolean)),
                );
                return { ...m, classes: matchedClasses, toolCount: matchedTools.length, tools: matchedTools };
              }
            }
            const modMatch = moduleNameMatch || (m.summary || '').toLowerCase().includes(q);
            if (modMatch) return m;
            const matchedTools = (m.tools || []).filter(
              (t) =>
                (t.name || '').toLowerCase().includes(q) ||
                (t.qualifiedName || '').toLowerCase().includes(q) ||
                (t.className || '').toLowerCase().includes(q) ||
                (t.summary || '').toLowerCase().includes(q),
            );
            if (matchedTools.length > 0) {
              const matchedClasses = Array.from(
                new Set(matchedTools.map((t) => t.className).filter(Boolean)),
              );
              return { ...m, classes: matchedClasses, toolCount: matchedTools.length, tools: matchedTools };
            }
            return null;
          })
          .filter(Boolean);
      }

      const filteredDecCount = list.reduce(
        (sum, m) => sum + (Array.isArray(m.tools) ? m.tools.length : m.toolCount || 0),
        0,
      );
      const clsSet = new Set();
      const globalNames = new Set();
      let uniquePerMod = 0;
      for (const m of list) {
        const modNames = new Set();
        for (const c of m.classes || []) clsSet.add(c);
        for (const t of m.tools || []) {
          if (t.className) clsSet.add(t.className);
          if (t.name) {
            modNames.add(t.name);
            globalNames.add(t.name);
          }
        }
        uniquePerMod += modNames.size;
      }

      return {
        schemaVersion: anim.schemaVersion,
        toolsetCount: list.length,
        toolsetClassCount: clsSet.size || list.length,
        totalTools: filteredDecCount,
        decoratorCount: filteredDecCount,
        uniquePerModuleCount: uniquePerMod,
        uniqueGlobalCount: globalNames.size,
        catalogTotals: {
          toolsetCount: anim.toolsetCount,
          toolsetClassCount: anim.toolsetClassCount,
          decoratorCount: anim.decoratorCount,
          uniquePerModuleCount: anim.uniquePerModuleCount,
          uniqueGlobalCount: anim.uniqueGlobalCount,
        },
        toolsets: list,
      };
    }

    case 'studio_animloco_cli': {
      const sub = String(args.subcommand || '').trim();
      if (!ANIMLOCO_CLI_SUBCOMMANDS.includes(sub)) {
        throw new Error(
          `Disallowed animloco_cli subcommand '${sub}'. Allowed: ${ANIMLOCO_CLI_SUBCOMMANDS.join(', ')}`,
        );
      }
      if (args.port !== undefined && args.port !== null) {
        if (!isValidAnimLocoPort(args.port)) {
          throw new Error(
            `Rejected port '${args.port}': AnimLoco MCP requires an isolated port in 8011..8029 (default 8017; port 8000 is reserved for Epic MCP).`,
          );
        }
      }

      const cliScript = path.join(PLUGIN_ROOT, 'tools', 'anim-build', 'animloco_cli.py');
      if (!fs.existsSync(cliScript)) {
        throw new Error(`Missing animloco_cli.py at ${cliScript}`);
      }

      const cliArgs = [sub];
      const pushFlag = (flag, val) => {
        if (val !== undefined && val !== null && String(val) !== '') {
          cliArgs.push(flag, String(val));
        }
      };
      pushFlag('--project', args.project);
      if (args.port !== undefined && args.port !== null) {
        cliArgs.push('--port', String(args.port));
      }
      pushFlag('--source', args.source);
      pushFlag('--target', args.target);
      pushFlag('--arch', args.arch);
      pushFlag('--mode', args.mode);
      if (args.params !== undefined && args.params !== null) {
        const paramStr = typeof args.params === 'string' ? args.params : JSON.stringify(args.params);
        cliArgs.push('--params', paramStr);
      }
      if (args.force) cliArgs.push('--force');
      if (args.dryRun) cliArgs.push('--dry-run');
      if (args.run) cliArgs.push('--run');
      if (args.requireColdBoot) cliArgs.push('--require-cold-boot');
      if (args.skipExisting) cliArgs.push('--skip-existing');
      if (args.allowNoAbParity) cliArgs.push('--allow-no-ab-parity');
      pushFlag('--out-path', args.outPath);
      pushFlag('--out-dir', args.outDir);
      pushFlag('--staging-root', args.stagingRoot);

      if (Array.isArray(args.extraArgs)) {
        for (const a of args.extraArgs) {
          const s = String(a);
          if (/^(--p(?:o(?:r(?:t)?)?)?|-port)(?:=|$)/i.test(s)) {
            throw new Error(
              `Rejected port flag '${s}' in extraArgs: pass the isolated port (8011..8029, default 8017) via args.port instead.`,
            );
          }
          cliArgs.push(s);
        }
      }

      // Defensive invariant: at most one --port flag in cliArgs, strictly in 8011..8029.
      let portCount = 0;
      for (let i = 0; i < cliArgs.length; i += 1) {
        const tok = cliArgs[i];
        if (/^(--p(?:o(?:r(?:t)?)?)?|-port)$/i.test(tok)) {
          portCount += 1;
          const val = cliArgs[i + 1];
          if (portCount > 1 || !isValidAnimLocoPort(val)) {
            throw new Error(
              `Rejected port configuration '${tok} ${val}': expected at most one --port in 8011..8029 (default 8017).`,
            );
          }
        } else if (/^(--p(?:o(?:r(?:t)?)?)?|-port)=/i.test(tok)) {
          portCount += 1;
          const val = tok.slice(tok.indexOf('=') + 1);
          if (portCount > 1 || !isValidAnimLocoPort(val)) {
            throw new Error(
              `Rejected port flag '${tok}': expected at most one --port in 8011..8029 (default 8017).`,
            );
          }
        }
      }

      const py = process.platform === 'win32' ? 'python' : 'python3';
      const res = spawnSync(py, [cliScript, ...cliArgs], {
        cwd: PLUGIN_ROOT,
        encoding: 'utf8',
        timeout: 60000,
        maxBuffer: 4 * 1024 * 1024,
      });
      return {
        ok: res.status === 0,
        exitCode: res.status ?? 1,
        subcommand: sub,
        args: cliArgs,
        stdout: (res.stdout || '').slice(0, 32768),
        stderr: (res.stderr || '').slice(0, 32768),
      };
    }

    case 'studio_search': {
      const q = String(args.query || '').toLowerCase();
      const lim = Number.isInteger(args.limit) && args.limit > 0 ? args.limit : 15;
      const anim = normalizeAnimlocoCatalog(cat.animlocoTools);
      const animTools = [];
      for (const ts of anim.toolsets) {
        for (const t of ts.tools || []) {
          const hay = [t.name, t.qualifiedName, t.className, t.summary, ts.module]
            .filter(Boolean)
            .join(' ')
            .toLowerCase();
          if (hay.includes(q)) {
            animTools.push({
              module: ts.module,
              className: t.className || null,
              name: t.name,
              qualifiedName: t.qualifiedName || (t.className ? `${t.className}.${t.name}` : t.name),
              summary: t.summary,
            });
          }
        }
      }
      return {
        query: args.query,
        agents: cat.agents.filter((a) => a.name.toLowerCase().includes(q) || a.description.toLowerCase().includes(q)).slice(0, lim),
        skills: cat.skills.filter((s) => s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q)).slice(0, lim),
        workflows: cat.workflows.filter((w) => w.command.toLowerCase().includes(q) || w.owner.toLowerCase().includes(q) || w.group.toLowerCase().includes(q)).slice(0, lim),
        rules: cat.rules.filter((r) => r.name.toLowerCase().includes(q) || r.title.toLowerCase().includes(q)).slice(0, lim),
        mcpChannels: cat.mcpChannels.filter((c) => c.channel.toLowerCase().includes(q) || c.setup.toLowerCase().includes(q)).slice(0, lim),
        animlocoTools: animTools.slice(0, lim),
        vibeueSkills: cat.vibeueSkills.filter((v) => v.toLowerCase().includes(q)).slice(0, lim),
      };
    }

    case 'studio_doctor':
      return runDoctorCheck();

    case 'studio_validate_path_guard':
      return {
        command: args.command ? evaluateCommand(args.command) : null,
        writePath: args.writePath ? evaluateWritePath(args.writePath) : null,
        readPath: args.readPath ? evaluateReadPath(args.readPath) : null,
      };

    case 'studio_read_project_config': {
      const ws = String(args.workspacePath || '');
      if (!ws || !fs.existsSync(ws)) throw new Error(`Workspace does not exist: ${ws}`);
      const entries = fs.readdirSync(ws);
      const uprojects = entries.filter((e) => e.endsWith('.uproject')).map((f) => {
        try {
          const parsed = JSON.parse(fs.readFileSync(path.join(ws, f), 'utf8'));
          return {
            file: f,
            engineAssociation: parsed.EngineAssociation || null,
            plugins: (parsed.Plugins || []).map((p) => ({ name: p.Name, enabled: p.Enabled })),
          };
        } catch (err) {
          return { file: f, error: err.message };
        }
      });
      let projectYaml = null;
      const pyPath = path.join(ws, 'project.yaml');
      if (fs.existsSync(pyPath)) {
        projectYaml = fs.readFileSync(pyPath, 'utf8').slice(0, 4000);
      }
      let mcpConfig = null;
      const mp = path.join(ws, '.mcp.json');
      if (fs.existsSync(mp)) {
        try {
          mcpConfig = redactObject(JSON.parse(fs.readFileSync(mp, 'utf8')));
        } catch (err) {
          mcpConfig = { error: err.message };
        }
      }
      const hasLocalYaml = fs.existsSync(path.join(ws, 'project.local.yaml'));
      const resolvedConfig = resolveConfig({ projectRoot: ws });
      const configValidation = validateProjectConfig(ws);
      const codeRoot = resolveCodeRoot(ws);
      return {
        workspacePath: ws,
        uprojects,
        hasProjectYaml: Boolean(projectYaml),
        hasLocalYaml,
        projectYamlPreview: projectYaml,
        resolvedConfig: {
          values: resolvedConfig.values,
          sources: resolvedConfig.sources,
          notes: resolvedConfig.notes,
        },
        configValidation: {
          ok: configValidation.ok,
          errors: configValidation.errors,
          warnings: configValidation.warnings,
        },
        codeRoot,
        mcpConfigRedacted: mcpConfig,
      };
    }

    case 'studio_inspect_ue_plugin_catalog': {
      const plugins = [
        {
          name: 'AnimLoco',
          path: 'tools/unreal-plugins/AnimLoco',
          upluginExists: fs.existsSync(path.join(PLUGIN_ROOT, 'tools/unreal-plugins/AnimLoco/AnimLoco.uplugin')),
          engine: 'UE 5.8+',
          port: 8017,
          portRange: '8011..8029 (default 8017, never 8000)',
          install: 'bash tools/mcp/setup-mcp.sh animloco --project <UPROJECT> --port 8017 --junction',
          license: 'MIT',
        },
        {
          name: 'BlueprintDumpTool',
          path: 'tools/unreal-plugins/BlueprintDumpTool',
          upluginExists: fs.existsSync(path.join(PLUGIN_ROOT, 'tools/unreal-plugins/BlueprintDumpTool/BlueprintDumpTool.uplugin')),
          engine: 'UE 5.4-5.8',
          install: 'bash tools/mcp/setup-mcp.sh blueprint-dump --project <UPROJECT>',
          license: 'MIT (knight-scripts)',
        },
        {
          name: 'VibeUE',
          path: 'tools/unreal-plugins/VibeUE',
          upluginExists: fs.existsSync(path.join(PLUGIN_ROOT, 'tools/unreal-plugins/VibeUE/VibeUE.uplugin')),
          engine: 'UE 5.8+',
          install: 'bash tools/mcp/setup-mcp.sh vibeue --project <UPROJECT>',
          license: 'MIT (Kevin Buckley / Buckley Builds LLC)',
        },
        {
          name: 'ALSAgentBridge',
          path: 'tools/als-reconstruction/ALSAgentBridge',
          upluginExists: fs.existsSync(path.join(PLUGIN_ROOT, 'tools/als-reconstruction/ALSAgentBridge/ALSAgentBridge.uplugin')),
          engine: 'UE 5.x (reconstruction)',
          install: 'See tools/als-reconstruction/procedures/README.md',
          license: 'MIT',
        },
      ];
      return { plugins };
    }

    case 'studio_generate_ue_mcp_config': {
      const hasPort = args.port !== undefined && args.port !== null;
      let epicPort = 8000;
      let animlocoPort = 8017;
      if (args.channel === 'epic' && hasPort) {
        const p = Number(args.port);
        if (!Number.isInteger(p) || p < 1 || p > 65535) {
          throw new Error(`Invalid Epic MCP port '${args.port}': expected integer 1..65535.`);
        }
        epicPort = p;
      } else if (args.channel === 'animloco' && hasPort) {
        if (!isValidAnimLocoPort(args.port)) {
          throw new Error(
            `Rejected port '${args.port}': AnimLoco MCP requires an isolated port in 8011..8029 (default 8017; port 8000 is reserved for Epic MCP).`,
          );
        }
        animlocoPort = Number(args.port);
      }
      if ((args.channel === 'animloco' || args.channel === 'all') && !isValidAnimLocoPort(animlocoPort)) {
        throw new Error(
          `Rejected AnimLoco port '${animlocoPort}': must be in 8011..8029 (default 8017; port 8000 is reserved for Epic MCP).`,
        );
      }
      const servers = {
        'agy-ue-studio': { command: 'node', args: ['mcp/agy-ue-studio-mcp.mjs'] },
      };
      if (args.channel === 'epic' || args.channel === 'all') {
        servers['agy-ue-epic-mcp'] = { url: `http://127.0.0.1:${epicPort}/mcp` };
      }
      if (args.channel === 'animloco' || args.channel === 'all') {
        servers['agy-ue-animloco'] = { url: `http://127.0.0.1:${animlocoPort}/mcp` };
      }
      if (args.channel === 'ue-mcp' || args.channel === 'all') {
        servers['agy-ue-community-mcp'] = { command: 'npx', args: ['-y', 'ue-mcp@1.4.11'] };
      }
      return { mcpServers: servers };
    }

    case 'studio_proxy_unreal_mcp':
      return await proxyUnrealMcp(args);

    case 'studio_check_update':
      return await checkRemoteUpdate(args.channel || 'stable');

    default:
      throw new Error(`Unknown tool: ${name}`);
  }
}

const RESOURCE_DEFS = [
  { uri: 'studio://manifest', name: 'Plugin Manifest', mimeType: 'application/json', description: 'AGY UE Studio plugin.json' },
  { uri: 'studio://catalog/agents', name: 'Agents Catalog', mimeType: 'application/json', description: 'All 52 role agents metadata' },
  { uri: 'studio://catalog/skills', name: 'Skills Catalog', mimeType: 'application/json', description: 'All 172 skills metadata' },
  { uri: 'studio://catalog/workflows', name: 'Workflows Catalog', mimeType: 'application/json', description: 'All 87 command routes (84 studio workflows + 3 AGY-native ops)' },
  { uri: 'studio://catalog/mcp-channels', name: 'UE MCP Channels', mimeType: 'application/json', description: 'All 8 Unreal MCP channels' },
  { uri: 'studio://rules/agents', name: 'Core Studio Rules', mimeType: 'text/markdown', description: 'Always-on rules/AGENTS.md' },
];

function readResource(uri) {
  const map = {
    'studio://manifest': ['plugin.json', 'application/json'],
    'studio://catalog/agents': ['studio/catalog/agents.json', 'application/json'],
    'studio://catalog/skills': ['studio/catalog/skills.json', 'application/json'],
    'studio://catalog/workflows': ['studio/catalog/workflows.json', 'application/json'],
    'studio://catalog/mcp-channels': ['studio/catalog/mcp-channels.json', 'application/json'],
    'studio://rules/agents': ['rules/AGENTS.md', 'text/markdown'],
  };
  const hit = map[uri];
  if (!hit) throw new Error(`Unknown resource URI: ${uri}`);
  return {
    contents: [{ uri, mimeType: hit[1], text: readText(hit[0], '') }],
  };
}

const PROMPT_DEFS = [
  {
    name: 'ue-studio-start',
    description: 'Guided onboarding for an Unreal Engine 5 game project using AGY UE Studio.',
    arguments: [{ name: 'projectPath', description: 'Optional path to the UE5 project', required: false }],
  },
  {
    name: 'ue-feature-pipeline',
    description: 'Plan, verify engine APIs, implement, and QA a UE5 Lyra/GAS gameplay feature.',
    arguments: [{ name: 'feature', description: 'Feature description', required: true }],
  },
  {
    name: 'ue-anim-architect',
    description: 'Design and verify GASP / ALS / ALS-GASP Animation Blueprint architecture via AnimLoco.',
    arguments: [{ name: 'target', description: 'Skeleton/pack/character target', required: true }],
  },
  {
    name: 'ue-studio-doctor',
    description: 'Audit plugin health, agents, skills, hooks, and MCP wiring.',
    arguments: [],
  },
];

function getPrompt(name, args = {}) {
  const prompts = {
    'ue-studio-start': `Inspect the UE5 project${args.projectPath ? ` at ${args.projectPath}` : ''} using studio_read_project_config, run studio_info, and guide me through the /start onboarding flow (engine version pin, Lyra baseline, rigor mode, and MCP channel setup).`,
    'ue-feature-pipeline': `Route the feature "${args.feature || '<feature>'}" using studio_route_workflow, read the relevant /ue-* skills and owning agent definitions, verify UE5 APIs against source/docs before coding, and propose a draft plan for approval before editing any files.`,
    'ue-anim-architect': `Read skills/anim-architect/SKILL.md and agents/anim-blueprint-architect.md, inspect AnimLoco tools via studio_animloco_catalog, and prepare a guarded /Game/_AnimBuild/ isolated-port (8011..8029, default 8017, never 8000) architecture plan for "${args.target || '<target>'}".`,
    'ue-studio-doctor': `Run studio_doctor, summarize any warnings or errors, and inspect studio_list_mcp_channels plus studio_list_hooks.`,
  };
  if (!prompts[name]) throw new Error(`Unknown prompt: ${name}`);
  return {
    description: PROMPT_DEFS.find((p) => p.name === name)?.description || '',
    messages: [{ role: 'user', content: { type: 'text', text: prompts[name] } }],
  };
}

let useContentLength = false;

function sendMessage(msg) {
  const body = JSON.stringify(msg);
  if (useContentLength) {
    const byteLen = Buffer.byteLength(body, 'utf8');
    process.stdout.write(`Content-Length: ${byteLen}\r\n\r\n${body}`);
  } else {
    process.stdout.write(`${body}\n`);
  }
}

async function handleRequest(msg) {
  if (!msg || typeof msg !== 'object') return;
  const { id, method, params } = msg;
  const isNotification = id === undefined || id === null;

  try {
    let result;
    switch (method) {
      case 'initialize':
        result = {
          protocolVersion: params?.protocolVersion || '2025-03-26',
          capabilities: {
            tools: { listChanged: false },
            resources: { subscribe: false, listChanged: false },
            prompts: { listChanged: false },
          },
          serverInfo: {
            name: 'agy-ue-studio',
            version: getManifest().version || '1.1.0',
          },
        };
        break;
      case 'notifications/initialized':
      case 'notifications/cancelled':
        return;
      case 'ping':
        result = {};
        break;
      case 'tools/list':
        result = { tools: TOOL_DEFS };
        break;
      case 'tools/call': {
        const toolName = params?.name;
        const toolArgs = params?.arguments || {};
        try {
          const data = await handleToolCall(toolName, toolArgs);
          result = {
            content: [{ type: 'text', text: JSON.stringify(data, null, 2) }],
            isError: false,
          };
        } catch (err) {
          result = {
            content: [{ type: 'text', text: JSON.stringify({ error: err.message }) }],
            isError: true,
          };
        }
        break;
      }
      case 'resources/list':
        result = { resources: RESOURCE_DEFS };
        break;
      case 'resources/read':
        result = readResource(params?.uri);
        break;
      case 'prompts/list':
        result = { prompts: PROMPT_DEFS };
        break;
      case 'prompts/get':
        result = getPrompt(params?.name, params?.arguments || {});
        break;
      default:
        if (!isNotification) {
          sendMessage({ jsonrpc: '2.0', id, error: { code: -32601, message: `Method not found: ${method}` } });
        }
        return;
    }
    if (!isNotification) {
      sendMessage({ jsonrpc: '2.0', id, result });
    }
  } catch (err) {
    if (!isNotification) {
      sendMessage({ jsonrpc: '2.0', id, error: { code: -32603, message: err.message || 'Internal error' } });
    }
  }
}

// Auto-detect Content-Length framing vs newline-delimited JSON
function startServer() {
  let buffer = Buffer.alloc(0);

  process.stdin.on('data', (chunk) => {
    buffer = Buffer.concat([buffer, chunk]);
    while (buffer.length > 0) {
      const head = buffer.toString('utf8', 0, Math.min(buffer.length, 32));
      if (/^Content-Length:/i.test(head)) {
        useContentLength = true;
        const sepIdx = buffer.indexOf('\r\n\r\n');
        if (sepIdx === -1) return;
        const headerStr = buffer.toString('utf8', 0, sepIdx);
        const lenMatch = headerStr.match(/Content-Length:\s*(\d+)/i);
        if (!lenMatch) {
          buffer = buffer.subarray(sepIdx + 4);
          continue;
        }
        const len = parseInt(lenMatch[1], 10);
        if (buffer.length < sepIdx + 4 + len) return;
        const body = buffer.toString('utf8', sepIdx + 4, sepIdx + 4 + len);
        buffer = buffer.subarray(sepIdx + 4 + len);
        try {
          handleRequest(JSON.parse(body));
        } catch {
          // ignore malformed frames
        }
      } else {
        const nlIdx = buffer.indexOf('\n');
        if (nlIdx === -1) return;
        const line = buffer.toString('utf8', 0, nlIdx).trim();
        buffer = buffer.subarray(nlIdx + 1);
        if (!line) continue;
        try {
          handleRequest(JSON.parse(line));
        } catch {
          // ignore malformed lines
        }
      }
    }
  });

  process.stdin.resume();
}

// Only auto-start stdio loop when executed directly (allows unit test imports).
const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  startServer();
}

export { TOOL_DEFS, RESOURCE_DEFS, PROMPT_DEFS, handleToolCall };

#!/usr/bin/env node
/**
 * AGY UE Studio — Zero-dependency Stdio MCP Server
 *
 * Implements MCP JSON-RPC 2.0 over stdio (supports both newline-delimited JSON
 * used by MCP 2024-11-05+/2025-03-26 stdio transport and Content-Length framing).
 *
 * Exposes:
 *   - 19 studio tools (catalog, routing, search, doctor, guard checks, UE plugin
 *     inspection, project config reader, AnimLoco T0-T7 catalog, hot-update check,
 *     UE MCP config generator, and optional live Streamable-HTTP Unreal MCP proxy)
 *   - 6 resources (studio://manifest, studio://catalog/*, studio://rules/agents)
 *   - 4 prompts (ue-studio-start, ue-feature-pipeline, ue-anim-architect, ue-studio-doctor)
 */

import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';
import {
  evaluateCommand,
  evaluateReadPath,
  evaluateWritePath,
} from '../hooks/lib/guards.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(process.env.PLUGIN_ROOT || path.resolve(__dirname, '..'));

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
  return readJson('plugin.json', { name: 'agy-ue-studio', version: '1.0.0' });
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
    legacyHooks: readJson('studio/catalog/legacy-hooks.json', []),
    vibeueSkills: readJson('studio/catalog/vibeue-skills.json', []),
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
    description: 'List active native AGY lifecycle hooks (hooks.json) and all 19 preserved legacy bash hooks.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_list_mcp_channels',
    description: 'List all 8 Unreal MCP channels, their setup commands, owning skills/agents, and VibeUE bundled skill count.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'studio_animloco_catalog',
    description: 'Return the AST-extracted catalog of all AnimLoco T0-T7 Python MCP toolsets and tools.',
    inputSchema: {
      type: 'object',
      properties: {
        module: { type: 'string', description: 'Optional toolset module substring filter (e.g., layering, chooser, verify).' },
      },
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
    description: 'Test a file path or shell command against AGY UE Studio safety guards (.uasset/.umap, AnimLoco port 8017, build flags, secrets).',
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
    description: 'Generate ready-to-paste AGY mcp_config.json snippets for Epic UE 5.8+, ue-mcp, AnimLoco (port 8017), or anim-dump.',
    inputSchema: {
      type: 'object',
      properties: {
        channel: { type: 'string', enum: ['epic', 'ue-mcp', 'animloco', 'all'] },
        port: { type: 'integer', description: 'Optional HTTP port override (default 8000 for epic, 8017 for animloco).' },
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
    case 'studio_info':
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
          legacyHooks: cat.legacyHooks.length,
          mcpChannels: cat.mcpChannels.length,
          animlocoToolsets: cat.animlocoTools.length,
          animlocoTools: cat.animlocoTools.reduce((a, b) => a + (b.toolCount || 0), 0),
          vibeueContentSkills: cat.vibeueSkills.length,
          builtinMcpTools: TOOL_DEFS.length,
        },
        repository: pj.repository,
      };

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
        legacyBashHooks: cat.legacyHooks,
      };

    case 'studio_list_mcp_channels':
      return {
        builtinServer: 'agy-ue-studio',
        channels: cat.mcpChannels,
        vibeueContentSkillsCount: cat.vibeueSkills.length,
        vibeueContentSkills: cat.vibeueSkills,
      };

    case 'studio_animloco_catalog': {
      let list = cat.animlocoTools;
      if (args.module) {
        const q = String(args.module).toLowerCase();
        list = list.filter((m) => m.module.toLowerCase().includes(q) || m.summary.toLowerCase().includes(q));
      }
      return {
        toolsetCount: list.length,
        totalTools: list.reduce((a, b) => a + (b.toolCount || 0), 0),
        toolsets: list,
      };
    }

    case 'studio_search': {
      const q = String(args.query || '').toLowerCase();
      const lim = Number.isInteger(args.limit) && args.limit > 0 ? args.limit : 15;
      const animTools = [];
      for (const ts of cat.animlocoTools) {
        for (const t of ts.tools || []) {
          if (t.name.toLowerCase().includes(q) || (t.summary || '').toLowerCase().includes(q)) {
            animTools.push({ module: ts.module, name: t.name, summary: t.summary });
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
      return { workspacePath: ws, uprojects, hasProjectYaml: Boolean(projectYaml), projectYamlPreview: projectYaml, mcpConfigRedacted: mcpConfig };
    }

    case 'studio_inspect_ue_plugin_catalog': {
      const plugins = [
        {
          name: 'AnimLoco',
          path: 'tools/unreal-plugins/AnimLoco',
          upluginExists: fs.existsSync(path.join(PLUGIN_ROOT, 'tools/unreal-plugins/AnimLoco/AnimLoco.uplugin')),
          engine: 'UE 5.8+',
          port: 8017,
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
      const epicPort = args.port || 8000;
      const animPort = args.port || 8017;
      const servers = {
        'agy-ue-studio': { command: 'node', args: ['mcp/agy-ue-studio-mcp.mjs'] },
      };
      if (args.channel === 'epic' || args.channel === 'all') {
        servers['agy-ue-epic-mcp'] = { url: `http://127.0.0.1:${epicPort}/mcp` };
      }
      if (args.channel === 'animloco' || args.channel === 'all') {
        servers['agy-ue-animloco'] = { url: `http://127.0.0.1:${animPort}/mcp` };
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
  { uri: 'studio://catalog/workflows', name: 'Workflows Catalog', mimeType: 'application/json', description: 'All 84 workflow command routes' },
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
    'ue-anim-architect': `Read skills/anim-architect/SKILL.md and agents/anim-blueprint-architect.md, inspect AnimLoco tools via studio_animloco_catalog, and prepare a guarded /Game/_AnimBuild/ port-8017 architecture plan for "${args.target || '<target>'}".`,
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
            version: getManifest().version || '1.0.0',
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

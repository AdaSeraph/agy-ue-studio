#!/usr/bin/env node
/**
 * agy-ue-studio — Unified Cross-Platform CLI for the AGY UE Studio Plugin.
 *
 * Commands:
 *   status                                  Show plugin version, counts, and environment
 *   doctor [--strict] [--json]              Run full AGY plugin health validation
 *   list <target> [--filter Q] [--json]     List agents|skills|workflows|rules|hooks|mcp-channels|animloco-tools|vibeue-skills
 *   search <query> [--json]                 Search across all studio layers
 *   route <command> [--json]                Resolve owner agent, routed agents, and MCP channels
 *   config resolve [--keys k1,k2,...] [--system S] [--project D] [--json]
 *                                           Resolve layered project.yaml/project.local.yaml config
 *   config get <dotted.key> [--default V] [--project D] [--json]
 *                                           Read one resolved setting
 *   config validate [--project D] [--json]  Validate project.yaml and project.local.yaml schema/scope
 *   config code-root [--project D] [--json] Resolve Unreal code root directory
 *   mcp serve                               Run built-in stdio MCP server
 *   mcp setup [args...]                     Invoke bundled tools/mcp/setup-mcp.sh
 *   animloco [args...]                      Invoke bundled tools/anim-build/animloco_cli.py
 *                                           (incl. export-raw, import-raw, build-clean-hub,
 *                                           audit-clean-hub, report-final; --force, --params,
 *                                           --mode snapshot-v4)
 *   blueprint-read [args...]                Invoke bundled tools/blueprint-reader/scripts/read-blueprint.mjs
 *   update [flags...]                       Run SHA-256 verified hot-update engine
 *   package [flags...]                      Build dist/ release archive, manifest, SHA256SUMS, update-feed.json
 *   ship [flags...]                         Full-auto test -> doctor -> package -> optional bump/tag/push
 *   version                                 Print version
 */

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { handleToolCall, runDoctorCheck } from '../mcp/agy-ue-studio-mcp.mjs';
import {
  resolveCodeRoot,
  resolveConfig,
  resolveProjectRoot,
  resolveSetting,
  validateProjectConfig,
} from '../hooks/lib/project-config.mjs';
import { isValidAnimLocoPort } from '../hooks/lib/guards.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function getVersion() {
  const pj = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'plugin.json'), 'utf8'));
  return pj.version || '1.1.0';
}

const BOOLEAN_FLAGS = new Set([
  'json',
  'strict',
  'verbose',
  'dry-run',
  'force',
  'help',
  'no-tag',
  'check',
  'rollback',
]);

function parseFlags(argv) {
  const pos = [];
  const flags = {};
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const eqIdx = a.indexOf('=');
      if (eqIdx >= 0) {
        const k = a.slice(2, eqIdx);
        const rawVal = a.slice(eqIdx + 1);
        flags[k] = BOOLEAN_FLAGS.has(k) && (rawVal === 'true' || rawVal === '1' || rawVal === 'false' || rawVal === '0')
          ? (rawVal === 'true' || rawVal === '1')
          : rawVal;
        continue;
      }
      const k = a.slice(2);
      const next = argv[i + 1];
      if (!BOOLEAN_FLAGS.has(k) && next !== undefined && !next.startsWith('--')) {
        flags[k] = next;
        i += 1;
      } else {
        flags[k] = true;
      }
    } else {
      pos.push(a);
    }
  }
  return { pos, flags };
}

function printJsonOrPretty(obj, asJson, formatter) {
  if (asJson || !formatter) {
    console.log(JSON.stringify(obj, null, 2));
  } else {
    formatter(obj);
  }
}

function spawnPassthrough(cmd, args, cwd = process.cwd()) {
  const res = spawnSync(cmd, args, { stdio: 'inherit', cwd });
  process.exit(res.status ?? 1);
}

function printHelp() {
  console.log(`agy-ue-studio v${getVersion()} — Unreal Engine 5 Studio Plugin CLI for Antigravity

Usage:
  agy-ue-studio status [--json]
  agy-ue-studio doctor [--strict] [--json]
  agy-ue-studio list <agents|skills|workflows|rules|hooks|mcp-channels|animloco-tools|vibeue-skills> [--filter <q>] [--json]
  agy-ue-studio search <query> [--json]
  agy-ue-studio route <command-or-skill> [--json]
  agy-ue-studio config resolve [--keys k1,k2,...] [--system <slug>] [--project <dir>] [--json] [--verbose]
  agy-ue-studio config get <dotted.key> [--default <val>] [--project <dir>] [--json]
  agy-ue-studio config validate [--project <dir>] [--json]
  agy-ue-studio config code-root [--project <dir>] [--json]
  agy-ue-studio mcp serve
  agy-ue-studio mcp setup [status|install|<channel>|remove <channel> ...]
  agy-ue-studio animloco <status|launch|build|deploy-plugin|editor|build-plugin|intake|distill|reconstruct|extend|bootstrap-clean-hub|scaffold-sandbox|inject-combo|synthesize|verify|golden|export-raw|import-raw|build-clean-hub|audit-clean-hub|report-final> [args...]
    Key flags: --force, --params <json>, --mode snapshot-v4, --dry-run, --port <8011..8029 (default 8017, never 8000)>
  agy-ue-studio blueprint-read [args...]
  agy-ue-studio update [--check] [--channel stable|canary] [--ref <tag>] [--rollback] [--dry-run] [--json]
  agy-ue-studio package [--out dist] [--channel stable|canary] [--json]
  agy-ue-studio ship [--bump patch|minor|major] [--no-tag] [--dry-run] [--message "..."]
  agy-ue-studio version
`);
}

async function main() {
  const rawArgs = process.argv.slice(2);
  const cmd = rawArgs[0] || 'help';
  const rest = rawArgs.slice(1);
  const { pos, flags } = parseFlags(rest);

  switch (cmd) {
    case 'version':
    case '--version':
    case '-v':
      console.log(getVersion());
      return;

    case 'help':
    case '--help':
    case '-h':
      printHelp();
      return;

    case 'status': {
      const info = await handleToolCall('studio_info', {});
      printJsonOrPretty(info, Boolean(flags.json), (d) => {
        console.log(`AGY UE Studio v${d.version}`);
        console.log(`Root: ${d.pluginRoot}`);
        console.log(`Repository: ${d.repository?.url || ''}`);
        console.log('Components:');
        for (const [k, v] of Object.entries(d.counts)) {
          console.log(`  - ${k}: ${v}`);
        }
      });
      return;
    }

    case 'doctor': {
      const report = runDoctorCheck();
      printJsonOrPretty(report, Boolean(flags.json), (r) => {
        console.log(`AGY UE Studio Doctor — ${r.ok ? 'PASS' : 'FAIL'}`);
        for (const c of r.checks) {
          console.log(`  [${c.ok ? 'OK' : 'FAIL'}] ${c.name} ${JSON.stringify(Object.entries(c).filter(([k]) => k !== 'name' && k !== 'ok').reduce((o, [k, v]) => { o[k] = v; return o; }, {}))}`);
        }
        if (r.warnings.length) {
          console.log('Warnings:');
          for (const w of r.warnings) console.log(`  - ${w}`);
        }
        if (r.errors.length) {
          console.log('Errors:');
          for (const e of r.errors) console.log(`  - ${e}`);
        }
      });
      if (!report.ok || (flags.strict && report.warnings.length > 0)) {
        process.exit(1);
      }
      return;
    }

    case 'list': {
      const target = pos[0] || '';
      const q = flags.filter ? String(flags.filter) : undefined;
      let data;
      if (target === 'agents') data = await handleToolCall('studio_list_agents', { filter: q });
      else if (target === 'skills') data = await handleToolCall('studio_list_skills', { filter: q, limit: 500 });
      else if (target === 'workflows') {
        const wf = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/workflows.json'), 'utf8'));
        const list = q ? wf.filter((w) => JSON.stringify(w).toLowerCase().includes(q.toLowerCase())) : wf;
        data = { total: list.length, workflows: list };
      } else if (target === 'rules') data = await handleToolCall('studio_list_rules', {});
      else if (target === 'hooks') data = await handleToolCall('studio_list_hooks', {});
      else if (target === 'mcp-channels') data = await handleToolCall('studio_list_mcp_channels', {});
      else if (target === 'animloco-tools') {
        data = await handleToolCall('studio_animloco_catalog', {
          module: q,
          className: flags.class ? String(flags.class) : undefined,
          tool: flags.tool ? String(flags.tool) : undefined,
        });
      } else if (target === 'vibeue-skills') {
        const vs = JSON.parse(fs.readFileSync(path.join(PLUGIN_ROOT, 'studio/catalog/vibeue-skills.json'), 'utf8'));
        const list = q ? vs.filter((v) => v.toLowerCase().includes(q.toLowerCase())) : vs;
        data = { total: list.length, vibeueSkills: list };
      } else {
        console.error(`Unknown list target: ${target}`);
        printHelp();
        process.exit(2);
      }
      printJsonOrPretty(data, Boolean(flags.json), (d) => {
        if (d.agents) d.agents.forEach((a) => console.log(`${a.name} — ${a.description}`));
        else if (d.skills) d.skills.forEach((s) => console.log(`[${s.kind}] ${s.name} — ${s.description}`));
        else if (d.workflows) d.workflows.forEach((w) => console.log(`/${w.command} -> owner:${w.owner} mcp:[${w.mcpChannels.join(',')}]`));
        else if (d.domainRules) {
          console.log(`alwaysOn: ${d.alwaysOn.path} (${d.alwaysOn.bytes}/${d.alwaysOn.limitBytes} B)`);
          d.domainRules.forEach((r) => console.log(`  ${r.name} (${r.bytes} B) — ${r.title}`));
        } else if (d.channels) d.channels.forEach((c) => console.log(`${c.channel} — ${c.setup}`));
        else if (d.toolsets) {
          if (d.toolsetClassCount !== undefined) {
            console.log(`AnimLoco: ${d.toolsetCount} modules, ${d.toolsetClassCount} classes, ${d.decoratorCount} decorators (${d.uniquePerModuleCount} per-module unique, ${d.uniqueGlobalCount} global unique)`);
          }
          d.toolsets.forEach((t) => console.log(`${t.module} (${t.toolCount} tools) — ${t.tools.map((x) => x.qualifiedName || x.name).join(', ')}`));
        } else if (d.vibeueSkills) d.vibeueSkills.forEach((v) => console.log(v));
        else console.log(JSON.stringify(d, null, 2));
      });
      return;
    }

    case 'search': {
      const q = pos.join(' ').trim();
      if (!q) {
        console.error('Usage: agy-ue-studio search <query>');
        process.exit(2);
      }
      const res = await handleToolCall('studio_search', { query: q, limit: 20 });
      console.log(JSON.stringify(res, null, 2));
      return;
    }

    case 'route': {
      const target = pos[0] || '';
      if (!target) {
        console.error('Usage: agy-ue-studio route <command-or-skill>');
        process.exit(2);
      }
      const res = await handleToolCall('studio_route_workflow', { command: target });
      console.log(JSON.stringify(res, null, 2));
      return;
    }

    case 'config': {
      const sub = pos[0] || 'resolve';
      const projectDir = flags.project ? String(flags.project) : null;
      const projectRoot = resolveProjectRoot(projectDir);

      if (sub === 'resolve') {
        const keys = flags.keys ? String(flags.keys).split(',').map((s) => s.trim()).filter(Boolean) : null;
        const system = flags.system ? String(flags.system) : (pos[1] || null);
        const res = resolveConfig({ projectRoot, keys, system });
        if (flags.json) {
          console.log(JSON.stringify(res, null, 2));
        } else if (flags.verbose) {
          for (const [k, v] of Object.entries(res.values)) {
            console.log(`${k}=${v} (${res.sources[k] || 'unset'})`);
          }
          if (res.notes.length > 0) {
            console.log(`notes=${res.notes.join('; ')}`);
          }
        } else {
          for (const line of res.lines) console.log(line);
          if (res.notes.length > 0) {
            console.log(`notes=${res.notes.join('; ')}`);
          }
        }
        return;
      }

      if (sub === 'get') {
        const dottedKey = pos[1] || '';
        if (!dottedKey) {
          console.error('Usage: agy-ue-studio config get <dotted.key> [--default <val>] [--project <dir>] [--json]');
          process.exit(2);
        }
        const res = resolveSetting(dottedKey, projectRoot);
        const defVal = flags.default !== undefined ? String(flags.default) : '';
        const finalVal = res.value !== '' ? res.value : defVal;
        if (flags.json) {
          console.log(JSON.stringify({
            projectRoot,
            key: dottedKey,
            value: finalVal,
            source: res.value !== '' ? res.source : (defVal !== '' ? 'cli-default' : 'unset'),
          }, null, 2));
        } else {
          console.log(finalVal);
        }
        return;
      }

      if (sub === 'validate') {
        const res = validateProjectConfig(projectRoot);
        printJsonOrPretty(res, Boolean(flags.json), (r) => {
          console.log(`AGY UE Studio Config Validation — ${r.ok ? 'PASS' : 'FAIL'} (${r.projectRoot})`);
          for (const w of r.warnings) console.log(`  [WARN] ${w}`);
          for (const e of r.errors) console.log(`  [ERROR] ${e}`);
          if (r.notes.length && r.ok && r.warnings.length === 0) {
            for (const n of r.notes) console.log(`  [INFO] ${n}`);
          }
        });
        if (!res.ok) process.exit(1);
        return;
      }

      if (sub === 'code-root') {
        const res = resolveCodeRoot(projectRoot);
        if (flags.json) {
          console.log(JSON.stringify({ projectRoot, ...res }, null, 2));
        } else {
          console.log(res.codeRoot);
        }
        return;
      }

      console.error(`Unknown config subcommand: ${sub}`);
      process.exit(2);
    }

    case 'mcp': {
      const sub = pos[0] || 'serve';
      if (sub === 'serve') {
        spawnPassthrough(process.execPath, [path.join(PLUGIN_ROOT, 'mcp', 'agy-ue-studio-mcp.mjs')], PLUGIN_ROOT);
      } else if (sub === 'setup') {
        const script = path.join(PLUGIN_ROOT, 'tools', 'mcp', 'setup-mcp.sh');
        spawnPassthrough('bash', [script, ...rest.slice(1)]);
      } else {
        console.error(`Unknown mcp subcommand: ${sub}`);
        process.exit(2);
      }
      return;
    }

    case 'animloco': {
      let portCount = 0;
      for (let i = 0; i < rest.length; i += 1) {
        const tok = rest[i];
        if (tok === '--') break;
        const m = tok.match(/^(--p(?:o(?:r(?:t)?)?)?|-port)(?:=(.*))?$/i);
        if (!m) continue;
        const flag = m[1];
        if (flag.toLowerCase() !== '--port') {
          console.error(
            `Rejected abbreviated/non-canonical port flag '${flag}': use exact '--port <8011..8029>' (default 8017, never 8000).`,
          );
          process.exit(2);
        }
        portCount += 1;
        const val = m[2] !== undefined ? m[2] : rest[i + 1];
        if (portCount > 1) {
          console.error(
            `Rejected duplicate '--port' flag: specify at most one isolated port in 8011..8029 (default 8017, never 8000).`,
          );
          process.exit(2);
        }
        if (!isValidAnimLocoPort(val)) {
          console.error(
            `Rejected invalid AnimLoco port '${val ?? ''}': must be in 8011..8029 (default 8017, never 8000).`,
          );
          process.exit(2);
        }
        if (m[2] === undefined) i += 1;
      }
      const py = process.platform === 'win32' ? 'python' : 'python3';
      spawnPassthrough(py, [path.join(PLUGIN_ROOT, 'tools', 'anim-build', 'animloco_cli.py'), ...rest]);
      return;
    }

    case 'blueprint-read': {
      spawnPassthrough(process.execPath, [path.join(PLUGIN_ROOT, 'tools', 'blueprint-reader', 'scripts', 'read-blueprint.mjs'), ...rest]);
      return;
    }

    case 'update':
      spawnPassthrough(process.execPath, [path.join(PLUGIN_ROOT, 'scripts', 'hot-update.mjs'), ...rest], PLUGIN_ROOT);
      return;

    case 'package':
      spawnPassthrough(process.execPath, [path.join(PLUGIN_ROOT, 'scripts', 'package.mjs'), ...rest], PLUGIN_ROOT);
      return;

    case 'ship':
      spawnPassthrough(process.execPath, [path.join(PLUGIN_ROOT, 'scripts', 'auto-push-package.mjs'), ...rest], PLUGIN_ROOT);
      return;

    default:
      console.error(`Unknown command: ${cmd}`);
      printHelp();
      process.exit(2);
  }
}

main().catch((err) => {
  console.error(err.message || err);
  process.exit(1);
});

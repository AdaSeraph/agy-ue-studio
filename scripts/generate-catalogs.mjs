#!/usr/bin/env node
/**
 * Regenerates ALL 8 studio/catalog/*.json files from repository sources:
 *   1. skills.json         (from skills/<name>/SKILL.md)
 *   2. agents.json         (from agents/*.md + workflows + mcp-channels)
 *   3. animloco-tools.json (v2 schema via Python AST over *_toolset.py)
 *   4. rules.json          (from studio/rules/*.md frontmatter paths:)
 *   5. workflows.json      (from studio/docs/workflow-skill-map.md)
 *   6. ue-skill-map.json   (from studio/docs/ue-skill-map.md)
 *   7. mcp-channels.json   (from studio/docs/workflow-skill-map.md § MCP channels)
 *   8. vibeue-skills.json  (from tools/unreal-plugins/VibeUE/Content/Skills/)
 *
 * Options:
 *   --out-dir <dir>   Write generated catalogs to <dir> instead of studio/catalog/
 *                     (useful for isolated testing without modifying live catalogs).
 */

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function parseArgs(argv) {
  let outDir = path.join(PLUGIN_ROOT, 'studio', 'catalog');
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--out-dir' && argv[i + 1]) {
      outDir = path.resolve(argv[i + 1]);
      i += 1;
    } else if (argv[i].startsWith('--out-dir=')) {
      outDir = path.resolve(argv[i].slice('--out-dir='.length));
    }
  }
  return { outDir };
}

function parseFrontmatter(text) {
  const m = text.replace(/\r\n/g, '\n').match(/^---\n([\s\S]*?)\n---/);
  if (!m) return {};
  const out = {};
  const lines = m[1].split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    const kv = lines[i].match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    const key = kv[1];
    let val = kv[2].trim();
    if (!val) {
      // Collect block-dash list items (e.g., paths: in studio/rules/*.md)
      const items = [];
      let j = i + 1;
      while (j < lines.length) {
        const lm = lines[j].match(/^\s+-\s*(.*)$/);
        if (!lm) break;
        let item = lm[1].trim();
        if (
          (item.startsWith('"') && item.endsWith('"')) ||
          (item.startsWith("'") && item.endsWith("'"))
        ) {
          item = item.slice(1, -1);
        }
        items.push(item);
        j += 1;
      }
      out[key] = items.length > 0 ? items : '';
      i = j - 1;
      continue;
    }
    if (val.startsWith('[') && val.endsWith(']')) {
      out[key] = val
        .slice(1, -1)
        .split(',')
        .map((s) => s.trim().replace(/^["']|["']$/g, ''))
        .filter(Boolean);
      continue;
    }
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
    out[key] = val;
  }
  return out;
}

function extractBackticks(cell) {
  const hits = [];
  const re = /`([^`]+)`/g;
  let m;
  while ((m = re.exec(cell)) !== null) {
    hits.push(m[1].trim());
  }
  return hits;
}

function splitMdRow(line) {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim());
}

const AGY_OPS_SKILLS = new Set(['agy-studio-cli', 'studio-hot-update', 'blueprint-reader']);

function classifySkill(name) {
  if (AGY_OPS_SKILLS.has(name)) return 'agy-ops';
  if (name.startsWith('team-')) return 'team';
  if (name === 'ue5-mcp' || name === 'setup-mcp') return 'mcp';
  if (['anim-architect', 'als-architect', 'gasp-architect', 'als-gasp-architect', 'als-reconstruct'].includes(name)) {
    return 'architecture';
  }
  if (name.startsWith('ue-')) return 'ue-knowledge';
  return 'workflow';
}

function buildSkillsCatalog() {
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
    const raw = fs.readFileSync(md, 'utf8');
    const fm = parseFrontmatter(raw);
    const metaLine = (/^> \*\*AGY Skill Meta\*\*[^\n]*$/m.exec(raw) || [''])[0];
    const metaPortMatch = metaLine.match(/Portability:\s*`([^`]+)`/i);
    const parsedPortability = fm.portability || (metaPortMatch ? metaPortMatch[1].trim() : '');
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
      kind: classifySkill(d),
      path: `skills/${d}/SKILL.md`,
      portability: parsedPortability || prev.portability || (AGY_OPS_SKILLS.has(d) ? 'universal' : 'studio'),
      userInvocable: fm['user-invocable'] ?? prev.userInvocable ?? true,
      supportingFilesCount: files.length,
      hasReferences: files.some((f) => f.startsWith('references/')),
      hasScripts: files.some((f) => f.startsWith('scripts/')),
      source: AGY_OPS_SKILLS.has(d) ? 'agy-native' : 'migrated',
    });
  }
  return skills;
}

function buildWorkflowsAndChannels() {
  const mapPath = path.join(PLUGIN_ROOT, 'studio', 'docs', 'workflow-skill-map.md');
  const lines = fs.readFileSync(mapPath, 'utf8').replace(/\r\n/g, '\n').split('\n');
  const workflows = [];
  const mcpChannels = [];
  let section = '';
  let inMcp = false;

  for (const line of lines) {
    const hm = line.match(/^##\s+(.+)$/);
    if (hm) {
      section = hm[1].trim();
      inMcp = /^MCP channels$/i.test(section);
      continue;
    }
    if (!line.trim().startsWith('|')) continue;
    const cols = splitMdRow(line);
    if (cols.length < 5) continue;
    if (/^Command$/i.test(cols[0]) || /^Channel$/i.test(cols[0]) || /^:?-+:?$/.test(cols[0])) continue;

    if (inMcp) {
      const channel = extractBackticks(cols[0])[0] || cols[0];
      const matchTokens = extractBackticks(cols[1]);
      if (channel === 'animloco') {
        for (const extraTok of ['clean_room_toolset', 'AnimLocoCleanRoomTools']) {
          if (!matchTokens.includes(extraTok)) matchTokens.push(extraTok);
        }
      }
      const setup = cols[2];
      const skills = extractBackticks(cols[3]).map((s) => s.replace(/^\//, ''));
      const agents = extractBackticks(cols[4]);
      mcpChannels.push({ channel, matchTokens, setup, skills, agents });
    } else {
      const cmdTok = extractBackticks(cols[0])[0] || cols[0];
      const command = cmdTok.replace(/^\//, '');
      const tier = cols[1];
      const owner = extractBackticks(cols[2])[0] || cols[2];
      const agents = cols[3] === '—' || cols[3] === '-' ? [] : extractBackticks(cols[3]);
      const channels = cols[4] === '—' || cols[4] === '-' ? [] : extractBackticks(cols[4]);
      workflows.push({ command, group: section, tier, owner, agents, mcpChannels: channels });
    }
  }
  return { workflows, mcpChannels };
}

function buildUeSkillMap() {
  const mapPath = path.join(PLUGIN_ROOT, 'studio', 'docs', 'ue-skill-map.md');
  const lines = fs.readFileSync(mapPath, 'utf8').replace(/\r\n/g, '\n').split('\n');
  const rows = [];
  let inTable = false;

  for (const line of lines) {
    if (/^##\s+Routing table/i.test(line)) {
      inTable = true;
      continue;
    }
    if (inTable && /^##\s+/.test(line)) break;
    if (!inTable || !line.trim().startsWith('|')) continue;
    const cols = splitMdRow(line);
    if (cols.length < 6) continue;
    if (/^Skill$/i.test(cols[0]) || /^:?-+:?$/.test(cols[0])) continue;
    const rawSkill = extractBackticks(cols[0])[0] || '';
    if (!rawSkill.startsWith('/')) continue;
    const skill = rawSkill.replace(/^\//, '');
    const domain = cols[1];
    const owner = extractBackticks(cols[2])[0] || cols[2];
    const consultedBy = extractBackticks(cols[3]);
    const dispatchedBy = extractBackticks(cols[4]).map((s) => s.replace(/^\//, ''));
    const tier = cols[5];
    rows.push({
      skill,
      domain,
      owner,
      consultedBy,
      dispatchedBy,
      tier,
      raw: line.trim().replace(/^\|/, '').replace(/\|$/, '').trim(),
    });
  }
  return rows;
}

function buildRulesCatalog() {
  const rulesDir = path.join(PLUGIN_ROOT, 'studio', 'rules');
  const rules = [];
  for (const f of fs.readdirSync(rulesDir).filter((x) => x.endsWith('.md')).sort()) {
    const full = path.join(rulesDir, f);
    const txt = fs.readFileSync(full, 'utf8').replace(/\r\n/g, '\n');
    const fm = parseFrontmatter(txt);
    const titleMatch = txt.match(/^#\s+(.+)$/m);
    const globs = Array.isArray(fm.paths) ? fm.paths : fm.paths ? [String(fm.paths)] : [];
    rules.push({
      name: f.replace(/\.md$/, ''),
      title: titleMatch ? titleMatch[1].trim() : f.replace(/\.md$/, ''),
      path: `studio/rules/${f}`,
      bytes: fs.statSync(full).size,
      globs,
    });
  }
  return rules;
}

function buildAgentsCatalog(workflows, mcpChannels) {
  const agentsDir = path.join(PLUGIN_ROOT, 'agents');
  const agents = [];

  for (const f of fs.readdirSync(agentsDir).filter((x) => x.endsWith('.md')).sort()) {
    const name = f.replace(/\.md$/, '');
    const full = path.join(agentsDir, f);
    const txt = fs.readFileSync(full, 'utf8').replace(/\r\n/g, '\n');
    const fm = parseFrontmatter(txt);
    const tools = Array.isArray(fm.tools) ? fm.tools : fm.tools ? [String(fm.tools)] : [];

    // Extract skills from frontmatter (if any) + ## Unreal Knowledge Skills table
    const skillSet = new Set(Array.isArray(fm.skills) ? fm.skills : []);
    const uksMatch = txt.match(/##\s+Unreal Knowledge Skills[\s\S]*?(?=\n##\s+|$)/);
    if (uksMatch) {
      const re = /`\/([a-z0-9-]+)`/g;
      let m;
      while ((m = re.exec(uksMatch[0])) !== null) {
        skillSet.add(m[1]);
      }
    }

    const ownedCommands = workflows
      .filter((w) => w.owner === name)
      .map((w) => `/${w.command}`)
      .sort();
    const routedCommands = workflows
      .filter((w) => w.owner !== name && w.agents.includes(name))
      .map((w) => `/${w.command}`)
      .sort();
    const channels = mcpChannels
      .filter((c) => c.agents.includes(name))
      .map((c) => c.channel)
      .sort();

    agents.push({
      name,
      description: String(fm.description || ''),
      path: `agents/${f}`,
      tools,
      skills: Array.from(skillSet).sort(),
      ownedCommands,
      routedCommands,
      mcpChannels: channels,
    });
  }
  return agents;
}

function buildAnimlocoCatalog() {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const toolsetsDir = path.join(
    PLUGIN_ROOT,
    'tools',
    'unreal-plugins',
    'AnimLoco',
    'Content',
    'Python',
    'animloco',
    'toolsets',
  );
  const pyCode = [
    'import ast, json, pathlib, sys',
    'root = pathlib.Path(sys.argv[1])',
    'tdir = pathlib.Path(sys.argv[2])',
    'def is_tool_call_decorator(dec):',
    '    target = dec.func if isinstance(dec, ast.Call) else dec',
    '    if isinstance(target, ast.Attribute) and target.attr == "tool_call":',
    '        return True',
    '    if isinstance(target, ast.Name) and target.id == "tool_call":',
    '        return True',
    '    return False',
    'def first_line(doc):',
    '    if not doc:',
    '        return ""',
    '    for line in doc.splitlines():',
    '        s = line.strip()',
    '        if s:',
    '            return s',
    '    return ""',
    '# Collect classes explicitly passed to Registration([...]) in __init__.py if present',
    'registered = []',
    'init_file = tdir / "__init__.py"',
    'if init_file.exists():',
    '    init_tree = ast.parse(init_file.read_text(encoding="utf-8-sig"))',
    '    for node in ast.walk(init_tree):',
    '        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Registration":',
    '            if node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):',
    '                for elt in node.args[0].elts:',
    '                    if isinstance(elt, ast.Name):',
    '                        registered.append(elt.id)',
    'registered_set = set(registered)',
    'toolsets = []',
    'all_classes = set()',
    'global_names = set()',
    'total_decorators = 0',
    'unique_per_module_sum = 0',
    'for fp in sorted(tdir.glob("*_toolset.py")):',
    '    src = fp.read_text(encoding="utf-8-sig")',
    '    tree = ast.parse(src, filename=str(fp))',
    '    mod_doc = first_line(ast.get_docstring(tree))',
    '    mod_classes = []',
    '    mod_tools = []',
    '    mod_names = set()',
    '    for node in tree.body:',
    '        if not isinstance(node, ast.ClassDef):',
    '            continue',
    '        cls_tools = []',
    '        for item in node.body:',
    '            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):',
    '                continue',
    '            if not any(is_tool_call_decorator(d) for d in item.decorator_list):',
    '                continue',
    '            args = [a.arg for a in item.args.args if a.arg not in ("self", "cls")]',
    '            args += [a.arg for a in item.args.kwonlyargs]',
    '            cls_tools.append({',
    '                "className": node.name,',
    '                "name": item.name,',
    '                "qualifiedName": f"{node.name}.{item.name}",',
    '                "args": args,',
    '                "summary": first_line(ast.get_docstring(item)),',
    '                "decorated": True,',
    '            })',
    '            mod_names.add(item.name)',
    '            global_names.add(item.name)',
    '        # Include every class that owns @tool_call methods (handles AnimLocoCleanRoomTools with no base class!)',
    '        if cls_tools or node.name in registered_set:',
    '            mod_classes.append(node.name)',
    '            all_classes.add(node.name)',
    '            mod_tools.extend(cls_tools)',
    '    total_decorators += len(mod_tools)',
    '    unique_per_module_sum += len(mod_names)',
    '    rel = fp.relative_to(root).as_posix()',
    '    toolsets.append({',
    '        "module": fp.stem,',
    '        "file": rel,',
    '        "summary": mod_doc,',
    '        "classes": mod_classes,',
    '        "toolCount": len(mod_tools),',
    '        "uniqueToolCount": len(mod_names),',
    '        "tools": mod_tools,',
    '    })',
    'out = {',
    '    "schemaVersion": 2,',
    '    "toolsetCount": len(toolsets),',
    '    "toolsetClassCount": len(all_classes),',
    '    "totalTools": total_decorators,',
    '    "decoratorCount": total_decorators,',
    '    "uniquePerModuleCount": unique_per_module_sum,',
    '    "uniqueGlobalCount": len(global_names),',
    '    "registeredClasses": registered,',
    '    "toolsets": toolsets,',
    '}',
    'print(json.dumps(out, ensure_ascii=False))',
  ].join('\n');

  const res = spawnSync(py, ['-c', pyCode, PLUGIN_ROOT, toolsetsDir], {
    encoding: 'utf8',
    maxBuffer: 8 * 1024 * 1024,
  });
  if (res.status !== 0) {
    throw new Error(`Python AST extraction for animloco-tools.json failed: ${res.stderr || res.stdout}`);
  }
  return JSON.parse(res.stdout);
}

function buildVibeueSkillsCatalog() {
  const vibeDir = path.join(PLUGIN_ROOT, 'tools', 'unreal-plugins', 'VibeUE', 'Content', 'Skills');
  if (!fs.existsSync(vibeDir)) return [];
  return fs
    .readdirSync(vibeDir, { withFileTypes: true })
    .filter((e) => e.isDirectory())
    .map((e) => e.name)
    .sort();
}

function writeJson(outDir, filename, data) {
  const full = path.join(outDir, filename);
  fs.writeFileSync(full, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
}

function main() {
  const { outDir } = parseArgs(process.argv.slice(2));
  fs.mkdirSync(outDir, { recursive: true });

  const skills = buildSkillsCatalog();
  const { workflows, mcpChannels } = buildWorkflowsAndChannels();
  const ueSkillMap = buildUeSkillMap();
  const rules = buildRulesCatalog();
  const agents = buildAgentsCatalog(workflows, mcpChannels);
  const animloco = buildAnimlocoCatalog();
  const vibeueSkills = buildVibeueSkillsCatalog();

  writeJson(outDir, 'skills.json', skills);
  writeJson(outDir, 'agents.json', agents);
  writeJson(outDir, 'animloco-tools.json', animloco);
  writeJson(outDir, 'rules.json', rules);
  writeJson(outDir, 'workflows.json', workflows);
  writeJson(outDir, 'ue-skill-map.json', ueSkillMap);
  writeJson(outDir, 'mcp-channels.json', mcpChannels);
  writeJson(outDir, 'vibeue-skills.json', vibeueSkills);

  console.log(`Generated 8 catalogs in ${outDir}:`);
  console.log(`  - skills.json: ${skills.length} skills`);
  console.log(`  - agents.json: ${agents.length} agents`);
  console.log(
    `  - animloco-tools.json: ${animloco.toolsetCount} modules, ${animloco.toolsetClassCount} classes, ${animloco.decoratorCount} decorators (${animloco.uniquePerModuleCount} per-module unique, ${animloco.uniqueGlobalCount} global unique)`,
  );
  console.log(`  - rules.json: ${rules.length} rules`);
  console.log(`  - workflows.json: ${workflows.length} workflows`);
  console.log(`  - ue-skill-map.json: ${ueSkillMap.length} entries`);
  console.log(`  - mcp-channels.json: ${mcpChannels.length} channels`);
  console.log(`  - vibeue-skills.json: ${vibeueSkills.length} skills`);
}

main();

/**
 * Zero-dependency YAML subset parser, config layering, validation, rigor
 * expansion, and code-root resolver for AGY UE Studio.
 *
 * Uses studio/config-schema.json as the single source of truth shared with shell helpers.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(__dirname, '..', '..');
const SCHEMA_PATH = path.join(PLUGIN_ROOT, 'studio', 'config-schema.json');

let _cachedSchema = null;

export function loadConfigSchema() {
  if (_cachedSchema) return _cachedSchema;
  _cachedSchema = JSON.parse(fs.readFileSync(SCHEMA_PATH, 'utf8'));
  return _cachedSchema;
}

const BLOCK_SCALAR_RE = /^[|>][-+0-9]*\s*(#.*)?$/;
const KEY_LINE_RE = /^([^:#\s][^:]*?)\s*:\s*(.*)$/;
const TEST_TYPES = ['logic', 'integration', 'visual', 'ui', 'config'];

function stripBom(text) {
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

function blockIndent(stripped, indent) {
  let rest = stripped;
  let baseIndent = indent;
  if (rest === '-' || rest.startsWith('- ')) {
    const afterDash = rest.slice(1);
    const trimmed = afterDash.replace(/^ +/, '');
    if (BLOCK_SCALAR_RE.test(trimmed)) return baseIndent;
    baseIndent += rest.length - trimmed.length;
    rest = trimmed;
  }
  const m = rest.match(KEY_LINE_RE);
  if (m && BLOCK_SCALAR_RE.test(m[2].trim())) return baseIndent;
  return null;
}

function unquoteScalar(raw) {
  const value = raw.trim();
  if (!value || value.startsWith('#')) return '';
  if (value[0] === '"' || value[0] === "'") {
    const quote = value[0];
    const end = value.indexOf(quote, 1);
    return end >= 0 ? value.slice(1, end) : value.slice(1);
  }
  const hashPos = value.indexOf(' #');
  return hashPos >= 0 ? value.slice(0, hashPos).trim() : value;
}

function parseInlineArray(raw) {
  const parts = [];
  let buf = '';
  let quote = null;
  for (let i = 1; i < raw.length; i += 1) {
    const ch = raw[i];
    if (quote !== null) {
      if (ch === quote) quote = null;
      else buf += ch;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === ']') {
      break;
    } else if (ch === ',') {
      if (buf.trim()) parts.push(buf.trim());
      buf = '';
    } else {
      buf += ch;
    }
  }
  if (buf.trim()) parts.push(buf.trim());
  return parts.filter((p) => p !== '');
}

/**
 * Parse the project.yaml subset into a nested object plus validation metadata
 * (tab-indented lines, duplicate keys, and scalar leaf line numbers).
 */
export function parseYamlSubset(text) {
  const lines = stripBom(String(text || '')).replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
  const root = {};
  const stack = [{ indent: -1, node: root, prefix: '' }];
  const leaves = [];
  const tabLines = [];

  let block = null;
  for (let i = 0; i < lines.length; i += 1) {
    const lineNum = i + 1;
    const line = lines[i];
    const strippedTabs = line.replace(/^[ \t]+/, '');
    if (!strippedTabs || strippedTabs.startsWith('#')) continue;

    const stripped = line.replace(/^ +/, '');
    const indent = line.length - stripped.length;

    if (block !== null) {
      if (indent > block) continue;
      block = null;
    }

    const lead = line.slice(0, line.length - strippedTabs.length);
    if (lead.includes('\t')) {
      tabLines.push(lineNum);
    }

    while (stack.length > 0 && stack[stack.length - 1].indent >= indent) {
      stack.pop();
    }
    if (stack.length === 0) break;

    const frame = stack[stack.length - 1];
    const parent = frame.node;
    block = blockIndent(stripped, indent);

    const m = stripped.match(KEY_LINE_RE);
    if (!m) continue;

    const key = m[1].trim();
    const rawVal = m[2].trim();
    const fullKey = frame.prefix ? `${frame.prefix}.${key}` : key;

    if (rawVal.startsWith('[')) {
      const arr = parseInlineArray(rawVal);
      parent[key] = arr;
      leaves.push({ key: fullKey, value: arr, line: lineNum, kind: 'array' });
      continue;
    }

    const scalar = unquoteScalar(rawVal);
    if (scalar === '' && (!rawVal || rawVal.startsWith('#'))) {
      // Peek ahead to distinguish block-dash list vs nested mapping.
      let j = i + 1;
      const items = [];
      let pblock = null;
      while (j < lines.length) {
        const pl = lines[j];
        const pstrippedTabs = pl.replace(/^[ \t]+/, '');
        if (!pstrippedTabs || pstrippedTabs.startsWith('#')) {
          j += 1;
          continue;
        }
        const pstripped = pl.replace(/^ +/, '');
        const pindent = pl.length - pstripped.length;
        if (pblock !== null) {
          if (pindent > pblock) {
            j += 1;
            continue;
          }
          pblock = null;
        }
        if (pindent <= indent) break;
        if (pstripped.startsWith('- ')) {
          pblock = blockIndent(pstripped, pindent);
          let item = pstripped.slice(2).trim();
          if (
            (item.startsWith('"') && item.endsWith('"') && item.length >= 2) ||
            (item.startsWith("'") && item.endsWith("'") && item.length >= 2)
          ) {
            item = item.slice(1, -1);
          } else {
            const hp = item.indexOf(' #');
            if (hp >= 0) item = item.slice(0, hp).trim();
          }
          items.push(item);
          j += 1;
          continue;
        }
        break;
      }
      if (items.length > 0) {
        parent[key] = items;
        leaves.push({ key: fullKey, value: items, line: lineNum, kind: 'array' });
        i = j - 1;
        continue;
      }
      // Empty value opens (or merges into) a mapping.
      const existing = parent[key];
      const nextMap =
        existing && typeof existing === 'object' && !Array.isArray(existing) ? existing : {};
      parent[key] = nextMap;
      stack.push({ indent, node: nextMap, prefix: fullKey });
    } else {
      parent[key] = scalar;
      leaves.push({ key: fullKey, value: scalar, line: lineNum, kind: 'scalar' });
    }
  }

  const duplicateKeys = findRepeatedKeys(lines);
  return { data: root, leaves, tabLines, duplicateKeys };
}

function findRepeatedKeys(lines) {
  const rows = [];
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const stripped = line.replace(/^ +/, '');
    if (!stripped.trim() || stripped.trimStart().startsWith('#')) continue;
    rows.push({ line: i + 1, indent: line.length - stripped.length, stripped });
  }

  const seen = new Map();
  const stack = [{ indent: -1, path: '', kind: 'map' }];
  const itemCounts = new Map();
  let block = null;

  for (let i = 0; i < rows.length; i += 1) {
    let { line, indent, stripped } = rows[i];
    if (block !== null) {
      if (indent > block) continue;
      block = null;
    }

    let key;
    let value;
    let fullPath;

    if (stripped === '-' || stripped.startsWith('- ')) {
      while (
        stack.length > 1 &&
        (stack[stack.length - 1].indent > indent ||
          (stack[stack.length - 1].indent === indent && stack[stack.length - 1].kind === 'item'))
      ) {
        stack.pop();
      }
      const owner = stack[stack.length - 1].path;
      const nextIdx = (itemCounts.get(owner) || 0) + 1;
      itemCounts.set(owner, nextIdx);
      const itemPath = `${owner}[${nextIdx}]`;
      stack.push({ indent, path: itemPath, kind: 'item' });

      const rest = stripped.slice(1).replace(/^ +/, '');
      const keyIndent = indent + (stripped.length - rest.length);
      if (!rest || rest[0] === '"' || rest[0] === "'" || rest.startsWith('#')) continue;
      if (BLOCK_SCALAR_RE.test(rest)) {
        block = indent;
        continue;
      }
      const m = rest.match(KEY_LINE_RE);
      if (!m) continue;
      key = m[1].trim();
      value = m[2].trim();
      indent = keyIndent;
      fullPath = `${itemPath}.${key}`;
    } else {
      while (stack.length > 1 && stack[stack.length - 1].indent >= indent) {
        stack.pop();
      }
      const m = stripped.match(KEY_LINE_RE);
      if (!m) continue;
      key = m[1].trim();
      value = m[2].trim();
      const parentPath = stack[stack.length - 1].path;
      fullPath = parentPath ? `${parentPath}.${key}` : key;
    }

    let kind = 'value';
    if (value === '' || value.startsWith('#')) {
      const nxt = rows[i + 1];
      if (nxt && nxt.indent >= indent && (nxt.stripped === '-' || nxt.stripped.startsWith('- '))) {
        kind = 'list';
      } else {
        kind = 'map';
      }
      stack.push({ indent, path: fullPath, kind });
    } else if (BLOCK_SCALAR_RE.test(value)) {
      block = indent;
    }

    if (!seen.has(fullPath)) seen.set(fullPath, []);
    seen.get(fullPath).push({ line, kind });
  }

  const dups = [];
  for (const [p, occ] of seen.entries()) {
    if (occ.length > 1) {
      dups.push({ path: p, occurrences: occ });
    }
  }
  return dups;
}

function readParsedFile(filePath) {
  if (!filePath || !fs.existsSync(filePath)) return null;
  try {
    const text = fs.readFileSync(filePath, 'utf8');
    return parseYamlSubset(text);
  } catch {
    return null;
  }
}

function lookupPath(data, dottedKey) {
  if (!data || !dottedKey) return undefined;
  const parts = String(dottedKey).split('.');
  let cur = data;
  for (const part of parts) {
    if (cur && typeof cur === 'object' && !Array.isArray(cur) && Object.prototype.hasOwnProperty.call(cur, part)) {
      cur = cur[part];
    } else {
      return undefined;
    }
  }
  return cur;
}

/**
 * Precedence matches studio config resolution contract (never walks upward):
 *   1. explicitDir (if provided)
 *   2. cwd if it holds project.yaml or project.local.yaml
 *   3. process.env.AGY_PROJECT_DIR if it holds project.yaml
 *   4. cwd
 */
export function resolveProjectRoot(explicitDir = null) {
  if (explicitDir) return path.resolve(explicitDir);
  const cwd = process.cwd();
  if (
    fs.existsSync(path.join(cwd, 'project.yaml')) ||
    fs.existsSync(path.join(cwd, 'project.local.yaml'))
  ) {
    return cwd;
  }
  const envDir = process.env.AGY_PROJECT_DIR;
  if (envDir && fs.existsSync(path.join(envDir, 'project.yaml'))) {
    return path.resolve(envDir);
  }
  return cwd;
}

export function getYamlKey(filePath, dottedKey) {
  const parsed = readParsedFile(filePath);
  if (!parsed) return '';
  const val = lookupPath(parsed.data, dottedKey);
  if (val === undefined || val === null || typeof val === 'object') return '';
  return String(val);
}

export function getYamlArray(filePath, dottedKey) {
  const parsed = readParsedFile(filePath);
  if (!parsed) return [];
  const val = lookupPath(parsed.data, dottedKey);
  return Array.isArray(val) ? val.map((x) => String(x)) : [];
}

export function getYamlChildKeys(filePath, dottedKey) {
  const parsed = readParsedFile(filePath);
  if (!parsed) return [];
  const val = lookupPath(parsed.data, dottedKey);
  if (!val || typeof val !== 'object' || Array.isArray(val)) return [];
  return Object.keys(val);
}

export function isLocallyOverridable(dottedKey) {
  const schema = loadConfigSchema();
  return schema.locallyOverridable.includes(String(dottedKey || ''));
}

export function isLocalExempt(dottedKey) {
  const key = String(dottedKey || '');
  const schema = loadConfigSchema();
  if ((schema.localExemptExact || []).includes(key)) return true;
  return (schema.localExemptPrefixes || []).some((prefix) => key.startsWith(prefix));
}

export function validateEnumValue(dottedKey, value) {
  const key = String(dottedKey || '');
  const val = String(value ?? '');
  const schema = loadConfigSchema();
  if (!key) return { ok: true };

  if (Object.prototype.hasOwnProperty.call(schema.scalarBackCompatEnums || {}, key)) {
    const allowed = schema.scalarBackCompatEnums[key];
    if (!allowed.includes(val)) {
      return {
        ok: false,
        key,
        value: val,
        allowed,
        message: `Invalid value '${val}' for '${key}'. Allowed: ${allowed.join('|')}`,
      };
    }
    return { ok: true };
  }

  if (Object.prototype.hasOwnProperty.call(schema.enums, key)) {
    const allowed = schema.enums[key];
    if (!allowed.includes(val)) {
      return {
        ok: false,
        key,
        value: val,
        allowed,
        message: `Invalid value '${val}' for '${key}'. Allowed: ${allowed.join('|')}`,
      };
    }
  }
  return { ok: true };
}

function collectLocalLeafPaths(node, prefix = '', out = []) {
  for (const [k, v] of Object.entries(node)) {
    const dotted = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length > 0) {
      collectLocalLeafPaths(v, dotted, out);
    } else {
      out.push(dotted);
    }
  }
  return out;
}

export function validateYamlContent(text, { fileLabel = 'project.yaml', isLocal = false } = {}) {
  const schema = loadConfigSchema();
  const parsed = parseYamlSubset(text);
  const errors = [];
  const enumErrors = [];
  const notLocalKeys = [];

  if (parsed.tabLines.length > 0) {
    const shown = parsed.tabLines.slice(0, 5).join(', ');
    const more = parsed.tabLines.length > 5 ? ` (and ${parsed.tabLines.length - 5} more)` : '';
    errors.push(
      `${fileLabel} line ${shown}${more}: indented with a TAB. YAML forbids tabs for indentation; replace leading tabs with spaces.`,
    );
  }

  for (const dup of parsed.duplicateKeys) {
    const linesStr = dup.occurrences.map((o) => o.line).join(', ');
    const allMaps = dup.occurrences.every((o) => o.kind === 'map');
    errors.push(
      allMaps
        ? `${fileLabel}: duplicate key \`${dup.path}\` (lines ${linesStr}): combine into one block.`
        : `${fileLabel}: duplicate key \`${dup.path}\` (lines ${linesStr}): only the last one is used.`,
    );
  }

  for (const [enumKey, allowed] of Object.entries(schema.enums)) {
    const val = lookupPath(parsed.data, enumKey);
    if (val === undefined || val === null || typeof val === 'object' || String(val) === '') continue;
    const strVal = String(val);
    if (!allowed.includes(strVal)) {
      const leaf = parsed.leaves.find((l) => l.key === enumKey);
      const err = {
        file: fileLabel,
        key: enumKey,
        value: strVal,
        allowed,
        line: leaf ? leaf.line : null,
        message: `${fileLabel}${leaf ? ` line ${leaf.line}` : ''}: ${enumKey}: '${strVal}' is not a valid value (expected: ${allowed.join('|')})`,
      };
      enumErrors.push(err);
      errors.push(err.message);
    }
  }

  // Back-compat scalar testing.strict
  const tsVal = lookupPath(parsed.data, 'testing.strict');
  if (typeof tsVal === 'string' && tsVal !== '') {
    const check = validateEnumValue('testing.strict', tsVal);
    if (!check.ok) {
      const leaf = parsed.leaves.find((l) => l.key === 'testing.strict');
      const err = {
        file: fileLabel,
        key: 'testing.strict',
        value: tsVal,
        allowed: check.allowed,
        line: leaf ? leaf.line : null,
        message: `${fileLabel}${leaf ? ` line ${leaf.line}` : ''}: testing.strict: '${tsVal}' is not a valid value (expected: true|false)`,
      };
      enumErrors.push(err);
      errors.push(err.message);
    }
  }

  if (isLocal) {
    const leafPaths = collectLocalLeafPaths(parsed.data);
    for (const dotted of leafPaths) {
      if (!isLocallyOverridable(dotted) && !isLocalExempt(dotted)) {
        const leaf = parsed.leaves.find((l) => l.key === dotted);
        notLocalKeys.push({
          file: fileLabel,
          key: dotted,
          line: leaf ? leaf.line : null,
          message: `${fileLabel}: \`${dotted}\` is not locally overridable — ignored, not applied. Move it to project.yaml or delete it.`,
        });
      }
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    tabLines: parsed.tabLines,
    duplicateKeys: parsed.duplicateKeys,
    enumErrors,
    notLocalKeys,
    leaves: parsed.leaves,
    data: parsed.data,
  };
}

export function validateYamlFile(filePath, options = {}) {
  if (!filePath || !fs.existsSync(filePath)) {
    return {
      ok: true,
      errors: [],
      tabLines: [],
      duplicateKeys: [],
      enumErrors: [],
      notLocalKeys: [],
      leaves: [],
      data: {},
    };
  }
  const text = fs.readFileSync(filePath, 'utf8');
  return validateYamlContent(text, {
    fileLabel: options.fileLabel || path.basename(filePath),
    isLocal: Boolean(options.isLocal),
  });
}

export function validateProjectConfig(explicitDir = null) {
  const projectRoot = resolveProjectRoot(explicitDir);
  const basePath = path.join(projectRoot, 'project.yaml');
  const localPath = path.join(projectRoot, 'project.local.yaml');
  const hasProjectYaml = fs.existsSync(basePath);
  const hasLocalYaml = fs.existsSync(localPath);

  const errors = [];
  const warnings = [];
  const notes = [];
  const files = {};

  if (!hasProjectYaml) {
    notes.push('project.yaml absent — defaults in use');
  } else if (fs.statSync(basePath).size === 0) {
    warnings.push('project.yaml is EMPTY — defaults in use');
    notes.push('project.yaml is EMPTY — defaults in use');
  }

  if (hasLocalYaml && !hasProjectYaml) {
    const msg =
      'project.local.yaml exists but project.yaml is missing — run /start to create one. Local overrides require a base.';
    errors.push(msg);
    notes.push(msg);
  }

  if (hasProjectYaml) {
    const res = validateYamlFile(basePath, { fileLabel: 'project.yaml', isLocal: false });
    files['project.yaml'] = res;
    errors.push(...res.errors);
    for (const e of res.enumErrors) {
      notes.push(`${e.key}: '${e.value}' is not valid — ignored, chain continued`);
    }
    for (const d of res.duplicateKeys) {
      notes.push(`duplicate key \`${d.path}\` (lines ${d.occurrences.map((o) => o.line).join(', ')})`);
    }
  }

  if (hasLocalYaml) {
    const res = validateYamlFile(localPath, { fileLabel: 'project.local.yaml', isLocal: true });
    files['project.local.yaml'] = res;
    errors.push(...res.errors);
    for (const nl of res.notLocalKeys) {
      warnings.push(nl.message);
    }
    if (res.notLocalKeys.length > 0) {
      notes.push(
        `local: not locally overridable, ignored — ${res.notLocalKeys.map((x) => x.key).join(', ')}`,
      );
    }
  }

  return {
    ok: errors.length === 0,
    projectRoot,
    hasProjectYaml,
    hasLocalYaml,
    errors,
    warnings,
    notes,
    files,
  };
}

export function getEffectiveYamlKey(dottedKey, explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  const localPath = path.join(root, 'project.local.yaml');
  const basePath = path.join(root, 'project.yaml');
  if (fs.existsSync(localPath)) {
    const v = getYamlKey(localPath, dottedKey);
    if (v !== '') return v;
  }
  if (fs.existsSync(basePath)) {
    return getYamlKey(basePath, dottedKey);
  }
  return '';
}

export function getEffectiveYamlArray(dottedKey, explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  const localPath = path.join(root, 'project.local.yaml');
  const basePath = path.join(root, 'project.yaml');
  if (fs.existsSync(localPath)) {
    const arr = getYamlArray(localPath, dottedKey);
    if (arr.length > 0) return arr;
  }
  if (fs.existsSync(basePath)) {
    return getYamlArray(basePath, dottedKey);
  }
  return [];
}

function readLegacyKey(dottedKey, projectRoot) {
  const schema = loadConfigSchema();
  const rel = schema.legacyFiles?.[dottedKey];
  if (!rel) return { value: '', file: '' };
  const full = path.join(projectRoot, rel);
  if (!fs.existsSync(full)) return { value: '', file: '' };
  try {
    const lines = fs.readFileSync(full, 'utf8').replace(/\r/g, '').split('\n');
    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed) return { value: trimmed, file: rel };
    }
  } catch {
    // ignore unreadable legacy file
  }
  return { value: '', file: '' };
}

function getEffectiveRigorLevel(projectRoot) {
  const schema = loadConfigSchema();
  const basePath = path.join(projectRoot, 'project.yaml');
  let level = fs.existsSync(basePath) ? getYamlKey(basePath, 'modes.rigor') : '';
  if (level && !validateEnumValue('modes.rigor', level).ok) level = '';
  if (!level) level = schema.defaults['modes.rigor'] || 'minimal';
  return level;
}

/**
 * Resolve one setting through the full precedence chain:
 *   project.local.yaml (if whitelisted) -> project.yaml -> legacy mirror
 *   -> rigor expansion -> terminal default -> unset.
 */
export function resolveSetting(dottedKey, explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  const schema = loadConfigSchema();
  const key = String(dottedKey || '');
  if (!key) return { key, value: '', source: 'unset' };

  const localPath = path.join(root, 'project.local.yaml');
  const basePath = path.join(root, 'project.yaml');

  if (isLocallyOverridable(key) && fs.existsSync(localPath)) {
    const val = getYamlKey(localPath, key);
    if (val !== '' && validateEnumValue(key, val).ok) {
      return { key, value: val, source: 'project.local.yaml' };
    }
  }

  if (fs.existsSync(basePath)) {
    const val = getYamlKey(basePath, key);
    if (val !== '' && validateEnumValue(key, val).ok) {
      return { key, value: val, source: 'project.yaml' };
    }
  }

  const leg = readLegacyKey(key, root);
  if (leg.value !== '' && validateEnumValue(key, leg.value).ok) {
    return { key, value: leg.value, source: leg.file };
  }

  if (key !== 'modes.rigor') {
    const level = getEffectiveRigorLevel(root);
    const preset = schema.rigorPresets?.[level];
    if (preset && Object.prototype.hasOwnProperty.call(preset, key)) {
      return { key, value: preset[key], source: `rigor:${level}` };
    }
  }

  if (Object.prototype.hasOwnProperty.call(schema.defaults || {}, key)) {
    return { key, value: String(schema.defaults[key]), source: 'default' };
  }

  return { key, value: '', source: 'unset' };
}

export function sessionStateEnabled(explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  for (const fname of ['project.local.yaml', 'project.yaml']) {
    const fp = path.join(root, fname);
    if (!fs.existsSync(fp)) continue;
    const v = getYamlKey(fp, 'features.session_state').trim();
    if (v) return v !== 'off';
  }
  return true;
}

export function readGuardSettings(explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  const schema = loadConfigSchema();
  const defKb = Number(schema.featureDefaults?.['features.read_guard_kb'] || 40);
  let enabled = true;
  let thresholdKb = defKb;

  for (const fname of ['project.local.yaml', 'project.yaml']) {
    const fp = path.join(root, fname);
    if (!fs.existsSync(fp)) continue;
    const val = getYamlKey(fp, 'features.read_guard').trim().toLowerCase();
    if (val === 'off' || val === 'false') {
      enabled = false;
      break;
    }
    if (val === 'on' || val === 'true') {
      enabled = true;
      break;
    }
  }

  for (const fname of ['project.local.yaml', 'project.yaml']) {
    const fp = path.join(root, fname);
    if (!fs.existsSync(fp)) continue;
    const rawKb = getYamlKey(fp, 'features.read_guard_kb').trim();
    if (rawKb) {
      const parsed = Number(rawKb);
      if (Number.isFinite(parsed) && parsed > 0) {
        thresholdKb = parsed;
      }
      break;
    }
  }

  return {
    enabled,
    thresholdKb,
    thresholdBytes: Math.round(thresholdKb * 1024),
  };
}

export function isAlwaysAskCategory(category, explicitDir = null) {
  if (!category) return false;
  const schema = loadConfigSchema();
  const configured = getEffectiveYamlArray('modes.automation_always_ask', explicitDir);
  const list = configured.length > 0 ? configured : schema.alwaysAskDefault || [];
  return list.includes(String(category));
}

function readTechPrefsField(label, projectRoot) {
  const schema = loadConfigSchema();
  const rel = schema.legacyTechnicalPreferencesPath || 'studio/docs/technical-preferences.md';
  const full = path.join(projectRoot, rel);
  if (!fs.existsSync(full)) return '';
  try {
    const lines = fs.readFileSync(full, 'utf8').replace(/\r/g, '').split('\n');
    const re = new RegExp(`^\\s*[-*]?\\s*\\*{0,2}${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\*{0,2}\\s*:\\s*(.*)$`, 'i');
    for (const line of lines) {
      const m = line.match(re);
      if (!m) continue;
      const val = m[1].replace(/\*/g, '').trim();
      if (!val || /TO BE CONFIGURED/i.test(val) || val.startsWith('[')) return '';
      return val;
    }
  } catch {
    // ignore
  }
  return '';
}

function normalizeNull(val) {
  const s = String(val ?? '').trim();
  if (s === 'null' || s === 'Null' || s === 'NULL' || s === '~') return '';
  return s;
}

export function resolveCodeRoot(explicitDir = null) {
  const root = resolveProjectRoot(explicitDir);
  const schema = loadConfigSchema();
  let engineName = '';
  let source = '';

  const basePath = path.join(root, 'project.yaml');
  if (fs.existsSync(basePath)) {
    const v = getYamlKey(basePath, 'engine.name');
    if (v) {
      engineName = v;
      source = 'engine.name';
    }
  }
  if (!engineName) {
    const tp = readTechPrefsField('Engine', root);
    if (tp) {
      engineName = tp.split(/\s+/)[0];
      source = schema.legacyTechnicalPreferencesPath || 'studio/docs/technical-preferences.md';
    }
  }

  let codeRoot = '';
  if (engineName.toLowerCase().startsWith('unreal')) {
    codeRoot = 'Source';
  } else if (fs.existsSync(path.join(root, 'Source')) && fs.statSync(path.join(root, 'Source')).isDirectory()) {
    codeRoot = 'Source';
    source = 'detected';
  } else {
    try {
      const hasUproject = fs.readdirSync(root).some((f) => f.endsWith('.uproject'));
      if (hasUproject) {
        codeRoot = 'Source';
        source = 'detected';
      }
    } catch {
      // ignore
    }
  }

  return { codeRoot, source: codeRoot ? source : 'unset' };
}

const KEY_LABEL_TO_PATH = {
  rigor: 'modes.rigor',
  review_mode: 'modes.review_mode',
  automation: 'modes.automation',
  workflow: 'modes.workflow',
  'docs.density': 'docs.density',
  story_granularity: 'modes.story_granularity',
  'qa.level': 'qa.level',
  'team.size': 'team.size',
  stage: 'project.stage',
  'project.stage': 'project.stage',
  'performance.enforce': 'performance.enforce',
  cert_tier: 'platform.cert_tier',
  'platform.cert_tier': 'platform.cert_tier',
};

/**
 * Resolve multiple config keys and optional derived blocks cleanly.
 * Returns { projectRoot, values, sources, notes, lines }.
 */
export function resolveConfig({ projectRoot: explicitDir = null, keys = null, system = null } = {}) {
  const projectRoot = resolveProjectRoot(explicitDir);
  const schema = loadConfigSchema();
  const basePath = path.join(projectRoot, 'project.yaml');
  const localPath = path.join(projectRoot, 'project.local.yaml');
  const validation = validateProjectConfig(projectRoot);
  const wantSet = Array.isArray(keys) && keys.length > 0 ? new Set(keys.map((k) => k.trim()).filter(Boolean)) : null;
  const want = (label) => !wantSet || wantSet.has(label);
  const wantNamed = (label) => Boolean(wantSet && wantSet.has(label));

  const values = {};
  const sources = {};
  const notes = [...validation.notes];

  const standardLabels = [
    ['rigor', 'modes.rigor'],
    ['review_mode', 'modes.review_mode'],
    ['automation', 'modes.automation'],
    ['workflow', 'modes.workflow'],
    ['docs.density', 'docs.density'],
    ['story_granularity', 'modes.story_granularity'],
    ['qa.level', 'qa.level'],
    ['team.size', 'team.size'],
    ['project.stage', 'project.stage'],
    ['performance.enforce', 'performance.enforce'],
  ];

  for (const [label, dotted] of standardLabels) {
    const aliases = [label, dotted];
    if (label === 'project.stage') aliases.push('stage');
    if (wantSet && !aliases.some((a) => wantSet.has(a))) continue;
    const outKey = wantSet && wantSet.has(dotted) && !wantSet.has(label) ? dotted : label;
    const res = resolveSetting(dotted, projectRoot);
    values[outKey] = res.value;
    sources[outKey] = res.source;
  }

  if (want('automation_always_ask')) {
    const arr = getEffectiveYamlArray('modes.automation_always_ask', projectRoot);
    if (arr.length > 0) {
      values.automation_always_ask = arr.join(',');
      sources.automation_always_ask = 'configured';
    } else {
      values.automation_always_ask = (schema.alwaysAskDefault || []).join(',');
      sources.automation_always_ask = 'default';
    }
  }

  if (want('engine')) {
    const en = getYamlKey(basePath, 'engine.name');
    const ev = getYamlKey(basePath, 'engine.version');
    if (en) {
      values.engine = ev ? `${en} ${ev}` : en;
      sources.engine = 'project.yaml';
    } else {
      values.engine = '';
      sources.engine = 'unset';
    }
  }

  if (want('testing.strict')) {
    const tsAll = validateEnumValue('testing.strict', getYamlKey(basePath, 'testing.strict')).ok
      ? getYamlKey(basePath, 'testing.strict')
      : '';
    const parts = [];
    for (const t of TEST_TYPES) {
      let tv = '';
      if (fs.existsSync(localPath)) {
        const cand = getYamlKey(localPath, `testing.strict.${t}`);
        if (cand && validateEnumValue(`testing.strict.${t}`, cand).ok) tv = cand;
      }
      if (!tv && fs.existsSync(basePath)) {
        const cand = getYamlKey(basePath, `testing.strict.${t}`);
        if (cand && validateEnumValue(`testing.strict.${t}`, cand).ok) tv = cand;
      }
      if (!tv) tv = tsAll;
      parts.push(`${t}=${tv || 'unset'}`);
    }
    values['testing.strict'] = parts.join(',');
    sources['testing.strict'] = 'resolved';
  }

  if (want('cert_tier') || want('platform.cert_tier')) {
    const outKey = wantSet && wantSet.has('platform.cert_tier') && !wantSet.has('cert_tier')
      ? 'platform.cert_tier'
      : 'cert_tier';
    const ct = resolveSetting('platform.cert_tier', projectRoot);
    if (ct.value && ct.source === 'project.yaml') {
      values[outKey] = ct.value;
      sources[outKey] = 'project.yaml';
    } else {
      values[outKey] = '';
      sources[outKey] = 'unset';
    }
  }

  if (want('system_overrides')) {
    const childKeys = getYamlChildKeys(basePath, 'workflow_overrides.system_overrides');
    const pairs = [];
    for (const sk of childKeys) {
      const sv = getYamlKey(basePath, `workflow_overrides.system_overrides.${sk}`);
      if (sv) pairs.push(`${sk}=${sv}`);
    }
    values.system_overrides = pairs.length > 0 ? pairs.join(',') : 'none';
    sources.system_overrides = pairs.length > 0 ? 'project.yaml' : 'unset';
  }

  if (system) {
    const ov = getYamlKey(basePath, `workflow_overrides.system_overrides.${system}`);
    if (ov) {
      values[`workflow[${system}]`] = ov;
      sources[`workflow[${system}]`] = 'system_overrides';
    } else {
      const wf = resolveSetting('modes.workflow', projectRoot);
      values[`workflow[${system}]`] = wf.value;
      sources[`workflow[${system}]`] = wf.source;
    }
  }

  // Derived blocks (emitted only when explicitly requested in --keys)
  if (wantNamed('gate_level')) {
    const tsAll = validateEnumValue('testing.strict', getYamlKey(basePath, 'testing.strict')).ok
      ? getYamlKey(basePath, 'testing.strict')
      : '';
    const parts = [];
    for (const t of TEST_TYPES) {
      let gv = '';
      let gsrc = '';
      if (fs.existsSync(localPath)) {
        const cand = getYamlKey(localPath, `testing.strict.${t}`);
        if (cand && validateEnumValue(`testing.strict.${t}`, cand).ok) {
          gv = cand;
          gsrc = 'project.local.yaml';
        }
      }
      if (!gv && fs.existsSync(basePath)) {
        const cand = getYamlKey(basePath, `testing.strict.${t}`);
        if (cand && validateEnumValue(`testing.strict.${t}`, cand).ok) {
          gv = cand;
          gsrc = 'project.yaml';
        }
      }
      if (!gv && tsAll) {
        gv = tsAll;
        gsrc = 'testing.strict';
      }
      if (gv === 'true') parts.push(`${t}=blocking(${gsrc})`);
      else if (gv === 'false') parts.push(`${t}=advisory(${gsrc})`);
      else if (t === 'config') parts.push('config=advisory(default)');
      else parts.push(`${t}=blocking(default)`);
    }
    values.gate_level = parts.join(',');
    sources.gate_level = 'derived';
  }

  if (wantNamed('engine_values') || wantNamed('specialists')) {
    const tpSrc = schema.legacyTechnicalPreferencesPath || 'studio/docs/technical-preferences.md';
    let evName = normalizeNull(getYamlKey(basePath, 'engine.name'));
    let evVer = normalizeNull(getYamlKey(basePath, 'engine.version'));
    let evLang = normalizeNull(getYamlKey(basePath, 'engine.language'));
    let evNs = evName ? 'project.yaml' : 'unset';
    let evVs = evVer ? 'project.yaml' : 'unset';
    let evLs = evLang ? 'project.yaml' : 'unset';
    if (!evName || !evVer) {
      const tpEngine = readTechPrefsField('Engine', projectRoot);
      if (tpEngine) {
        const words = tpEngine.split(/\s+/);
        const last = words[words.length - 1];
        if (/^[0-9]/.test(last) && words.length > 1) {
          if (!evVer) { evVer = last; evVs = tpSrc; }
          if (!evName) { evName = words.slice(0, -1).join(' '); evNs = tpSrc; }
        } else if (!evName) {
          evName = tpEngine;
          evNs = tpSrc;
        }
      }
    }
    if (!evLang) {
      const tpLang = readTechPrefsField('Language', projectRoot);
      if (tpLang) { evLang = tpLang; evLs = tpSrc; }
    }
    if (wantNamed('engine_values')) {
      values.engine_values = `name=${evName || 'unset'},version=${evVer || 'unset'},language=${evLang || 'unset'}`;
      sources.engine_values = `${evNs}/${evVs}/${evLs}`;
    }
    if (wantNamed('specialists')) {
      let primary = evName.toLowerCase().startsWith('unreal') ? 'unreal-specialist' : '';
      if (!primary) primary = readTechPrefsField('Primary', projectRoot);
      const hasBlock = getYamlChildKeys(basePath, 'specialists').length > 0;
      let spCode = '';
      let spShader = '';
      let spUi = '';
      let spAdd = '';
      if (hasBlock) {
        spCode = normalizeNull(getYamlKey(basePath, 'specialists.code'));
        spShader = normalizeNull(getYamlKey(basePath, 'specialists.shader'));
        spUi = normalizeNull(getYamlKey(basePath, 'specialists.ui'));
        spAdd = getYamlArray(basePath, 'specialists.additional').map(normalizeNull).filter(Boolean).join(';');
      } else {
        spCode = readTechPrefsField('Language/Code Specialist', projectRoot);
        spShader = readTechPrefsField('Shader Specialist', projectRoot);
        spUi = readTechPrefsField('UI Specialist', projectRoot);
        spAdd = readTechPrefsField('Additional Specialists', projectRoot);
      }
      values.specialists = `primary=${primary || 'unset'},code=${spCode || 'unset'},shader=${spShader || 'unset'},ui=${spUi || 'unset'},additional=${spAdd || 'none'}`;
      sources.specialists = hasBlock ? 'project.yaml' : 'unset';
    }
  }

  if (wantNamed('review_gate')) {
    const rm = resolveSetting('modes.review_mode', projectRoot);
    const skillGates = rm.value === 'full' ? 'run' : 'skip';
    const phaseGates = rm.value === 'full' || rm.value === 'lean' ? 'run' : 'skip';
    values.review_gate = `skill-gates=${skillGates},phase-gates=${phaseGates}`;
    sources.review_gate = `review_mode:${rm.value || 'solo'}(${rm.source})`;
  }

  if (wantNamed('input_methods')) {
    const hasPlat = getYamlChildKeys(basePath, 'platform').length > 0;
    if (hasPlat) {
      const targets = getYamlArray(basePath, 'platform.targets').map((t) => t.toLowerCase());
      const gp = normalizeNull(getYamlKey(basePath, 'platform.gamepad_support')).toLowerCase();
      const touch = normalizeNull(getYamlKey(basePath, 'platform.touch_support')).toLowerCase();
      const primary = normalizeNull(getYamlKey(basePath, 'platform.primary_input'));
      const set = new Set();
      if (targets.includes('pc') || targets.includes('web')) set.add('keyboard/mouse');
      if (gp === 'full' || gp === 'partial') set.add('gamepad');
      if (touch === 'full' || touch === 'partial') set.add('touch');
      const pNorm = primary.toLowerCase().replace(/\s+/g, '');
      if (['keyboard', 'mouse', 'keyboard/mouse', 'mouse/keyboard', 'keyboard+mouse', 'mouse+keyboard', 'keyboard&mouse', 'keyboardandmouse', 'keyboard-mouse', 'kbm', 'kb/m', 'kb+m', 'm+kb', 'mkb'].includes(pNorm)) {
        set.add('keyboard/mouse');
      } else if (['gamepad', 'controller', 'gamecontroller', 'joypad'].includes(pNorm)) {
        set.add('gamepad');
      } else if (['touch', 'touchscreen'].includes(pNorm)) {
        set.add('touch');
      } else if (primary) {
        set.add(primary.toLowerCase());
      }
      values.input_methods = set.size > 0 ? Array.from(set).join(',') : 'none';
      sources.input_methods = 'project.yaml';
    } else {
      const tpIm = readTechPrefsField('Input Methods', projectRoot);
      values.input_methods = tpIm || '';
      sources.input_methods = tpIm ? schema.legacyTechnicalPreferencesPath : 'unset';
    }
  }

  if (wantNamed('perf_budgets')) {
    const fields = ['target_framerate', 'frame_budget_ms', 'draw_call_limit', 'memory_ceiling_mb'];
    values.perf_budgets = fields
      .map((f) => `${f}=${normalizeNull(getYamlKey(basePath, `performance.${f}`)) || 'unset'}`)
      .join(',');
    sources.perf_budgets = 'project.yaml';
  }

  // Handle any arbitrary dotted keys passed directly via --keys (e.g. features.read_guard)
  if (wantSet) {
    for (const k of wantSet) {
      if (Object.prototype.hasOwnProperty.call(values, k)) continue;
      if (Object.prototype.hasOwnProperty.call(KEY_LABEL_TO_PATH, k)) continue;
      if (k.includes('.')) {
        const res = resolveSetting(k, projectRoot);
        values[k] = res.value;
        sources[k] = res.source;
      }
    }
  }

  const lines = Object.entries(values).map(([k, v]) => `${k}=${v}`);
  return {
    ok: validation.ok,
    projectRoot,
    values,
    sources,
    notes,
    lines,
  };
}

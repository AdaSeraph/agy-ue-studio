/**
 * Shared guard logic for AGY UE Studio hooks, MCP validation tool, and tests.
 * Pure, deterministic, zero external dependencies (Node 22 stdlib only).
 *
 * Absorbs the safety and quality checks into zero-dependency native Node guards
 * (AnimLoco MCP isolation, asset validation, commit checks, push/release guards,
 * bounded read guard, write guard, registry guard, skill-change advisory,
 * project gap detection, session-start context, and session-stop archival).
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import {
  loadConfigSchema,
  readGuardSettings,
  resolveCodeRoot,
  resolveSetting,
  sessionStateEnabled,
  validateProjectConfig,
  validateYamlContent,
} from './project-config.mjs';

const BINARY_UE_ASSET_RE = /\.(uasset|umap)$/i;
const PROTECTED_CONFIG_RE = /(^|[\\/])\.gemini[\\/]config[\\/]config\.json(?=$|["'\s;|&>),])/i;
const SECRET_FILE_RE = /(^|[\\/])(\.env(\.[a-z0-9_-]+)?|id_rsa|id_ed25519|.*\.(pem|key|pfx|p12))$/i;
const SAFE_ENV_EXAMPLE_RE = /\.env\.(example|sample|template)$/i;

const BINARY_SHELL_WRITE_RE =
  /(?:(?:>>?\|?|<>)\s*|\b(?:Set-Content|Out-File|Add-Content|Remove-Item|truncate|sed\s+-i|perl\s+-pi|del(?:\s+\/[A-Za-z]+)*|rm(?:\s+-[A-Za-z-]+)*(?:\s+--)?)\s+)[^;|&]*\.(uasset|umap)(?=["'\s;|&)`]|$)/i;
const FORCE_PUSH_MAIN_RE =
  /\bgit\s+push\b.*(?:--force(?!-with-lease)|-f\b).*\b(?:main|master)\b|\bgit\s+push\b.*\b(?:main|master)\b.*(?:--force(?!-with-lease)|-f\b)/i;
const FORCE_PUSH_ANY_RE = /\bgit\s+push\b.*(?:--force-with-lease|--force|-f\b)/i;
const GIT_DESTRUCTIVE_RESET_RE = /\bgit\s+(?:reset\s+--hard|clean\s+(?:-[a-z]*f[a-z]*d|-[a-z]*d[a-z]*f))/i;
const UNREAL_BUILD_RE = /(?:Build\.bat|RunUAT(?:\.bat|\.sh)?\s+BuildPlugin|safe_ubt_build\.py)/i;
const ANIMLOCO_STOP_RE =
  /(?:(?:UnrealEditor|ModelContextProtocolPort|AnimLoco).*(?:taskkill|Stop-Process|pkill|killall)|(?:taskkill|Stop-Process|pkill|killall).*(?:UnrealEditor|ModelContextProtocolPort|AnimLoco))/i;
const STOP_BIN_RE = /^(?:taskkill|stop-process|pkill|killall|pgrep)$/;
const OBFUSCATED_STOP_TARGETS = [
  { text: 'unrealeditor', minPartial: 7, minFull: 6 },
  { text: 'modelcontextprotocolport', minPartial: 12, minFull: 12 },
  { text: 'animloco', minPartial: 6, minFull: 4 },
];
const ANIMLOCO_PORT_MIN = 8011;
const ANIMLOCO_PORT_MAX = 8029;
const SAFE_ANIMLOCO_PORT_RE = /ModelContextProtocolPort\s*=\s*["']?([^\s"']*)/gi;
const MCP_PORT_ALL_RE = /ModelContextProtocolPort\s*=\s*["']?([^\s"']*)/gi;
const ANIMLOCO_CLI_PORT_FLAG_RE = /^(--p(?:o(?:r(?:t)?)?)?|-port)(?:=(.*))?$/i;
const ANIMLOCO_URL_FLAG_RE = /^(--u(?:r(?:l)?)?|-url)(?:=(.*))?$/i;
const ANIMLOCO_ENV_PORT_ALL_RE = /\b(?:ANIMLOCO_MCP_PORT|ANIM_BUILD_MCP_PORT)\s*(\+?=)\s*["']?([^\s"']*)/gi;

function stripStopPortWildcard(raw, stopBin = '') {
  const s = String(raw ?? '').trim();
  if (stopBin === 'taskkill') {
    const m = s.match(/^([0-9]+)\*$/);
    return m ? m[1] : s;
  }
  // In ERE (pkill/pgrep/killall), trailing `*` or `.*` widens the match (e.g. 8017* matches 8010/80170).
  // Only allow bare digits or end-of-line anchored `$`.
  const m = s.match(/^([0-9]+)\$$/);
  return m ? m[1] : s;
}

const POSIX_LETTER_CLASSES = new Set([
  'alpha', 'alnum', 'upper', 'lower', 'graph', 'print', 'word',
]);

function parseBracketAtom(pattern, openIdx) {
  let j = openIdx + 1;
  let neg = false;
  if (j < pattern.length && (pattern[j] === '^' || pattern[j] === '!')) {
    neg = true;
    j += 1;
  }
  const start = j;
  const items = [];
  while (j < pattern.length) {
    const ch = pattern[j];
    if (ch === ']' && j > start) {
      return { atom: { kind: 'class', items, neg }, endIndex: j };
    }
    if (ch === '[' && (pattern[j + 1] === ':' || pattern[j + 1] === '=' || pattern[j + 1] === '.')) {
      const delim = pattern[j + 1];
      const closeIdx = pattern.indexOf(`${delim}]`, j + 2);
      if (closeIdx >= 0) {
        const inner = pattern.slice(j + 2, closeIdx).toLowerCase();
        if (delim === ':') items.push({ kind: 'posix', name: inner });
        else if (delim === '=') items.push({ kind: 'equiv', ch: inner[0] || '' });
        else items.push({ kind: 'coll', text: inner });
        j = closeIdx + 2;
        continue;
      }
    }
    let lo = ch;
    if (lo === '\\' && j + 1 < pattern.length) {
      j += 1;
      lo = pattern[j];
    }
    if (j + 2 < pattern.length && pattern[j + 1] === '-' && pattern[j + 2] !== ']') {
      let hi = pattern[j + 2];
      j += 2;
      if (hi === '\\' && j + 1 < pattern.length) {
        j += 1;
        hi = pattern[j];
      }
      items.push({ kind: 'range', lo: lo.toLowerCase(), hi: hi.toLowerCase() });
    } else {
      items.push({ kind: 'char', ch: lo.toLowerCase() });
    }
    j += 1;
  }
  return null;
}

function classItemMatchesLowerLetter(item, targetCh) {
  if (item.kind === 'char') return item.ch === targetCh;
  if (item.kind === 'range') return targetCh >= item.lo && targetCh <= item.hi;
  if (item.kind === 'posix') {
    if (POSIX_LETTER_CLASSES.has(item.name)) return targetCh >= 'a' && targetCh <= 'z';
    if (item.name === 'xdigit') return targetCh >= 'a' && targetCh <= 'f';
    return false;
  }
  if (item.kind === 'equiv') return item.ch === targetCh;
  if (item.kind === 'coll') return item.text === targetCh;
  return false;
}

function atomMatchesChar(atom, targetCh) {
  if (atom.kind === 'dot') return true;
  if (atom.kind === 'lit') return atom.ch === targetCh;
  let matched = false;
  for (const item of atom.items) {
    if (classItemMatchesLowerLetter(item, targetCh)) {
      matched = true;
      break;
    }
  }
  return atom.neg ? !matched : matched;
}

function isNarrowAtom(atom) {
  if (atom.kind === 'lit') return true;
  if (atom.kind !== 'class' || atom.neg) return false;
  let letterCount = 0;
  for (let code = 97; code <= 122; code += 1) {
    if (atomMatchesChar(atom, String.fromCharCode(code))) {
      letterCount += 1;
      if (letterCount > 5) return false;
    }
  }
  return true;
}

// Linear-size Thompson NFA compiler for POSIX EREs (zero dynamic RegExp, zero ReDoS).
function compileEreToNfa(pattern) {
  const s = String(pattern || '');
  const states = [];
  const newState = () => {
    const id = states.length;
    states.push({ eps: [], trans: null });
    return id;
  };
  let pos = 0;
  let parenDepth = 0;
  let truncated = false;

  const makeAtomFrag = (atom) => {
    const st = newState();
    const ac = newState();
    states[st].trans = { atom, narrow: isNarrowAtom(atom), next: ac };
    return { start: st, accept: ac };
  };

  const makeEpsFrag = () => {
    const st = newState();
    const ac = newState();
    states[st].eps.push(ac);
    return { start: st, accept: ac };
  };

  const concatFrags = (a, b) => {
    states[a.accept].eps.push(b.start);
    return { start: a.start, accept: b.accept };
  };

  const parseBraceQuant = () => {
    const m = s.slice(pos).match(/^\{([0-9]+)(?:,([0-9]*))?\}/);
    if (!m) return null;
    const min = Number(m[1]);
    const max = m[2] === undefined ? min : (m[2] === '' ? Infinity : Number(m[2]));
    return { len: m[0].length, min, max };
  };

  const applyQuant = (frag, kind) => {
    if (kind === 'zero') return makeEpsFrag();
    if (kind === 'one') return frag;
    if (kind === '?') {
      const st = newState();
      const ac = newState();
      states[st].eps.push(frag.start, ac);
      states[frag.accept].eps.push(ac);
      return { start: st, accept: ac };
    }
    if (kind === '*') {
      const st = newState();
      const ac = newState();
      states[st].eps.push(frag.start, ac);
      states[frag.accept].eps.push(frag.start, ac);
      return { start: st, accept: ac };
    }
    // '+'
    const st = newState();
    const ac = newState();
    states[st].eps.push(frag.start);
    states[frag.accept].eps.push(frag.start, ac);
    return { start: st, accept: ac };
  };

  const parseAtom = () => {
    const ch = s[pos];
    if (ch === '(') {
      if (parenDepth < 32) {
        const savePos = pos;
        pos += 1;
        parenDepth += 1;
        const inner = parseExpr();
        parenDepth -= 1;
        if (truncated) return inner;
        if (pos < s.length && s[pos] === ')') {
          pos += 1;
          return inner;
        }
        pos = savePos + 1;
        return makeAtomFrag({ kind: 'lit', ch: '(' });
      }
      truncated = true;
      pos += 1;
      return makeAtomFrag({ kind: 'lit', ch: '(' });
    }
    if (ch === '\\' && pos + 1 < s.length) {
      const lit = s[pos + 1].toLowerCase();
      pos += 2;
      return makeAtomFrag({ kind: 'lit', ch: lit });
    }
    if (ch === '[') {
      const parsed = parseBracketAtom(s, pos);
      if (parsed) {
        pos = parsed.endIndex + 1;
        return makeAtomFrag(parsed.atom);
      }
      pos += 1;
      return makeAtomFrag({ kind: 'lit', ch: '[' });
    }
    if (ch === '.') {
      pos += 1;
      return makeAtomFrag({ kind: 'dot' });
    }
    if (ch === '^' || ch === '$') {
      pos += 1;
      return makeEpsFrag();
    }
    pos += 1;
    return makeAtomFrag({ kind: 'lit', ch: ch.toLowerCase() });
  };

  const parseBranch = () => {
    let frag = null;
    while (pos < s.length && !truncated) {
      const ch = s[pos];
      if (ch === '|' || (ch === ')' && parenDepth > 0)) break;
      let piece = parseAtom();
      let quantCount = 0;
      while (pos < s.length && !truncated) {
        const q = s[pos];
        if (q === '*' || q === '+' || q === '?') {
          if (quantCount >= 4) {
            truncated = true;
            break;
          }
          pos += 1;
          piece = applyQuant(piece, q);
          quantCount += 1;
        } else if (q === '{') {
          const bq = parseBraceQuant();
          if (!bq) break;
          if (quantCount >= 4) {
            truncated = true;
            break;
          }
          pos += bq.len;
          // Bound state growth: map {m,n} conservatively to zero/one/?/*/+.
          if (bq.max === 0) piece = applyQuant(piece, 'zero');
          else if (bq.min === 0 && bq.max === 1) piece = applyQuant(piece, '?');
          else if (bq.min === 0) piece = applyQuant(piece, '*');
          else if (bq.min === 1 && bq.max === 1) piece = applyQuant(piece, 'one');
          else piece = applyQuant(piece, '+');
          quantCount += 1;
        } else {
          break;
        }
        // Avoid accidental quadratic nesting if caller stacks quantifiers on a large group.
        if (states.length > 2000) {
          truncated = true;
          break;
        }
      }
      if (states.length > 2000 || truncated) {
        truncated = true;
        break;
      }
      frag = frag ? concatFrags(frag, piece) : piece;
    }
    return frag || makeEpsFrag();
  };

  const parseExpr = () => {
    let frag = parseBranch();
    while (pos < s.length && s[pos] === '|' && !truncated) {
      pos += 1;
      const alt = parseBranch();
      const st = newState();
      const ac = newState();
      states[st].eps.push(frag.start, alt.start);
      states[frag.accept].eps.push(ac);
      states[alt.accept].eps.push(ac);
      frag = { start: st, accept: ac };
      if (states.length > 2000 || truncated) {
        truncated = true;
        break;
      }
    }
    return frag;
  };

  const root = parseExpr();
  return { states, start: root.start, accept: root.accept, truncated };
}

const NFA_OVERFLOW_SENTINEL = '\x00__nfa_budget_exceeded__\x00';

// Check if the ERE can match a string overlapping `target` with enough narrow (non-wildcard)
// characters so `pkill -f "Unreal.*Editor"` / `"Unrea.Editor"` / `"UnrealEd|foo"` are caught
// without false-positiving on `"my.app"` or `"foo.*bar"`.
// Returns 'match' | 'overflow' | 'none' so callers fail closed on any budget cap.
function matchNfaStopTarget(nfa, spec) {
  if (nfa.truncated) return 'overflow';
  const target = spec.text;
  const L = target.length;
  const minPartial = spec.minPartial;
  const minFull = spec.minFull;
  const numStates = nfa.states.length;
  // Slots:
  //   0           : phase 0 (prefix before target match)
  //   1..L        : phase 1 (partial/wildcard-leading target match at pos = slot)
  //   L+1..2*L    : phase 1 (full-target match started narrowly at target[0], pos = slot - L)
  //   2*L+1       : phase 2 (threshold satisfied; consume remaining pattern freely)
  const p2 = 2 * L + 1;
  const numSlots = p2 + 1;
  const total = numStates * numSlots;
  const best = new Int8Array(total);
  best.fill(-1);
  const inQueue = new Uint8Array(total);
  const queue = [];
  let qHead = 0;

  const relax = (state, slot, score) => {
    const capped = score > minPartial ? minPartial : score;
    const idx = state * numSlots + slot;
    if (capped <= best[idx]) return;
    best[idx] = capped;
    if (!inQueue[idx]) {
      inQueue[idx] = 1;
      queue.push(idx);
    }
  };

  relax(nfa.start, 0, 0);
  let steps = 0;
  while (qHead < queue.length && steps < 250000) {
    steps += 1;
    const idx = queue[qHead];
    qHead += 1;
    inQueue[idx] = 0;
    const state = Math.floor(idx / numSlots);
    const slot = idx - state * numSlots;
    const score = best[idx];

    if (state === nfa.accept && slot === p2) return 'match';

    const node = nfa.states[state];
    for (const next of node.eps) {
      relax(next, slot, score);
    }
    const tr = node.trans;
    if (!tr) continue;

    if (slot === p2) {
      relax(tr.next, p2, score);
      continue;
    }

    const inc = tr.narrow ? 1 : 0;
    if (slot === 0) {
      // Skip prefix char in phase 0.
      relax(tr.next, 0, 0);
      // Or begin matching target at any index k.
      for (let k = 0; k < L; k += 1) {
        if (atomMatchesChar(tr.atom, target[k])) {
          const nextPos = k + 1;
          if (inc >= minPartial || (k === 0 && tr.narrow && nextPos === L && inc >= minFull)) {
            relax(tr.next, p2, inc);
          } else if (nextPos < L) {
            const nextSlot = k === 0 && tr.narrow ? L + 1 + nextPos : 1 + nextPos;
            relax(tr.next, nextSlot, inc);
          }
        }
      }
      continue;
    }

    const isFull = slot > L;
    const pos = isFull ? slot - L - 1 : slot - 1;
    if (pos < L && atomMatchesChar(tr.atom, target[pos])) {
      const nextPos = pos + 1;
      const nextScore = score + inc;
      if (nextScore >= minPartial || (isFull && nextPos === L && nextScore >= minFull)) {
        relax(tr.next, p2, nextScore);
      } else if (nextPos < L) {
        relax(tr.next, isFull ? L + 1 + nextPos : 1 + nextPos, nextScore);
      }
    }
  }
  if (qHead < queue.length) return 'overflow';
  return 'none';
}

function getMatchingObfuscatedStopTargets(text) {
  const s = String(text || '');
  if (!s) return [];
  if (s.length > 4096) return [NFA_OVERFLOW_SENTINEL];
  const nfa = compileEreToNfa(s);
  if (nfa.truncated) return [NFA_OVERFLOW_SENTINEL];
  const lower = s.toLowerCase();
  const hits = [];
  for (const spec of OBFUSCATED_STOP_TARGETS) {
    if (lower.includes(spec.text)) {
      hits.push(spec.text);
    } else {
      const res = matchNfaStopTarget(nfa, spec);
      if (res === 'overflow') return [NFA_OVERFLOW_SENTINEL];
      if (res === 'match') hits.push(spec.text);
    }
  }
  return hits;
}

function matchesObfuscatedStopTarget(text) {
  return getMatchingObfuscatedStopTargets(text).length > 0;
}

export function isValidAnimLocoPort(portVal) {
  const s = String(portVal ?? '').trim();
  if (!/^[1-9][0-9]*$/.test(s)) return false;
  const n = Number(s);
  return Number.isInteger(n) && n >= ANIMLOCO_PORT_MIN && n <= ANIMLOCO_PORT_MAX;
}
const SECRET_LEAK_RE =
  /(?:ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)/;

const DATA_JSON_RE = /^(assets|Content)\/(?:.*\/)?[Dd]ata\/.*\.json$/i;
const HARDCODED_VALUE_RE = /\b(damage|health|speed|rate|chance|cost|duration)\s*[:=]\s*[0-9]+/;
const UNOWNED_TODO_RE = /\b(TODO|FIXME|HACK)(?!\()/;
const SOURCE_CODE_EXT_RE = /\.(cpp|cc|hpp|h|c|inl)$/i;
const ANY_SOURCE_EXT_RE = /\.(cpp|cc|hpp|h|c|inl|cs|usf|ush|hlsl)$/i;
const READ_GUARD_ROOTS_RE = /^(design|docs\/architecture|production\/session-state)\//;
const COMMENTABLE_EXTS = new Set([
  'gd', 'py', 'cs', 'cpp', 'cc', 'cxx', 'h', 'hpp', 'js', 'mjs', 'ts', 'tsx',
  'lua', 'html', 'htm', 'md', 'gdshader', 'shader', 'hlsl', 'glsl', 'sh',
]);

const GIT_VALUE_OPTS = new Set([
  '-C', '-c', '--git-dir', '--work-tree', '--namespace',
  '--super-prefix', '--config-env', '--attr-source',
]);
const PUSH_VALUE_OPTS = new Set([
  '-o', '--push-option', '--receive-pack', '--exec', '--repo',
]);
const COMMIT_VALUE_OPTS = new Set([
  '--message', '--file', '--reuse-message', '--reedit-message', '--fixup',
  '--squash', '--author', '--date', '--template', '--cleanup', '--trailer',
  '--pathspec-from-file',
]);
const TAG_READONLY_FLAGS_RE =
  /^(?:-l|--list|-v|--verify|-n[0-9]*|--contains|--no-contains|--points-at|--merged|--no-merged|--sort(?:=[^\s]+)?|--format(?:=[^\s]+)?|--column|--no-column)(?=\s|$)/;

const GIT_PREFIX_RE =
  /^(?:\s*(?:(?:if|then|else|elif|do|while|until|time|exec|command|nohup|!|\{)\s+|(?:env|sudo|doas|xargs|nice|timeout|stdbuf|winpty|command)(?:\s+-[A-Za-z0-9-]+(?:=[^\s]*)?(?:\s+[^-\s][^\s]*)?)*\s+(?:[0-9][0-9.]*[smhd]?\s+)?|[A-Za-z_][A-Za-z0-9_]*=[^\s]*\s+))*(?:[^\s]*[/\\])?git(?:\.exe)?(?:\s+(?:-[Cc]\s+[^\s]+|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source)\s+[^\s]+|-[A-Za-z]|--[A-Za-z-]+(?:=[^\s]+)?))*\s+/i;

const TOOL_PREFIX_STR =
  '^(?:[A-Za-z_][A-Za-z0-9_]*=[^\\s]*\\s+|(?:sudo|doas|env|nice|nohup|time|exec|command|xargs|stdbuf|winpty)\\s+|timeout\\s+[0-9.]+[smhd]?\\s+)*(?:[^\\s]*[/\\\\])?';

function normalizeSlashes(p) {
  return String(p || '').replace(/\\\\/g, '/').replace(/\\/g, '/');
}

/**
 * Convert a possibly-absolute file path to a project-relative POSIX path.
 * Returns null if the path is absolute and outside rootDir.
 */
export function toRepoRelative(filePath, rootDir) {
  const norm = normalizeSlashes(filePath);
  if (!norm) return null;
  if (!rootDir) return norm.replace(/^\.\//, '');
  const rootNorm = normalizeSlashes(path.resolve(rootDir)).replace(/\/+$/, '');
  const normLower = norm.toLowerCase();
  const rootLower = rootNorm.toLowerCase();
  if (normLower === rootLower) return '';
  if (normLower.startsWith(`${rootLower}/`)) {
    return norm.slice(rootNorm.length + 1);
  }
  if (path.isAbsolute(filePath) || /^[A-Za-z]:\//.test(norm)) {
    // Check symlink-resolved paths when possible.
    try {
      const realRoot = normalizeSlashes(fs.realpathSync(rootDir)).replace(/\/+$/, '');
      const realDir = normalizeSlashes(fs.realpathSync(path.dirname(filePath))).replace(/\/+$/, '');
      const fullReal = `${realDir}/${path.basename(filePath)}`;
      if (fullReal.toLowerCase().startsWith(`${realRoot.toLowerCase()}/`)) {
        return fullReal.slice(realRoot.length + 1);
      }
    } catch {
      // Directory does not exist on disk; treat as outside root.
    }
    return null;
  }
  return norm.replace(/^\.\//, '');
}

function stripBom(text) {
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

function runGit(args, cwd, { input, timeout = 3000 } = {}) {
  try {
    return execFileSync('git', ['-c', 'core.quotePath=false', ...args], {
      cwd,
      input,
      encoding: null,
      stdio: ['pipe', 'pipe', 'pipe'],
      timeout,
      maxBuffer: 16 * 1024 * 1024,
    });
  } catch {
    return null;
  }
}

function runGitText(args, cwd, opts = {}) {
  const buf = runGit(args, cwd, opts);
  return buf ? buf.toString('utf8') : null;
}

/**
 * Mask text inside single/double quoted arguments with underscores (preserving
 * newlines), so `grep "git tag v1"` or commit messages do not trigger command
 * guards. Leaves quoted git binary paths, `bash -c "..."`, `eval "..."`, and
 * here-doc bodies intact.
 */
export function maskQuotedArgs(command) {
  const s = String(command || '');
  const n = s.length;
  let i = 0;
  let out = '';
  const heredocs = [];

  while (i < n) {
    const c = s[i];
    if (c === '\\') {
      out += s.slice(i, i + 2);
      i += 2;
      continue;
    }
    if (c === '\n' && heredocs.length > 0) {
      out += c;
      i += 1;
      for (const hd of heredocs) {
        while (i < n) {
          const nl = s.indexOf('\n', i);
          const line = nl >= 0 ? s.slice(i, nl) : s.slice(i);
          out += nl >= 0 ? `${line}\n` : line;
          i = nl >= 0 ? nl + 1 : n;
          let trimmed = line.replace(/\r$/, '');
          if (hd.tabs) trimmed = trimmed.replace(/^\t+/, '');
          if (trimmed === hd.delim || nl < 0) break;
        }
      }
      heredocs.length = 0;
      continue;
    }
    if (c === '<' && s[i + 1] === '<' && s[i + 2] !== '<' && (i === 0 || s[i - 1] !== '<')) {
      let j = i + 2;
      let tabs = false;
      if (s[j] === '-') {
        tabs = true;
        j += 1;
      }
      while (s[j] === ' ' || s[j] === '\t') j += 1;
      const q = s[j];
      let delim = '';
      if (q === '"' || q === "'") {
        const end = s.indexOf(q, j + 1);
        if (end >= 0) {
          delim = s.slice(j + 1, end);
          j = end + 1;
        }
      } else {
        if (q === '\\') j += 1;
        while (j < n && !/[ \t\n;&|()<>"'\\]/.test(s[j])) {
          delim += s[j];
          j += 1;
        }
      }
      if (delim) heredocs.push({ delim, tabs });
      out += s.slice(i, j);
      i = j;
      continue;
    }
    if (c === '"' || c === "'") {
      let j = i + 1;
      while (j < n && s[j] !== c) {
        j += c === '"' && s[j] === '\\' ? 2 : 1;
      }
      if (j >= n) {
        out += s.slice(i);
        break;
      }
      const body = s.slice(i + 1, j);
      const pre = out.replace(/^[\s\S]*[\n;&|(]/, '');
      const isGitBin = /^(?:[^"]*[/\\])?git(?:\.exe)?$/i.test(body);
      const isShellExec =
        /(?:^|[ \t/\\])(?:(?:ba|z|da|k)?sh|pwsh|powershell)(?:\.exe)?(?:\s+-[A-Za-z]+)*\s+-[A-Za-z]*[Cc](?:ommand)?\s+$/i.test(
          pre,
        ) || /(?:^|\s)eval\s+$/.test(pre);
      const masked = isGitBin || isShellExec ? body : body.replace(/[^\n]/g, '_');
      out += c + masked + c;
      i = j + 1;
      continue;
    }
    out += c;
    i += 1;
  }
  return out;
}

/**
 * Split a shell command into individual segments, joining line continuations,
 * dropping non-interpreter here-doc bodies and PowerShell single-quoted
 * here-strings, and keeping quoted git option values together.
 */
export function splitCommandSegments(command) {
  const rawLines = String(command || '').replace(/\r\n/g, '\n').split('\n');
  const joined = [];
  for (let i = 0; i < rawLines.length; i += 1) {
    let line = rawLines[i];
    while (line.endsWith('\\') && i + 1 < rawLines.length) {
      i += 1;
      line = line.slice(0, -1) + rawLines[i];
    }
    joined.push(line);
  }

  const activeLines = [];
  let psHereEnd = false;
  let hdDelim = null;
  let hdTabs = false;

  for (const line of joined) {
    if (psHereEnd) {
      if (/^'@/.test(line.replace(/\r$/, ''))) psHereEnd = false;
      continue;
    }
    if (hdDelim !== null) {
      let t = line.replace(/\r$/, '');
      if (hdTabs) t = t.replace(/^\t+/, '');
      if (t === hdDelim) hdDelim = null;
      continue;
    }
    activeLines.push(line);

    const hm = line.match(/<<-?[ \t]*("[^"]*"|'[^']*'|\\?[A-Za-z_][^ \t\r;&|()<>"'\\]*)/);
    if (
      hm &&
      (hm.index === 0 || line[hm.index - 1] !== '<') &&
      !/\$\(\([^)]*$/.test(line.slice(0, hm.index)) &&
      !/(?:^|[^A-Za-z0-9_.-])(?:bash|sh|zsh|dash|ksh|fish|pwsh|powershell|python[0-9.]*|py|node|ruby|perl|php|eval|source)(?:\s|$)/.test(
        line,
      )
    ) {
      let q = null;
      for (let i = 0; i < hm.index; i += 1) {
        const ch = line[i];
        if (q === null) {
          if (ch === '"' || ch === "'") q = ch;
        } else if (ch === q || (q === '"' && ch === '$' && line[i + 1] === '(')) {
          q = null;
        }
      }
      if (q === null) {
        hdTabs = hm[0].startsWith('<<-');
        hdDelim = hm[0].replace(/^<<-?[ \t]*/, '').replace(/[\\"']/g, '');
      }
    }
    if (/'\s*$/.test(line) && /@'\s*$/.test(line)) {
      psHereEnd = true;
    }
  }

  const segments = [];
  for (let s of activeLines) {
    s = s.replace(/"(?:[^"]*[/\\])?git(?:\.exe)?"/gi, 'git');
    s = s.replace(/'(?:[^']*[/\\])?git(?:\.exe)?'/gi, 'git');
    s = s.replace(/\$\([^ \t;&|()`"']*\)|`[^ \t;&|()`"']*`/g, '$_');

    // Keep quoted git option values intact (e.g. git -C "my repo" commit),
    // but NEVER glue non-git flags like `bash -c "git tag v1.0"`.
    s = s.replace(
      /(-[Cc]|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source))[ \t]+("[^"]*"|'[^']*')/g,
      (match, flag, quoted, offset, full) => {
        const prefix = full.slice(0, offset);
        const isGitFlag =
          /(?:^|[ \t;&|(){`"'])(?:[^ \t;&|(){`"']*[/\\])?git(?:\.exe)?(?:[ \t]+[^ \t;&|(){`"']+)*[ \t]+$/i.test(
            prefix,
          );
        if (!isGitFlag) return match;
        return `${flag} ${quoted.slice(1, -1).replace(/[ \t;&|()`]/g, '\x01')}`;
      },
    );
    // Unquote simple quoted words without split chars
    s = s.replace(/"([^" \t;&|()`]*)"|'([^' \t;&|()`]*)'/g, (_, dq, sq) => dq ?? sq);

    const parts = s.replace(/&&|\|\|/g, '\n').replace(/[;&|()`"']/g, '\n').split('\n');
    for (const part of parts) {
      const trimmed = part.trim();
      if (trimmed) segments.push(trimmed);
    }
  }
  return segments;
}

/**
 * Find segments running `git <subcommand>` across chained shell commands.
 */
export function findGitSegments(subcommandPattern, command) {
  const re = new RegExp(`${GIT_PREFIX_RE.source}(?:${subcommandPattern})(?:\\s|$)`, 'i');
  return splitCommandSegments(command).filter((seg) => re.test(seg));
}

function decodeAnsiCEscape(cmd, startAfterDollarQuote) {
  let out = '';
  let i = startAfterDollarQuote;
  while (i < cmd.length) {
    const ch = cmd[i];
    if (ch === "'") return { value: out, endIndex: i };
    if (ch === '\\' && i + 1 < cmd.length) {
      i += 1;
      const esc = cmd[i];
      if (esc === 'a') out += '\x07';
      else if (esc === 'b') out += '\x08';
      else if (esc === 'e' || esc === 'E') out += '\x1b';
      else if (esc === 'f') out += '\x0c';
      else if (esc === 'n') out += '\n';
      else if (esc === 'r') out += '\r';
      else if (esc === 't') out += '\t';
      else if (esc === 'v') out += '\x0b';
      else if (esc === '\\' || esc === "'" || esc === '"' || esc === '?') out += esc;
      else if (esc === 'x') {
        const hm = cmd.slice(i + 1, i + 3).match(/^[0-9a-fA-F]{1,2}/);
        if (hm) {
          out += String.fromCharCode(Number.parseInt(hm[0], 16));
          i += hm[0].length;
        } else {
          out += '\\x';
        }
      } else if (esc === 'u' || esc === 'U') {
        const maxLen = esc === 'u' ? 4 : 8;
        const hm = cmd.slice(i + 1, i + 1 + maxLen).match(/^[0-9a-fA-F]+/);
        if (hm) {
          const cp = Number.parseInt(hm[0], 16);
          out += cp <= 0x10ffff ? String.fromCodePoint(cp) : '\ufffd';
          i += hm[0].length;
        } else {
          out += `\\${esc}`;
        }
      } else if (/[0-7]/.test(esc)) {
        const om = cmd.slice(i, i + 3).match(/^[0-7]{1,3}/);
        out += String.fromCharCode(Number.parseInt(om[0], 8) & 0xff);
        i += om[0].length - 1;
      } else if (esc === 'c' && i + 1 < cmd.length) {
        i += 1;
        out += String.fromCharCode(cmd.charCodeAt(i) & 0x1f);
      } else {
        out += `\\${esc}`;
      }
      i += 1;
      continue;
    }
    out += ch;
    i += 1;
  }
  return { value: out, endIndex: cmd.length };
}

function tokenizeSimpleShellMeta(cmd, { preserveSubst = false } = {}) {
  const tokens = [];
  let cur = '';
  let safeCur = '';
  let quote = null;
  let hasTok = false;
  let hasUnquotedRedir = false;
  let isAnsiC = false;
  const flush = () => {
    if (hasTok) {
      tokens.push({ value: cur, redirectSafeValue: safeCur, hasUnquotedRedir, isAnsiC });
      cur = '';
      safeCur = '';
      hasTok = false;
      hasUnquotedRedir = false;
      isAnsiC = false;
    }
  };
  const pushOp = (op) => {
    flush();
    tokens.push({ value: op, redirectSafeValue: op, hasUnquotedRedir: false, isAnsiC: false, isOp: true });
  };
  const maskAngle = (s) => s.replace(/[<>]/g, '\x02');

  for (let i = 0; i < cmd.length; i += 1) {
    const ch = cmd[i];
    if (quote !== null) {
      if (ch === quote) {
        quote = null;
      } else if (quote === '"' && preserveSubst && ch === '$' && cmd[i + 1] === '(') {
        const end = scanParenSubst(cmd, i + 2);
        if (end >= 0) {
          const span = cmd.slice(i, end + 1);
          cur += span;
          safeCur += maskAngle(span);
          hasTok = true;
          i = end;
          continue;
        }
        cur += ch;
        safeCur += maskAngle(ch);
      } else if (quote === '"' && preserveSubst && ch === '`') {
        const end = scanBacktickSubst(cmd, i + 1);
        if (end >= 0) {
          const span = cmd.slice(i, end + 1);
          cur += span;
          safeCur += maskAngle(span);
          hasTok = true;
          i = end;
          continue;
        }
        cur += ch;
        safeCur += maskAngle(ch);
      } else if (quote === '"' && ch === '\\' && i + 1 < cmd.length) {
        const next = cmd[i + 1];
        i += 1;
        if (next === '\n') {
          // POSIX/bash double-quote line continuation removes both backslash and newline.
        } else if (next === '$' || next === '`' || next === '"' || next === '\\') {
          cur += next;
          safeCur += maskAngle(next);
        } else {
          cur += `\\${next}`;
          safeCur += maskAngle(`\\${next}`);
        }
      } else {
        cur += ch;
        safeCur += maskAngle(ch);
      }
      hasTok = true;
    } else if (ch === '$' && cmd[i + 1] === "'") {
      const dec = decodeAnsiCEscape(cmd, i + 2);
      cur += dec.value;
      safeCur += maskAngle(dec.value);
      i = dec.endIndex;
      hasTok = true;
      isAnsiC = true;
    } else if (preserveSubst && ch === '$' && cmd[i + 1] === '(') {
      const end = scanParenSubst(cmd, i + 2);
      if (end >= 0) {
        const span = cmd.slice(i, end + 1);
        cur += span;
        safeCur += maskAngle(span);
        hasTok = true;
        i = end;
        continue;
      }
      cur += ch;
      safeCur += ch;
      hasTok = true;
    } else if (preserveSubst && ch === '`') {
      const end = scanBacktickSubst(cmd, i + 1);
      if (end >= 0) {
        const span = cmd.slice(i, end + 1);
        cur += span;
        safeCur += maskAngle(span);
        hasTok = true;
        i = end;
        continue;
      }
      cur += ch;
      safeCur += ch;
      hasTok = true;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
      hasTok = true;
    } else if (ch === '\\' && i + 1 < cmd.length) {
      i += 1;
      if (preserveSubst && cmd[i] === '\n') continue;
      cur += cmd[i];
      safeCur += maskAngle(cmd[i]);
      hasTok = true;
    } else if (ch === '&' && cmd[i + 1] === '&') {
      pushOp('&&');
      i += 1;
    } else if (ch === '&' && cmd[i + 1] === '>') {
      // Preserve &>, &>>, and &>| without splitting on & or |.
      cur += '&>';
      safeCur += '&>';
      hasUnquotedRedir = true;
      hasTok = true;
      i += 1;
      if (cmd[i + 1] === '>' || cmd[i + 1] === '|') {
        i += 1;
        cur += cmd[i];
        safeCur += cmd[i];
      }
    } else if (preserveSubst && (ch === '<' || ch === '>') && cmd[i + 1] === '(' && cmd[i - 1] !== ch) {
      const end = scanParenSubst(cmd, i + 2);
      if (end >= 0) {
        const span = cmd.slice(i, end + 1);
        cur += span;
        safeCur += maskAngle(span);
        hasTok = true;
        i = end;
        continue;
      }
      cur += ch;
      safeCur += ch;
      hasTok = true;
    } else if (ch === '>' && (cmd[i + 1] === '|' || cmd[i + 1] === '>')) {
      // Preserve POSIX noclobber redirect >| and append >> without splitting on |.
      cur += ch + cmd[i + 1];
      safeCur += ch + cmd[i + 1];
      hasUnquotedRedir = true;
      hasTok = true;
      i += 1;
    } else if (ch === '>' || ch === '<') {
      cur += ch;
      safeCur += ch;
      hasUnquotedRedir = true;
      hasTok = true;
    } else if (ch === '|' && cmd[i + 1] === '|') {
      pushOp('||');
      i += 1;
    } else if (ch === '|' && cmd[i + 1] === '&') {
      pushOp('|&');
      i += 1;
    } else if (/[;&|()\n]/.test(ch)) {
      pushOp(ch);
    } else if (/\s/.test(ch)) {
      flush();
    } else {
      cur += ch;
      safeCur += ch;
      hasTok = true;
    }
  }
  flush();
  return tokens;
}

function tokenizeSimpleShell(cmd) {
  return tokenizeSimpleShellMeta(cmd).map((t) => t.value);
}

function isProtectedBranchName(name) {
  return name === 'main' || name === 'master' || /^release\/[^\s:]+$/.test(name);
}

function stripUnquotedComments(command, depth = 0) {
  const s = String(command || '');
  let out = '';
  let quote = null;
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if (quote !== null) {
      out += ch;
      if (ch === quote) quote = null;
      else if (quote === '"' && ch === '\\' && i + 1 < s.length) {
        i += 1;
        out += s[i];
      }
      continue;
    }
    if (ch === '\\' && i + 1 < s.length) {
      out += ch + s[i + 1];
      i += 1;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      out += ch;
      continue;
    }
    if (ch === '`' && depth <= 8) {
      // Match bash two-pass backtick parsing: find the outer unescaped closing `,
      // unescape one layer (\\, \`, \$), recursively strip comments at the inner level,
      // and preserve the original raw body if nothing was stripped.
      let j = i + 1;
      while (j < s.length) {
        if (s[j] === '\\' && j + 1 < s.length) {
          j += 2;
          continue;
        }
        if (s[j] === '`') break;
        j += 1;
      }
      if (j >= s.length) {
        out += s.slice(i);
        break;
      }
      const rawBody = s.slice(i + 1, j);
      const unescaped = rawBody.replace(/\\([\\`$])/g, '$1');
      const stripped = stripUnquotedComments(unescaped, depth + 1);
      if (stripped === unescaped) {
        out += '`' + rawBody + '`';
      } else {
        const reescaped = stripped.replace(/([`$])|\\(?=[\\`$])/g, '\\$&');
        out += '`' + reescaped + '`';
      }
      i = j;
      continue;
    }
    if (ch === '#' && isUnquotedCommentHash(s, i, 0)) {
      const nl = s.indexOf('\n', i);
      if (nl < 0) break;
      out += '\n';
      i = nl;
      continue;
    }
    out += ch;
  }
  return out;
}

const PASSIVE_DISPLAY_BINS = new Set(['echo', 'printf', 'grep', 'egrep', 'fgrep', 'rg']);
const SHELL_EXEC_BINS = new Set(['sh', 'bash', 'zsh', 'dash', 'ksh', 'pwsh', 'powershell']);
const WRAPPER_BINS = new Set([
  'env', 'sudo', 'doas', 'xargs', 'nice', 'nohup', 'time', 'exec', 'command', 'builtin', 'stdbuf', 'winpty',
]);

function splitTopLevelTokenMetas(tokenMetas) {
  const ops = new Set(['&&', '||', ';', '&', '|', '|&', '(', ')', '\n']);
  const groups = [];
  let cur = [];
  for (const tm of tokenMetas) {
    if ((tm.isOp || !tm.hasUnquotedRedir) && ops.has(tm.value)) {
      if (cur.length > 0) {
        groups.push({ tokenMetas: cur, tokens: cur.map((x) => x.value), nextOp: tm.value });
        cur = [];
      }
    } else {
      cur.push(tm);
    }
  }
  if (cur.length > 0) groups.push({ tokenMetas: cur, tokens: cur.map((x) => x.value), nextOp: '' });
  return groups;
}

function splitTopLevelTokens(tokens) {
  const ops = new Set(['&&', '||', ';', '&', '|', '|&', '(', ')', '\n']);
  const groups = [];
  let cur = [];
  for (const tok of tokens) {
    if (ops.has(tok)) {
      if (cur.length > 0) {
        groups.push({ tokens: cur, nextOp: tok });
        cur = [];
      }
    } else {
      cur.push(tok);
    }
  }
  if (cur.length > 0) groups.push({ tokens: cur, nextOp: '' });
  return groups;
}

const SHELL_PREFIX_KEYWORDS = new Set(['do', 'then', 'else', 'elif', '!', '{']);
const TIMEOUT_DURATION_RE =
  /^[ \t\n\r\v\f]*[+-]?(?:inf(?:inity)?|0x(?:[0-9a-f]+(?:\.[0-9a-f]*)?|\.[0-9a-f]+)(?:p[+-]?\d+)?|(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)[smhd]?$/i;
const WRAPPER_OPT_SPECS = {
  env: {
    valueShortOpts: new Set(['u', 'C', 'S', 'a']),
    valueLongOpts: new Set(['--unset', '--chdir', '--split-string', '--argv0']),
    allLongOpts: [
      '--ignore-environment', '--null', '--unset', '--chdir', '--split-string', '--argv0',
      '--block-signal', '--default-signal', '--ignore-signal', '--list-signal-handling',
      '--debug', '--help', '--version',
    ],
    allowBareDash: true,
  },
  nice: {
    valueShortOpts: new Set(['n']),
    valueLongOpts: new Set(['--adjustment']),
    allLongOpts: ['--adjustment', '--help', '--version'],
  },
  sudo: {
    valueShortOpts: new Set(['u', 'g', 'C', 'D', 'h', 'p', 'R', 'r', 't', 'T', 'U']),
    valueLongOpts: new Set([
      '--user', '--group', '--close-from', '--chdir', '--host', '--prompt',
      '--chroot', '--role', '--type', '--command-timeout', '--other-user',
    ]),
    allLongOpts: [
      '--askpass', '--background', '--bell', '--close-from', '--chdir', '--preserve-env',
      '--edit', '--group', '--set-home', '--help', '--host', '--login', '--remove-timestamp',
      '--reset-timestamp', '--list', '--non-interactive', '--preserve-groups', '--prompt',
      '--chroot', '--role', '--stdin', '--shell', '--type', '--command-timeout',
      '--other-user', '--user', '--version', '--validate',
    ],
  },
  stdbuf: {
    valueShortOpts: new Set(['i', 'o', 'e']),
    valueLongOpts: new Set(['--input', '--output', '--error']),
    allLongOpts: ['--input', '--output', '--error', '--help', '--version'],
  },
  xargs: {
    valueShortOpts: new Set(['a', 'd', 'E', 'I', 'L', 'n', 'P', 's']),
    valueLongOpts: new Set([
      '--arg-file', '--delimiter', '--max-lines', '--max-args',
      '--max-procs', '--max-chars', '--process-slot-var',
    ]),
    allLongOpts: [
      '--null', '--arg-file', '--delimiter', '--eof', '--replace', '--max-lines',
      '--max-args', '--open-tty', '--max-procs', '--interactive', '--process-slot-var',
      '--no-run-if-empty', '--max-chars', '--show-limits', '--verbose', '--exit',
      '--help', '--version',
    ],
  },
  timeout: {
    valueShortOpts: new Set(['k', 's']),
    valueLongOpts: new Set(['--kill-after', '--signal']),
    allLongOpts: [
      '--preserve-status', '--foreground', '--kill-after', '--signal',
      '--verbose', '--help', '--version',
    ],
  },
  exec: {
    valueShortOpts: new Set(['a']),
    valueLongOpts: new Set(),
    allLongOpts: [],
  },
};

function isWrapperValueLongOpt(optName, spec) {
  if (spec.valueLongOpts.has(optName)) return true;
  if (!spec.allLongOpts || optName.length < 3 || !optName.startsWith('--')) return false;
  const matches = spec.allLongOpts.filter((opt) => opt.startsWith(optName));
  return matches.length === 1 && spec.valueLongOpts.has(matches[0]);
}

function isWrapperUniqueLongOpt(optName, targetLongOpt, allLongOpts) {
  if (optName === targetLongOpt) return true;
  if (optName.length < 3 || !optName.startsWith('--')) return false;
  const matches = allLongOpts.filter((opt) => opt.startsWith(optName));
  return matches.length === 1 && matches[0] === targetLongOpt;
}

function skipShortOrLongWrapperOpts(tokens, startIdx, spec) {
  let i = startIdx;
  while (i < tokens.length) {
    const t = tokens[i];
    if (t === '--') {
      i += 1;
      break;
    }
    if (spec.allowBareDash && t === '-') {
      i += 1;
      continue;
    }
    if (!t.startsWith('-') || t === '-') break;
    if (t.startsWith('--')) {
      i += 1;
      if (!t.includes('=') && isWrapperValueLongOpt(t, spec) && i < tokens.length) i += 1;
      continue;
    }
    // Short flag or cluster: if the flag takes a mandatory value and ends the token, consume the next token.
    const flags = t.slice(1);
    let consumesNext = false;
    for (let k = 0; k < flags.length; k += 1) {
      if (spec.valueShortOpts.has(flags[k])) {
        consumesNext = k === flags.length - 1;
        break;
      }
    }
    i += consumesNext && i + 1 < tokens.length ? 2 : 1;
  }
  return i;
}

function skipLeadingWrappers(tokens) {
  let i = 0;
  while (i < tokens.length) {
    const t = tokens[i];
    if (SHELL_PREFIX_KEYWORDS.has(t)) {
      i += 1;
      continue;
    }
    if (/^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(t)) {
      i += 1;
      continue;
    }
    const base = normalizeSlashes(t).split('/').pop().toLowerCase().replace(/\.exe$/, '');
    const spec = WRAPPER_OPT_SPECS[base];
    if (spec) {
      i = skipShortOrLongWrapperOpts(tokens, i + 1, spec);
      if (base === 'timeout' && i < tokens.length && TIMEOUT_DURATION_RE.test(tokens[i])) i += 1;
      continue;
    }
    if (WRAPPER_BINS.has(base)) {
      i += 1;
      while (i < tokens.length && tokens[i].startsWith('-')) i += 1;
      continue;
    }
    break;
  }
  return i;
}

const MAX_CMD_DEPTH = 4;
const MAX_ENV_SPLIT_EXPANSIONS = 16;

function splitEnvString(raw) {
  const s = String(raw ?? '');
  const tokens = [];
  let cur = '';
  let quote = null;
  let hasTok = false;
  const flush = () => {
    if (hasTok) {
      tokens.push(cur);
      cur = '';
      hasTok = false;
    }
  };
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if (quote === "'") {
      if (ch === "'") {
        quote = null;
      } else if (ch === '\\' && i + 1 < s.length && (s[i + 1] === '\\' || s[i + 1] === "'")) {
        i += 1;
        cur += s[i];
      } else {
        cur += ch;
      }
      hasTok = true;
      continue;
    }
    if (quote === '"') {
      if (ch === '"') {
        quote = null;
        continue;
      }
      if (ch === '\\' && i + 1 < s.length) {
        const next = s[i + 1];
        if (next === 'c') {
          flush();
          return tokens;
        }
        i += 1;
        if (next === '_') cur += ' ';
        else if (next === 't') cur += '\t';
        else if (next === 'n') cur += '\n';
        else if (next === 'r') cur += '\r';
        else if (next === 'v') cur += '\v';
        else if (next === 'f') cur += '\f';
        else cur += next;
        hasTok = true;
        continue;
      }
      cur += ch;
      hasTok = true;
      continue;
    }
    // Unquoted mode follows GNU coreutils env parse_split_string semantics.
    if (ch === '\\' && i + 1 < s.length) {
      const next = s[i + 1];
      i += 1;
      if (next === '_') {
        flush();
      } else if (next === 'c') {
        flush();
        return tokens;
      } else if (next === 't') {
        cur += '\t';
        hasTok = true;
      } else if (next === 'n') {
        cur += '\n';
        hasTok = true;
      } else if (next === 'r') {
        cur += '\r';
        hasTok = true;
      } else if (next === 'v') {
        cur += '\v';
        hasTok = true;
      } else if (next === 'f') {
        cur += '\f';
        hasTok = true;
      } else {
        cur += next;
        hasTok = true;
      }
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      hasTok = true;
      continue;
    }
    if (ch === '#' && !hasTok) {
      break;
    }
    if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r' || ch === '\v' || ch === '\f') {
      flush();
      continue;
    }
    cur += ch;
    hasTok = true;
  }
  flush();
  return tokens;
}

function resolveEnvSplitTokenMetas(tokenMetas, baseDepth = 0) {
  const envSpec = WRAPPER_OPT_SPECS.env;
  const argv = tokenMetas.map((tm) => ({ ...tm, splitDepth: tm.splitDepth || 0 }));
  let expanded = false;
  let splitCount = 0;
  let i = 0;
  while (i < argv.length) {
    const t = argv[i].value;
    if (SHELL_PREFIX_KEYWORDS.has(t) || /^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(t)) {
      i += 1;
      continue;
    }
    const base = normalizeSlashes(t).split('/').pop().toLowerCase().replace(/\.exe$/, '');
    if (base === 'env') {
      let j = i + 1;
      let envExpanded = false;
      const pendingEnvOps = [];
      while (j < argv.length) {
        const opt = argv[j].value;
        if (opt === '--') {
          j += 1;
          break;
        }
        if (opt === '-') {
          pendingEnvOps.push({ type: 'ignore' });
          j += 1;
          continue;
        }
        if (!opt.startsWith('-')) break;
        if (opt.startsWith('--')) {
          const eqIdx = opt.indexOf('=');
          const optName = eqIdx >= 0 ? opt.slice(0, eqIdx) : opt;
          const optVal = eqIdx >= 0 ? opt.slice(eqIdx + 1) : undefined;
          if (isWrapperUniqueLongOpt(optName, '--split-string', envSpec.allLongOpts)) {
            const hasNext = optVal === undefined && j + 1 < argv.length;
            const rawSplit = optVal !== undefined ? optVal : (hasNext ? argv[j + 1].value : null);
            const consumeCount = hasNext ? 2 : 1;
            if (rawSplit !== null) {
              const parentDepth = Math.max(argv[j].splitDepth || 0, hasNext ? (argv[j + 1].splitDepth || 0) : 0);
              if (baseDepth + parentDepth + 1 > MAX_CMD_DEPTH || splitCount >= MAX_ENV_SPLIT_EXPANSIONS) {
                return { overflow: true, tokenMetas: [] };
              }
              splitCount += 1;
              expanded = true;
              envExpanded = true;
              const spliced = splitEnvString(rawSplit).map((val) => ({
                value: val,
                redirectSafeValue: val.replace(/[<>]/g, '\x02'),
                hasUnquotedRedir: false,
                isAnsiC: false,
                splitDepth: parentDepth + 1,
              }));
              argv.splice(j, consumeCount, ...spliced);
              // Re-inspect spliced tokens in place to match GNU env getopt_long semantics.
              continue;
            }
            j += consumeCount;
            continue;
          }
          if (isWrapperUniqueLongOpt(optName, '--ignore-environment', envSpec.allLongOpts)) {
            pendingEnvOps.push({ type: 'ignore' });
            j += 1;
            continue;
          }
          if (isWrapperUniqueLongOpt(optName, '--unset', envSpec.allLongOpts)) {
            const val = optVal !== undefined ? optVal : (j + 1 < argv.length ? argv[j + 1].value : undefined);
            if (val !== undefined) pendingEnvOps.push({ type: 'unset', name: val });
            j += optVal === undefined && j + 1 < argv.length ? 2 : 1;
            continue;
          }
          j += 1;
          if (optVal === undefined && isWrapperValueLongOpt(optName, envSpec) && j < argv.length) {
            j += 1;
          }
          continue;
        }
        const flags = opt.slice(1);
        let consumesNext = false;
        let splicedInPlace = false;
        for (let k = 0; k < flags.length; k += 1) {
          const fc = flags[k];
          if (fc === 'i') {
            pendingEnvOps.push({ type: 'ignore' });
            continue;
          }
          if (fc === 'u') {
            const inlineVal = k < flags.length - 1 ? flags.slice(k + 1) : undefined;
            const val = inlineVal !== undefined ? inlineVal : (j + 1 < argv.length ? argv[j + 1].value : undefined);
            if (val !== undefined) pendingEnvOps.push({ type: 'unset', name: val });
            consumesNext = inlineVal === undefined;
            break;
          }
          if (fc === 'S') {
            const inlineVal = k < flags.length - 1 ? flags.slice(k + 1) : undefined;
            const hasNext = inlineVal === undefined && j + 1 < argv.length;
            const rawSplit = inlineVal !== undefined ? inlineVal : (hasNext ? argv[j + 1].value : null);
            const consumeCount = hasNext ? 2 : 1;
            if (rawSplit !== null) {
              const parentDepth = Math.max(argv[j].splitDepth || 0, hasNext ? (argv[j + 1].splitDepth || 0) : 0);
              if (baseDepth + parentDepth + 1 > MAX_CMD_DEPTH || splitCount >= MAX_ENV_SPLIT_EXPANSIONS) {
                return { overflow: true, tokenMetas: [] };
              }
              splitCount += 1;
              expanded = true;
              envExpanded = true;
              const spliced = splitEnvString(rawSplit).map((val) => ({
                value: val,
                redirectSafeValue: val.replace(/[<>]/g, '\x02'),
                hasUnquotedRedir: false,
                isAnsiC: false,
                splitDepth: parentDepth + 1,
              }));
              argv.splice(j, consumeCount, ...spliced);
              splicedInPlace = true;
            } else {
              j += consumeCount;
              splicedInPlace = true;
            }
            break;
          }
          if (envSpec.valueShortOpts.has(fc)) {
            consumesNext = k === flags.length - 1;
            break;
          }
        }
        if (!splicedInPlace) {
          j += consumesNext && j + 1 < argv.length ? 2 : 1;
        }
      }
      if (envExpanded) {
        // Drop `env` and its parsed options, retaining any prefix assignments/wrappers
        // and attaching any dropped -i/-u operations to the next token so per-command clears survive.
        argv.splice(i, j - i);
        if (pendingEnvOps.length > 0 && i < argv.length) {
          const prevOps = argv[i].envOpsBefore || [];
          argv[i] = { ...argv[i], envOpsBefore: [...prevOps, ...pendingEnvOps] };
        }
        continue;
      }
      i = j;
      continue;
    }
    const spec = WRAPPER_OPT_SPECS[base];
    if (spec) {
      const tokStrings = argv.map((tm) => tm.value);
      i = skipShortOrLongWrapperOpts(tokStrings, i + 1, spec);
      if (base === 'timeout' && i < tokStrings.length && TIMEOUT_DURATION_RE.test(tokStrings[i])) i += 1;
      continue;
    }
    if (WRAPPER_BINS.has(base)) {
      i += 1;
      while (i < argv.length && argv[i].value.startsWith('-')) i += 1;
      continue;
    }
    break;
  }
  return expanded ? { overflow: false, tokenMetas: argv } : null;
}

function scanBacktickSubst(s, startAfterOpen) {
  let j = startAfterOpen;
  while (j < s.length) {
    const ch = s[j];
    if (ch === '\\' && j + 1 < s.length) {
      j += 2;
      continue;
    }
    if (ch === '`') return j;
    j += 1;
  }
  return -1;
}

function isShellWordBoundary(ch) {
  return ch === undefined || /[\s;|&()<>]/.test(ch);
}

function collapseLineContinuations(s) {
  let out = '';
  let quote = null;
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if (quote === "'") {
      out += ch;
      if (ch === "'") quote = null;
      continue;
    }
    if (ch === '\\' && i + 1 < s.length) {
      if (s[i + 1] === '\n') {
        i += 1;
        continue;
      }
      out += ch + s[i + 1];
      i += 1;
      continue;
    }
    if (ch === '"' || (quote === null && ch === "'")) {
      quote = quote === ch ? null : ch;
    }
    out += ch;
  }
  return out;
}

function isUnquotedCommentHash(s, i, startIdx = 0) {
  let prev = i - 1;
  // Walk backward past immediately preceding odd-backslash `\\\n` line continuations.
  while (prev >= startIdx && s[prev] === '\n') {
    let bs = 0;
    let k = prev - 1;
    while (k >= startIdx && s[k] === '\\') {
      bs += 1;
      k -= 1;
    }
    if (bs % 2 === 1) {
      prev -= 2;
      continue;
    }
    break;
  }
  return prev < startIdx || /[\s;|&(]/.test(s[prev]);
}

const FUNC_RESERVED_WORDS = new Set([
  'case', 'esac', 'if', 'then', 'elif', 'else', 'fi', 'for', 'select', 'while', 'until',
  'do', 'done', 'in', 'time', 'coproc', 'function', '!', '{', '}',
]);

function scanParenSubst(s, startAfterOpen) {
  let depth = 1;
  let innerQuote = null;
  let atCmdPos = true;
  let inTimePrefix = false;
  let afterCoproc = false;
  let afterFuncKeyword = false;
  let afterFuncName = false;
  let funcParenDepth = 0;
  const caseStack = []; // { parenDepth, state: 'header' | 'pattern' | 'body', patternStart }
  let j = startAfterOpen;

  const readUnquotedWord = (pos) => {
    let k = pos;
    let word = '';
    while (k < s.length) {
      if (s[k] === '\\' && s[k + 1] === '\n') {
        k += 2;
        continue;
      }
      if (
        isShellWordBoundary(s[k]) ||
        s[k] === '"' ||
        s[k] === "'" ||
        s[k] === '`' ||
        s[k] === '\\' ||
        (s[k] === '$' && s[k + 1] === '(')
      ) {
        break;
      }
      word += s[k];
      k += 1;
    }
    return { end: k, word };
  };

  while (j < s.length) {
    const ch = s[j];
    if (innerQuote === "'") {
      if (ch === "'") innerQuote = null;
      j += 1;
      continue;
    }
    if (ch === '\\' && j + 1 < s.length) {
      if (s[j + 1] === '\n') {
        j += 2;
        continue;
      }
      atCmdPos = false;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      j += 2;
      continue;
    }
    if (innerQuote === '"') {
      if (ch === '"') {
        innerQuote = null;
      } else if (ch === '$' && s[j + 1] === '(') {
        const endSub = scanParenSubst(s, j + 2);
        j = endSub >= 0 ? endSub + 1 : s.length;
        continue;
      } else if (ch === '`') {
        const endBt = scanBacktickSubst(s, j + 1);
        j = endBt >= 0 ? endBt + 1 : s.length;
        continue;
      }
      j += 1;
      continue;
    }
    if (ch === '"' || ch === "'") {
      innerQuote = ch;
      atCmdPos = false;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === depth && top.state === 'pattern') top.patternStart = false;
      j += 1;
      continue;
    }
    if (ch === '#' && isUnquotedCommentHash(s, j, startAfterOpen)) {
      const nl = s.indexOf('\n', j);
      j = nl >= 0 ? nl + 1 : s.length;
      continue;
    }
    if (ch === '$' && s[j + 1] === '(') {
      atCmdPos = false;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      depth += 1;
      j += 2;
      continue;
    }
    if ((ch === '<' || ch === '>') && s[j + 1] === '(' && s[j - 1] !== ch) {
      atCmdPos = true;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      depth += 1;
      j += 2;
      continue;
    }
    if (ch === '`') {
      atCmdPos = false;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      const endBt = scanBacktickSubst(s, j + 1);
      j = endBt >= 0 ? endBt + 1 : s.length;
      continue;
    }

    const top = caseStack[caseStack.length - 1];
    if (top && top.parenDepth === depth) {
      if (top.state === 'pattern') {
        if (ch === '(' && top.patternStart) {
          top.patternStart = false;
          j += 1;
          continue;
        }
        if (ch === ')') {
          top.state = 'body';
          top.patternStart = false;
          atCmdPos = true;
          inTimePrefix = false;
          afterCoproc = false;
          j += 1;
          continue;
        }
      } else if (top.state === 'body' && ch === ';') {
        if (s[j + 1] === ';' && s[j + 2] === '&') {
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          inTimePrefix = false;
          afterCoproc = false;
          j += 3;
          continue;
        }
        if (s[j + 1] === ';' || s[j + 1] === '&') {
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          inTimePrefix = false;
          afterCoproc = false;
          j += 2;
          continue;
        }
      }
    }

    if (ch === '(') {
      depth += 1;
      funcParenDepth = afterFuncName ? depth : 0;
      afterFuncName = false;
      afterFuncKeyword = false;
      atCmdPos = true;
      inTimePrefix = false;
      afterCoproc = false;
      j += 1;
      continue;
    }
    if (ch === ')') {
      const closedFuncParens = funcParenDepth > 0 && funcParenDepth === depth;
      funcParenDepth = 0;
      afterFuncName = false;
      afterFuncKeyword = false;
      depth -= 1;
      atCmdPos = closedFuncParens;
      inTimePrefix = false;
      afterCoproc = false;
      if (depth === 0) return j;
      j += 1;
      continue;
    }
    if (ch === ';' || ch === '&' || ch === '|' || ch === '\n') {
      atCmdPos = true;
      inTimePrefix = false;
      afterCoproc = false;
      afterFuncKeyword = false;
      afterFuncName = false;
      funcParenDepth = 0;
      j += 1;
      continue;
    }
    if (/\s/.test(ch)) {
      j += 1;
      continue;
    }

    const { end: wEnd, word } = readUnquotedWord(j);
    if (
      wEnd > j &&
      isShellWordBoundary(s[wEnd]) &&
      (j === startAfterOpen || isShellWordBoundary(s[j - 1]))
    ) {
      if (top && top.parenDepth === depth) {
        if (top.state === 'header' && word === 'in') {
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          inTimePrefix = false;
          afterCoproc = false;
          j = wEnd;
          continue;
        }
        if (top.state === 'pattern' && top.patternStart && word === 'esac') {
          caseStack.pop();
          atCmdPos = false;
          inTimePrefix = false;
          afterCoproc = false;
          j = wEnd;
          continue;
        }
        if (top.state === 'pattern') {
          top.patternStart = false;
          j = wEnd;
          continue;
        }
        if (top.state === 'body' && atCmdPos && word === 'esac') {
          caseStack.pop();
          atCmdPos = false;
          inTimePrefix = false;
          afterCoproc = false;
          j = wEnd;
          continue;
        }
      }
      if (atCmdPos && word === 'case') {
        caseStack.push({ parenDepth: depth, state: 'header', patternStart: false });
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
        j = wEnd;
        continue;
      }
      if (atCmdPos && word === 'function') {
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = true;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (afterFuncKeyword) {
        // `function NAME { ... }` or `function NAME() { ... }`
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = true;
        funcParenDepth = 0;
      } else if (atCmdPos && word === 'time') {
        atCmdPos = true;
        inTimePrefix = true;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (inTimePrefix && (word === '-p' || word === '--')) {
        atCmdPos = true;
        inTimePrefix = word !== '--';
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (atCmdPos && word === 'coproc') {
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = true;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (
        atCmdPos &&
        (word === 'then' ||
          word === 'do' ||
          word === 'else' ||
          word === 'elif' ||
          word === 'if' ||
          word === 'while' ||
          word === 'until' ||
          word === '!' ||
          word === '{')
      ) {
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (afterCoproc && /^[A-Za-z_][A-Za-z0-9_]*$/.test(word)) {
        // Optional coproc NAME before compound command (e.g. `coproc MYPROC case ... in`).
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (
        atCmdPos &&
        !FUNC_RESERVED_WORDS.has(word) &&
        /^[^\s;|&()<>"'`\\$]+$/.test(word) &&
        !/^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(word)
      ) {
        // Potential `NAME() { ... }` or `NAME() case ...` function header.
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = true;
        funcParenDepth = 0;
      } else {
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      }
      j = wEnd;
      continue;
    }

    atCmdPos = false;
    inTimePrefix = false;
    afterCoproc = false;
    afterFuncKeyword = false;
    afterFuncName = false;
    funcParenDepth = 0;
    if (top && top.parenDepth === depth && top.state === 'pattern') top.patternStart = false;
    j += 1;
  }
  return -1;
}

function extractCommandSubstitutions(command) {
  const s = String(command || '');
  const subs = [];
  let quote = null;
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if (quote === "'") {
      if (ch === "'") quote = null;
      continue;
    }
    if (ch === '\\' && i + 1 < s.length) {
      i += 1;
      continue;
    }
    if (ch === '"' || (quote === null && ch === "'")) {
      quote = quote === ch ? null : ch;
      continue;
    }
    if (ch === '$' && s[i + 1] === '(') {
      const end = scanParenSubst(s, i + 2);
      if (end >= 0) {
        subs.push(s.slice(i + 2, end));
        i = end;
      }
      continue;
    }
    if (quote === null && (ch === '<' || ch === '>') && s[i + 1] === '(' && s[i - 1] !== ch) {
      const end = scanParenSubst(s, i + 2);
      if (end >= 0) {
        subs.push(s.slice(i + 2, end));
        i = end;
      }
      continue;
    }
    if (ch === '`') {
      const end = scanBacktickSubst(s, i + 1);
      if (end >= 0) {
        const inner = s.slice(i + 1, end).replace(/\\([\\"`$])/g, '$1');
        subs.push(inner);
        i = end;
      }
    }
  }
  return subs;
}

function getMaxSplitDepth(tokenMetas) {
  let max = 0;
  for (const tm of tokenMetas) {
    if (tm.splitDepth && tm.splitDepth > max) max = tm.splitDepth;
  }
  return max;
}

const MAX_SUBSHELL_DEPTH = 64;

function parseRawGroupStream(command) {
  const s = String(command || '');
  const events = [];
  let start = 0;
  let quote = null;
  let atCmdPos = true;
  let inTimePrefix = false;
  let afterCoproc = false;
  let afterFuncKeyword = false;
  let afterFuncName = false;
  let funcParenDepth = 0;
  let parenDepth = 0;
  let ifDepth = 0;
  let loopDepth = 0;
  let braceDepth = 0;
  let malformed = false;
  let sawCloseOrCmd = false;
  const caseStack = []; // { parenDepth, state: 'header' | 'pattern' | 'body', patternStart }
  const pendingCondStack = [false];

  const compoundDepthNow = () => ifDepth + loopDepth + braceDepth + caseStack.length;

  const canClearNow = () =>
    !malformed &&
    compoundDepthNow() === 0 &&
    !pendingCondStack[pendingCondStack.length - 1];

  const updateCondForOp = (op) => {
    if (op === '&&' || op === '||') {
      pendingCondStack[pendingCondStack.length - 1] = true;
      sawCloseOrCmd = false;
    } else if (op === ';' || op === '&' || op === '\n') {
      if (sawCloseOrCmd) {
        pendingCondStack[pendingCondStack.length - 1] = false;
        sawCloseOrCmd = false;
      }
    } else if (op === '|' || op === '|&') {
      sawCloseOrCmd = false;
    }
  };

  const resetPrefixFlags = () => {
    inTimePrefix = false;
    afterCoproc = false;
    afterFuncKeyword = false;
    afterFuncName = false;
    funcParenDepth = 0;
  };

  const flush = (end, nextOp, canClear = canClearNow()) => {
    const raw = s.slice(start, end);
    const compoundDepth = compoundDepthNow();
    if (raw.trim().length > 0) {
      events.push({ kind: 'group', raw, nextOp, canClear, compoundDepth });
      sawCloseOrCmd = true;
    } else if (nextOp) {
      events.push({ kind: 'op', op: nextOp, compoundDepth });
    }
    updateCondForOp(nextOp);
  };

  const readUnquotedWord = (pos) => {
    let k = pos;
    let word = '';
    while (k < s.length) {
      if (s[k] === '\\' && s[k + 1] === '\n') {
        k += 2;
        continue;
      }
      if (
        isShellWordBoundary(s[k]) ||
        s[k] === '"' ||
        s[k] === "'" ||
        s[k] === '`' ||
        s[k] === '\\' ||
        (s[k] === '$' && s[k + 1] === '(')
      ) {
        break;
      }
      word += s[k];
      k += 1;
    }
    return { end: k, word };
  };

  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    if (quote === "'") {
      if (ch === "'") quote = null;
      continue;
    }
    if (ch === '\\' && i + 1 < s.length) {
      if (s[i + 1] === '\n') {
        i += 1;
        continue;
      }
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      i += 1;
      continue;
    }
    if (quote === '"') {
      if (ch === '"') {
        quote = null;
      } else if (ch === '$' && s[i + 1] === '(') {
        const end = scanParenSubst(s, i + 2);
        if (end >= 0) i = end;
        else malformed = true;
      } else if (ch === '`') {
        const end = scanBacktickSubst(s, i + 1);
        if (end >= 0) i = end;
        else malformed = true;
      }
      continue;
    }
    if (ch === '$' && s[i + 1] === "'") {
      const dec = decodeAnsiCEscape(s, i + 2);
      i = dec.endIndex;
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      continue;
    }
    if (ch === '$' && s[i + 1] === '(') {
      const end = scanParenSubst(s, i + 2);
      if (end >= 0) i = end;
      else malformed = true;
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      continue;
    }
    if ((ch === '<' || ch === '>') && s[i + 1] === '(' && s[i - 1] !== ch) {
      const end = scanParenSubst(s, i + 2);
      if (end >= 0) i = end;
      else malformed = true;
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      continue;
    }
    if (ch === '`') {
      const end = scanBacktickSubst(s, i + 1);
      if (end >= 0) i = end;
      else malformed = true;
      atCmdPos = false;
      resetPrefixFlags();
      const top = caseStack[caseStack.length - 1];
      if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
      continue;
    }

    const top = caseStack[caseStack.length - 1];
    if (top && top.parenDepth === parenDepth) {
      if (top.state === 'pattern') {
        if (ch === '(' && top.patternStart) {
          top.patternStart = false;
          continue;
        }
        if (ch === ')') {
          flush(i, ';;', false);
          top.state = 'body';
          top.patternStart = false;
          atCmdPos = true;
          resetPrefixFlags();
          start = i + 1;
          continue;
        }
        if (ch === '|') {
          // '|' alternates patterns inside a case arm rather than starting a pipeline.
          continue;
        }
      } else if (top.state === 'body' && ch === ';') {
        if (s[i + 1] === ';' && s[i + 2] === '&') {
          flush(i, ';;', false);
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          resetPrefixFlags();
          i += 2;
          start = i + 1;
          continue;
        }
        if (s[i + 1] === ';' || s[i + 1] === '&') {
          flush(i, ';;', false);
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          resetPrefixFlags();
          i += 1;
          start = i + 1;
          continue;
        }
      }
    }

    if (ch === '&' && s[i + 1] === '&') {
      flush(i, '&&');
      i += 1;
      start = i + 1;
      atCmdPos = true;
      resetPrefixFlags();
      continue;
    }
    if (ch === '&' && s[i + 1] === '>') {
      i += 1;
      if (s[i + 1] === '>' || s[i + 1] === '|') i += 1;
      continue;
    }
    if ((ch === '>' && (s[i + 1] === '|' || s[i + 1] === '>' || s[i + 1] === '&')) || (ch === '<' && s[i + 1] === '&')) {
      i += 1;
      continue;
    }
    if (ch === '|' && s[i + 1] === '|') {
      flush(i, '||');
      i += 1;
      start = i + 1;
      atCmdPos = true;
      resetPrefixFlags();
      continue;
    }
    if (ch === '|' && s[i + 1] === '&') {
      flush(i, '|&');
      i += 1;
      start = i + 1;
      atCmdPos = true;
      resetPrefixFlags();
      continue;
    }
    if (ch === '(') {
      flush(i, '');
      events.push({ kind: 'enterParen' });
      parenDepth += 1;
      pendingCondStack.push(false);
      sawCloseOrCmd = false;
      funcParenDepth = afterFuncName ? parenDepth : 0;
      afterFuncName = false;
      afterFuncKeyword = false;
      atCmdPos = true;
      inTimePrefix = false;
      afterCoproc = false;
      start = i + 1;
      continue;
    }
    if (ch === ')') {
      flush(i, '');
      events.push({ kind: 'exitParen' });
      const closedFuncParens = funcParenDepth > 0 && funcParenDepth === parenDepth;
      funcParenDepth = 0;
      afterFuncName = false;
      afterFuncKeyword = false;
      if (parenDepth > 0) {
        parenDepth -= 1;
        pendingCondStack.pop();
        sawCloseOrCmd = true;
      } else {
        malformed = true;
      }
      atCmdPos = closedFuncParens;
      inTimePrefix = false;
      afterCoproc = false;
      start = i + 1;
      continue;
    }
    if (/[;&|\n]/.test(ch)) {
      flush(i, ch);
      start = i + 1;
      atCmdPos = true;
      resetPrefixFlags();
      continue;
    }
    if (/\s/.test(ch)) continue;

    const { end: wEnd, word } = readUnquotedWord(i);
    if (
      wEnd > i &&
      isShellWordBoundary(s[wEnd]) &&
      (i === 0 || isShellWordBoundary(s[i - 1]))
    ) {
      if (top && top.parenDepth === parenDepth) {
        if (top.state === 'header' && word === 'in') {
          top.state = 'pattern';
          top.patternStart = true;
          atCmdPos = false;
          resetPrefixFlags();
          i = wEnd - 1;
          continue;
        }
        if ((top.state === 'pattern' && top.patternStart && word === 'esac') || (top.state === 'body' && atCmdPos && word === 'esac')) {
          flush(i, ';;', false);
          caseStack.pop();
          sawCloseOrCmd = true;
          atCmdPos = false;
          resetPrefixFlags();
          start = wEnd;
          i = wEnd - 1;
          continue;
        }
        if (top.state === 'pattern') {
          top.patternStart = false;
          i = wEnd - 1;
          continue;
        }
      }
      if (atCmdPos && word === 'case') {
        flush(i, '', false);
        caseStack.push({ parenDepth, state: 'header', patternStart: false });
        atCmdPos = false;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === 'if') {
        flush(i, '', false);
        ifDepth += 1;
        atCmdPos = true;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === 'fi') {
        flush(i, '', false);
        if (ifDepth > 0) ifDepth -= 1;
        else malformed = true;
        sawCloseOrCmd = true;
        atCmdPos = false;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && (word === 'for' || word === 'while' || word === 'until' || word === 'select')) {
        flush(i, '', false);
        loopDepth += 1;
        atCmdPos = word === 'while' || word === 'until';
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === 'done') {
        flush(i, '', false);
        if (loopDepth > 0) loopDepth -= 1;
        else malformed = true;
        sawCloseOrCmd = true;
        atCmdPos = false;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === '{') {
        flush(i, '', false);
        braceDepth += 1;
        atCmdPos = true;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === '}') {
        flush(i, '', false);
        if (braceDepth > 0) braceDepth -= 1;
        else malformed = true;
        sawCloseOrCmd = true;
        atCmdPos = false;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && (word === 'then' || word === 'else' || word === 'elif' || word === 'do')) {
        flush(i, '', false);
        atCmdPos = true;
        resetPrefixFlags();
        start = wEnd;
        i = wEnd - 1;
        continue;
      }
      if (atCmdPos && word === 'function') {
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = true;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (afterFuncKeyword) {
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = true;
        funcParenDepth = 0;
      } else if (atCmdPos && word === 'time') {
        atCmdPos = true;
        inTimePrefix = true;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (inTimePrefix && (word === '-p' || word === '--')) {
        atCmdPos = true;
        inTimePrefix = word !== '--';
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (atCmdPos && word === 'coproc') {
        atCmdPos = true;
        inTimePrefix = false;
        afterCoproc = true;
        afterFuncKeyword = false;
        afterFuncName = false;
        funcParenDepth = 0;
      } else if (atCmdPos && word === '!') {
        atCmdPos = true;
        resetPrefixFlags();
      } else if (afterCoproc && /^[A-Za-z_][A-Za-z0-9_]*$/.test(word)) {
        atCmdPos = true;
        resetPrefixFlags();
      } else if (
        atCmdPos &&
        !FUNC_RESERVED_WORDS.has(word) &&
        /^[^\s;|&()<>"'`\\$]+$/.test(word) &&
        !/^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(word)
      ) {
        atCmdPos = false;
        inTimePrefix = false;
        afterCoproc = false;
        afterFuncKeyword = false;
        afterFuncName = true;
        funcParenDepth = 0;
      } else {
        atCmdPos = false;
        resetPrefixFlags();
      }
      i = wEnd - 1;
      continue;
    }

    atCmdPos = false;
    resetPrefixFlags();
    if (top && top.parenDepth === parenDepth && top.state === 'pattern') top.patternStart = false;
  }
  flush(s.length, '');
  return events;
}

function wrapScopeGroups(groups, spec) {
  if (groups.length === 0) return groups;
  const first = groups[0];
  const last = groups[groups.length - 1];
  if (first.scopeEnter) first.scopeEnter.push(spec);
  else first.scopeEnter = [spec];
  last.scopeExit = (last.scopeExit || 0) + 1;
  return groups;
}

function collectPrefixEnvOps(tokens, tokenMetas, limitIdx) {
  const envSpec = WRAPPER_OPT_SPECS.env;
  const ops = [];
  let i = 0;
  while (i < limitIdx && i < tokens.length) {
    const metaOps = tokenMetas && tokenMetas[i] && tokenMetas[i].envOpsBefore;
    if (metaOps) ops.push(...metaOps);
    const t = tokens[i];
    if (SHELL_PREFIX_KEYWORDS.has(t)) {
      i += 1;
      continue;
    }
    if (/^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(t)) {
      const info = classifyHooksPathEnvAssignment(t);
      if (info) ops.push({ type: info.kind, name: info.name, hit: info.hit });
      i += 1;
      continue;
    }
    const base = normalizeSlashes(t).split('/').pop().toLowerCase().replace(/\.exe$/, '');
    if (base === 'env') {
      let j = i + 1;
      while (j < limitIdx && j < tokens.length) {
        const opt = tokens[j];
        if (opt === '--') { j += 1; break; }
        if (opt === '-') {
          ops.push({ type: 'ignore' });
          j += 1;
          continue;
        }
        if (!opt.startsWith('-')) break;
        if (opt.startsWith('--')) {
          const eqIdx = opt.indexOf('=');
          const optName = eqIdx >= 0 ? opt.slice(0, eqIdx) : opt;
          const optVal = eqIdx >= 0 ? opt.slice(eqIdx + 1) : undefined;
          if (isWrapperUniqueLongOpt(optName, '--ignore-environment', envSpec.allLongOpts)) {
            ops.push({ type: 'ignore' });
            j += 1;
            continue;
          }
          if (isWrapperUniqueLongOpt(optName, '--unset', envSpec.allLongOpts)) {
            const val = optVal !== undefined ? optVal : (j + 1 < limitIdx ? tokens[j + 1] : undefined);
            if (val !== undefined) ops.push({ type: 'unset', name: val });
            j += optVal === undefined && j + 1 < limitIdx ? 2 : 1;
            continue;
          }
          j += 1;
          if (optVal === undefined && isWrapperValueLongOpt(optName, envSpec) && j < limitIdx) j += 1;
          continue;
        }
        const flags = opt.slice(1);
        let consumesNext = false;
        for (let k = 0; k < flags.length; k += 1) {
          const fc = flags[k];
          if (fc === 'i') {
            ops.push({ type: 'ignore' });
            continue;
          }
          if (fc === 'u') {
            const inlineVal = k < flags.length - 1 ? flags.slice(k + 1) : undefined;
            const val = inlineVal !== undefined ? inlineVal : (j + 1 < limitIdx ? tokens[j + 1] : undefined);
            if (val !== undefined) ops.push({ type: 'unset', name: val });
            consumesNext = inlineVal === undefined;
            break;
          }
          if (envSpec.valueShortOpts.has(fc)) {
            consumesNext = k === flags.length - 1;
            break;
          }
        }
        j += consumesNext && j + 1 < limitIdx ? 2 : 1;
      }
      i = j;
      continue;
    }
    const spec = WRAPPER_OPT_SPECS[base];
    if (spec) {
      i = skipShortOrLongWrapperOpts(tokens, i + 1, spec);
      if (base === 'timeout' && i < limitIdx && TIMEOUT_DURATION_RE.test(tokens[i])) i += 1;
      continue;
    }
    if (WRAPPER_BINS.has(base)) {
      i += 1;
      while (i < limitIdx && tokens[i].startsWith('-')) i += 1;
      continue;
    }
    break;
  }
  if (limitIdx < tokens.length && tokenMetas && tokenMetas[limitIdx] && tokenMetas[limitIdx].envOpsBefore) {
    ops.push(...tokenMetas[limitIdx].envOpsBefore);
  }
  return ops;
}

function extractActiveCommandGroupObjects(command, depth = 0, inheritedHooksPath = false, allowClear = true) {
  if (depth > MAX_CMD_DEPTH) {
    return [{ tokens: [], tokenMetas: [], text: '', redirectSafeText: '', base: '', nextOp: '', overflow: true }];
  }
  const noComments = stripUnquotedComments(String(command || '').replace(/\r\n/g, '\n'));

  const makeFrame = () => ({ groups: [], curPipeline: [], curStage: [], inPipeline: false, pipeDepth: 0 });
  const flushStage = (frame, isPipeOp, opDepth = 0) => {
    if (isPipeOp) {
      if (!frame.inPipeline || opDepth < frame.pipeDepth) {
        frame.inPipeline = true;
        frame.pipeDepth = opDepth;
      }
    }
    if (frame.curStage.length > 0) {
      frame.curPipeline.push(frame.curStage);
      frame.curStage = [];
    }
  };
  const flushPipeline = (frame, forceSubshell = false) => {
    flushStage(frame, false);
    const wrap = frame.inPipeline || forceSubshell;
    for (const stage of frame.curPipeline) {
      if (wrap && !stage.some((g) => g.overflow)) {
        frame.groups.push(...wrapScopeGroups(stage, { isSubshell: true }));
      } else {
        frame.groups.push(...stage);
      }
    }
    frame.curPipeline = [];
    frame.inPipeline = false;
    frame.pipeDepth = 0;
  };
  const applyOpBoundary = (frame, op, opDepth) => {
    if (op === '|' || op === '|&') {
      if (!frame.inPipeline || opDepth <= frame.pipeDepth) flushStage(frame, true, opDepth);
    } else if (op && (!frame.inPipeline || opDepth <= frame.pipeDepth)) {
      flushPipeline(frame, op === '&');
    }
  };

  const frameStack = [makeFrame()];

  // Split raw groups with subshell/compound/conditional metadata BEFORE extracting
  // substitutions so $(...), `...`, <(...), >(...), (...), and pipeline stages all
  // evaluate in source order inside isolated subshell scopes.
  const events = parseRawGroupStream(noComments);
  for (const ev of events) {
    const frame = frameStack[frameStack.length - 1];
    if (ev.kind === 'enterParen') {
      if (frameStack.length > MAX_SUBSHELL_DEPTH) {
        return [{ tokens: [], tokenMetas: [], text: '', redirectSafeText: '', base: '', nextOp: '', overflow: true }];
      }
      frameStack.push(makeFrame());
      continue;
    }
    if (ev.kind === 'exitParen') {
      if (frameStack.length > 1) {
        const subFrame = frameStack.pop();
        flushPipeline(subFrame);
        const parent = frameStack[frameStack.length - 1];
        if (subFrame.groups.some((g) => g.overflow)) {
          parent.curStage.push(...subFrame.groups);
        } else if (subFrame.groups.length > 0) {
          parent.curStage.push(...wrapScopeGroups(subFrame.groups, { isSubshell: true }));
        }
      }
      continue;
    }
    if (ev.kind === 'op') {
      applyOpBoundary(frame, ev.op, ev.compoundDepth);
      continue;
    }

    const groupAllowClear = allowClear && ev.canClear;
    for (const sub of extractCommandSubstitutions(ev.raw)) {
      const subGroups = extractActiveCommandGroupObjects(sub, depth + 1, false, true);
      if (subGroups.some((g) => g.overflow)) {
        frame.curStage.push(...subGroups);
      } else if (subGroups.length > 0) {
        frame.curStage.push(...wrapScopeGroups(subGroups, { isSubshell: true }));
      }
    }

    const tokenMetas = tokenizeSimpleShellMeta(ev.raw, { preserveSubst: true });
    const tokens = tokenMetas.map((tm) => tm.value);
    const nextOp = ev.nextOp;
    const finishOp = () => applyOpBoundary(frame, nextOp, ev.compoundDepth);
    if (tokens.length === 0) {
      finishOp();
      continue;
    }
    let curTokenMetas = tokenMetas;
    let curTokens = tokens;
    const envRes = resolveEnvSplitTokenMetas(tokenMetas, depth);
    if (envRes) {
      if (envRes.overflow) {
        frame.curStage.push({ tokens: [], tokenMetas: [], text: '', redirectSafeText: '', base: '', nextOp: '', overflow: true });
        finishOp();
        continue;
      }
      curTokenMetas = envRes.tokenMetas;
      if (curTokenMetas.length === 0) {
        finishOp();
        continue;
      }
      curTokens = curTokenMetas.map((tm) => tm.value);
    }
    const cmdIdx = skipLeadingWrappers(curTokens);
    const cmdTok = curTokens[cmdIdx] || '';
    const base = normalizeSlashes(cmdTok).split('/').pop().toLowerCase().replace(/\.exe$/, '');

    // Recurse into shell -c / eval strings so embedded commands stay active.
    if (SHELL_EXEC_BINS.has(base)) {
      let cIdx = -1;
      for (let j = cmdIdx + 1; j < curTokens.length; j += 1) {
        if (/^-[A-Za-z]*[cC](?:ommand)?$/.test(curTokens[j]) && j + 1 < curTokens.length) {
          cIdx = j + 1;
          break;
        }
      }
      const effectiveDepth = depth + getMaxSplitDepth(curTokenMetas);
      if (cIdx >= 0) {
        const prefixEnvOps = collectPrefixEnvOps(curTokens, curTokenMetas, cmdIdx);
        const childGroups = extractActiveCommandGroupObjects(curTokens[cIdx], effectiveDepth + 1, false, true);
        if (childGroups.some((g) => g.overflow)) {
          frame.curStage.push(...childGroups);
        } else if (childGroups.length > 0) {
          frame.curStage.push(...wrapScopeGroups(childGroups, { isChildProcess: true, envOps: prefixEnvOps }));
        }
        finishOp();
        continue;
      }
    } else if (base === 'eval' && cmdIdx + 1 < curTokens.length) {
      const nextInheritedHooksPath = inheritedHooksPath || hasEnvHooksPathOverride(curTokens, cmdIdx);
      const effectiveDepth = depth + getMaxSplitDepth(curTokenMetas);
      const evalGroups = extractActiveCommandGroupObjects(
        curTokens.slice(cmdIdx + 1).join(' '),
        effectiveDepth + 1,
        nextInheritedHooksPath,
        groupAllowClear,
      );
      frame.curStage.push(...evalGroups);
      finishOp();
      continue;
    }

    const hasRedirect = curTokenMetas.some(
      (tm) =>
        tm.hasUnquotedRedir &&
        tm.redirectSafeValue !== '->' &&
        (/(?:>>?\|?|<>)$/.test(tm.redirectSafeValue) ||
          (/[<>]/.test(tm.redirectSafeValue) && tm.redirectSafeValue.includes('.'))),
    );
    if (PASSIVE_DISPLAY_BINS.has(base) && nextOp !== '|' && nextOp !== '|&' && !hasRedirect) {
      finishOp();
      continue;
    }
    frame.curStage.push({
      tokens: curTokens,
      tokenMetas: curTokenMetas,
      text: curTokens.join(' '),
      redirectSafeText: curTokenMetas.map((tm) => tm.redirectSafeValue).join(' '),
      base,
      nextOp,
      allowClear: groupAllowClear,
      ...(inheritedHooksPath ? { inheritedHooksPath: true } : {}),
    });
    finishOp();
  }

  // Unwind any unclosed '(' subshell frames fail-closed as isolated subshells.
  while (frameStack.length > 1) {
    const subFrame = frameStack.pop();
    flushPipeline(subFrame);
    for (const g of subFrame.groups) g.allowClear = false;
    const parent = frameStack[frameStack.length - 1];
    if (subFrame.groups.some((g) => g.overflow)) {
      parent.curStage.push(...subFrame.groups);
    } else if (subFrame.groups.length > 0) {
      parent.curStage.push(...wrapScopeGroups(subFrame.groups, { isSubshell: true }));
    }
  }
  const rootFrame = frameStack[0];
  flushPipeline(rootFrame);
  return rootFrame.groups;
}

export function extractActiveCommandGroups(command) {
  return extractActiveCommandGroupObjects(command)
    .filter((g) => !g.overflow)
    .map((g) => g.text);
}

function skipGitGlobalOpts(tokens, cmdIdx) {
  let j = cmdIdx + 1;
  while (j < tokens.length && tokens[j].startsWith('-')) {
    const opt = tokens[j];
    j += GIT_VALUE_OPTS.has(opt) ? 2 : 1;
  }
  return j;
}

const TAG_VALUE_OPTS = new Set([
  '--contains', '--no-contains', '--points-at', '--merged', '--no-merged',
  '--sort', '--format', '--color', '--column',
]);
const TAG_MUTATING_LONG_RE =
  /^--(?:delete|annotate|sign|local-user|force|message|file|edit|create-reflog|cleanup)(?:=|$)/;

function isReadOnlyGitTagArgs(tagArgs) {
  let afterDashDash = false;
  let sawListOrVerify = false;
  let sawPositionalBeforeList = false;
  let positionalCount = 0;
  for (let k = 0; k < tagArgs.length; k += 1) {
    const a = tagArgs[k];
    if (!afterDashDash && a === '--') {
      afterDashDash = true;
      continue;
    }
    if (!afterDashDash && a.startsWith('-') && a !== '-') {
      if (TAG_MUTATING_LONG_RE.test(a)) return false;
      if (!a.startsWith('--') && /[dasufmFe]/.test(a.slice(1))) return false;
      if (a === '-l' || a === '--list' || a === '-v' || a === '--verify' || /^-n[0-9]*$/.test(a)) {
        sawListOrVerify = true;
        if (a === '-n' && k + 1 < tagArgs.length && /^[0-9]+$/.test(tagArgs[k + 1])) {
          k += 1;
        }
        continue;
      }
      if (TAG_VALUE_OPTS.has(a)) {
        if (k + 1 < tagArgs.length && !tagArgs[k + 1].startsWith('-')) {
          k += 1;
        }
        continue;
      }
      continue;
    }
    positionalCount += 1;
    if (!sawListOrVerify) sawPositionalBeforeList = true;
  }
  return positionalCount === 0 || (sawListOrVerify && !sawPositionalBeforeList);
}

function isDestructiveGitCleanArgs(cleanArgs) {
  let hasD = false;
  let hasF = false;
  for (let k = 0; k < cleanArgs.length; k += 1) {
    const a = cleanArgs[k];
    if (a === '--') break;
    if (!a.startsWith('-') || a === '-') continue;
    if (a === '--force') {
      hasF = true;
    } else if (a === '-e' || a === '--exclude') {
      k += 1;
    } else if (!a.startsWith('--')) {
      const flags = a.slice(1);
      if (flags.includes('e')) {
        // -e<pattern> consumes the rest of this cluster; only inspect chars before 'e'.
        const pre = flags.slice(0, flags.indexOf('e'));
        if (pre.includes('d')) hasD = true;
        if (pre.includes('f')) hasF = true;
        if (pre.length + 1 === flags.length) k += 1;
      } else {
        if (flags.includes('d')) hasD = true;
        if (flags.includes('f')) hasF = true;
      }
    }
    if (hasD && hasF) return true;
  }
  return false;
}

const GIT_COMMIT_VALUE_OPTS = new Set([
  '-m', '--message', '-F', '--file', '-C', '--reuse-message', '-c', '--reedit-message',
  '--author', '--date', '--cleanup', '--fixup', '--squash', '--trailer',
  '--pathspec-from-file', '--template', '-t', '-U', '--unified', '--inter-hunk-context',
]);

const CHECKOUT_VALUE_OPTS = new Set([
  '--conflict', '--pathspec-from-file', '-U', '--unified', '--inter-hunk-context',
]);

const GIT_CONFIG_KEY_ENV_RE = /^GIT_CONFIG_KEY_\d+$/;
const GIT_CONFIG_PARAMS_HOOKS_PATH_RE = /(?:^|[\s'"])core\.hookspath['"]?\s*=/i;

function readGlobBracketEnd(seg, startIdx) {
  let i = startIdx + 1;
  if (i < seg.length && (seg[i] === '!' || seg[i] === '^')) i += 1;
  if (i < seg.length && seg[i] === ']') i += 1;
  let noMorePosix = false;
  while (i < seg.length) {
    if (seg[i] === '\\' && i + 1 < seg.length) {
      i += 2;
      continue;
    }
    if (!noMorePosix && seg[i] === '[' && seg[i + 1] === ':') {
      const endPosix = seg.indexOf(':]', i + 2);
      if (endPosix >= 0) {
        i = endPosix + 2;
        continue;
      }
      noMorePosix = true;
    }
    if (seg[i] === ']') return i;
    i += 1;
  }
  return -1;
}

function isBroadBracketBody(body, isIcase = false) {
  if (!body) return false;
  if ((body[0] === '!' || body[0] === '^') && body.length > 1) return true;
  const covered = new Uint8Array(128);
  let count = 0;
  let noMorePosix = false;
  const markOne = (code) => {
    if (code >= 32 && code <= 126 && !covered[code]) {
      covered[code] = 1;
      count += 1;
    }
  };
  const mark = (code) => {
    markOne(code);
    if (isIcase) {
      if (code >= 97 && code <= 122) markOne(code - 32);
      else if (code >= 65 && code <= 90) markOne(code + 32);
    }
  };
  for (let i = 0; i < body.length; i += 1) {
    if (!noMorePosix && body[i] === '[' && body[i + 1] === ':') {
      const endPosix = body.indexOf(':]', i + 2);
      if (endPosix >= 0) {
        const cls = body.slice(i + 2, endPosix);
        if (
          cls === 'print' ||
          cls === 'graph' ||
          cls === 'ascii' ||
          cls === 'alnum' ||
          cls === 'alpha'
        ) {
          return true;
        }
        if (cls === 'lower') {
          for (let c = 97; c <= 122; c += 1) mark(c);
        } else if (cls === 'upper') {
          for (let c = 65; c <= 90; c += 1) mark(c);
        } else if (cls === 'digit') {
          for (let c = 48; c <= 57; c += 1) mark(c);
        } else if (cls === 'xdigit') {
          for (let c = 48; c <= 57; c += 1) mark(c);
          for (let c = 65; c <= 70; c += 1) mark(c);
          for (let c = 97; c <= 102; c += 1) mark(c);
        } else if (cls === 'punct') {
          for (let c = 33; c <= 47; c += 1) mark(c);
          for (let c = 58; c <= 64; c += 1) mark(c);
          for (let c = 91; c <= 96; c += 1) mark(c);
          for (let c = 123; c <= 126; c += 1) mark(c);
        }
        i = endPosix + 1;
        continue;
      }
      noMorePosix = true;
    }
    let lo = body.charCodeAt(i);
    if (body[i] === '\\' && i + 1 < body.length) {
      i += 1;
      lo = body.charCodeAt(i);
    }
    if (i + 2 < body.length && body[i + 1] === '-') {
      let hiIdx = i + 2;
      let hi = body.charCodeAt(hiIdx);
      if (body[hiIdx] === '\\' && hiIdx + 1 < body.length) {
        hiIdx += 1;
        hi = body.charCodeAt(hiIdx);
      }
      if (hi >= lo) {
        const start = Math.max(32, lo);
        const end = Math.min(126, hi);
        for (let c = start; c <= end; c += 1) mark(c);
        i = hiIdx;
        continue;
      }
    }
    mark(lo);
  }
  if (count >= 60) return true;
  for (let c = 97; c <= 122; c += 1) {
    if (!covered[c]) return false;
  }
  for (let c = 65; c <= 90; c += 1) {
    if (!covered[c]) return false;
  }
  return true;
}

function isPureWildGlob(seg, isIcase = false) {
  if (!seg || !seg.includes('*')) return false;
  for (let i = 0; i < seg.length; i += 1) {
    const ch = seg[i];
    if (ch === '*' || ch === '?') continue;
    if (ch === '[') {
      const end = readGlobBracketEnd(seg, i);
      if (end < 0 || !isBroadBracketBody(seg.slice(i + 1, end), isIcase)) return false;
      i = end;
      continue;
    }
    return false;
  }
  return true;
}

function isRepoWideGlobSegment(seg, isIcase = false) {
  if (!seg || !seg.includes('*')) return false;
  if (isPureWildGlob(seg, isIcase)) return true;
  if (seg[0] === '.' && isPureWildGlob(seg.slice(1), isIcase)) return true;
  const dotIdx = seg.indexOf('.');
  if (dotIdx > 0 && isPureWildGlob(seg.slice(0, dotIdx), isIcase) && isPureWildGlob(seg.slice(dotIdx + 1), isIcase)) {
    return true;
  }
  return false;
}

function splitGlobPathSegments(norm) {
  const parts = [];
  let start = 0;
  let noMoreBracketEnd = false;
  for (let i = 0; i < norm.length; i += 1) {
    const ch = norm[i];
    if (ch === '\\' && i + 1 < norm.length && norm[i + 1] !== '/') {
      i += 1;
      continue;
    }
    if (!noMoreBracketEnd && ch === '[') {
      const end = readGlobBracketEnd(norm, i);
      if (end >= 0) {
        i = end;
        continue;
      }
      noMoreBracketEnd = true;
    }
    if (ch === '/') {
      parts.push(norm.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(norm.slice(start));
  return parts;
}

function isRepoWideGlob(norm, { icase = false } = {}) {
  if (!norm) return false;
  const parts = splitGlobPathSegments(norm);
  for (const part of parts) {
    if (!isRepoWideGlobSegment(part, icase)) return false;
  }
  return true;
}

function classifyHooksPathEnvAssignment(tok) {
  const eqIdx = tok.indexOf('=');
  if (eqIdx <= 0) return null;
  const rawName = tok.slice(0, eqIdx);
  const isAppend = rawName.endsWith('+');
  const name = isAppend ? rawName.slice(0, -1) : rawName;
  const val = tok.slice(eqIdx + 1);
  if (GIT_CONFIG_KEY_ENV_RE.test(name)) {
    return { kind: 'key', name, hit: isAppend || /^core\.hookspath$/i.test(val) };
  }
  if (name === 'GIT_CONFIG_PARAMETERS') {
    return { kind: 'params', name, hit: isAppend || GIT_CONFIG_PARAMS_HOOKS_PATH_RE.test(val) };
  }
  return null;
}

function hasEnvHooksPathOverride(tokens, limitIdx) {
  for (let k = 0; k < limitIdx; k += 1) {
    const info = classifyHooksPathEnvAssignment(tokens[k]);
    if (info && info.hit) return true;
  }
  return false;
}

function hasGitHooksPathOverride(tokens, cmdIdx, subIdx) {
  for (let k = cmdIdx + 1; k < subIdx; k += 1) {
    const opt = tokens[k];
    if (opt === '-c' && k + 1 < subIdx) {
      if (/^core\.hookspath(?:=|$)/i.test(tokens[k + 1])) return true;
      k += 1;
    } else if (opt.startsWith('-c') && opt.length > 2) {
      if (/^core\.hookspath(?:=|$)/i.test(opt.slice(2))) return true;
    } else if (opt === '--config-env' && k + 1 < subIdx) {
      if (/^core\.hookspath(?:=|$)/i.test(tokens[k + 1])) return true;
      k += 1;
    } else if (opt.startsWith('--config-env=')) {
      if (/^core\.hookspath(?:=|$)/i.test(opt.slice('--config-env='.length))) return true;
    } else if (GIT_VALUE_OPTS.has(opt)) {
      k += 1;
    }
  }
  return false;
}

function parseGitPathspecMagic(tok) {
  let s = String(tok ?? '');
  let isExclude = false;
  let isLiteral = false;
  let isTop = false;
  let isIcase = false;
  let sawMagic = false;
  while (s.startsWith(':')) {
    if (s.startsWith(':(')) {
      const closeIdx = s.indexOf(')');
      if (closeIdx < 0) break;
      sawMagic = true;
      const magicList = s.slice(2, closeIdx).split(',');
      for (const m of magicList) {
        const kw = m.trim().toLowerCase();
        if (kw === 'exclude') isExclude = true;
        else if (kw === 'literal') isLiteral = true;
        else if (kw === 'top') isTop = true;
        else if (kw === 'icase') isIcase = true;
      }
      s = s.slice(closeIdx + 1);
      if (isLiteral) break;
      continue;
    }
    sawMagic = true;
    let i = 1;
    let terminated = false;
    while (i < s.length) {
      const ch = s[i];
      if (ch === ':') {
        i += 1;
        terminated = true;
        break;
      }
      if (ch === '!' || ch === '^') {
        isExclude = true;
        i += 1;
      } else if (ch === '/') {
        isTop = true;
        i += 1;
      } else {
        break;
      }
    }
    s = s.slice(i);
    if (terminated) break;
  }
  return { sawMagic, isExclude, isLiteral, isTop, isIcase, remainder: s };
}

function normalizeGlobSlashes(tok) {
  let out = '';
  let noMoreBracketEnd = false;
  let prevSlash = false;
  for (let i = 0; i < tok.length; i += 1) {
    const ch = tok[i];
    if (ch === '\\' && tok[i + 1] === '[') {
      out += '\\[';
      i += 1;
      prevSlash = false;
      continue;
    }
    if (!noMoreBracketEnd && ch === '[') {
      const end = readGlobBracketEnd(tok, i);
      if (end >= 0) {
        out += tok.slice(i, end + 1);
        i = end;
        prevSlash = false;
        continue;
      }
      noMoreBracketEnd = true;
    }
    if (ch === '\\') {
      if (tok[i + 1] === '\\') i += 1;
      if (!prevSlash) {
        out += '/';
        prevSlash = true;
      }
      continue;
    }
    if (ch === '/') {
      if (!prevSlash) {
        out += '/';
        prevSlash = true;
      }
      continue;
    }
    out += ch;
    prevSlash = false;
  }
  return out;
}

function normalizeRelativePathspecParts(parts) {
  const stack = [];
  for (const part of parts) {
    if (part === '' || part === '.') continue;
    if (part === '..') {
      if (stack.length > 0 && stack[stack.length - 1] !== '..') {
        stack.pop();
      } else {
        stack.push('..');
      }
    } else {
      stack.push(part);
    }
  }
  return stack.length === 0 ? '.' : stack.join('/');
}

function normalizeRelativePathspec(tok) {
  const s = normalizeSlashes(tok).replace(/\/+/g, '/').replace(/\/+$/, '');
  if (s === '') return '';
  return normalizeRelativePathspecParts(s.split('/'));
}

function isDotPathspec(tok) {
  if (!tok) return false;
  const rawNorm = normalizeSlashes(tok).replace(/\/+/g, '/');
  if (rawNorm === '') return false;
  if (rawNorm === '/') return true;
  return normalizeRelativePathspec(rawNorm) === '.';
}

function classifyCheckoutPathspec(tok) {
  const s = String(tok ?? '');
  if (!s) return 'narrow';
  const { sawMagic, isExclude, isLiteral, isTop, isIcase, remainder } = parseGitPathspecMagic(s);
  if (isExclude) return 'exclude';
  if (sawMagic && remainder === '') return 'repo-wide';
  if (isLiteral) {
    const rawNorm = normalizeSlashes(remainder).replace(/\/+/g, '/');
    if ((isTop && rawNorm === '/') || rawNorm === '/') return 'repo-wide';
    if (normalizeRelativePathspec(rawNorm) === '.') return 'repo-wide';
    // On POSIX git treats `\` literally even under :(literal), so check raw `/` segments too.
    if (remainder.includes('\\')) {
      const posixNorm = normalizeRelativePathspecParts(remainder.split('/'));
      if (posixNorm === '.') return 'repo-wide';
    }
    return 'narrow';
  }
  const rawNorm = normalizeGlobSlashes(remainder);
  if ((isTop && rawNorm === '/') || rawNorm === '/') return 'repo-wide';
  const isWideNorm = (norm) => norm === '.' || isRepoWideGlob(norm, { icase: isIcase });
  const winNorm = rawNorm === '' ? '' : normalizeRelativePathspecParts(splitGlobPathSegments(rawNorm));
  if (isWideNorm(winNorm)) return 'repo-wide';
  // Check raw POSIX `/` view too so `a\b\/../*` or `a[x/y]b/../../*` cannot hide `/..` behind `\` or `[...]`.
  if (remainder.includes('\\') || remainder.includes('[')) {
    const posixNorm = normalizeRelativePathspecParts(remainder.split('/'));
    if (isWideNorm(posixNorm)) return 'repo-wide';
  }
  return 'narrow';
}

function isDestructiveGitCheckoutArgs(subArgs) {
  let afterDashDash = false;
  const beforeDashDashPos = [];
  const afterDashDashPathspecs = [];
  for (let k = 0; k < subArgs.length; k += 1) {
    const a = subArgs[k];
    if (!afterDashDash && a === '--') {
      afterDashDash = true;
      continue;
    }
    if (!afterDashDash && a.startsWith('-') && a !== '-') {
      if (a === '--orphan' || a.startsWith('--orphan=')) return false;
      if (CHECKOUT_VALUE_OPTS.has(a)) {
        k += 1;
        continue;
      }
      if (!a.startsWith('--')) {
        const flags = a.slice(1);
        for (let ci = 0; ci < flags.length; ci += 1) {
          const ch = flags[ci];
          if (ch === 'b' || ch === 'B') return false;
          if (ch === 'U') {
            if (ci === flags.length - 1) k += 1;
            break;
          }
        }
      }
      continue;
    }
    if (afterDashDash) afterDashDashPathspecs.push(a);
    else beforeDashDashPos.push(a);
  }
  const pathspecs = afterDashDash ? afterDashDashPathspecs : beforeDashDashPos;
  let sawPositive = false;
  let sawExclude = false;
  for (const p of pathspecs) {
    const cls = classifyCheckoutPathspec(p);
    if (cls === 'repo-wide') return true;
    if (cls === 'exclude') sawExclude = true;
    else sawPositive = true;
  }
  // Without `--`, earlier positionals may be a <tree-ish> ref (e.g. `git checkout HEAD ':!README.md'`).
  return sawExclude && (!afterDashDash || !sawPositive);
}

function parsePushInvocations(command, depth = 0) {
  if (depth > MAX_CMD_DEPTH) return [{ overflow: true }];
  const noComments = stripUnquotedComments(String(command || '').replace(/\r\n/g, '\n'));
  const pushes = [];

  // Inspect $(...) and `...` BEFORE collapsing `\\\n` so comment-ending newlines survive.
  for (const sub of extractCommandSubstitutions(noComments)) {
    pushes.push(...parsePushInvocations(sub, depth + 1));
  }

  const joined = collapseLineContinuations(noComments);

  const groups = splitTopLevelTokenMetas(tokenizeSimpleShellMeta(joined));
  for (const { tokenMetas, tokens: rawTokens } of groups) {
    if (rawTokens.length === 0) continue;
    let curTokenMetas = tokenMetas;
    let tokens = rawTokens;
    const envRes = resolveEnvSplitTokenMetas(tokenMetas, depth);
    if (envRes) {
      if (envRes.overflow) {
        pushes.push({ overflow: true });
        continue;
      }
      curTokenMetas = envRes.tokenMetas;
      tokens = curTokenMetas.map((tm) => tm.value);
      if (tokens.length === 0) continue;
    }
    const cmdIdx = skipLeadingWrappers(tokens);
    if (cmdIdx >= tokens.length) continue;
    const base = normalizeSlashes(tokens[cmdIdx]).split('/').pop().toLowerCase().replace(/\.exe$/, '');

    if (SHELL_EXEC_BINS.has(base)) {
      const effectiveDepth = depth + getMaxSplitDepth(curTokenMetas);
      for (let j = cmdIdx + 1; j < tokens.length; j += 1) {
        if (/^-[A-Za-z]*[cC](?:ommand)?$/.test(tokens[j]) && j + 1 < tokens.length) {
          pushes.push(...parsePushInvocations(tokens[j + 1], effectiveDepth + 1));
          break;
        }
      }
      continue;
    }
    if (base === 'eval' && cmdIdx + 1 < tokens.length) {
      const effectiveDepth = depth + getMaxSplitDepth(curTokenMetas);
      pushes.push(...parsePushInvocations(tokens.slice(cmdIdx + 1).join(' '), effectiveDepth + 1));
      continue;
    }
    if (base !== 'git') continue;

    const j = skipGitGlobalOpts(tokens, cmdIdx);
    if (j >= tokens.length || tokens[j].toLowerCase() !== 'push') continue;

    let isForce = false;
    let isForceWithLease = false;
    let isAllOrMirror = false;
    let hasRepoOpt = false;
    let afterDashDash = false;
    const positionals = [];

    for (let k = j + 1; k < tokens.length; k += 1) {
      const a = tokens[k];
      if (!afterDashDash && a === '--') {
        afterDashDash = true;
        continue;
      }
      if (!afterDashDash && a.startsWith('-') && a !== '-') {
        if (a === '--force') {
          isForce = true;
        } else if (a === '--force-with-lease' || a.startsWith('--force-with-lease=')) {
          isForceWithLease = true;
        } else if (a === '--all' || a === '--mirror') {
          isAllOrMirror = true;
        } else if (a === '--repo') {
          hasRepoOpt = true;
          k += 1;
        } else if (a.startsWith('--repo=')) {
          hasRepoOpt = true;
        } else if (PUSH_VALUE_OPTS.has(a)) {
          k += 1;
        } else if (a.startsWith('--push-option=')) {
          // inline --push-option=<value> (must precede -f cluster check)
        } else if (/^-[A-Za-z]/.test(a) && !a.startsWith('--')) {
          const flags = a.slice(1);
          for (let ci = 0; ci < flags.length; ci += 1) {
            const ch = flags[ci];
            if (ch === 'o') {
              // -o consumes the rest of this cluster (e.g. -uof, -of), or the next token if last.
              if (ci === flags.length - 1) k += 1;
              break;
            }
            if (ch === 'f') {
              isForce = true;
            }
          }
        }
        continue;
      }
      positionals.push(a);
    }

    const refspecs = hasRepoOpt ? positionals : (positionals.length > 1 ? positionals.slice(1) : []);
    pushes.push({ isForce, isForceWithLease, isAllOrMirror, hasRepoOpt, positionals, refspecs });
  }
  return pushes;
}

function getPushProtectedBranch(pushInv, currentBranch) {
  if (pushInv.refspecs.length > 0) {
    for (const spec of pushInv.refspecs) {
      const clean = spec.replace(/^\+/, '');
      const dest = clean.includes(':') ? clean.split(':').pop() : clean;
      const destShort = dest.replace(/^refs\/heads\//, '');
      if (destShort === 'HEAD' && currentBranch && isProtectedBranchName(currentBranch)) {
        return currentBranch;
      }
      if (isProtectedBranchName(destShort)) return destShort;
    }
    return '';
  }
  if (currentBranch && isProtectedBranchName(currentBranch)) return currentBranch;
  return '';
}

/**
 * Evaluate non-force git push to protected branches and confirm-first git/release
 * actions (git tag, git merge, gh release, butler push, steamcmd +run_app_build).
 */
export function evaluateGitPushAndActions(command, { cwd = null, currentBranch = null } = {}) {
  const activeGroups = extractActiveCommandGroupObjects(command);
  if (activeGroups.some((g) => g.overflow)) {
    return {
      decision: 'deny',
      rule: 'command-nesting-limit',
      reason: 'Blocked excessively nested command substitution or wrapper (nesting depth limit exceeded).',
    };
  }
  const actions = [];
  const seen = new Set();

  const addAction = (label) => {
    if (!seen.has(label)) {
      seen.add(label);
      actions.push(label);
    }
  };

  for (const { tokens } of activeGroups) {
    if (tokens.length === 0) continue;
    const cmdIdx = skipLeadingWrappers(tokens);
    if (cmdIdx >= tokens.length) continue;
    const base = normalizeSlashes(tokens[cmdIdx]).split('/').pop().toLowerCase().replace(/\.exe$/, '');

    if (base === 'git') {
      const j = skipGitGlobalOpts(tokens, cmdIdx);
      if (j < tokens.length) {
        const sub = tokens[j].toLowerCase();
        if (sub === 'tag') {
          if (!isReadOnlyGitTagArgs(tokens.slice(j + 1))) {
            addAction('git tag');
          }
          continue;
        }
        if (sub === 'merge') {
          const rest = tokens.slice(j + 1);
          if (!rest.includes('--abort') && !rest.includes('--quit')) {
            addAction('git merge');
          }
          continue;
        }
      }
    } else if (base === 'gh') {
      const sub1 = (tokens[cmdIdx + 1] || '').toLowerCase();
      const sub2 = (tokens[cmdIdx + 2] || '').toLowerCase();
      if (sub1 === 'release' && ['create', 'upload', 'edit', 'delete'].includes(sub2)) {
        addAction('gh release');
      }
    } else if (base === 'butler') {
      if ((tokens[cmdIdx + 1] || '').toLowerCase() === 'push') {
        addAction('butler push');
      }
    } else if (base === 'steamcmd' || base === 'steamcmd.sh') {
      if (tokens.slice(cmdIdx + 1).some((t) => t.toLowerCase() === '+run_app_build')) {
        addAction('steamcmd +run_app_build');
      }
    }
  }

  if (actions.length > 0) {
    return {
      decision: 'ask',
      rule: 'git-release-action',
      actions,
      reason: `This command runs ${actions.join(', ')}. Tagging, merging, and deploying require confirmation before proceeding.`,
    };
  }

  const pushInvs = parsePushInvocations(command);
  if (pushInvs.some((p) => p.overflow)) {
    return {
      decision: 'deny',
      rule: 'command-nesting-limit',
      reason: 'Blocked excessively nested command substitution or wrapper (nesting depth limit exceeded).',
    };
  }
  if (pushInvs.length === 0) return { decision: 'allow' };

  let branch = currentBranch;
  if (branch === null && cwd && fs.existsSync(cwd)) {
    const out = runGitText(['rev-parse', '--abbrev-ref', 'HEAD'], cwd);
    branch = out ? out.trim() : '';
  }

  for (const pushInv of pushInvs) {
    if (pushInv.isAllOrMirror) {
      return {
        decision: 'ask',
        rule: 'git-protected-branch-push',
        branch: 'all/mirror',
        reason: 'Push with --all/--mirror may update protected branches (main/master/release/*). Confirm before proceeding.',
      };
    }
    const matchedBranch = getPushProtectedBranch(pushInv, branch);
    if (matchedBranch) {
      return {
        decision: 'ask',
        rule: 'git-protected-branch-push',
        branch: matchedBranch,
        reason: `Push to protected branch '${matchedBranch}' detected. Confirm build passes, unit tests pass, and release gates are clear before proceeding.`,
      };
    }
  }

  return { decision: 'allow' };
}

function readGitBlobsBatch(cwd, prefix, relPaths) {
  const blobs = new Map();
  if (relPaths.length === 0) return blobs;
  const input = relPaths.map((p) => `:${prefix}${p}\n`).join('');
  const buf = runGit(['cat-file', '--batch'], cwd, { input });
  if (!buf) return blobs;
  let pos = 0;
  for (const p of relPaths) {
    const nl = buf.indexOf(0x0a, pos);
    if (nl < 0) break;
    const head = buf.subarray(pos, nl).toString('utf8').split(' ');
    pos = nl + 1;
    if (head.length === 3 && head[1] === 'blob') {
      const size = Number.parseInt(head[2], 10);
      if (Number.isFinite(size) && pos + size <= buf.length) {
        blobs.set(p, buf.subarray(pos, pos + size));
        pos += size + 1;
      }
    }
  }
  return blobs;
}

/**
 * Evaluate `git commit` commands against staged/working-tree files.
 * Blocks invalid JSON under (assets|Content)/.../Data/*.json.
 * Warns on missing GDD sections (tier-scaled), hardcoded gameplay values,
 * and unowned TODO/FIXME/HACK markers.
 */
export function evaluateGitCommit(command, { cwd = null } = {}) {
  const masked = maskQuotedArgs(command);
  const commitSegs = findGitSegments('commit', masked);
  if (commitSegs.length === 0) return { decision: 'allow', warnings: [] };
  if (!cwd || !fs.existsSync(cwd)) return { decision: 'allow', warnings: [] };

  const ourTopRaw = runGitText(['rev-parse', '--show-toplevel'], cwd);
  if (!ourTopRaw) return { decision: 'allow', warnings: [] };
  const ourTop = ourTopRaw.trim();

  // Single `git -C <other-repo> commit` skips checks for this repository.
  // Use unmasked command so quoted -C "<dir>" resolves to the real path.
  if (commitSegs.length === 1) {
    const rawCommitSegs = findGitSegments('commit', command);
    const gitOpts = (rawCommitSegs[0] || commitSegs[0]).replace(/\s+commit\b[\s\S]*$/i, '');
    const cMatch = gitOpts.match(/(?:^|\s)-C\s+([^\s]+)/);
    if (cMatch) {
      const cDir = cMatch[1].replace(/\x01/g, ' ');
      const resolvedC = path.resolve(cwd, cDir);
      const otherTopRaw = runGitText(['rev-parse', '--show-toplevel'], resolvedC);
      if (otherTopRaw) {
        const otherTop = otherTopRaw.trim();
        let same = otherTop === ourTop;
        if (!same) {
          try {
            same = fs.realpathSync(otherTop) === fs.realpathSync(ourTop);
          } catch {
            // keep false
          }
        }
        if (!same) return { decision: 'allow', warnings: [] };
      }
    }
  }

  // Parse tokens to capture `git add`/`stage` prior to commit, `-a`, and pathspecs.
  const tokens = tokenizeSimpleShell(command);
  const ops = new Set(['&&', '||', ';', '&', '|', '(', ')', '\n']);
  let away = false;
  const specs = [];
  const adds = [];
  let pendingAdds = [];
  let commits = 0;
  let onlyPathLimited = true;

  for (let i = 0; i < tokens.length; i += 1) {
    const tok = tokens[i];
    if (tok === 'cd' || tok === 'pushd' || tok === 'popd') {
      away = true;
      continue;
    }
    const base = normalizeSlashes(tok).split('/').pop().toLowerCase();
    if (base !== 'git' && base !== 'git.exe') continue;
    let j = i + 1;
    while (j < tokens.length && tokens[j].startsWith('-')) {
      const opt = tokens[j];
      if (opt === '-C' || opt === '--git-dir' || opt === '--work-tree' || opt.startsWith('--git-dir=') || opt.startsWith('--work-tree=')) {
        away = true;
      }
      j += GIT_VALUE_OPTS.has(opt) ? 2 : 1;
    }
    if (j >= tokens.length) break;
    const sub = tokens[j];
    if (sub === 'add' || sub === 'stage') {
      let k = j + 1;
      let rest = false;
      let alln = false;
      let upd = false;
      let force = false;
      let dry = false;
      const addSpecs = [];
      while (k < tokens.length && !ops.has(tokens[k])) {
        const a = tokens[k];
        if (rest || !a.startsWith('-') || a === '-') {
          addSpecs.push(a.includes('$') || a.includes('`') ? ':/' : a);
        } else if (a === '--') {
          rest = true;
        } else if (a.startsWith('--')) {
          if (a === '--all' || a === '--no-ignore-removal') alln = true;
          if (a === '--update') upd = true;
          if (a === '--force') force = true;
          if (a === '--dry-run') dry = true;
          if (a.startsWith('--pathspec-from-file')) addSpecs.push(':/');
        } else {
          if (a.includes('A')) alln = true;
          if (a.includes('u')) upd = true;
          if (a.includes('f')) force = true;
          if (a.includes('n')) dry = true;
        }
        k += 1;
      }
      if (addSpecs.length === 0 && (alln || upd)) addSpecs.push(':/');
      if (!dry) pendingAdds.push({ specs: addSpecs, includeNew: alln || !upd, force });
      i = k - 1;
      continue;
    }
    if (sub !== 'commit') {
      i = j;
      continue;
    }
    commits += 1;
    adds.push(...pendingAdds);
    pendingAdds = [];
    let k = j + 1;
    let rest = false;
    let includeIndex = false;
    const mine = [];
    while (k < tokens.length && !ops.has(tokens[k])) {
      const a = tokens[k];
      if (rest || !a.startsWith('-') || a === '-') {
        mine.push(a);
      } else if (a === '--') {
        rest = true;
      } else if (a.startsWith('--')) {
        if (a === '--all' || a.startsWith('--pathspec-from-file')) mine.push(':/');
        if (
          a === '--all' || a === '--include' || a === '--patch' ||
          a === '--interactive' || a.startsWith('--pathspec-from-file')
        ) {
          includeIndex = true;
        }
        if (COMMIT_VALUE_OPTS.has(a)) k += 1;
      } else {
        for (let n = 1; n < a.length; n += 1) {
          const ch = a[n];
          if ('mFCct'.includes(ch)) {
            if (n === a.length - 1) k += 1;
            break;
          }
          if (ch === 'u' || ch === 'S') break;
          if (ch === 'a') mine.push(':/');
          if ('aip'.includes(ch)) includeIndex = true;
        }
      }
      k += 1;
    }
    specs.push(...mine);
    onlyPathLimited = onlyPathLimited && mine.length > 0 && !includeIndex;
    i = k - 1;
  }

  // Keep repo-root-relative paths so DATA_JSON_RE, design/gdd/, and codeRoot/
  // match even when git commit runs from a subdirectory (e.g., Content/ or design/).
  const normalizeRel = (lines) => lines.map((l) => l.trim()).filter(Boolean);

  let wtFiles = new Set();
  if (specs.length > 0 && !away) {
    const chk = runGit(['ls-files', '--error-unmatch', '--', ...specs], cwd);
    if (!chk) away = true;
  }
  const effSpecs = specs.length > 0 && away ? [...specs, ':/'] : specs;
  if (away && specs.length > 0) onlyPathLimited = false;

  let onlyActive = onlyPathLimited && commits > 0;
  if (onlyActive) {
    const dOut = runGitText(['diff', '--name-only', 'HEAD', '--', ...effSpecs], cwd);
    if (dOut === null) {
      onlyActive = false;
    } else {
      for (const f of normalizeRel(dOut.split('\n'))) wtFiles.add(f);
    }
  }
  if (!onlyActive && effSpecs.length > 0) {
    const dOut = runGitText(['diff', '--name-only', '--', ...effSpecs], cwd);
    if (dOut) {
      for (const f of normalizeRel(dOut.split('\n'))) wtFiles.add(f);
    }
  }
  if (!onlyActive) {
    for (const add of adds) {
      const s = away ? [':/'] : add.specs;
      if (s.length === 0) continue;
      const dOut = runGitText(['diff', '--name-only', '--', ...s], cwd);
      if (dOut) {
        for (const f of normalizeRel(dOut.split('\n'))) wtFiles.add(f);
      }
      if (add.includeNew) {
        const lsArgs = ['ls-files', '--others', '--full-name'];
        if (!add.force) lsArgs.push('--exclude-standard');
        lsArgs.push('--', ...s);
        const oOut = runGitText(lsArgs, cwd);
        if (oOut) {
          for (const f of normalizeRel(oOut.split('\n'))) wtFiles.add(f);
        }
      }
    }
  }

  let indexFiles = [];
  if (!onlyActive) {
    const idxOut = runGitText(['diff', '--cached', '--name-only'], cwd);
    if (idxOut) indexFiles = normalizeRel(idxOut.split('\n'));
  }

  const allFiles = Array.from(new Set([...indexFiles, ...wtFiles])).sort();
  if (allFiles.length === 0) return { decision: 'allow', warnings: [] };

  const warnings = [];

  // 1. BLOCKING: invalid JSON in (assets|Content)/**/Data/*.json
  const dataFiles = allFiles.filter((f) => DATA_JSON_RE.test(f));
  if (dataFiles.length > 0) {
    const stagedData = dataFiles.filter((f) => !wtFiles.has(f));
    const blobs = readGitBlobsBatch(ourTop, '', stagedData);
    const badJson = [];
    const lfsUnread = [];

    for (const rel of dataFiles) {
      let buf = null;
      if (wtFiles.has(rel)) {
        const full = path.join(ourTop, rel);
        if (!fs.existsSync(full) || !fs.statSync(full).isFile()) continue;
        buf = fs.readFileSync(full);
      } else {
        if (!blobs.has(rel)) continue;
        buf = blobs.get(rel);
        if (buf.subarray(0, 42).toString('utf8').startsWith('version https://git-lfs.github.com/spec/')) {
          const full = path.join(ourTop, rel);
          if (!fs.existsSync(full) || !fs.statSync(full).isFile()) {
            lfsUnread.push(rel);
            continue;
          }
          buf = fs.readFileSync(full);
        }
      }
      try {
        JSON.parse(stripBom(buf.toString('utf8')));
      } catch {
        badJson.push(rel);
      }
    }

    if (lfsUnread.length > 0) {
      warnings.push(
        `SKIPPED: ${lfsUnread.length} staged data file(s) are Git LFS pointers with no working copy: ${lfsUnread.join(', ')}`,
      );
    }
    if (badJson.length > 0) {
      return {
        decision: 'deny',
        rule: 'commit-invalid-data-json',
        warnings,
        reason: `BLOCKED: invalid JSON in staged data file(s): ${badJson.join(', ')}. Fix syntax errors before committing.`,
      };
    }
  }

  // 2. ADVISORY: tier-scaled GDD section check (matched on markdown headings)
  const schema = loadConfigSchema();
  const nonSys = new Set(schema.nonSystemGddFiles || []);
  const gddFiles = allFiles.filter((f) => {
    const m = f.match(/^design\/gdd\/([^/]+\.md)$/);
    if (!m) return false;
    if (nonSys.has(m[1]) || m[1].startsWith('gdd-cross-review-')) return false;
    return true;
  });
  if (gddFiles.length > 0) {
    const wfRes = resolveSetting('modes.workflow', ourTop);
    const workflow = wfRes.value || 'standard';
    const required = schema.gddRequiredSections?.[workflow] ?? schema.gddRequiredSections?.standard ?? [];
    if (required.length > 0) {
      const stagedGdds = gddFiles.filter((f) => !wtFiles.has(f));
      const blobs = readGitBlobsBatch(ourTop, '', stagedGdds);
      for (const rel of gddFiles) {
        let body = '';
        if (wtFiles.has(rel)) {
          const full = path.join(ourTop, rel);
          if (!fs.existsSync(full)) continue;
          body = fs.readFileSync(full, 'utf8');
        } else if (blobs.has(rel)) {
          body = blobs.get(rel).toString('utf8');
        } else {
          continue;
        }
        const headings = body
          .split(/\r?\n/)
          .filter((l) => /^#{1,6}\s+/.test(l))
          .map((l) => l.toLowerCase());
        for (const section of required) {
          const needle = section.toLowerCase();
          if (!headings.some((h) => h.includes(needle))) {
            warnings.push(`DESIGN: ${rel} missing section required at workflow=${workflow}: ${section}`);
          }
        }
      }
    }
  }

  // 3. ADVISORY: hardcoded gameplay values & unowned TODO/FIXME/HACK under code root
  const { codeRoot } = resolveCodeRoot(ourTop);
  if (!codeRoot) {
    if (allFiles.some((f) => ANY_SOURCE_EXT_RE.test(f))) {
      warnings.push(
        'SKIPPED: source files are staged but no code root could be resolved (set engine.name in project.yaml). Hardcoded-value and TODO-owner scans did not run.',
      );
    }
  } else {
    const srcFiles = allFiles.filter((f) => f.startsWith(`${codeRoot}/`));
    const stagedSrc = srcFiles.filter((f) => !wtFiles.has(f));
    const blobs = readGitBlobsBatch(ourTop, '', stagedSrc);
    for (const rel of srcFiles) {
      let text = '';
      if (wtFiles.has(rel)) {
        const full = path.join(ourTop, rel);
        if (!fs.existsSync(full) || !fs.statSync(full).isFile()) continue;
        try {
          text = fs.readFileSync(full, 'utf8');
        } catch {
          continue;
        }
      } else if (blobs.has(rel)) {
        text = blobs.get(rel).toString('utf8');
      } else {
        continue;
      }
      if (SOURCE_CODE_EXT_RE.test(rel) && HARDCODED_VALUE_RE.test(text)) {
        warnings.push(`CODE: ${rel} may contain hardcoded gameplay values. Use data files.`);
      }
      if (UNOWNED_TODO_RE.test(text)) {
        warnings.push(`STYLE: ${rel} has TODO/FIXME/HACK without owner tag. Use TODO(name) format.`);
      }
    }
  }

  return { decision: 'allow', warnings };
}

/**
 * Evaluate a shell command before execution.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string, warnings?: string[] }.
 */
export function evaluateCommand(command, options = {}) {
  // Preserve trailing `\n` so trailing `\\\n` line continuations fold cleanly before parsing.
  let cmd = String(command || '').replace(/\r\n/g, '\n').replace(/^[ \t\n]+/, '');
  let end = cmd.length;
  while (end > 0 && (cmd[end - 1] === ' ' || cmd[end - 1] === '\t')) end -= 1;
  if (end !== cmd.length) cmd = cmd.slice(0, end);
  const joinedRawCmd = collapseLineContinuations(cmd);
  if (!cmd || !joinedRawCmd.trim()) return { decision: 'allow' };

  // 1. Protected AGY config.json mutation
  if (
    PROTECTED_CONFIG_RE.test(joinedRawCmd) &&
    /(?:>|>>|Set-Content|Out-File|Add-Content|sed\s+-i|WriteAllText|open\([^)]*['"]w)/i.test(joinedRawCmd)
  ) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-guard',
      reason: 'Blocked shell write to ~/.gemini/config/config.json.',
    };
  }

  // Quote/comment-aware active command groups (incl. recursive $(...) / `...` / env -S substitutions).
  const activeGroups = extractActiveCommandGroupObjects(cmd);
  if (activeGroups.some((g) => g.overflow)) {
    return {
      decision: 'deny',
      rule: 'command-nesting-limit',
      reason: 'Blocked excessively nested command substitution or wrapper (nesting depth limit exceeded).',
    };
  }
  const hasKillGroup = activeGroups.some((g) => g.base === 'kill');

  // 2. Direct binary .uasset / .umap shell manipulation (per active group so quoted literals
  //    do not false-positive while $(...), `...`, and bash -c substitutions are still caught).
  for (const { redirectSafeText } of activeGroups) {
    if (BINARY_SHELL_WRITE_RE.test(redirectSafeText)) {
      return {
        decision: 'deny',
        rule: 'ue-binary-asset-shell-guard',
        reason:
          'Blocked direct shell modification/deletion of binary .uasset/.umap Unreal package. Use Unreal Editor, Python scripting, commandlets, or MCP tools (/ue5-mcp).',
      };
    }
  }

  // 3. AnimLoco MCP port isolation (8011..8029, default 8017; port 8000 strictly forbidden)
  for (const { tokens, text: groupText, base } of activeGroups) {
    const stopCmdIdx = skipLeadingWrappers(tokens);
    const stopArgTokens = tokens.slice(stopCmdIdx + 1);
    const argMatchedTargets = STOP_BIN_RE.test(base)
      ? [...new Set(stopArgTokens.flatMap((t) => getMatchingObfuscatedStopTargets(t)))]
      : [];
    const hasObfuscatedStopArg = argMatchedTargets.length > 0;
    const isPgrepStopGroup =
      base === 'pgrep' &&
      hasObfuscatedStopArg &&
      (hasKillGroup || /ModelContextProtocolPort|\[/i.test(groupText));
    const hasStopBin = STOP_BIN_RE.test(base) && (base !== 'pgrep' || isPgrepStopGroup);
    const isStopGroup =
      ANIMLOCO_STOP_RE.test(groupText) ||
      isPgrepStopGroup ||
      (hasStopBin && hasObfuscatedStopArg);
    const mentionsAnimLoco = /animloco|anim-build|AnimBuild/i.test(groupText);
    const invokesAnimLocoCli = /animloco_cli\.py|\bagy-ue-studio(?:\.mjs)?\s+animloco\b/i.test(groupText);
    const invokesRunEditor = /\brun_editor\.py\b/i.test(groupText);

    // 3a. ModelContextProtocolPort= in any AnimLoco-referencing non-stop group
    // (stop groups are validated strictly in step 5, including single trailing wildcard handling)
    if (mentionsAnimLoco && !isStopGroup) {
      const mcpMatches = [...groupText.matchAll(MCP_PORT_ALL_RE)];
      if (mcpMatches.length > 1) {
        return {
          decision: 'deny',
          rule: 'animloco-port-isolation',
          reason: `AnimLoco MCP guard blocked command: duplicate ModelContextProtocolPort flags (${mcpMatches.length}) are forbidden; specify at most one isolated port in 8011..8029 (default 8017, never 8000).`,
        };
      }
      for (const m of mcpMatches) {
        const port = m[1];
        if (!isValidAnimLocoPort(port)) {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: `AnimLoco MCP guard blocked command: AnimLoco editor commands must use an isolated port in 8011..8029 (default 8017; port 8000 is forbidden; found ${port}).`,
          };
        }
      }
    }

    // 3b. Token-aware AnimLoco CLI port flag checks (reject --p/--po/--por/-port, duplicates, invalid/missing values)
    if (invokesAnimLocoCli) {
      let portFlagCount = 0;
      for (let i = 0; i < tokens.length; i += 1) {
        const tok = tokens[i];
        if (tok === '--') break;
        const m = tok.match(ANIMLOCO_CLI_PORT_FLAG_RE);
        if (!m) continue;
        const flag = m[1];
        if (flag.toLowerCase() !== '--port') {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: `AnimLoco MCP guard blocked command: abbreviated/non-canonical port flag '${flag}' is forbidden; use exact '--port <8011..8029>' (default 8017, never 8000).`,
          };
        }
        portFlagCount += 1;
        if (portFlagCount > 1) {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: 'AnimLoco MCP guard blocked command: duplicate --port flags are forbidden; specify at most one isolated port in 8011..8029 (default 8017, never 8000).',
          };
        }
        const val = m[2] !== undefined ? m[2] : tokens[i + 1];
        if (!isValidAnimLocoPort(val)) {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: `AnimLoco MCP guard blocked command: animloco CLI must use an isolated port in 8011..8029 (default 8017; port 8000 is forbidden; found ${val ?? ''}).`,
          };
        }
        if (m[2] === undefined) i += 1;
      }
    }

    // 3c. run_editor.py --url port check
    if (invokesRunEditor) {
      let urlFlagCount = 0;
      for (let i = 0; i < tokens.length; i += 1) {
        const tok = tokens[i];
        if (tok === '--') break;
        const m = tok.match(ANIMLOCO_URL_FLAG_RE);
        if (!m) continue;
        const flag = m[1];
        if (flag.toLowerCase() !== '--url') {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: `AnimLoco MCP guard blocked command: abbreviated/non-canonical URL flag '${flag}' on run_editor.py is forbidden; use exact '--url http://127.0.0.1:<8011..8029>/mcp'.`,
          };
        }
        urlFlagCount += 1;
        if (urlFlagCount > 1) {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: 'AnimLoco MCP guard blocked command: duplicate --url flags on run_editor.py are forbidden.',
          };
        }
        const urlVal = m[2] !== undefined ? m[2] : tokens[i + 1];
        const portMatch = String(urlVal ?? '').match(/^https?:\/\/\[[^\]]+\]:([^/?#]+)/i)
          || String(urlVal ?? '').match(/^https?:\/\/[^/?#:[\]]+:([^/?#]+)/i);
        const port = portMatch ? portMatch[1] : '';
        if (!isValidAnimLocoPort(port)) {
          return {
            decision: 'deny',
            rule: 'animloco-port-isolation',
            reason: `AnimLoco MCP guard blocked command: run_editor.py --url must target an isolated port in 8011..8029 (default 8017; port 8000 is forbidden; found ${urlVal ?? ''}).`,
          };
        }
        if (m[2] === undefined) i += 1;
      }
    }

    // 3d. Env vars: ANIMLOCO_MCP_PORT and ANIM_BUILD_MCP_PORT (per group; deny duplicates & invalid values)
    const envMatches = [...groupText.matchAll(ANIMLOCO_ENV_PORT_ALL_RE)];
    if (envMatches.length > 1) {
      return {
        decision: 'deny',
        rule: 'animloco-port-isolation',
        reason: `AnimLoco MCP guard blocked command: duplicate MCP port env overrides (${envMatches.length}) are forbidden; specify at most one port in 8011..8029 (default 8017, never 8000).`,
      };
    }
    for (const m of envMatches) {
      const op = m[1];
      const port = m[2];
      if (op === '+=' || !isValidAnimLocoPort(port)) {
        return {
          decision: 'deny',
          rule: 'animloco-port-isolation',
          reason:
            op === '+='
              ? 'AnimLoco MCP guard blocked command: append assignment (+=) to ANIMLOCO_MCP_PORT/ANIM_BUILD_MCP_PORT is forbidden; assign a port in 8011..8029 (default 8017, never 8000).'
              : `AnimLoco MCP guard blocked command: ANIMLOCO_MCP_PORT/ANIM_BUILD_MCP_PORT must be in 8011..8029 (default 8017; port 8000 is forbidden; found ${port}).`,
        };
      }
    }

    // 4. AnimLoco module-scoped build flags (per command group)
    if (UNREAL_BUILD_RE.test(groupText) && /AnimBuild|AnimLoco/i.test(groupText)) {
      const requiredFlags = [
        '-Module=AnimBuildRuntime',
        '-Module=AnimBuildEditor',
        '-WaitMutex',
        '-NoHotReloadFromIDE',
      ];
      for (const flag of requiredFlags) {
        const flagRe = new RegExp(`(?:^|\\s)${flag.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?=$|\\s|["'])`);
        if (!flagRe.test(groupText)) {
          return {
            decision: 'deny',
            rule: 'animloco-build-flags',
            reason: `AnimLoco MCP guard blocked build: must include ${flag} to avoid full engine relink or race conditions.`,
          };
        }
      }
    }

    // 5. Safe UnrealEditor termination guard (per command group — prevents cross-segment spoofing,
    //    inverse matching, ANSI-C obfuscation, character classes, and unsafe ERE metacharacters)
    if (isStopGroup) {
      const stopBin = STOP_BIN_RE.test(base)
        ? base
        : (groupText.match(/\b(taskkill|stop-process|pkill|killall|pgrep)\b/i)?.[1] || '').toLowerCase();
      const isPgrepOrPkill = stopBin === 'pkill' || stopBin === 'pgrep';
      let hasInverseFlag = false;
      if (isPgrepOrPkill) {
        const stopCmdIdx2 = skipLeadingWrappers(tokens);
        for (let ti = stopCmdIdx2 + 1; ti < tokens.length; ti += 1) {
          const t = tokens[ti];
          if (t === '--') break;
          // procps-ng getopt_long accepts --in, --inv, --inve, --inver, --invers, --inverse.
          if (/^--in(?:v(?:e(?:r(?:s(?:e)?)?)?)?)?(?:=|$)/.test(t) || t === '-v' || (/^-[A-Za-z0-9]+$/.test(t) && t.slice(1).includes('v'))) {
            hasInverseFlag = true;
            break;
          }
        }
      }
      const stopPortMatches = [...groupText.matchAll(SAFE_ANIMLOCO_PORT_RE)];
      const hasUnsafeRegexMeta = tokens.some((t) => {
        if (t.includes('\x00') || t.includes('\n') || t.includes('\r')) return true;
        for (let ci = 0; ci < t.length; ci += 1) {
          if (t[ci] === '\\') { ci += 1; continue; }
          if (
            t[ci] === '|' ||
            t[ci] === '(' ||
            t[ci] === ')' ||
            t[ci] === '?' ||
            t[ci] === '{' ||
            t[ci] === '[' ||
            t[ci] === ']'
          ) {
            return true;
          }
        }
        return false;
      });
      const groupLower = groupText.toLowerCase();
      const hasObfuscatedTarget =
        stopBin !== 'taskkill' &&
        argMatchedTargets.some((target) => target === NFA_OVERFLOW_SENTINEL || !groupLower.includes(target));
      const hasSafeStopPort =
        !hasInverseFlag &&
        !hasUnsafeRegexMeta &&
        !hasObfuscatedTarget &&
        stopPortMatches.length === 1 &&
        isValidAnimLocoPort(stripStopPortWildcard(stopPortMatches[0][1], stopBin));
      if (!hasSafeStopPort) {
        return {
          decision: 'deny',
          rule: 'animloco-safe-stop',
          reason:
            'AnimLoco MCP guard blocked broad or ambiguous UnrealEditor kill: stop only by matching exactly one isolated -ModelContextProtocolPort=<8011..8029> command line (default 8017, never 8000).',
        };
      }
    }
  }

  // 6. Git safety guards (parse push invocations unmasked so quoted refspecs stay visible)
  const pushInvs = parsePushInvocations(cmd);
  if (pushInvs.some((p) => p.overflow)) {
    return {
      decision: 'deny',
      rule: 'command-nesting-limit',
      reason: 'Blocked excessively nested command substitution or wrapper (nesting depth limit exceeded).',
    };
  }
  if (pushInvs.length > 0) {
    let branch = options.currentBranch ?? null;
    if (branch === null && options.cwd && fs.existsSync(options.cwd)) {
      const out = runGitText(['rev-parse', '--abbrev-ref', 'HEAD'], options.cwd);
      branch = out ? out.trim() : '';
    }
    for (const inv of pushInvs) {
      if (inv.isForce) {
        const dest = getPushProtectedBranch(inv, branch);
        if (dest === 'main' || dest === 'master') {
          return {
            decision: 'force_ask',
            rule: 'git-force-push-main',
            reason: 'Force-pushing to main/master is destructive and requires explicit confirmation.',
          };
        }
        return {
          decision: 'ask',
          rule: 'git-force-push',
          reason: 'Force-push rewrites remote history. Confirm before proceeding.',
        };
      }
      if (inv.isForceWithLease) {
        return {
          decision: 'ask',
          rule: 'git-force-push',
          reason: 'Force-push rewrites remote history. Confirm before proceeding.',
        };
      }
    }
  }

  const maskedCmd = maskQuotedArgs(
    collapseLineContinuations(stripUnquotedComments(cmd.replace(/\r\n/g, '\n'))),
  );
  if (FORCE_PUSH_MAIN_RE.test(maskedCmd)) {
    return {
      decision: 'force_ask',
      rule: 'git-force-push-main',
      reason: 'Force-pushing to main/master is destructive and requires explicit confirmation.',
    };
  }
  if (FORCE_PUSH_ANY_RE.test(maskedCmd)) {
    return {
      decision: 'ask',
      rule: 'git-force-push',
      reason: 'Force-push rewrites remote history. Confirm before proceeding.',
    };
  }
  if (GIT_DESTRUCTIVE_RESET_RE.test(maskedCmd)) {
    return {
      decision: 'ask',
      rule: 'git-destructive-reset',
      reason: 'Command discards uncommitted local changes. Confirm before proceeding.',
    };
  }
  const createHooksPathEnvState = (parent = null, copyLocal = true) => ({
    exportedHooksPathKeys: new Set(parent ? parent.exportedHooksPathKeys : []),
    pendingHooksPathKeys: new Set(parent && copyLocal ? parent.pendingHooksPathKeys : []),
    exportedHooksPathParams: parent ? parent.exportedHooksPathParams : false,
    pendingHooksPathParams: parent && copyLocal ? parent.pendingHooksPathParams : false,
    exportedVarNames: new Set(parent ? parent.exportedVarNames : []),
    allexport: parent && copyLocal ? parent.allexport : false,
  });
  const applyEnvOps = (target, ops) => {
    for (const op of ops) {
      if (op.type === 'ignore') {
        target.exportedHooksPathKeys.clear();
        target.exportedHooksPathParams = false;
        target.exportedVarNames.clear();
      } else if (op.type === 'unset') {
        target.exportedHooksPathKeys.delete(op.name);
        target.exportedVarNames.delete(op.name);
        if (op.name === 'GIT_CONFIG_PARAMETERS') target.exportedHooksPathParams = false;
      } else if (op.type === 'key') {
        if (op.hit) target.exportedHooksPathKeys.add(op.name);
        else target.exportedHooksPathKeys.delete(op.name);
        target.exportedVarNames.add(op.name);
      } else if (op.type === 'params') {
        target.exportedHooksPathParams = op.hit;
        target.exportedVarNames.add('GIT_CONFIG_PARAMETERS');
      }
    }
  };
  // R14 monotonic fail-closed in-shell taint: once exported hooksPath taint or allexport
  // is set in a scope, shell builtins/assignments/heredocs/readonly/wrappers cannot erase it.
  // Only direct per-command `env -i` / `env -u` on `git` / `bash -c` clears via applyEnvOps().
  const applyHooksPathAssignment = (target, tok, forceExport) => {
    const info = classifyHooksPathEnvAssignment(tok);
    if (!info) return;
    if (info.kind === 'key') {
      if (info.hit) target.pendingHooksPathKeys.add(info.name);
      if (forceExport === true) {
        target.exportedVarNames.add(info.name);
        if (info.hit) target.exportedHooksPathKeys.add(info.name);
      } else if (forceExport !== false && (target.allexport || target.exportedVarNames.has(info.name))) {
        target.exportedVarNames.add(info.name);
        if (info.hit) target.exportedHooksPathKeys.add(info.name);
      }
    } else {
      if (info.hit) target.pendingHooksPathParams = true;
      if (forceExport === true) {
        target.exportedVarNames.add(info.name);
        if (info.hit) target.exportedHooksPathParams = true;
      } else if (forceExport !== false && (target.allexport || target.exportedVarNames.has(info.name))) {
        target.exportedVarNames.add(info.name);
        if (info.hit) target.exportedHooksPathParams = true;
      }
    }
  };

  let envState = createHooksPathEnvState();
  const stateStack = [];
  for (const group of activeGroups) {
    if (group.scopeEnter) {
      for (let sei = group.scopeEnter.length - 1; sei >= 0; sei -= 1) {
        const spec = group.scopeEnter[sei];
        stateStack.push(envState);
        if (spec.isChildProcess) {
          envState = createHooksPathEnvState(envState, false);
          if (spec.envOps && spec.envOps.length > 0) applyEnvOps(envState, spec.envOps);
        } else {
          envState = createHooksPathEnvState(envState, true);
        }
      }
    }
    try {
      const { tokens, tokenMetas } = group;
      const cmdIdx = skipLeadingWrappers(tokens);
      if (cmdIdx >= tokens.length) {
        for (const tok of tokens) {
          applyHooksPathAssignment(envState, tok, null);
        }
        continue;
      }
      const base = normalizeSlashes(tokens[cmdIdx]).split('/').pop().toLowerCase().replace(/\.exe$/, '');
      if (base === 'set') {
        for (let si = cmdIdx + 1; si < tokens.length; si += 1) {
          const tok = tokens[si];
          if (tok === '--' || tok === '-') break;
          // In bash, bare '+' does not terminate option parsing (`set + -a` enables allexport).
          if (tok === '+') continue;
          if (!((tok.startsWith('-') || tok.startsWith('+')) && tok.length > 1)) break;
          const enable = tok[0] === '-';
          const flags = tok.slice(1);
          for (let fi = 0; fi < flags.length; fi += 1) {
            const fc = flags[fi];
            if (fc === 'a') {
              if (enable) envState.allexport = true;
            } else if (fc === 'o') {
              const optName = fi < flags.length - 1 ? flags.slice(fi + 1) : tokens[si + 1];
              if (optName === 'allexport' && enable) envState.allexport = true;
              if (fi === flags.length - 1 && si + 1 < tokens.length) si += 1;
              break;
            }
          }
        }
        continue;
      }
      if (base === 'export') {
        let exportMode = true;
        let isFunc = false;
        let hasInvalidFlag = false;
        let argStart = cmdIdx + 1;
        while (argStart < tokens.length) {
          const tok = tokens[argStart];
          if (tok === '--') { argStart += 1; break; }
          if (!tok.startsWith('-') || tok === '-') break;
          const flags = tok.slice(1);
          if (!/^[nfp]+$/.test(flags)) hasInvalidFlag = true;
          if (flags.includes('n')) exportMode = false;
          if (flags.includes('f')) isFunc = true;
          argStart += 1;
        }
        if (hasInvalidFlag) {
          exportMode = true;
          isFunc = false;
        }
        if (!isFunc) {
          for (let ei = argStart; ei < tokens.length; ei += 1) {
            const tok = tokens[ei];
            if (tok.includes('=')) {
              applyHooksPathAssignment(envState, tok, exportMode);
            } else if (exportMode) {
              envState.exportedVarNames.add(tok);
              if (GIT_CONFIG_KEY_ENV_RE.test(tok) && envState.pendingHooksPathKeys.has(tok)) {
                envState.exportedHooksPathKeys.add(tok);
              } else if (tok === 'GIT_CONFIG_PARAMETERS' && envState.pendingHooksPathParams) {
                envState.exportedHooksPathParams = true;
              }
            }
          }
        }
        continue;
      }
      if (base === 'declare' || base === 'typeset' || base === 'local') {
        let sawMinusX = false;
        let sawPlusX = false;
        let skipMutate = false;
        let hasInvalidFlag = false;
        let argStart = cmdIdx + 1;
        while (argStart < tokens.length) {
          const tok = tokens[argStart];
          if (tok === '--') { argStart += 1; break; }
          if (!((tok.startsWith('-') || tok.startsWith('+')) && tok.length > 1)) break;
          const isMinus = tok[0] === '-';
          const flags = tok.slice(1);
          // Reject unknown flags and -n nameref (fails on dotted keys) fail-closed.
          if (!/^[aAfFgiIlnrtuxp]+$/.test(flags) || (isMinus && flags.includes('n'))) {
            hasInvalidFlag = true;
          }
          if (flags.includes('p') || (isMinus && (flags.includes('f') || flags.includes('F')))) {
            skipMutate = true;
          }
          if (flags.includes('x')) {
            if (isMinus) sawMinusX = true;
            else sawPlusX = true;
          }
          argStart += 1;
        }
        if (hasInvalidFlag) skipMutate = false;
        if (!skipMutate) {
          // Bash declare/typeset clears +x after setting -x when both appear;
          // invalid/conflicting flags fail closed as exporting.
          const exportMode = hasInvalidFlag ? true : (sawPlusX ? false : (sawMinusX ? true : null));
          for (let di = argStart; di < tokens.length; di += 1) {
            const tok = tokens[di];
            if (tok.includes('=')) {
              // Under `set -a`, bash still exports `declare +x NAME=val` assignments.
              const assignExportMode = envState.allexport ? true : exportMode;
              applyHooksPathAssignment(envState, tok, assignExportMode);
            } else if (exportMode === true) {
              envState.exportedVarNames.add(tok);
              if (GIT_CONFIG_KEY_ENV_RE.test(tok) && envState.pendingHooksPathKeys.has(tok)) {
                envState.exportedHooksPathKeys.add(tok);
              } else if (tok === 'GIT_CONFIG_PARAMETERS' && envState.pendingHooksPathParams) {
                envState.exportedHooksPathParams = true;
              }
            }
          }
        }
        continue;
      }
      if (base === 'readonly') {
        let isFunc = false;
        let hasInvalidFlag = false;
        let argStart = cmdIdx + 1;
        while (argStart < tokens.length) {
          const tok = tokens[argStart];
          if (tok === '--') { argStart += 1; break; }
          if (!tok.startsWith('-') || tok === '-') break;
          const flags = tok.slice(1);
          if (!/^[aAfpr]+$/.test(flags)) hasInvalidFlag = true;
          if (flags.includes('f')) isFunc = true;
          argStart += 1;
        }
        if (hasInvalidFlag) isFunc = false;
        if (!isFunc) {
          // GNU bash 5.2.21 assigns on `readonly -p K=v`; skip mutation only for -f without invalid flags.
          const assignExportMode = envState.allexport ? true : null;
          for (let ri = argStart; ri < tokens.length; ri += 1) {
            const tok = tokens[ri];
            if (tok.includes('=')) {
              applyHooksPathAssignment(envState, tok, assignExportMode);
            }
          }
        }
        continue;
      }
      if (base === 'unset') {
        continue;
      }
      if (base !== 'git') continue;
      const j = skipGitGlobalOpts(tokens, cmdIdx);
      if (j >= tokens.length) continue;
      const sub = tokens[j].toLowerCase();
      const subArgs = tokens.slice(j + 1);
      if (sub === 'clean' && isDestructiveGitCleanArgs(subArgs)) {
        return {
          decision: 'ask',
          rule: 'git-destructive-reset',
          reason: 'Command discards uncommitted local changes. Confirm before proceeding.',
        };
      }
      if (sub === 'reset') {
        for (const a of subArgs) {
          if (a === '--') break;
          if (a === '--hard') {
            return {
              decision: 'ask',
              rule: 'git-destructive-reset',
              reason: 'Command discards uncommitted local changes. Confirm before proceeding.',
            };
          }
        }
      }
      if (sub === 'checkout' && isDestructiveGitCheckoutArgs(subArgs)) {
        return {
          decision: 'ask',
          rule: 'git-destructive-reset',
          reason: 'Command discards uncommitted local changes. Confirm before proceeding.',
        };
      }
      if (sub === 'commit' || sub === 'push') {
        const prefixOps = collectPrefixEnvOps(tokens, tokenMetas, cmdIdx);
        let hasEffectiveEnvHooksPath = false;
        if (prefixOps.length === 0) {
          hasEffectiveEnvHooksPath = envState.exportedHooksPathKeys.size > 0 || envState.exportedHooksPathParams;
        } else {
          const effState = createHooksPathEnvState(envState, false);
          applyEnvOps(effState, prefixOps);
          hasEffectiveEnvHooksPath = effState.exportedHooksPathKeys.size > 0 || effState.exportedHooksPathParams;
        }
        if (
          hasGitHooksPathOverride(tokens, cmdIdx, j) ||
          group.inheritedHooksPath ||
          hasEffectiveEnvHooksPath
        ) {
          return {
            decision: 'ask',
            rule: 'git-no-verify',
            reason: 'Command overrides Git hooksPath (core.hooksPath). Confirm before proceeding.',
          };
        }
        const valueOpts = sub === 'commit' ? GIT_COMMIT_VALUE_OPTS : PUSH_VALUE_OPTS;
        for (let k = 0; k < subArgs.length; k += 1) {
          const a = subArgs[k];
          if (a === '--') break;
          if (/^--no-veri(?:f(?:y)?)?$/.test(a)) {
            return {
              decision: 'ask',
              rule: 'git-no-verify',
              reason: 'Command bypasses Git verification hooks (--no-verify). Confirm before proceeding.',
            };
          }
          if (valueOpts.has(a)) {
            k += 1;
          } else if (sub === 'commit' && /^-[A-Za-z]/.test(a) && !a.startsWith('--')) {
            const flags = a.slice(1);
            for (let ci = 0; ci < flags.length; ci += 1) {
              const ch = flags[ci];
              if (ch === 'n') {
                return {
                  decision: 'ask',
                  rule: 'git-no-verify',
                  reason: 'Command bypasses Git verification hooks (-n / --no-verify). Confirm before proceeding.',
                };
              }
              if (ch === 'm' || ch === 'F' || ch === 'C' || ch === 'c' || ch === 't' || ch === 'U') {
                if (ci === flags.length - 1) k += 1;
                break;
              }
              if (ch === 'u' || ch === 'S') {
                // Optional attached-only arg: stop scanning cluster without consuming next token.
                break;
              }
            }
          }
        }
      }
    } finally {
      const exits = group.scopeExit || 0;
      for (let sx = 0; sx < exits && stateStack.length > 0; sx += 1) {
        envState = stateStack.pop();
      }
    }
  }

  // 7. Protected-branch non-force push + release/tag/merge actions
  const pushAction = evaluateGitPushAndActions(cmd, {
    cwd: options.cwd || null,
    currentBranch: options.currentBranch ?? null,
  });
  if (pushAction.decision !== 'allow') return pushAction;

  // 8. git commit staged JSON validation & quality advisories
  if (options.checkGit !== false && options.cwd && /\bgit\b/i.test(maskedCmd) && /\bcommit\b/i.test(maskedCmd)) {
    const commitRes = evaluateGitCommit(cmd, { cwd: options.cwd });
    if (commitRes.decision !== 'allow') return commitRes;
    if (commitRes.warnings && commitRes.warnings.length > 0) {
      return {
        decision: 'allow',
        rule: 'commit-validation-warnings',
        warnings: commitRes.warnings,
        reason: `Commit validation warnings:\n- ${commitRes.warnings.join('\n- ')}`,
      };
    }
  }

  return { decision: 'allow' };
}

// ---------------------------------------------------------------------------
// Registry validation (pure JS port of scripts/studio/registry.sh compare)
// ---------------------------------------------------------------------------

const REGISTRY_SPECS = {
  'design/registry/entities.yaml': {
    name: 'entities',
    sections: new Set(['entities', 'items', 'formulas', 'constants']),
    keyBySection: { entities: 'name', items: 'name', formulas: 'name', constants: 'name' },
    statusAllowed: (val) => val === 'active' || val === 'deprecated',
    statusLabel: 'active | deprecated',
  },
  'docs/architecture/tr-registry.yaml': {
    name: 'tr',
    sections: new Set(['requirements']),
    keyBySection: { requirements: 'id' },
    statusAllowed: (val) =>
      val === 'active' || val === 'deprecated' || /^superseded-by:\s*TR-[a-z0-9-]+-\d+$/.test(val),
    statusLabel: 'active | deprecated | "superseded-by: TR-[system]-NNN"',
  },
};

function parseRegistryEntries(text, spec) {
  const lines = stripBom(String(text || '')).replace(/\r\n/g, '\n').split('\n');
  const entries = new Map();
  let section = null;
  let dashIndent = null;
  let current = null;

  for (let i = 0; i < lines.length; i += 1) {
    const lineNum = i + 1;
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;

    const indent = raw.length - raw.replace(/^ +/, '').length;
    if (indent === 0 && /^[a-z_]+:\s*(\[\])?\s*(#.*)?$/.test(raw)) {
      const secName = raw.split(':')[0].trim();
      section = spec.sections.has(secName) ? secName : null;
      dashIndent = null;
      current = null;
      continue;
    }
    if (!section) continue;

    const nameKey = spec.keyBySection[section];
    const entryRe = new RegExp(`^( *)- ${nameKey}:\\s*(.*)$`);
    const em = raw.match(entryRe);
    if (em) {
      dashIndent = em[1].length;
      const rawName = em[2].replace(/\s+#.*$/, '').trim().replace(/^["']|["']$/g, '');
      const key = `${section}::${rawName}`;
      current = { section, name: rawName, status: '', line: lineNum, statusLine: lineNum };
      entries.set(key, current);
      continue;
    }
    if (current && dashIndent !== null && indent >= dashIndent + 2) {
      const sm = trimmed.match(/^status:\s*(.*)$/);
      if (sm) {
        let sv = sm[1].trim();
        if ((sv.startsWith('"') && sv.endsWith('"')) || (sv.startsWith("'") && sv.endsWith("'"))) {
          sv = sv.slice(1, -1);
        } else {
          sv = sv.replace(/\s+#.*$/, '').trim();
        }
        current.status = sv;
        current.statusLine = lineNum;
      }
    }
  }
  return entries;
}

export function evaluateRegistryWrite(relPath, oldContent, newContent) {
  const spec = REGISTRY_SPECS[relPath];
  if (!spec) return { decision: 'allow' };

  const oldEntries = parseRegistryEntries(oldContent || '', spec);
  const newEntries = parseRegistryEntries(newContent || '', spec);
  const removed = [];
  const badStatus = [];

  for (const [k, entry] of oldEntries.entries()) {
    if (!newEntries.has(k)) {
      removed.push(`${entry.name} (line ${entry.line})`);
    }
  }
  for (const [k, entry] of newEntries.entries()) {
    if (!entry.status) continue;
    const prev = oldEntries.get(k);
    if (prev && prev.status === entry.status) continue;
    if (!spec.statusAllowed(entry.status)) {
      badStatus.push(`${entry.name}='${entry.status}' (line ${entry.statusLine})`);
    }
  }

  if (removed.length > 0 || badStatus.length > 0) {
    const parts = [];
    if (removed.length > 0) {
      parts.push(
        `Removes/renumbers append-only registry entry(s): ${removed.join(', ')}. Keep entries and mark status: deprecated instead.`,
      );
    }
    if (badStatus.length > 0) {
      parts.push(
        `Invalid status value(s) (${spec.statusLabel}): ${badStatus.join(', ')}.`,
      );
    }
    return {
      decision: 'ask',
      rule: removed.length > 0 ? 'registry-append-only-guard' : 'registry-status-guard',
      reason: `Registry guard on ${relPath}: ${parts.join(' ')}`,
    };
  }
  return { decision: 'allow' };
}

function isNeverOverwritePath(relPath) {
  if (/^production\/epics\/[^/]+\/EPIC\.md$/.test(relPath)) {
    return '/create-epics updates an existing EPIC.md in place and never rewrites it';
  }
  if (relPath === 'project.godot') {
    return '/setup-engine never replaces an existing Godot project file';
  }
  if (relPath.startsWith('tests/helpers/')) {
    return '/test-helpers never overwrites existing helpers';
  }
  if (
    /^Source\/[^/]*Tests\/[^/]*Tests\.Build\.cs$/.test(relPath) ||
    /^Source\/[^/]*Tests\/Private\/[^/]*Tests\.cpp$/.test(relPath) ||
    /^Source\/[^/]*Tests\/Private\/(?:Unit|Integration)\/README\.md$/.test(relPath)
  ) {
    return '/test-setup only creates missing test scaffold files';
  }
  if (relPath === 'docs/tech-debt-register.md') {
    return '/tech-debt appends to the register and never rewrites it';
  }
  if (relPath.startsWith('docs/engine-reference/')) {
    return '/setup-engine never overwrites an engine reference doc without asking';
  }
  return null;
}

/**
 * Evaluate a file write/edit operation.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string, warnings?: string[] }.
 */
export function evaluateWritePath(filePath, content = '', options = {}) {
  const fp = String(filePath || '');
  if (!fp) return { decision: 'allow' };

  if (BINARY_UE_ASSET_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'ue-binary-asset-write-guard',
      reason:
        'Blocked direct edit to binary Unreal package (.uasset/.umap). Modify it through Unreal Editor, Python scripting, commandlets, or MCP tools (/ue5-mcp).',
    };
  }

  if (PROTECTED_CONFIG_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-guard',
      reason: 'Blocked direct edit to ~/.gemini/config/config.json.',
    };
  }

  if (SECRET_FILE_RE.test(fp) && !SAFE_ENV_EXAMPLE_RE.test(fp)) {
    return {
      decision: 'ask',
      rule: 'sensitive-file-write-guard',
      reason: 'Target file may contain secrets or credentials. Confirm before writing.',
    };
  }

  if (content && SECRET_LEAK_RE.test(String(content))) {
    return {
      decision: 'deny',
      rule: 'secret-content-guard',
      reason: 'Detected a high-confidence API key, token, or private key in file content.',
    };
  }

  // Repo-relative studio write guards (only when cwd is provided and target is inside it)
  const cwd = options.cwd || null;
  if (!cwd) return { decision: 'allow' };

  const rel = toRepoRelative(fp, cwd);
  if (!rel) return { decision: 'allow' };

  const warnings = [];
  const fullPath = path.join(cwd, rel);
  const existed = options.existed ?? fs.existsSync(fullPath);
  const tool = options.tool || 'Write';
  const isFullWrite =
    tool === 'Write' || tool === 'write_file' || tool === 'write_to_file';

  // 1. Never-overwrite guard
  if (isFullWrite && existed && !options.append) {
    const why = isNeverOverwritePath(rel);
    if (why) {
      return {
        decision: 'ask',
        rule: 'never-overwrite-guard',
        reason: `Write replaces ${rel}, which is never overwritten: ${why}. Edit it in place or confirm first.`,
      };
    }
  }

  // 2. Registry append-only & status guard (runs even when overwriting to empty string — B11)
  if (Object.prototype.hasOwnProperty.call(REGISTRY_SPECS, rel)) {
    const oldText = existed ? fs.readFileSync(fullPath, 'utf8') : '';
    let newText = String(content ?? '');
    if (isFullWrite && options.append && existed) {
      newText = `${oldText}${oldText.endsWith('\n') || oldText.length === 0 ? '' : '\n'}${newText}`;
    } else if (!isFullWrite && existed && options.oldString !== undefined) {
      newText = oldText.includes(options.oldString)
        ? oldText.replace(options.oldString, String(options.newString ?? content ?? ''))
        : oldText;
    }
    if (isFullWrite || options.oldString !== undefined) {
      const regVerdict = evaluateRegistryWrite(rel, oldText, newText);
      if (regVerdict.decision !== 'allow') return regVerdict;
    }
  }

  // 3. project.yaml / project.local.yaml validation & notLocal lock check (B12)
  if (rel === 'project.yaml' || rel === 'project.local.yaml') {
    const isLocal = rel === 'project.local.yaml';
    let candidate = String(content ?? '');
    let canValidateFull = isFullWrite;
    if (isFullWrite && options.append && existed) {
      const oldText = fs.readFileSync(fullPath, 'utf8');
      candidate = `${oldText}${oldText.endsWith('\n') || oldText.length === 0 ? '' : '\n'}${candidate}`;
      canValidateFull = true;
    } else if (!isFullWrite && existed && options.oldString !== undefined && candidate) {
      const oldText = fs.readFileSync(fullPath, 'utf8');
      if (oldText.includes(options.oldString)) {
        candidate = oldText.replace(options.oldString, String(options.newString ?? content ?? ''));
        canValidateFull = true;
      }
    }
    if (canValidateFull && candidate) {
      const val = validateYamlContent(candidate, { fileLabel: rel, isLocal });
      if (val.tabLines.length > 0) {
        return {
          decision: 'ask',
          rule: 'config-yaml-tab-guard',
          reason: `${rel} line(s) ${val.tabLines.slice(0, 5).join(', ')} indented with a TAB. Replace leading tabs with spaces.`,
        };
      }
      if (val.duplicateKeys.length > 0) {
        const dupDesc = val.duplicateKeys
          .map((d) => `${d.path} (lines ${d.occurrences.map((o) => o.line).join(', ')})`)
          .join('; ');
        return {
          decision: 'ask',
          rule: 'config-duplicate-key-guard',
          reason: `${rel} contains duplicate key(s): ${dupDesc}. Combine or remove duplicates before writing.`,
        };
      }
      if (val.enumErrors.length > 0) {
        return {
          decision: 'ask',
          rule: 'config-enum-guard',
          reason: `Invalid config value in ${rel}: ${val.enumErrors.map((e) => e.message).join('; ')}`,
        };
      }
      if (isLocal && val.notLocalKeys.length > 0) {
        return {
          decision: 'ask',
          rule: 'config-not-local-guard',
          reason: `${rel} contains key(s) that are not locally overridable (ignored by resolution): ${val.notLocalKeys.map((x) => x.key).join(', ')}. Move them to project.yaml.`,
        };
      }
      if (val.leaves.some((l) => l.key === 'modes.review_mode')) {
        warnings.push(
          `Setting modes.review_mode in ${rel} pins it past modes.rigor expansion.`,
        );
      }
    }
  } else if (rel === 'production/review-mode.txt') {
    warnings.push(
      'Writing legacy mirror production/review-mode.txt; prefer modes.review_mode in project.yaml.',
    );
  }

  // 4. Prototype header & cross-import firewall
  const ext = path.extname(rel).replace(/^\./, '').toLowerCase();
  if (rel.startsWith('prototypes/')) {
    if (content && isFullWrite && COMMENTABLE_EXTS.has(ext)) {
      const firstLines = String(content).split('\n').slice(0, 5).join('\n');
      if (!/PROTOTYPE - NOT FOR PRODUCTION|VERTICAL SLICE - NOT FOR PRODUCTION/.test(firstLines)) {
        const expected = /^prototypes\/[^/]+-vertical-slice\//.test(rel)
          ? 'VERTICAL SLICE - NOT FOR PRODUCTION'
          : 'PROTOTYPE - NOT FOR PRODUCTION';
        warnings.push(`${rel} lacks its '${expected}' header in the first 5 lines.`);
      }
    }
    if (content && /(?:res:\/\/|\.\.\/)(?:\.\.\/)*(?:Source|src|Assets)\//.test(String(content))) {
      warnings.push(`${rel} reaches from prototypes/ into the production code root.`);
    }
  } else if (rel.startsWith('Source/') && content) {
    if (/(?:res:\/\/|\.\.\/|["'(<])(?:\.\.\/)*prototypes\//.test(String(content))) {
      warnings.push(`${rel} imports or references prototypes/ from the production code root.`);
    }
  }

  // 5. Localization string freeze check
  if (rel.startsWith('assets/data/strings/')) {
    const freezePath = path.join(cwd, 'production', 'localization', 'freeze-status.md');
    if (fs.existsSync(freezePath)) {
      const freezeTxt = fs.readFileSync(freezePath, 'utf8');
      if (/^(?:\*\*STATUS\*\*|STATUS):[ \t]*ACTIVE(?:\s|$)/im.test(freezeTxt)) {
        return {
          decision: 'ask',
          rule: 'localization-freeze-guard',
          reason:
            'Localization string freeze is ACTIVE (production/localization/freeze-status.md). Record this change under Post-Freeze Changes or lift the freeze first.',
        };
      }
    }
  }

  // 6. Subagent write exception (only when agentType is provided)
  if (options.agentType) {
    const isExempt =
      rel.startsWith('production/agent-memory/') || rel === 'production/session-state/active.md';
    if (!isExempt) {
      const inAllowedDir =
        rel.startsWith('production/') || rel.startsWith('docs/') || rel.startsWith('tests/');
      if (!inAllowedDir || existed) {
        warnings.push(
          `Subagent (${options.agentType}) writes ${rel} (${!inAllowedDir ? 'outside production/, docs/, tests/' : 'existing file'}).`,
        );
      }
    }
  }

  if (warnings.length > 0) {
    return {
      decision: 'allow',
      rule: 'write-advisory-warnings',
      warnings,
      reason: `Write check on ${rel}:\n- ${warnings.join('\n- ')}`,
    };
  }
  return { decision: 'allow' };
}

function extractMarkdownHeadings(filePath, maxHeadings = 40) {
  const headings = [];
  let total = 0;
  const lines = fs.readFileSync(filePath, 'utf8').split(/\r?\n/);
  for (let i = 0; i < lines.length; i += 1) {
    if (/^#{1,6}\s+/.test(lines[i])) {
      total += 1;
      if (headings.length < maxHeadings) {
        headings.push(`${String(i + 1).padStart(5)}  ${lines[i]}`);
      }
    }
  }
  return { headings, total };
}

/**
 * Evaluate a file read operation.
 * Returns { decision: 'allow'|'ask'|'force_ask'|'deny', reason?: string, rule?: string }.
 */
export function evaluateReadPath(filePath, options = {}) {
  const fp = String(filePath || '');
  if (!fp) return { decision: 'allow' };

  if (PROTECTED_CONFIG_RE.test(fp)) {
    return {
      decision: 'deny',
      rule: 'protected-agy-config-read-guard',
      reason: 'Blocked direct read of ~/.gemini/config/config.json.',
    };
  }

  if (SECRET_FILE_RE.test(fp) && !SAFE_ENV_EXAMPLE_RE.test(fp)) {
    return {
      decision: 'ask',
      rule: 'sensitive-file-read-guard',
      reason: 'Target file may hold credentials or private keys. Confirm before reading.',
    };
  }

  // Bounded read guard for large docs under design/, docs/architecture/, production/session-state/
  const cwd = options.cwd || null;
  if (cwd && !options.bounded) {
    const rel = toRepoRelative(fp, cwd);
    if (rel && READ_GUARD_ROOTS_RE.test(rel)) {
      const fullPath = path.join(cwd, rel);
      if (fs.existsSync(fullPath)) {
        try {
          const stat = fs.statSync(fullPath);
          if (stat.isFile()) {
            const cfg = readGuardSettings(cwd);
            if (cfg.enabled && stat.size > cfg.thresholdBytes) {
              const sizeKb = Math.ceil(stat.size / 1024);
              const { headings, total } = extractMarkdownHeadings(fullPath, 40);
              const idxLines =
                headings.length > 0
                  ? headings.join('\n') +
                    (total > 40 ? `\n  ... and ${total - 40} more headings` : '')
                  : '  (no markdown headings: read in ranges of a few hundred lines)';
              return {
                decision: 'deny',
                rule: 'large-doc-unbounded-read',
                reason: `Read refused: ${rel} is ${sizeKb} KB, over the ${cfg.thresholdKb} KB read_guard_kb bar. Read by section using StartLine/EndLine (or offset/limit):\n${idxLines}\nDisable via features.read_guard: off in project.yaml or project.local.yaml.`,
              };
            }
          }
        } catch {
          // Ignore unreadable stat errors
        }
      }
    }
  }

  return { decision: 'allow' };
}

/**
 * Post-write checks absorbed from validate-assets.sh and validate-skill-change.sh.
 * Returns { ok, errors: string[], warnings: string[], messages: string[] }.
 */
export function evaluatePostWrite(filePath, options = {}) {
  const cwd = options.cwd || null;
  const rel = cwd ? toRepoRelative(filePath, cwd) : normalizeSlashes(filePath).replace(/^\.\//, '');
  if (!rel) return { ok: true, errors: [], warnings: [], messages: [] };

  const errors = [];
  const warnings = [];

  // 1. Skill modification advisory (AGY path: skills/<name>/...)
  const skillMatch = rel.match(/^skills\/([^/]+)\//);
  if (skillMatch) {
    warnings.push(
      `Skill modified: ${skillMatch[1]}. Run /skill-test static ${skillMatch[1]} to validate structural compliance.`,
    );
  }

  // 2. Asset root checks (assets/ and Content/)
  if (rel.startsWith('assets/') || rel.startsWith('Content/')) {
    const base = path.posix.basename(rel);
    // Naming convention applies ONLY to assets/*, NEVER Content/*
    if (rel.startsWith('assets/') && /[A-Z\s-]/.test(base)) {
      warnings.push(`NAMING: ${rel} must be lowercase with underscores (got: ${base}).`);
    }
    // JSON validity check (UTF-8 BOM aware) for (assets|Content)/**/Data/*.json
    if (DATA_JSON_RE.test(rel)) {
      const fullPath = cwd ? path.join(cwd, rel) : filePath;
      if (fullPath && fs.existsSync(fullPath)) {
        try {
          const raw = fs.readFileSync(fullPath, 'utf8');
          JSON.parse(stripBom(raw));
        } catch (err) {
          errors.push(`FORMAT: ${rel} is not valid JSON (${err.message}) — fix syntax errors before continuing.`);
        }
      }
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    warnings,
    messages: [...errors, ...warnings],
  };
}

// ---------------------------------------------------------------------------
// Session lifecycle helpers (detect-gaps, session-start, session-stop)
// ---------------------------------------------------------------------------

function walkFilesBounded(dir, predicate, maxDepth = 5, maxFiles = 2000) {
  const hits = [];
  if (!fs.existsSync(dir)) return hits;
  const walk = (cur, depth) => {
    if (depth > maxDepth || hits.length >= maxFiles) return;
    let entries;
    try {
      entries = fs.readdirSync(cur, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (hits.length >= maxFiles) return;
      if (e.name === '.git' || e.name === 'node_modules' || e.name === 'Intermediate' || e.name === 'Binaries' || e.name === 'Saved') continue;
      const full = path.join(cur, e.name);
      if (e.isDirectory()) walk(full, depth + 1);
      else if (e.isFile() && predicate(full, e.name)) hits.push(full);
    }
  };
  walk(dir, 0);
  return hits;
}

function readUemcpFeedbackDisabled(ueMcpYmlPath) {
  try {
    const lines = fs.readFileSync(ueMcpYmlPath, 'utf8').split(/\r?\n/);
    let inList = false;
    for (const line of lines) {
      if (/^\s*disable:/.test(line)) {
        inList = true;
        if (/[^A-Za-z_]feedback(?:[^A-Za-z_]|$)/.test(line)) return true;
        continue;
      }
      if (inList && /^\s*-\s*feedback\s*$/.test(line)) return true;
      if (inList && !/^\s*-/.test(line)) inList = false;
    }
  } catch {
    // ignore
  }
  return false;
}

/**
 * AGY-native project gap checks (fresh project, v1.0 legacy config, Epic MCP,
 * ue-mcp, AnimLoco completeness, doc/stage drift).
 */
export function detectProjectGaps(workspaceRoot, { pluginRoot = null } = {}) {
  const notes = [];
  if (!workspaceRoot || !fs.existsSync(workspaceRoot)) return notes;

  const projectYamlPath = path.join(workspaceRoot, 'project.yaml');
  const hasProjectYaml = fs.existsSync(projectYamlPath);
  const techPrefsPath = path.join(workspaceRoot, 'studio', 'docs', 'technical-preferences.md');

  let fresh = true;
  if (hasProjectYaml) {
    const eng = resolveSetting('engine.name', workspaceRoot);
    if (eng.value && eng.source === 'project.yaml') fresh = false;
  }
  if (fresh && fs.existsSync(techPrefsPath)) {
    const txt = fs.readFileSync(techPrefsPath, 'utf8');
    if (/^\s*-\s+\*\*Engine\*\*:(?!.*TO BE CONFIGURED)/im.test(txt)) fresh = false;
  }
  if (
    fs.existsSync(path.join(workspaceRoot, 'design', 'gdd', 'game-concept.md')) ||
    fs.existsSync(path.join(workspaceRoot, 'design', 'game-brief.md'))
  ) {
    fresh = false;
  }
  const srcHits = [
    ...walkFilesBounded(path.join(workspaceRoot, 'Source'), (_, n) => SOURCE_CODE_EXT_RE.test(n), 4, 200),
    ...walkFilesBounded(path.join(workspaceRoot, 'Plugins'), (_, n) => SOURCE_CODE_EXT_RE.test(n), 5, 200),
  ];
  if (srcHits.length > 0) fresh = false;

  // Check 0b: v1.0 legacy config present without project.yaml
  if (!hasProjectYaml) {
    const legacy = [];
    if (fs.existsSync(path.join(workspaceRoot, 'production', 'stage.txt'))) legacy.push('production/stage.txt');
    if (fs.existsSync(path.join(workspaceRoot, 'production', 'review-mode.txt'))) legacy.push('production/review-mode.txt');
    if (fs.existsSync(techPrefsPath)) {
      const txt = fs.readFileSync(techPrefsPath, 'utf8');
      if (/^\s*-\s+\*\*Engine\*\*:(?!.*TO BE CONFIGURED)/im.test(txt)) {
        legacy.push('studio/docs/technical-preferences.md');
      }
    }
    if (legacy.length > 0) {
      fresh = false;
      notes.push(`v1.0 legacy config (${legacy.join(', ')}) without project.yaml — run /adopt`);
    }
  }

  // Check 0e: Epic ModelContextProtocol readiness
  let rootEntries = [];
  try {
    rootEntries = fs.readdirSync(workspaceRoot);
  } catch {
    rootEntries = [];
  }
  const uprojectFile = rootEntries.find((f) => f.endsWith('.uproject'));
  const mcpJsonPath = path.join(workspaceRoot, '.mcp.json');
  let mcpJson = null;
  if (fs.existsSync(mcpJsonPath)) {
    try {
      mcpJson = JSON.parse(fs.readFileSync(mcpJsonPath, 'utf8'));
    } catch {
      mcpJson = null;
    }
  }
  if (uprojectFile) {
    let parsedUproj = null;
    try {
      parsedUproj = JSON.parse(fs.readFileSync(path.join(workspaceRoot, uprojectFile), 'utf8'));
    } catch {
      parsedUproj = null;
    }
    const plugins = Array.isArray(parsedUproj?.Plugins) ? parsedUproj.Plugins : [];
    const serverOn = plugins.some((p) => p?.Name === 'ModelContextProtocol' && p?.Enabled === true);
    const toolsOn = plugins.some(
      (p) =>
        p?.Enabled === true &&
        (p?.Name === 'AllToolsets' || /^[A-Za-z]+Tool[Ss]ets?$/.test(String(p?.Name || ''))),
    );
    const servers = mcpJson?.mcpServers || {};
    const hasEpicEntry = Boolean(servers['unreal-mcp-proxy'] || servers['unreal-mcp']);
    if (serverOn || hasEpicEntry) {
      if (serverOn && toolsOn && hasEpicEntry) {
        notes.push(`Unreal MCP ready: ${uprojectFile} enables ModelContextProtocol`);
      } else {
        const missing = [];
        if (!serverOn) missing.push('ModelContextProtocol disabled in .uproject');
        if (serverOn && !toolsOn) missing.push('no AllToolsets/toolset plugin enabled');
        if (!hasEpicEntry) missing.push('missing unreal-mcp entry in .mcp.json');
        notes.push(`Unreal MCP half-configured (${uprojectFile}): ${missing.join('; ')}`);
      }
    }
  }

  // Check 0f: ue-mcp readiness & feedback disabled
  const hasUeMcpEntry = Boolean(
    mcpJson?.mcpServers && Object.keys(mcpJson.mcpServers).some((k) => k.includes('ue-mcp')),
  );
  const strayUeMcpSkills = [
    'ue-mcp-workflow', 'ue-mcp-blueprint', 'ue-mcp-niagara',
    'ue-mcp-animation', 'ue-mcp-native-cpp', 'ue-mcp-epic-routing',
  ].filter((s) => fs.existsSync(path.join(workspaceRoot, 'skills', s)));
  if (hasUeMcpEntry || strayUeMcpSkills.length > 0) {
    const issues = [];
    if (hasUeMcpEntry) {
      if (!fs.existsSync(path.join(workspaceRoot, 'Plugins', 'UE_MCP_Bridge'))) {
        issues.push('Plugins/UE_MCP_Bridge missing');
      }
      const ymlPath = path.join(workspaceRoot, 'ue-mcp.yml');
      if (!fs.existsSync(ymlPath)) {
        issues.push('ue-mcp.yml missing');
      } else if (!readUemcpFeedbackDisabled(ymlPath)) {
        issues.push("ue-mcp.yml does not disable 'feedback'");
      }
    }
    if (strayUeMcpSkills.length > 0) {
      issues.push(`stray ue-mcp skills in skills/: ${strayUeMcpSkills.join(', ')}`);
    }
    if (issues.length > 0) {
      notes.push(`ue-mcp check: ${issues.join('; ')}`);
    }
  }

  // AnimLoco completeness check (AGY paths)
  const animLocoDir = path.join(workspaceRoot, 'tools', 'unreal-plugins', 'AnimLoco');
  if (fs.existsSync(animLocoDir)) {
    const checkRoot = pluginRoot && fs.existsSync(path.join(pluginRoot, 'skills')) ? pluginRoot : workspaceRoot;
    const animSkill = path.join(checkRoot, 'skills', 'anim-architect', 'SKILL.md');
    const animAgent = path.join(checkRoot, 'agents', 'anim-blueprint-architect.md');
    const hookRouter = path.join(checkRoot, 'hooks', 'agy-hook-router.mjs');
    if (!fs.existsSync(animSkill)) notes.push('GAP: AnimLoco exists but skills/anim-architect/SKILL.md is missing');
    if (!fs.existsSync(animAgent)) notes.push('GAP: AnimLoco exists but agents/anim-blueprint-architect.md is missing');
    if (!fs.existsSync(hookRouter)) notes.push('GAP: AnimLoco exists but hooks/agy-hook-router.mjs is missing');
    if (fs.existsSync(animSkill)) {
      const txt = fs.readFileSync(animSkill, 'utf8');
      if (!/## Agent handoff/.test(txt)) {
        notes.push('GAP: skills/anim-architect/SKILL.md missing "## Agent handoff" section');
      }
    }
  }

  if (fresh) {
    notes.push('Fresh project detected (no engine, design doc, or Source code) — run /start');
    return notes;
  }

  // Checks 1-3, 5, 6 (Checks 1, 3, 6 skipped at workflow=minimal; Check 4 omitted)
  const workflow = resolveSetting('modes.workflow', workspaceRoot).value || 'standard';
  const docChecks = workflow !== 'minimal';
  const { codeRoot } = resolveCodeRoot(workspaceRoot);
  const allCodeCount = codeRoot
    ? walkFilesBounded(path.join(workspaceRoot, codeRoot), (_, n) => SOURCE_CODE_EXT_RE.test(n), 6, 500).length
    : 0;
  const gddDir = path.join(workspaceRoot, 'design', 'gdd');
  const topGdds = fs.existsSync(gddDir)
    ? fs.readdirSync(gddDir).filter((f) => f.endsWith('.md')).length
    : 0;

  if (docChecks && allCodeCount > 50 && topGdds < 5) {
    notes.push(`GAP: ${allCodeCount} source files but only ${topGdds} design docs in design/gdd/`);
  }

  const protoDir = path.join(workspaceRoot, 'prototypes');
  if (fs.existsSync(protoDir)) {
    const undoc = fs
      .readdirSync(protoDir, { withFileTypes: true })
      .filter((e) => e.isDirectory())
      .map((e) => e.name)
      .filter(
        (name) =>
          !fs.existsSync(path.join(protoDir, name, 'README.md')) &&
          !fs.existsSync(path.join(protoDir, name, 'CONCEPT.md')),
      );
    if (undoc.length > 0) {
      notes.push(`GAP: undocumented prototype(s): ${undoc.join(', ')}`);
    }
  }

  if (docChecks && codeRoot && fs.existsSync(path.join(workspaceRoot, codeRoot))) {
    const adrDir = path.join(workspaceRoot, 'docs', 'architecture');
    const coreExists = (() => {
        try {
          const scan = (d, depth) => {
            if (depth > 3) return false;
            for (const e of fs.readdirSync(d, { withFileTypes: true })) {
              if (!e.isDirectory()) continue;
              if (/^(core|engine)$/i.test(e.name)) return true;
              if (scan(path.join(d, e.name), depth + 1)) return true;
            }
            return false;
          };
          return scan(path.join(workspaceRoot, codeRoot), 0);
        } catch {
          return false;
        }
      })();
    if (coreExists) {
      const adrCount = fs.existsSync(adrDir)
        ? walkFilesBounded(adrDir, (_, n) => n.endsWith('.md'), 3, 100).length
        : 0;
      if (adrCount < 3) {
        notes.push(`GAP: core/engine module exists but only ${adrCount} doc(s) under docs/architecture/`);
      }
    }
  }

  if (
    allCodeCount > 100 &&
    !fs.existsSync(path.join(workspaceRoot, 'production', 'sprints')) &&
    !fs.existsSync(path.join(workspaceRoot, 'production', 'milestones'))
  ) {
    notes.push(`GAP: large codebase (${allCodeCount} source files) without production/sprints or production/milestones`);
  }

  if (docChecks) {
    const stageRes = resolveSetting('project.stage', workspaceRoot);
    const stage = stageRes.value;
    if (stage && /^(concept|pre-production)$/i.test(stage)) {
      const storyCount = walkFilesBounded(
        path.join(workspaceRoot, 'production', 'epics'),
        (_, n) => /^story-.*\.md$/.test(n),
        4,
        100,
      ).length;
      if (storyCount > 0 && allCodeCount > 0) {
        notes.push(`GAP: project.stage='${stage}' but ${storyCount} stories and ${allCodeCount} source files exist — consider /gate-check`);
      }
    }
  }

  return notes;
}

function findLatestFile(dirPath, filterFn) {
  if (!fs.existsSync(dirPath)) return null;
  try {
    const items = fs
      .readdirSync(dirPath)
      .filter(filterFn)
      .map((name) => ({ name, mtime: fs.statSync(path.join(dirPath, name)).mtimeMs }))
      .sort((a, b) => b.mtime - a.mtime);
    return items.length > 0 ? items[0].name.replace(/\.md$/, '') : null;
  } catch {
    return null;
  }
}

/**
 * Build bounded SessionStart context string absorbed from session-start.sh and
 * detect-gaps.sh.
 */
export function buildSessionStartContext(workspaceRoot, { pluginRoot = null } = {}) {
  const parts = [];
  if (!workspaceRoot || !fs.existsSync(workspaceRoot)) return parts;

  // Git branch + recent commits
  const branchRaw = runGitText(['rev-parse', '--abbrev-ref', 'HEAD'], workspaceRoot, { timeout: 1500 });
  const branch = branchRaw ? branchRaw.trim() : '';
  if (branch) {
    parts.push(`branch: ${branch}`);
    const logRaw = runGitText(['log', '--oneline', '-5'], workspaceRoot, { timeout: 1500 });
    if (logRaw && logRaw.trim()) {
      parts.push(`recent commits: ${logRaw.trim().split('\n').slice(0, 5).join(' ; ')}`);
    }
  }

  // Resolved review_mode + project.yaml validation
  const rm = resolveSetting('modes.review_mode', workspaceRoot);
  parts.push(`review_mode: ${rm.value || 'solo'} (${rm.source})`);

  const cfgVal = validateProjectConfig(workspaceRoot);
  if (cfgVal.errors.length > 0) {
    parts.push(`config errors: ${cfgVal.errors.join(' | ')}`);
  }
  if (cfgVal.warnings.length > 0) {
    parts.push(`config warnings: ${cfgVal.warnings.slice(0, 3).join(' | ')}`);
  }

  // Stage-source agreement
  const stageTxtPath = path.join(workspaceRoot, 'production', 'stage.txt');
  const stageYaml = resolveSetting('project.stage', workspaceRoot);
  if (stageYaml.source === 'project.yaml' && fs.existsSync(stageTxtPath)) {
    const stageTxt = (fs.readFileSync(stageTxtPath, 'utf8').split(/\r?\n/)[0] || '').trim();
    if (stageTxt && stageTxt !== stageYaml.value) {
      parts.push(
        `stage mismatch: project.yaml='${stageYaml.value}' vs production/stage.txt='${stageTxt}' (only /gate-check updates stage)`,
      );
    }
  }

  // Active sprint / milestone
  const sprint = findLatestFile(path.join(workspaceRoot, 'production', 'sprints'), (f) => /^sprint-.*\.md$/.test(f));
  if (sprint) parts.push(`active sprint: ${sprint}`);
  const milestone = findLatestFile(path.join(workspaceRoot, 'production', 'milestones'), (f) => f.endsWith('.md'));
  if (milestone) parts.push(`active milestone: ${milestone}`);

  // Engine reference mismatch check against AGENTS.md / rules/AGENTS.md
  const agentsCandidates = [
    path.join(workspaceRoot, 'AGENTS.md'),
    path.join(workspaceRoot, 'rules', 'AGENTS.md'),
  ];
  const cfgEng = resolveSetting('engine.name', workspaceRoot);
  if (cfgEng.value && cfgEng.source === 'project.yaml') {
    const cfgWord = cfgEng.value.split(/\s+/)[0].toLowerCase();
    for (const ap of agentsCandidates) {
      if (!fs.existsSync(ap)) continue;
      const m = fs.readFileSync(ap, 'utf8').match(/^@docs\/engine-reference\/([a-z]+)\/VERSION\.md/m);
      if (m && m[1] !== cfgWord) {
        parts.push(
          `ENGINE REFERENCE MISMATCH: project.yaml engine.name='${cfgWord}' but ${path.basename(ap)} imports docs/engine-reference/${m[1]}/VERSION.md`,
        );
      }
      break;
    }
  }

  // Bounded active.md checkpoint preview (gated by features.session_state)
  const activeMd = path.join(workspaceRoot, 'production', 'session-state', 'active.md');
  if (fs.existsSync(activeMd) && sessionStateEnabled(workspaceRoot)) {
    const raw = fs.readFileSync(activeMd, 'utf8').replace(/\r\n/g, '\n');
    const lines = raw.split('\n');
    const totalLines = lines.length;
    const openIdx = lines.findIndex((l) => /^\s*<!-- CHECKPOINT -->\s*$/.test(l));
    const closeIdx = lines.findIndex((l, idx) => idx > openIdx && /^\s*<!-- \/CHECKPOINT -->\s*$/.test(l));

    if (openIdx >= 0 && closeIdx < 0) {
      parts.push(
        `CHECKPOINT WARNING: production/session-state/active.md has unterminated <!-- CHECKPOINT --> marker (${totalLines} lines).`,
      );
    } else if (openIdx >= 0 && closeIdx > openIdx) {
      const cpLines = lines.slice(openIdx + 1, closeIdx);
      const cpText = cpLines.join('\n');
      const bm = cpText.match(/^\*\*Branch(?::\*\*|\*\*:)\s*(?:`([^`]+)`|(\S+))/m);
      const cpBranch = (bm && (bm[1] || bm[2])) || '';
      if (cpBranch && !cpBranch.startsWith('[') && branch && branch !== 'HEAD' && cpBranch !== branch) {
        parts.push(`CHECKPOINT BRANCH MISMATCH: active.md is from '${cpBranch}', current branch is '${branch}'.`);
      }
      const preview = [];
      let chars = 0;
      let truncated = false;
      for (const l of cpLines) {
        if (preview.length >= 25 || chars + l.length + 1 > 3000) {
          truncated = true;
          break;
        }
        preview.push(l);
        chars += l.length + 1;
      }
      parts.push(
        `checkpoint (${totalLines} lines${truncated ? ', truncated' : ''}):\n${preview.join('\n')}`,
      );
    } else {
      parts.push(`session checkpoint present: production/session-state/active.md (${totalLines} lines)`);
    }

    if (totalLines > 200) {
      parts.push(
        `active.md has ${totalLines} lines (>200) — rotate narrative via bash scripts/studio/rotate-session-state.sh`,
      );
    }
  }

  // Project gap checks
  const gaps = detectProjectGaps(workspaceRoot, { pluginRoot });
  for (const g of gaps) parts.push(g);

  return parts;
}

function sha256Hex(content) {
  return crypto.createHash('sha256').update(content).digest('hex');
}

function formatStamp(date = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}${pad(date.getUTCDate())}_${pad(date.getUTCHours())}${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}`;
}

/**
 * Content-hash-deduped Stop archival into production/session-logs/session-log.md.
 * Gated by features.session_state. Never deletes active.md.
 */
export function archiveSessionOnStop(workspaceRoot, { now = new Date() } = {}) {
  if (!workspaceRoot || !fs.existsSync(workspaceRoot)) return { archived: false, skipped: 'no-workspace' };
  if (!sessionStateEnabled(workspaceRoot)) return { archived: false, skipped: 'session-state-off' };

  const logDir = path.join(workspaceRoot, 'production', 'session-logs');
  const logFile = path.join(logDir, 'session-log.md');
  const stateFile = path.join(workspaceRoot, 'production', 'session-state', 'active.md');
  const stateHashFile = path.join(logDir, '.active-state.hash');
  const summaryHashFile = path.join(logDir, '.session-end.hash');
  const stamp = formatStamp(now);
  let archived = false;

  try {
    if (fs.existsSync(stateFile)) {
      const stateContent = fs.readFileSync(stateFile, 'utf8');
      const stateHash = sha256Hex(stateContent);
      const prevHash = fs.existsSync(stateHashFile) ? fs.readFileSync(stateHashFile, 'utf8').trim() : '';
      if (stateHash !== prevHash) {
        fs.mkdirSync(logDir, { recursive: true });
        fs.appendFileSync(
          logFile,
          `## Archived Session State: ${stamp}\n${stateContent}\n---\n\n`,
          'utf8',
        );
        fs.writeFileSync(stateHashFile, `${stateHash}\n`, 'utf8');
        archived = true;
      }
    }

    const recentCommits = (runGitText(['log', '--oneline', '--since=8 hours ago'], workspaceRoot, { timeout: 1500 }) || '').trim();
    const modifiedFiles = (runGitText(['diff', '--name-only'], workspaceRoot, { timeout: 1500 }) || '').trim();
    if (recentCommits || modifiedFiles) {
      const summaryBody = `${recentCommits}\n---\n${modifiedFiles}`;
      const summaryHash = sha256Hex(summaryBody);
      const prevSummary = fs.existsSync(summaryHashFile)
        ? fs.readFileSync(summaryHashFile, 'utf8').trim()
        : '';
      if (summaryHash !== prevSummary) {
        fs.mkdirSync(logDir, { recursive: true });
        const lines = [`## Session End: ${stamp}`];
        if (recentCommits) lines.push('### Commits', recentCommits);
        if (modifiedFiles) lines.push('### Uncommitted Changes', modifiedFiles);
        lines.push('---', '', '');
        fs.appendFileSync(logFile, lines.join('\n'), 'utf8');
        fs.writeFileSync(summaryHashFile, `${summaryHash}\n`, 'utf8');
        archived = true;
      }
    }
  } catch {
    // Archiving is best-effort and must never fail Stop.
    return { archived: false, skipped: 'io-error' };
  }

  return { archived };
}

/**
 * Extract target file path from AGY tool call args across possible casing variants.
 */
export function extractFilePath(args = {}) {
  return (
    args.Path ||
    args.path ||
    args.AbsolutePath ||
    args.absolutePath ||
    args.TargetFile ||
    args.targetFile ||
    args.file_path ||
    args.filePath ||
    ''
  );
}

/**
 * Extract shell command from AGY run_command args.
 */
export function extractCommand(args = {}) {
  return args.CommandLine || args.commandLine || args.command || '';
}

/**
 * Extract content written by write_file / edit_file.
 */
export function extractWriteContent(args = {}) {
  const parts = [];
  if (args.Content) parts.push(String(args.Content));
  if (args.CodeContent) parts.push(String(args.CodeContent));
  if (args.Replacement) parts.push(String(args.Replacement));
  if (args.ReplacementContent) parts.push(String(args.ReplacementContent));
  if (Array.isArray(args.Edits)) {
    for (const e of args.Edits) {
      if (e && e.Replacement) parts.push(String(e.Replacement));
    }
  }
  return parts.join('\n');
}

/**
 * Detect whether a read tool call supplied line/offset bounds.
 */
function isNumericBound(v, min = 1) {
  if (typeof v === 'number') return Number.isSafeInteger(v) && v >= min;
  if (typeof v === 'string') {
    const trimmed = v.trim();
    if (!/^\d+$/.test(trimmed)) return false;
    const n = Number(trimmed);
    return Number.isSafeInteger(n) && n >= min;
  }
  return false;
}

export function isReadBounded(args = {}) {
  return (
    isNumericBound(args.StartLine, 1) ||
    isNumericBound(args.EndLine, 1) ||
    isNumericBound(args.startLine, 1) ||
    isNumericBound(args.endLine, 1) ||
    isNumericBound(args.offset, 0) ||
    isNumericBound(args.limit, 1)
  );
}

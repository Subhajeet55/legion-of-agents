'use strict';
// Helpers with no VS Code dependency, so they can be tested with plain Node (see test/unit).
// They read a run's files the same way the Python watcher does (legion/core.py).

const fs = require('fs');
const os = require('os');
const path = require('path');

const HUMAN = 'human';
const RESERVED = new Set(['human', 'system', 'orchestrator']);
const PREFERRED = {
  planner: ['gemini', 'claude', 'codex', 'copilot'],
  builder: ['claude', 'codex', 'gemini', 'copilot'],
  reviewer: ['codex', 'gemini', 'claude', 'copilot'],
};

function legionHome(env = process.env) {
  return env.LEGION_HOME || path.join(os.homedir(), '.legion');
}

function runsDir(env = process.env) {
  return path.join(legionHome(env), 'runs');
}

/** The commands to try for the CLI, best first. A configured command wins. */
function cliCandidates(setting, platform = process.platform) {
  if (Array.isArray(setting) && setting.length) return [setting];
  if (typeof setting === 'string' && setting.trim()) return [[setting.trim()]];
  const list = [['legion'], ['python', '-m', 'legion_of_agents']];
  list.push(platform === 'win32' ? ['py', '-m', 'legion_of_agents'] : ['python3', '-m', 'legion_of_agents']);
  return list;
}

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (e) {
    return null;
  }
}

/** Messages from chat.jsonl text. Same rules as Chat.read in core.py: the id is the line's position,
 *  a last line still being written is skipped, a line that is not JSON is kept and marked invalid. */
function parseChat(text, defaultTo = null) {
  let lines = String(text || '').split('\n');
  const last = lines[lines.length - 1];
  if (last && last.trim()) {
    try {
      JSON.parse(last);
    } catch (e) {
      lines = lines.slice(0, -1);
    }
  }
  const msgs = [];
  for (const raw of lines) {
    if (!raw.trim()) continue;
    const id = msgs.length + 1;
    let obj;
    try {
      obj = JSON.parse(raw);
    } catch (e) {
      msgs.push({ id, from: HUMAN, to: null, status: 'continue', content: raw, ts: '', invalid: true });
      continue;
    }
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) obj = { content: String(obj) };
    const msg = Object.assign({ from: HUMAN, to: defaultTo, status: 'continue', content: '', ts: '' }, obj, { id });
    if (typeof msg.to === 'string') msg.to = msg.to.trim().toLowerCase();
    msgs.push(msg);
  }
  return msgs;
}

/** A model as people name it: claude-opus-5-5 is Opus 5.5. Same rules as model_label in providers.py. */
function modelLabel(model) {
  const m = String(model || '').trim();
  const c = /^claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?(?:\[[^\]]*\])?$/.exec(m);
  if (c) return `${c[1][0].toUpperCase()}${c[1].slice(1)} ${c[2]}.${c[3]}`;
  return ['opus', 'sonnet', 'haiku', 'fable'].includes(m) ? m[0].toUpperCase() + m.slice(1) : m;
}

/** Who uses which model in a ready-made team at a level, grouped by model: "Opus: lead, qa · gpt-6.3-astra: …". */
function teamModels(agents, level) {
  const by = new Map();
  for (const a of agents) by.set(a[level], (by.get(a[level]) || []).concat(a.id));
  return [...by].map(([model, ids]) => `${model}: ${ids.join(', ')}`).join(' · ');
}

/** The model each provider uses for a seat with no model set: its CLI's settings, else the model Legion saw it use
 *  last (~/.legion/models.json). Same order as default_model in providers.py. */
function knownDefaults(env = process.env, home = os.homedir()) {
  const out = Object.assign({}, readJson(path.join(legionHome(env), 'models.json')) || {});
  try {
    const toml = fs.readFileSync(path.join(env.CODEX_HOME || path.join(home, '.codex'), 'config.toml'), 'utf8');
    const m = /^\s*model\s*=\s*"([^"]+)"/m.exec(toml.split(/^\s*\[/m)[0]);
    if (m) out.codex = m[1];
  } catch (e) {
    // no codex settings
  }
  const claude = env.ANTHROPIC_MODEL || (readJson(path.join(home, '.claude', 'settings.json')) || {}).model;
  if (typeof claude === 'string' && claude) out.claude = claude;
  return out;
}

/** What to show for a seat's model, and where it comes from. */
function seatModelText(s) {
  if (s.used) return { text: modelLabel(s.used), why: `${s.used}: the model its last turn used` };
  if (s.model) return { text: modelLabel(s.model), why: `${s.model}: set for this agent` };
  if (s.default) return { text: modelLabel(s.default), why: `${s.default}: ${s.provider}'s default` };
  return { text: 'default model', why: `${s.provider}'s own default, not known until its first turn` };
}

/** Each seat with the model it used last in this run (`used`), or else its provider's default (`default`),
 *  and the text to show for it (`modelText`, `modelWhy`). */
function seatModels(team, messages, defaults = {}) {
  const used = {};
  for (const m of messages) if (m.model) used[m.from] = String(m.model);
  return team.map((s) => {
    const seat = Object.assign({}, s);
    if (used[s.name]) seat.used = used[s.name];
    else if (!s.model && defaults[s.provider]) seat.default = defaults[s.provider];
    const shown = seatModelText(seat);
    return Object.assign(seat, { modelText: shown.text, modelWhy: shown.why });
  });
}

/** Everything the extension shows about one run. */
function readRun(runPath, defaults = knownDefaults()) {
  const meta = readJson(path.join(runPath, 'run.json')) || {};
  const state = Object.assign({ turns: 0, finished: false }, readJson(path.join(runPath, 'state.json')) || {});
  let text = '';
  try {
    text = fs.readFileSync(path.join(runPath, 'chat.jsonl'), 'utf8');
  } catch (e) {
    // a run being created
  }
  const seats = Array.isArray(meta.team) ? meta.team : [];
  const messages = parseChat(text, seats.length ? seats[0].name : null);
  for (const m of messages) if (m.model) m.modelText = modelLabel(m.model);
  const team = seatModels(seats, messages, defaults);
  return {
    id: path.basename(runPath),
    path: runPath,
    goal: meta.goal || (messages[0] && messages[0].content) || '',
    created: meta.created || '',
    team,
    workspace: meta.workspace || path.join(runPath, 'workspace'),
    ownFolder: !meta.workspace,
    checkCommand: meta.check_command || null,
    maxTurns: (meta.settings && meta.settings.max_turns) || null,
    turns: state.turns || 0,
    finished: !!state.finished,
    kind: meta.kind === 'graph' ? 'graph' : 'team',
    graphName: meta.kind === 'graph' ? ((meta.graph && meta.graph.name) || 'graph') : null,
    waiting: Array.isArray(state.waiting) ? state.waiting : [],
    running: Array.isArray(state.running) ? state.running : [],
    paused: !!state.paused,
    messages,
  };
}

/** Runs, newest first. */
function listRuns(dir = runsDir(), limit = 50, defaults = knownDefaults()) {
  let names;
  try {
    names = fs.readdirSync(dir);
  } catch (e) {
    return [];
  }
  return names
    .filter((n) => fs.existsSync(path.join(dir, n, 'chat.jsonl')))
    .sort()
    .reverse()
    .slice(0, limit)
    .map((n) => readRun(path.join(dir, n), defaults));
}

/** What a run is doing now, for the sidebar and the chat header. */
function runState(run, watching) {
  if (run.finished) return { key: 'finished', text: 'finished' };
  if (run.kind === 'graph') return graphRunState(run, watching);
  const last = run.messages[run.messages.length - 1];
  const seats = run.team.map((s) => s.name);
  if (last && last.to === HUMAN) return { key: 'waiting', text: Array.isArray(last.ask) ? 'waiting for your OK' : 'waiting for you' };
  if (watching) {
    if (last && seats.includes(last.to)) return { key: 'working', text: `${last.to} is working`, seat: last.to };
    return { key: 'watching', text: 'watching' };
  }
  return { key: 'paused', text: 'paused' };
}

/** A graph run keeps what it is doing in state.json: the nodes running, and what waits for you. */
function graphRunState(run, watching) {
  const names = [...new Set(run.running.map((a) => a.node))];
  if (watching && names.length) {
    return { key: 'working', text: `${names.join(', ')} ${names.length > 1 ? 'are' : 'is'} working`, seat: names.join(', ') };
  }
  if (run.waiting.some((w) => w.kind === 'choose')) return { key: 'waiting', text: 'waiting for your choice' };
  if (run.waiting.some((w) => Array.isArray(w.ask))) return { key: 'waiting', text: 'waiting for your OK' };
  if (run.waiting.length || run.paused) return { key: 'waiting', text: 'waiting for you' };
  if (watching) return { key: 'watching', text: 'watching' };
  return { key: 'paused', text: 'paused' };
}

/** A seat as the CLI's --seat flag: [NAME=]PROVIDER[:MODEL][@ROLE] */
function seatSpec(seat) {
  let spec = seat.provider;
  if (seat.model) spec += `:${seat.model}`;
  if (seat.role) spec += `@${seat.role}`;
  if (seat.name) spec = `${seat.name}=${spec}`;
  return spec;
}

function defaultRoles(n) {
  if (n <= 2) return ['builder', 'reviewer'];
  return ['planner', 'builder', ...Array(n - 2).fill('reviewer')];
}

function uniqueName(base, taken) {
  base = base === 'openai-compatible' ? 'openai' : base;
  let name = base;
  for (let i = 2; taken.includes(name); i++) name = `${base}-${i}`;
  return name;
}

/** Why a seat name cannot be used, or null. Same rules as seat_name_error in core.py. */
function seatNameError(name, taken = []) {
  if (!/^[a-z0-9][a-z0-9_-]{0,31}$/.test(name || '')) return 'Use up to 32 lowercase letters, digits, - and _';
  if (RESERVED.has(name)) return `"${name}" is reserved`;
  if (taken.includes(name)) return `Another seat is already named "${name}"`;
  return null;
}

function suggestProvider(role, ready, used) {
  for (const p of PREFERRED[role] || []) if (ready.includes(p) && !used.includes(p)) return p;
  const rest = ready.filter((p) => !used.includes(p));
  return rest[0] || ready[0] || 'claude';
}

function shorten(text, limit = 60) {
  const flat = String(text || '').split(/\s+/).filter(Boolean).join(' ');
  return flat.length <= limit ? flat : `${flat.slice(0, limit - 1)}…`;
}

/** Bytes in a folder and everything under it (0 if it does not exist). */
function dirSize(dir) {
  let total = 0;
  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch (e) {
    return 0;
  }
  for (const e of entries) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) total += dirSize(p);
    else if (e.isFile()) {
      try {
        total += fs.statSync(p).size;
      } catch (err) {
        // gone meanwhile
      }
    }
  }
  return total;
}

/** The same sizes the CLI prints (legion/tools.py human_size). */
function humanSize(n) {
  const units = ['bytes', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return i === 0 ? `${Math.round(n)} bytes` : `${n.toFixed(1)} ${units[i]}`;
}

/** Text for a pseudoterminal, which needs \r\n line ends. */
function toTerminal(text) {
  return String(text).replace(/\r?\n/g, '\r\n');
}

/** Is `child` the folder `parent` or inside it? */
/** How a knowledge base names a picked file: relative to the graph file's folder (with /) when it is inside
 *  that folder, so the graph still works when the folder moves; else the full path. */
function knowledgePath(graphDir, file) {
  const rel = path.relative(path.resolve(graphDir), path.resolve(file));
  if (rel === '') return '.';
  return !rel.startsWith('..') && !path.isAbsolute(rel) ? rel.split(path.sep).join('/') : path.resolve(file);
}

function isInside(child, parent) {
  const rel = path.relative(path.resolve(parent), path.resolve(child));
  return rel === '' || (!!rel && !rel.startsWith('..') && !path.isAbsolute(rel));
}

/** The id of the run's last message when it is yours, to an agent, and nobody has answered it yet; else null.
 * A watcher that ends just as you send a message leaves it like this. */
function unansweredMessage(runPath) {
  let text = '';
  try {
    text = fs.readFileSync(path.join(runPath, 'chat.jsonl'), 'utf8');
  } catch (e) {
    return null;
  }
  const msgs = parseChat(text);
  const last = msgs[msgs.length - 1];
  if (!last || last.from !== HUMAN) return null;
  const to = Array.isArray(last.to) ? last.to : [last.to];
  return to.some((t) => t && t !== HUMAN) ? last.id : null;
}

/** A name for a saved key: what `legion auth set NAME` accepts. */
function isKeyName(name) {
  return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(String(name || ''));
}

/** The environment variable names in a text (one or more, separated by spaces or commas), or null. */
function varNames(text) {
  const names = String(text || '').split(/[\s,]+/).filter(Boolean);
  return names.length && names.every((n) => /^[A-Za-z_][A-Za-z0-9_]{1,63}$/.test(n)) ? names : null;
}

/** A GitHub gist link (or a bare gist id), as `legion graph open` accepts. */
function isGistLink(text) {
  const t = String(text || '').trim();
  return /^(?:https?:\/\/)?(?:gist\.github\.com|gist\.githubusercontent\.com)\/(?:[A-Za-z0-9-]+\/)?[0-9a-f]{20,40}(?:[/#?].*)?$/.test(t)
    || /^(?:https?:\/\/)?api\.github\.com\/gists\/[0-9a-f]{20,40}\/?$/.test(t) || /^[0-9a-f]{20,40}$/.test(t);
}

module.exports = {
  HUMAN, legionHome, runsDir, cliCandidates, readJson, parseChat, readRun, listRuns, runState, seatSpec,
  modelLabel, teamModels, knownDefaults, seatModels, seatModelText,
  defaultRoles, uniqueName, seatNameError, suggestProvider, shorten, toTerminal, isInside, dirSize, humanSize,
  isKeyName, varNames, isGistLink, unansweredMessage, knowledgePath,
};

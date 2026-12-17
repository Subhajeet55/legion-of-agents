// The graph editor page. The .legion.json document is the source of truth: this page edits a copy and sends
// the whole graph back after each change, so VS Code's undo, save and dirty marker all work as for any file.
// Built with DOM calls only (no innerHTML), so text in the file can never become markup.
(function () {
  'use strict';
  const vscode = acquireVsCodeApi();
  const app = document.getElementById('app');
  const SVG = 'http://www.w3.org/2000/svg';
  const SIZE = { agent: [210, 112], human: [140, 56], check: [190, 66], choose: [160, 60], combine: [160, 60], output: [140, 56], knowledge: [210, 100] };
  const TYPE_TEXT = { human: 'You', agent: 'Agent', check: 'Check', choose: 'Choose', combine: 'Combine', output: 'Output', knowledge: 'Knowledge' };
  const NAME_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;
  const RESERVED = ['human', 'system', 'orchestrator'];
  const PROVIDERS = ['claude', 'codex', 'gemini', 'copilot', 'ollama', 'openrouter', 'openai-compatible'];
  const KEY_NAMES = { claude: 'anthropic', codex: 'openai', gemini: 'gemini' }; // providers that can use a plan or a key
  const CHAT_APIS = ['ollama', 'openrouter', 'openai-compatible'];
  // The reasoning-effort levels each agent CLI takes (its own --help; Codex's depend on the model). Chat APIs have none.
  const EFFORTS = {
    claude: ['low', 'medium', 'high', 'xhigh', 'max'],
    codex: ['low', 'medium', 'high', 'xhigh', 'max', 'ultra'],
    gemini: ['none', 'low', 'medium', 'high', 'xhigh', 'max'],
    copilot: ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'],
  };
  const EFFORT_DEFAULTS = { codex: 'high' }; // Legion's own default; the others use their CLI's
  const LEVELS = ['best', 'saver']; // a ready-made team's two sets of models (presets.py)
  // A node that sets any of these has its own limits, so it has basic access unless it says "full" (providers.py).
  const LIMIT_KEYS = ['permission_mode', 'allowed_tools', 'disallowed_tools', 'lean', 'builtin_tools', 'sandbox', 'auto_review',
    'mode', 'settings', 'allow_tools', 'deny_tools', 'builtin_mcps'];
  // The same links legion/tools.py accepts: a GitHub repository, or one folder of it.
  const TOOL_RE = /^(?:(?:https?:\/\/)?(?:www\.)?github\.com\/)?[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9._-]{1,100}?(?:\.git)?(?:\/tree\/[A-Za-z0-9._-]+(?:\/[^\s?#]+?)?)?\/?$/;
  const MAX_TOOLS = 8;
  const STATE_TEXT = { ready: 'ready', missing: 'not installed', 'signed-out': 'not signed in', off: 'not running',
    'no-key': 'no key', manual: 'set up by hand' };

  let graph = null;        // the graph being edited
  let parseError = null;   // why the document is not a graph
  let lastText = null;     // the text last sent or received, so an echo of our own edit is not re-rendered
  let switching = false; // a change of the team's models is on its way
  let problems = null;     // { errors, warnings } from `legion graph check`, or { unavailable }
  let providers = null;    // { key: { state, ... } } from `legion providers`
  let services = [];       // the services whose keys agents can be given: [{ name, label, set, vars, ... }], never a value
  const models = {};       // provider -> [{ id, description }]
  let defaults = {};       // provider -> { id, label }: the model it uses when a node sets none
  let drag = null;
  let editTimer = null;
  let notice = '';
  const saved = vscode.getState() || {};
  let selected = saved.selected || null; // { kind: 'node', id } | { kind: 'edge', from, to }

  // ---------------------------------------------------------------- helpers

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    setAttrs(el, attrs);
    for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
    return el;
  }

  function s(tag, attrs) {
    const el = document.createElementNS(SVG, tag);
    setAttrs(el, attrs);
    return el;
  }

  function setAttrs(el, attrs) {
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') el.setAttribute('class', v);
      else if (k === 'text') el.textContent = v;
      else if (k === 'style') Object.assign(el.style, v);
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'value') el.value = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
  }

  function remember() {
    saved.selected = selected;
    vscode.setState(saved);
  }

  function textOf(g) {
    return `${JSON.stringify(g, null, 2)}\n`;
  }

  /** Send the graph to the document. Typing waits a moment, so one word is one undo step, not five. */
  function commit(later) {
    clearTimeout(editTimer);
    const send = () => {
      lastText = textOf(graph);
      vscode.postMessage({ type: 'edit', text: lastText });
    };
    if (later) editTimer = setTimeout(send, 350);
    else send();
  }

  function node(id) {
    return graph.nodes.find((n) => n.id === id);
  }

  function size(n) {
    return SIZE[n.type] || [160, 60];
  }

  function center(n) {
    const [w, hh] = size(n);
    return { x: n.x + w / 2, y: n.y + hh / 2 };
  }

  function outs(id) {
    return graph.edges.filter((e) => e.from === id);
  }

  /** Unlabeled arrows that fire together, in parallel: from the human, choose and combine nodes, and from an
   *  agent set to send to all. An agent otherwise picks one of its arrows each time. */
  function parallelCount(id) {
    const n = node(id);
    if (!n || (n.type === 'agent' && n.sends !== 'all')) return 0;
    return outs(id).filter((e) => !e.label).length;
  }

  /** How many choices an agent that picks has: one for each label and for each unlabeled arrow. */
  function choiceCount(id) {
    const n = node(id);
    if (!n || n.type !== 'agent') return 0;
    const names = new Set(outs(id).filter((e) => e.label || n.sends !== 'all').map((e) => e.label || `node ${e.to}`));
    return names.size;
  }

  /** The agents a node with no arrow out reports back to: those that give it work. */
  function givers(id) {
    const n = node(id);
    if (!n || n.type !== 'agent' || outs(id).length) return [];
    return graph.edges.filter((e) => e.to === id && node(e.from) && node(e.from).type === 'agent').map((e) => e.from);
  }

  function edgeOf(sel) {
    return sel && sel.kind === 'edge' ? graph.edges.find((e) => e.from === sel.from && e.to === sel.to) : null;
  }

  function shorten(text, limit) {
    const flat = String(text || '').split(/\s+/).filter(Boolean).join(' ');
    return flat.length <= limit ? flat : `${flat.slice(0, limit - 1)}…`;
  }

  function say(text) {
    notice = text;
    const el = document.getElementById('notice');
    if (el) el.textContent = text;
  }

  /** A graph from a file may lack positions or lists; give it what the editor needs (in memory only). */
  function normalise(g) {
    if (!Array.isArray(g.nodes)) g.nodes = [];
    if (!Array.isArray(g.edges)) g.edges = [];
    g.nodes = g.nodes.filter((n) => n && typeof n === 'object');
    g.edges = g.edges.filter((e) => e && typeof e === 'object');
    if (g.nodes.some((n) => typeof n.x !== 'number' || typeof n.y !== 'number')) layout(g);
    return g;
  }

  /** Columns by distance from the human node, for a graph written by hand without positions. */
  function layout(g) {
    const depth = { human: 0 };
    const queue = ['human'];
    while (queue.length) {
      const id = queue.shift();
      for (const e of g.edges.filter((x) => x.from === id)) {
        if (depth[e.to] === undefined) {
          depth[e.to] = depth[id] + 1;
          queue.push(e.to);
        }
      }
    }
    const rows = {};
    for (const n of g.nodes) {
      const d = depth[n.id] !== undefined ? depth[n.id] : Math.max(0, ...Object.values(depth)) + 1;
      rows[d] = (rows[d] || 0) + 1;
      if (typeof n.x !== 'number' || typeof n.y !== 'number') {
        n.x = 40 + d * 260;
        n.y = 40 + (rows[d] - 1) * 130;
      }
    }
  }

  function freeSpot(type) {
    const [w, hh] = SIZE[type];
    const sel = selected && selected.kind === 'node' ? node(selected.id) : null;
    const wrap = document.getElementById('wrap');
    let x = sel ? sel.x + size(sel)[0] + 70 : (wrap ? wrap.scrollLeft + 80 : 80);
    let y = sel ? sel.y : (wrap ? wrap.scrollTop + 80 : 80);
    const overlaps = () => graph.nodes.some((n) => {
      const [nw, nh] = size(n);
      return x < n.x + nw + 20 && n.x < x + w + 20 && y < n.y + nh + 20 && n.y < y + hh + 20;
    });
    for (let i = 0; i < 40 && overlaps(); i++) y += 40;
    return { x: Math.round(x / 10) * 10, y: Math.round(y / 10) * 10 };
  }

  function uniqueId(base) {
    let id = base;
    for (let i = 2; node(id); i++) id = `${base}-${i}`;
    return id;
  }

/** The tool's link as owner/repo[/tree/...], for showing and comparing. */
  function shortLink(link) {
    return String(link || '').trim().replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, '').replace(/(\.git)?\/?$/, '');
  }

  function toolError(link, list) {
    const t = String(link || '').trim();
    if (!t) return 'Paste a GitHub link';
    if (/github\.com\/[^/]+\/[^/]+\/blob\//i.test(t)) return 'That links to one file. Link to the repository, or to a folder (…/tree/branch/folder).';
    if (!TOOL_RE.test(t) || /(^|\/)\.\.?(\/|$)/.test(shortLink(t))) return 'Use a GitHub link: https://github.com/owner/repo, or …/tree/branch/folder for one folder';
    if (list.some((x) => shortLink(x).toLowerCase() === shortLink(t).toLowerCase())) return 'This agent already has that tool';
    if (list.length >= MAX_TOOLS) return `At most ${MAX_TOOLS} tools per agent`;
    return null;
  }

  function accessOf(n) {
    return n.access || (LIMIT_KEYS.some((k) => k in n) ? 'basic' : 'full');
  }

  /** What an agent CLI's agent may use: everything its own app has, or files and a few commands. */
  function accessField(n) {
    const own = n.provider === 'claude' && n.lean === true; // only Claude can leave out what you set up yourself
    const now = accessOf(n) === 'full' && own ? 'own' : accessOf(n);
    const box = h('select', { id: 'f-access', onchange: (ev) => {
      const v = ev.target.value;
      if (v === 'own') n.lean = true;
      else if (own) delete n.lean;
      const access = v === 'basic' ? 'basic' : 'full';
      if (access === accessOf({ ...n, access: undefined })) delete n.access;
      else n.access = access;
      commit();
      renderAll();
    } },
    h('option', { value: 'full', selected: now === 'full', text: 'Everything its own app has' }),
    n.provider === 'claude' ? h('option', { value: 'own', selected: now === 'own', text: 'Its own tools, without my MCP servers and skills' }) : null,
    h('option', { value: 'basic', selected: now === 'basic', text: 'Basic: files and a few commands' }));
    return field('Can use', box, now === 'own'
      ? 'Its file tools, shell, web search and page fetching, with its automatic review of risky actions. Costs less: your MCP servers and skills are not in its prompt.'
      : now === 'full'
      ? `All of ${n.provider}'s built-in tools, web access, and the MCP servers, connectors and skills you set up in it. Its own automatic review checks risky actions. It is told to ask you before it spends money or sends anything out, but nothing forces it to.`
      : `Files and a short list of commands; it asks you to run any other.${n.provider === 'claude' ? ' Costs less: the tools it does not get are not in its prompt.' : ''}`);
  }

  /** The service keys an agent gets. The file holds only the services' names. */
  function servicesField(n) {
    const given = Array.isArray(n.service_keys) ? n.service_keys : [];
    const shown = services.filter((x) => x.set).map((x) => x.name);
    const rows = shown.concat(given.filter((name) => !shown.includes(name))).map((name) => {
      const info = services.find((x) => x.name === name);
      const box = h('input', { type: 'checkbox', 'data-service': name, checked: given.includes(name), onchange: (ev) => {
        const next = ev.target.checked ? given.concat(name) : given.filter((x) => x !== name);
        if (next.length) n.service_keys = next; else delete n.service_keys;
        commit();
        renderAll();
      } });
      return h('label', { class: 'check' }, box, h('span', {}, ` ${info && info.label !== 'your own service' ? info.label : name}`,
        info && info.set ? h('span', { class: 'muted', text: ` ${info.vars.join(', ')}` })
          : h('span', { class: 'error' }, ' not saved on this computer. ', saveLink('Save it…', name))));
    });
    return [
      h('h3', { text: 'Service keys' }),
      ...rows,
      h('p', { class: 'help' }, rows.length ? '' : 'None saved yet. ', saveLink('Add a service key…', null),
        ' for Runpod, Modal, Vultr, AWS or any other service. Keys stay in your system\'s password store, and only the agents you tick get them.'),
      given.length ? h('p', { class: 'help warn', text: 'This agent can use these accounts, and spend money on them.' }) : null,
    ];
  }

  function saveLink(text, name) {
    return h('a', { href: '#', text, onclick: (ev) => { ev.preventDefault(); vscode.postMessage({ type: 'saveKey', name, service: true }); } });
  }

  function toolsField(n) {
    const list = Array.isArray(n.tools) ? n.tools : [];
    const err = h('span', { class: 'help error', id: 'tool-error' });
    const input = h('input', { id: 'f-tool', placeholder: 'https://github.com/owner/repo', spellcheck: 'false',
      oninput: () => { err.textContent = ''; },
      onkeydown: (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); add(); } } });
    const changed = (next) => {
      if (next.length) n.tools = next;
      else delete n.tools;
      commit();
      renderCanvas();
      renderInspector();
    };
    const add = () => {
      const why = toolError(input.value, list);
      if (why) {
        err.textContent = why;
        return;
      }
      changed([...list, input.value.trim()]);
      const again = document.getElementById('f-tool');
      if (again) again.focus();
    };
    const rows = list.map((link, i) => h('li', { class: 'tool' },
      h('a', { href: '#', title: `Open ${link}`, text: shortLink(link),
        onclick: (ev) => { ev.preventDefault(); vscode.postMessage({ type: 'openLink', url: link }); } }),
      h('button', { class: 'icon', title: 'Remove this tool', 'aria-label': `Remove ${shortLink(link)}`, text: '×',
        onclick: () => changed(list.filter((_, j) => j !== i)) })));
    return [
      h('h3', { text: 'More tools from GitHub (optional)' }),
      rows.length ? h('ul', { class: 'tools' }, rows) : null,
      h('div', { class: 'tool-add' }, input, h('button', { class: 'secondary', onclick: add, text: 'Add' })),
      err,
      h('p', { class: 'help', text: CHAT_APIS.includes(n.provider)
        ? 'GitHub repositories for this agent. This provider cannot run programs, so it gets each tool\'s README to use as reference.'
        : 'GitHub repositories this agent can read and run: a command-line tool, a library, or a skill folder (…/tree/main/skills/pdf). They are downloaded into the run when it starts. When it finishes, you are asked whether to delete them.' }),
      h('p', { class: 'help warn', text: 'Add only repositories you trust: the agent reads their instructions and may run their code.' }),
    ];
  }

  function knowledgeCount(n) {
    return (Array.isArray(n.files) ? n.files.length : 0) + (typeof n.text === 'string' && n.text.trim() ? 1 : 0);
  }

  /** The knowledge base's panel: files and folders (picked in VS Code's own dialog), and rules written here. */
  function knowledgeFields(n) {
    const list = Array.isArray(n.files) ? n.files : [];
    const changed = (next) => {
      n.files = next;
      commit();
      renderCanvas();
      renderInspector();
    };
    const rows = list.map((f, i) => h('li', { class: 'tool' },
      h('a', { href: '#', title: `Open ${f}`, text: f,
        onclick: (ev) => { ev.preventDefault(); vscode.postMessage({ type: 'openKnowledge', path: f }); } }),
      h('button', { class: 'icon', title: 'Take it out of the knowledge base (the file stays)', 'aria-label': `Remove ${f}`, text: '×',
        onclick: () => changed(list.filter((_, j) => j !== i)) })));
    const pick = (folder) => vscode.postMessage({ type: 'pickKnowledge', node: n.id, folder });
    return [
      h('p', { class: 'help', text: 'Rules, limits and facts for the whole team. Every agent gets them in its prompt on every turn; it needs no arrows.' }),
      h('h3', { text: 'Files' }),
      rows.length ? h('ul', { class: 'tools' }, rows) : h('p', { class: 'help', text: 'No files yet.' }),
      h('div', { class: 'tool-add' },
        h('button', { class: 'secondary', id: 'f-kfiles', onclick: () => pick(false), text: 'Add files…' }),
        h('button', { class: 'secondary', id: 'f-kfolder', onclick: () => pick(true), text: 'Add a folder…' })),
      h('p', { class: 'help', text: 'Text files: .md, .txt, .json, code. A folder means the text files in it. Paths are read from the graph file\'s folder. The files are read when a run starts, so later edits apply to the next run.' }),
      field('Rules written here', textInput('f-ktext', n.text, update((v) => {
        if (v.trim()) n.text = v;
        else delete n.text;
      }), { area: true, attrs: { rows: '6', placeholder: 'For example: Use Python 3.12 and the standard library only. Keep every file under 300 lines. Never touch the migrations folder.' } }),
      'Shared with the graph if you share it; the files are not (only their names).'),
    ];
  }

  function nameError(name, current) {
    if (!NAME_RE.test(name || '')) return 'Use up to 32 lowercase letters, digits, - and _';
    if (RESERVED.includes(name)) return `"${name}" is reserved`;
    if (name !== current && node(name)) return `Another node is named "${name}"`;
    return null;
  }

  // ---------------------------------------------------------------- changes

  function addNode(type) {
    const base = { agent: 'agent', check: 'tests', choose: 'pick', combine: 'combine', output: 'output', knowledge: 'knowledge' }[type];
    const n = Object.assign({ id: uniqueId(base), type }, freeSpot(type));
    if (type === 'agent') Object.assign(n, { provider: 'claude', model: null, task: '', context: 'inputs' });
    if (type === 'check') n.command = '';
    if (type === 'knowledge') n.files = [];
    graph.nodes.push(n);
    selected = { kind: 'node', id: n.id };
    remember();
    commit();
    renderAll();
    const first = document.querySelector('.inspector input, .inspector textarea');
    if (type === 'agent') {
      const task = document.getElementById('f-task');
      if (task) task.focus();
    } else if (first) first.focus();
  }

  function addEdge(from, to) {
    const a = node(from);
    const b = node(to);
    if (!a || !b) return;
    let why = null;
    if (a.type === 'knowledge' || b.type === 'knowledge') why = 'A knowledge base needs no arrows: every agent reads it.';
    else if (from === to) why = 'A node cannot send to itself.';
    else if (b.type === 'human') why = 'Nothing goes to the human by arrow: an agent that is stuck asks you in the chat.';
    else if (a.type === 'output') why = 'The output node ends the run, so no arrow leaves it.';
    else if (graph.edges.some((e) => e.from === from && e.to === to)) why = `There is already an arrow from ${from} to ${to}.`;
    if (why) {
      say(why);
      return;
    }
    const e = { from, to };
    if (a.type === 'check') e.label = outs(from).some((x) => x.label === 'pass') ? 'fail' : 'pass';
    graph.edges.push(e);
    selected = { kind: 'edge', from, to };
    remember();
    if (a.type === 'agent' && parallelCount(from) > 1) {
      say(`${from} now sends to ${parallelCount(from)} nodes at once: they work in parallel, each in its own copy of the folder.`);
    } else if (a.type === 'agent' && choiceCount(from) > 1) {
      say(`${from} now hands its result to one of ${choiceCount(from)} nodes and decides which each time, like a lead. `
        + 'An agent with no arrow out reports back to it. To send to all of them at once instead, change "Hands its result to".');
    } else say('');
    commit();
    renderAll();
  }

  function removeSelected() {
    if (!selected) return;
    if (selected.kind === 'node') {
      const n = node(selected.id);
      if (!n || n.type === 'human') return;
      graph.nodes = graph.nodes.filter((x) => x !== n);
      graph.edges = graph.edges.filter((e) => e.from !== n.id && e.to !== n.id);
    } else {
      const e = edgeOf(selected);
      graph.edges = graph.edges.filter((x) => x !== e);
    }
    selected = null;
    remember();
    commit();
    renderAll();
  }

  function rename(n, name) {
    const old = n.id;
    for (const e of graph.edges) {
      if (e.from === old) e.from = name;
      if (e.to === old) e.to = name;
    }
    n.id = name;
    selected = { kind: 'node', id: name };
    remember();
  }

  // ---------------------------------------------------------------- the canvas

  /** The point where the line from n's centre toward p leaves n's box. */
  function border(n, p) {
    const c = center(n);
    const [w, hh] = size(n);
    const dx = p.x - c.x;
    const dy = p.y - c.y;
    if (!dx && !dy) return c;
    const t = Math.min(dx ? (w / 2) / Math.abs(dx) : Infinity, dy ? (hh / 2) / Math.abs(dy) : Infinity);
    return { x: c.x + dx * t, y: c.y + dy * t };
  }

  function bezier(p0, c, p1, t) {
    const u = 1 - t;
    return { x: u * u * p0.x + 2 * u * t * c.x + t * t * p1.x, y: u * u * p0.y + 2 * u * t * c.y + t * t * p1.y };
  }

/** How many points of the curve lie on other nodes. */
  function crossings(a, b, start, c, end) {
    let count = 0;
    for (let i = 1; i < 12; i++) {
      const p = bezier(start, c, end, i / 12);
      for (const n of graph.nodes) {
        if (n === a || n === b) continue;
        const [w, hh] = size(n);
        if (p.x > n.x - 10 && p.x < n.x + w + 10 && p.y > n.y - 10 && p.y < n.y + hh + 10) count++;
      }
    }
    return count;
  }

  /** An arrow's curve. A pair of opposite arrows bends apart; an arrow bends around nodes in its way. */
  function geometry(e) {
    const a = node(e.from);
    const b = node(e.to);
    const ca = center(a);
    const cb = center(b);
    const dx = cb.x - ca.x;
    const dy = cb.y - ca.y;
    const len = Math.hypot(dx, dy) || 1;
    const both = graph.edges.some((o) => o.from === e.to && o.to === e.from);
    const bends = both ? [45, 90, 140] : [0, 60, -60, 110, -110, 170, -170];
    let best = null;
    for (const bend of bends) {
      const c = { x: (ca.x + cb.x) / 2 - (dy / len) * bend, y: (ca.y + cb.y) / 2 + (dx / len) * bend };
      const start = border(a, c);
      const end = border(b, c);
      const g = { start, c, end, hits: crossings(a, b, start, c, end) };
      if (!g.hits) return g;
      if (!best || g.hits < best.hits) best = g;
    }
    return best;
  }

  function edgeClass(e) {
    const a = node(e.from);
    const cls = ['edge'];
    if (a.type === 'check') cls.push(e.label === 'fail' ? 'fail' : 'pass');
    else if (!e.label && parallelCount(e.from) > 1) cls.push('parallel');
    if (a.type !== 'check' && (e.label || (!parallelCount(e.from) && choiceCount(e.from) > 1))) cls.push('labeled');
    const sel = edgeOf(selected);
    if (sel === e) cls.push('selected');
    return cls.join(' ');
  }

  function renderCanvas() {
    const canvas = document.getElementById('canvas');
    if (!canvas) return;
    let maxX = 600;
    let maxY = 400;
    for (const n of graph.nodes) {
      const [w, hh] = size(n);
      maxX = Math.max(maxX, n.x + w + 320);
      maxY = Math.max(maxY, n.y + hh + 240);
    }
    canvas.style.width = `${maxX}px`;
    canvas.style.height = `${maxY}px`;
    const svg = s('svg', { class: 'edges', width: maxX, height: maxY });
    const labels = [];
    for (const e of graph.edges) {
      if (!node(e.from) || !node(e.to)) continue;
      const g = geometry(e);
      const d = `M${g.start.x},${g.start.y} Q${g.c.x},${g.c.y} ${g.end.x},${g.end.y}`;
      const group = s('g', { class: edgeClass(e) });
      const pick = (ev) => {
        ev.stopPropagation();
        selected = { kind: 'edge', from: e.from, to: e.to };
        remember();
        renderAll();
      };
      group.append(s('path', { d, class: 'line' }));
      const dir = { x: g.end.x - g.c.x, y: g.end.y - g.c.y };
      const l = Math.hypot(dir.x, dir.y) || 1;
      const ux = dir.x / l;
      const uy = dir.y / l;
      const tip = g.end;
      const head = `${tip.x},${tip.y} ${tip.x - ux * 11 - uy * 5.5},${tip.y - uy * 11 + ux * 5.5} ${tip.x - ux * 11 + uy * 5.5},${tip.y - uy * 11 - ux * 5.5}`;
      group.append(s('polygon', { points: head, class: 'head' }));
      group.append(s('path', { d, class: 'hit', onmousedown: pick }));
      svg.append(group);
      const mid = bezier(g.start, g.c, g.end, 0.5);
      if (e.label) {
        labels.push(h('div', { class: `edge-label ${edgeClass(e)}`, style: { left: `${mid.x}px`, top: `${mid.y}px` },
          text: e.label, title: `${e.from} → ${e.to}`, onmousedown: pick }));
      }
    }
    if (drag && drag.kind === 'connect' && drag.to) {
      const from = border(node(drag.from), drag.to);
      svg.append(s('path', { d: `M${from.x},${from.y} L${drag.to.x},${drag.to.y}`, class: 'draft' }));
    }
    const nodes = graph.nodes.map(renderNode);
    canvas.replaceChildren(svg, ...nodes, ...labels);
  }

  function renderNode(n) {
    const [w, hh] = size(n);
    const isSel = selected && selected.kind === 'node' && selected.id === n.id;
    let sub = '';
    let body = null;
    if (n.type === 'agent') {
      const count = Array.isArray(n.tools) ? n.tools.length : 0;
      const fallback = defaults[n.provider] ? `${defaults[n.provider].label} (default)` : 'default model';
      sub = `${n.provider || '?'} · ${n.model || fallback}${n.effort ? ` · ${n.effort} effort` : ''}`
        + `${count ? ` · ${count} tool${count > 1 ? 's' : ''}` : ''}`;
      body = h('div', { class: 'node-task', text: n.task ? shorten(n.task, 90) : 'No task yet: say what this agent does' });
    } else if (n.type === 'human') sub = 'The goal starts here';
    else if (n.type === 'check') sub = n.command ? `runs: ${shorten(n.command, 34)}` : 'No command yet';
    else if (n.type === 'choose') sub = 'You keep the best result';
    else if (n.type === 'combine') sub = 'Puts the parts together';
    else if (n.type === 'output') sub = 'End of the run';
    else if (n.type === 'knowledge') {
      const files = Array.isArray(n.files) ? n.files : [];
      const written = typeof n.text === 'string' && n.text.trim();
      sub = 'Every agent reads it';
      const names = files.map((f) => String(f).replace(/[\\/]+$/, '').split(/[\\/]/).pop() + (/[\\/]$/.test(f) ? '/' : ''));
      body = h('div', { class: 'node-task', text: files.length || written
        ? [written ? 'rules written here' : null, ...names].filter(Boolean).join(', ')
        : 'Empty: add files or write rules' });
    }
    const par = n.type !== 'check' && parallelCount(n.id) > 1;
    const picks = !par && choiceCount(n.id) > 1;
    const back = givers(n.id);
    const el = h('div', {
      class: `node type-${n.type}${isSel ? ' selected' : ''}${(n.type === 'agent' && !n.task) || (n.type === 'knowledge' && !knowledgeCount(n)) ? ' incomplete' : ''}`,
      style: { left: `${n.x}px`, top: `${n.y}px`, width: `${w}px`, height: `${hh}px` },
      'data-id': n.id,
      onmousedown: (ev) => startMove(ev, n),
    },
    h('div', { class: 'node-head' },
      h('span', { class: 'kind', text: TYPE_TEXT[n.type] || n.type }),
      h('b', { class: 'name', text: n.type === 'human' ? '' : n.id }),
      par ? h('span', { class: 'par', title: 'Its result goes to several nodes at once; each works in its own copy of the folder',
        text: `⑂ ${parallelCount(n.id)} in parallel` }) : null,
      picks ? h('span', { class: 'par picks', title: 'It decides which one gets its result each time',
        text: `◇ picks 1 of ${choiceCount(n.id)}` }) : null,
      back.length ? h('span', { class: 'par back',
        title: `No arrow out: its result goes back to ${back.join(' or ')}, whichever gave it the work`, text: '↩ reports back' }) : null),
    h('div', { class: 'node-sub', title: sub }, sub),
    body,
    n.type !== 'output' && n.type !== 'knowledge' ? h('div', { class: 'port', title: 'Drag from here to another node to connect them',
      onmousedown: (ev) => startConnect(ev, n) }) : null);
    return el;
  }

  function point(ev) {
    const r = document.getElementById('canvas').getBoundingClientRect();
    return { x: ev.clientX - r.left, y: ev.clientY - r.top };
  }

  function startMove(ev, n) {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    ev.preventDefault();
    const p = point(ev);
    drag = { kind: 'move', id: n.id, dx: p.x - n.x, dy: p.y - n.y, moved: false };
    if (!(selected && selected.kind === 'node' && selected.id === n.id)) {
      selected = { kind: 'node', id: n.id };
      remember();
      renderAll();
    }
  }

  function startConnect(ev, n) {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    ev.preventDefault();
    drag = { kind: 'connect', from: n.id, to: point(ev) };
  }

  function startPan(ev) {
    if (ev.button !== 0 || ev.target.closest('.node, .edge-label')) return;
    const wrap = document.getElementById('wrap');
    drag = { kind: 'pan', x: ev.clientX, y: ev.clientY, left: wrap.scrollLeft, top: wrap.scrollTop, moved: false };
  }

  window.addEventListener('mousemove', (ev) => {
    if (!drag || !graph) return;
    if (drag.kind === 'move') {
      const n = node(drag.id);
      if (!n) return;
      const p = point(ev);
      const x = Math.max(0, Math.round((p.x - drag.dx) / 10) * 10);
      const y = Math.max(0, Math.round((p.y - drag.dy) / 10) * 10);
      if (x !== n.x || y !== n.y) {
        n.x = x;
        n.y = y;
        drag.moved = true;
        renderCanvas();
      }
    } else if (drag.kind === 'connect') {
      drag.to = point(ev);
      renderCanvas();
    } else if (drag.kind === 'pan') {
      const wrap = document.getElementById('wrap');
      wrap.scrollLeft = drag.left - (ev.clientX - drag.x);
      wrap.scrollTop = drag.top - (ev.clientY - drag.y);
      drag.moved = drag.moved || Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) > 3;
    }
  });

  window.addEventListener('mouseup', (ev) => {
    if (!drag || !graph) return;
    const d = drag;
    drag = null;
    if (d.kind === 'move' && d.moved) commit();
    else if (d.kind === 'connect') {
      const target = document.elementFromPoint(ev.clientX, ev.clientY);
      const el = target && target.closest('.node');
      renderCanvas();
      if (el) addEdge(d.from, el.getAttribute('data-id'));
    } else if (d.kind === 'pan' && !d.moved && selected) {
      selected = null;
      remember();
      renderAll();
    }
  });

  window.addEventListener('keydown', (ev) => {
    const typing = ev.target.closest && ev.target.closest('input, textarea, select');
    if (typing || !graph) return;
    if (ev.key === 'Delete' || ev.key === 'Backspace') {
      ev.preventDefault();
      removeSelected();
    } else if (ev.key === 'Escape' && selected) {
      selected = null;
      remember();
      renderAll();
    }
  });

  // ---------------------------------------------------------------- the side panel

  function field(label, input, help) {
    return h('label', { class: 'field' }, h('span', { class: 'label', text: label }), input,
      !help ? null : typeof help === 'string' ? h('span', { class: 'help', text: help }) : h('span', { class: 'help' }, help));
  }

  function textInput(id, value, onChange, opts = {}) {
    return h(opts.area ? 'textarea' : 'input', Object.assign({ id, value: value || '', spellcheck: opts.area ? 'true' : 'false',
      oninput: (ev) => onChange(ev.target.value, ev.target) }, opts.attrs || {}));
  }

  function update(fn) {
    return (value, el) => {
      fn(value, el);
      renderCanvas();
      commit(true);
    };
  }

  /** A ready-made team's models: the best for each job, or cheaper ones. Legion picks those this computer can use. */
  function levelField() {
    const box = h('select', { id: 'f-level', disabled: switching, onchange: (ev) => {
      switching = true;
      say('Choosing the models…');
      vscode.postMessage({ type: 'level', level: ev.target.value });
      renderInspector();
    } },
    LEVELS.includes(graph.level) ? null : h('option', { value: '', selected: true, text: 'Choose…' }),
    h('option', { value: 'best', selected: graph.level === 'best', text: 'Best results' }),
    h('option', { value: 'saver', selected: graph.level === 'saver', text: 'Lower cost' }));
    return field('Models', box, 'Sets the model of every agent that came with the team. Change a single agent\'s model in its own settings.');
  }

  function graphPanel() {
    graph.settings = graph.settings && typeof graph.settings === 'object' ? graph.settings : {};
    const st = graph.settings;
    const num = (key, value) => {
      const v = parseInt(value, 10);
      if (Number.isFinite(v) && v > 0) st[key] = v;
      else delete st[key];
    };
    return [
      h('h2', { text: 'Graph' }),
      field('Name', textInput('f-name', graph.name, update((v) => { graph.name = v; }))),
      graph.nodes.some((n) => n.job) ? levelField() : null,
      field('What it is for', textInput('f-desc', graph.description, update((v) => { graph.description = v; }), { area: true, attrs: { rows: '3' } })),
      field('Turn limit', textInput('f-turns', st.max_turns, update((v) => num('max_turns', v)), { attrs: { type: 'number', min: '1' } }),
        'The run pauses after this many agent turns; a message from you continues it.'),
      field('Models working at once', textInput('f-par', st.max_parallel, update((v) => num('max_parallel', v)), { attrs: { type: 'number', min: '1' } }),
        'For parallel branches. Several at once uses your plan limits faster.'),
      h('h2', { text: 'How it works' }),
      h('ul', { class: 'howto' },
        h('li', { text: 'Add agents and give each one task. Drag from the dot on a node\'s right edge to another node to connect them.' }),
        h('li', { text: 'An agent with several arrows hands its result to one of them and decides which each time, like a lead handing out tasks. An agent with no arrow out reports back to the agent that gave it the work.' }),
        h('li', { text: 'Labels on arrows name the choices (for example approved or changes needed). That is how review loops work.' }),
        h('li', { text: 'To run several agents at once instead, set the agent\'s "Hands its result to" to all of them: each works in its own copy of the folder. A Choose node then lets you keep the best result, and a Combine node puts all of them together, for agents that did different parts. Two or more arrows from the human node always start in parallel.' }),
        h('li', { text: 'A Check runs a command, such as your tests, and follows its pass or fail arrow.' }),
        h('li', { text: 'A Knowledge node holds files and rules every agent reads, such as your team\'s rules and limits. It needs no arrows.' })),
    ];
  }

  function nodePanel(n) {
    const parts = [h('h2', { text: n.type === 'human' ? 'You (the human)' : `${TYPE_TEXT[n.type]} node` })];
    if (n.type !== 'human') {
      const err = h('span', { class: 'help error' });
      const nameBox = h('input', { id: 'f-id', value: n.id, spellcheck: 'false',
        oninput: (ev) => { err.textContent = nameError(ev.target.value, n.id) || ''; },
        onchange: (ev) => {
          const v = ev.target.value.trim();
          if (v === n.id) return;
          const why = nameError(v, n.id);
          if (why) {
            err.textContent = why;
            return;
          }
          rename(n, v);
          commit();
          renderAll();
        } });
      parts.push(h('label', { class: 'field' }, h('span', { class: 'label', text: 'Name' }), nameBox, err));
    }
    if (n.type === 'agent') {
      const providerBox = h('select', { id: 'f-provider', onchange: (ev) => {
        n.provider = ev.target.value;
        n.model = null;
        if (n.provider !== 'claude') delete n.lean;
        if (!CHAT_APIS.includes(n.provider)) delete n.can_write;
        if (!KEY_NAMES[n.provider]) delete n.auth;
        if (n.provider !== 'openai-compatible') delete n.key;
        if (!(EFFORTS[n.provider] || []).includes(n.effort)) delete n.effort;
        commit();
        renderAll();
      } }, PROVIDERS.concat(PROVIDERS.includes(n.provider) ? [] : [n.provider || '']).map((p) => {
        const st = providers && providers[p] ? STATE_TEXT[providers[p].state] || providers[p].state : '';
        return h('option', { value: p, selected: p === n.provider, text: st ? `${p} (${st})` : p });
      }));
      parts.push(field('Model provider', providerBox));
      const list = h('datalist', { id: 'model-list' }, (models[n.provider] || []).map((m) =>
        h('option', { value: m.id, text: m.description ? shorten(m.description, 60) : null })));
      if (!models[n.provider]) vscode.postMessage({ type: 'models', provider: n.provider });
      parts.push(field('Model', textInput('f-model', n.model, update((v) => { n.model = v.trim() || null; }),
        { attrs: { list: 'model-list', placeholder: ['ollama', 'openrouter', 'openai-compatible'].includes(n.provider) ? 'required'
          : `${n.provider}'s default${defaults[n.provider] ? `: ${defaults[n.provider].id}` : ''}` } }),
      n.provider === 'openrouter' ? 'Models ending in :free cost nothing.' : null), list);
      if (EFFORTS[n.provider]) {
        const levels = EFFORTS[n.provider].concat(n.effort && !EFFORTS[n.provider].includes(n.effort) ? [n.effort] : []);
        const own = EFFORT_DEFAULTS[n.provider];
        const effortBox = h('select', { id: 'f-effort', onchange: (ev) => {
          if (ev.target.value) n.effort = ev.target.value; else delete n.effort;
          commit();
          renderAll();
        } },
        h('option', { value: '', selected: !n.effort, text: own ? `Default (${own})` : `${n.provider}'s default` }),
        ...levels.map((l) => h('option', { value: l, selected: l === n.effort, text: l })));
        parts.push(field('Effort', effortBox, 'How long the model thinks before it answers. Higher is better on hard work '
          + 'but uses more tokens: billed as output with an API key, and more of your plan\'s limits.'
          + (n.provider === 'codex' ? ' Not every model has every level.' : '')));
      }
      if (n.provider === 'openai-compatible') {
        parts.push(field('Server address', textInput('f-url', n.base_url, update((v) => { n.base_url = v.trim() || undefined; }),
          { attrs: { placeholder: 'http://localhost:1234/v1' } })));
        parts.push(field('Key name', textInput('f-key', n.key, update((v) => { n.key = v.trim() || undefined; }),
          { attrs: { placeholder: 'groq   (empty if the server needs no key)' } }),
        'The name of a key saved with "Legion: Save an API Key". Never the key itself: this file may be shared.'));
      }
      if (KEY_NAMES[n.provider]) {
        const keyName = KEY_NAMES[n.provider];
        const authBox = h('select', { id: 'f-auth', onchange: (ev) => {
          if (ev.target.value === 'api-key') n.auth = 'api-key'; else delete n.auth;
          commit();
          renderAll();
        } },
        h('option', { value: 'subscription', selected: n.auth !== 'api-key', text: 'Your subscription' }),
        h('option', { value: 'api-key', selected: n.auth === 'api-key', text: 'An API key (paid per use)' }));
        parts.push(field('Signs in with', authBox, n.auth === 'api-key'
          ? h('span', {}, `Uses your saved ${keyName} key. `, h('a', { href: '#', text: 'Save it…',
            onclick: (ev) => { ev.preventDefault(); vscode.postMessage({ type: 'saveKey', name: keyName }); } }))
          : 'Your plan, signed in through its own CLI. API keys in your environment are kept away from it.'));
      }
      parts.push(field('Task', textInput('f-task', n.task, update((v) => { n.task = v; }), { area: true, attrs: { rows: '7',
        placeholder: 'What this agent does, and only that. For example: Reviewer: run the tests and read the diff; approve only what you checked, otherwise list what to fix.' } }),
      'Keep it to one job: the next agents do the rest.'));
      const ctxBox = h('select', { id: 'f-context', onchange: (ev) => { n.context = ev.target.value; commit(); } },
        h('option', { value: 'inputs', selected: (n.context || 'inputs') === 'inputs', text: 'Only what it receives' }),
        h('option', { value: 'full', selected: n.context === 'full', text: 'The whole run on its line of work' }));
      parts.push(field('What it sees', ctxBox,
        'Only what it receives keeps its prompt small: the goal, the messages sent to it, and its own earlier replies.'));
      if (!CHAT_APIS.includes(n.provider)) parts.push(accessField(n));
      parts.push(...servicesField(n), ...toolsField(n));
      if (CHAT_APIS.includes(n.provider)) {
        const box = h('input', { type: 'checkbox', id: 'f-write', checked: n.can_write !== false,
          onchange: (ev) => { n.can_write = ev.target.checked; commit(); } });
        parts.push(h('label', { class: 'check' }, box, ' Can write files (it has no tools; it sends files back in its reply)'));
      }
    } else if (n.type === 'knowledge') {
      parts.push(...knowledgeFields(n));
    } else if (n.type === 'check') {
      parts.push(field('Command', textInput('f-command', n.command, update((v) => { n.command = v; }),
        { attrs: { placeholder: 'python -m pytest -q   or   npm test' } }),
      'Runs in the folder. Exit code 0 follows the "pass" arrows, anything else the "fail" arrows. With no fail arrow, the work goes back to whoever sent it.'));
    } else {
      const help = {
        human: 'The goal starts here. Draw arrows from this node to the agents that start; two or more start in parallel.',
        choose: 'Waits for the parallel branches that reach it and asks you which result to keep. The kept result\'s files are written into the folder, and the run goes on along this node\'s arrows.',
        combine: 'Waits for the parallel branches that reach it and puts everything they changed together in the folder, for agents that do different parts. What comes next gets every branch\'s result. If two branches changed the same lines, both versions are kept and the next agent is told to settle it.',
        output: 'The run ends when work reaches this node. If parallel branches reach it, you choose one first.',
      }[n.type];
      parts.push(h('p', { class: 'help', text: help }));
    }
    const arrows = outs(n.id);
    if (arrows.length) {
      if (n.type === 'agent' && arrows.length > 1) {
        const sendsBox = h('select', { id: 'f-sends', onchange: (ev) => {
          if (ev.target.value === 'all') n.sends = 'all'; else delete n.sends;
          commit();
          renderAll();
        } },
        h('option', { value: 'one', selected: n.sends !== 'all', text: 'One of them: it decides each time' }),
        h('option', { value: 'all', selected: n.sends === 'all', text: 'All of them at once, in parallel' }));
        parts.push(field('Hands its result to', sendsBox, n.sends === 'all'
          ? 'Each one works in its own copy of the folder; a Choose or Output node lets you keep one result. Labeled arrows are still a choice.'
          : 'Like a lead handing out tasks: it picks who goes next. An agent with no arrow out reports back to it, so it can decide the next step.'));
      }
      const par = parallelCount(n.id) > 1;
      const picks = choiceCount(n.id) > 1;
      parts.push(h('h3', { text: 'Sends to' }), h('ul', { class: 'arrows' }, arrows.map((e) =>
        h('li', {}, h('a', { href: '#', text: e.to, onclick: (ev) => { ev.preventDefault(); selected = { kind: 'edge', from: e.from, to: e.to }; remember(); renderAll(); } }),
          h('span', { class: 'muted', text: e.label ? ` when "${e.label}"` : par ? ' (in parallel)' : picks ? ' (when it picks this one)' : ' (always)' })))));
    } else if (givers(n.id).length) {
      parts.push(h('p', { class: 'help', text: `No arrow out: its result goes back to ${givers(n.id).join(' or ')}, whichever gave it the work. Drag from the dot on its right edge to send it somewhere else instead.` }));
    } else if (n.type !== 'output' && n.type !== 'knowledge') {
      parts.push(h('p', { class: 'help', text: 'No arrows out yet. Drag from the dot on its right edge to the next node.' }));
    }
    if (n.type !== 'human') parts.push(h('button', { class: 'danger', onclick: removeSelected, text: 'Delete node' }));
    return parts;
  }

  function edgePanel(e) {
    const a = node(e.from);
    const parts = [h('h2', {}, `Arrow: ${e.from} → ${e.to}`)];
    if (a.type === 'check') {
      parts.push(field('When the check', h('select', { id: 'f-label', onchange: (ev) => { e.label = ev.target.value; selected = { kind: 'edge', from: e.from, to: e.to }; commit(); renderAll(); } },
        h('option', { value: 'pass', selected: e.label === 'pass', text: 'passes' }),
        h('option', { value: 'fail', selected: e.label === 'fail', text: 'fails' }))));
    } else if (a.type === 'agent') {
      const picks = a.sends !== 'all';
      parts.push(field('Label', textInput('f-label', e.label, update((v) => {
        const label = v.trim().slice(0, 40);
        if (label) e.label = label;
        else delete e.label;
      }), { attrs: { placeholder: picks ? `none: the choice is called ${e.to}` : 'none: always fires', maxlength: '40' } }),
      picks
        ? `${e.from} picks one of its arrows each time. A label names this choice for it (like "approved" or "changes needed"); without one, the choice is named after ${e.to}.`
        : 'Leave it empty and the arrow fires every time, with the other unlabeled ones. With labels (like "approved" and "changes needed"), the agent chooses one, and only the arrows with that label fire.'));
    } else {
      parts.push(h('p', { class: 'help', text: `Arrows from the ${a.type === 'human' ? 'human' : a.type} node have no label: they always fire.` }));
    }
    const others = parallelCount(e.from);
    if (!e.label && others > 1) {
      parts.push(h('p', { class: 'help', text: `${e.from} sends to ${others} nodes at once. They work in parallel, each in its own copy of the folder, and a Choose or Output node lets you keep one result, or a Combine node puts them together.` }));
    }
    parts.push(h('button', { class: 'danger', onclick: removeSelected, text: 'Delete arrow' }));
    return parts;
  }

  function renderInspector() {
    const panel = document.getElementById('inspector');
    if (!panel) return;
    const n = selected && selected.kind === 'node' ? node(selected.id) : null;
    const e = edgeOf(selected);
    if (selected && !n && !e) selected = null;
    panel.replaceChildren(...(n ? nodePanel(n) : e ? edgePanel(e) : graphPanel()).filter((x) => x !== null && x !== undefined));
  }

  function renderProblems() {
    const box = document.getElementById('problems');
    const status = document.getElementById('status');
    const run = document.getElementById('run');
    if (!box) return;
    const items = [];
    let summary = '';
    let ok = false;
    if (!problems) summary = 'Checking…';
    else if (problems.unavailable) summary = problems.unavailable;
    else {
      for (const t of problems.errors) items.push(h('li', { class: 'error', text: t }));
      for (const t of problems.warnings) items.push(h('li', { class: 'warning', text: t }));
      ok = !problems.errors.length;
      summary = problems.errors.length
        ? `${problems.errors.length} problem${problems.errors.length === 1 ? '' : 's'} to fix before it can run`
        : problems.warnings.length ? `Ready to run (${problems.warnings.length} warning${problems.warnings.length === 1 ? '' : 's'})` : 'Ready to run';
    }
    box.replaceChildren(...items);
    status.textContent = summary;
    status.className = `status ${problems && !problems.unavailable ? (ok ? 'ok' : 'bad') : ''}`;
    if (run) {
      run.disabled = !!(problems && problems.errors && problems.errors.length);
      run.title = run.disabled ? 'Fix the problems first' : 'Save the graph and start a run with it';
    }
  }

  function toolbar() {
    const add = (type, label, title) => h('button', { class: 'secondary', title, onclick: () => addNode(type), text: label });
    return h('div', { class: 'toolbar' },
      h('span', { class: 'title', text: graph.name || 'Graph' }),
      add('agent', '+ Agent', 'A model with one task'),
      add('check', '+ Check', 'Runs a command, such as your tests: pass or fail'),
      add('choose', '+ Choose', 'You keep the best of the parallel results'),
      add('combine', '+ Combine', 'Puts the work of agents in parallel together'),
      add('output', '+ Output', 'The end of the run'),
      add('knowledge', '+ Knowledge', 'Files and rules every agent reads: your rules, limits and facts'),
      h('span', { id: 'notice', class: 'notice', text: notice }),
      h('span', { id: 'status', class: 'status' }),
      h('button', { class: 'secondary', onclick: () => vscode.postMessage({ type: 'openText' }), text: 'Edit as JSON' }),
      h('button', { id: 'share', class: 'secondary', title: 'Share this graph as a GitHub gist (you choose: link only, or public)',
        onclick: () => vscode.postMessage({ type: 'share' }), text: 'Share' }),
      h('button', { id: 'run', onclick: () => vscode.postMessage({ type: 'run' }), text: '▶ Run' }));
  }

  function renderAll() {
    if (parseError) {
      app.replaceChildren(h('div', { class: 'broken' },
        h('h2', { text: 'This file is not a graph the editor can show' }),
        h('p', { text: parseError }),
        h('button', { onclick: () => vscode.postMessage({ type: 'openText' }), text: 'Edit as JSON' })));
      return;
    }
    if (!graph) return;
    const wrap = document.getElementById('wrap');
    const scroll = wrap ? [wrap.scrollLeft, wrap.scrollTop] : saved.scroll || [0, 0];
    const focused = document.activeElement && document.activeElement.id;
    app.replaceChildren(toolbar(),
      h('div', { class: 'body' },
        h('div', { id: 'wrap', class: 'wrap', onmousedown: startPan,
          onscroll: (ev) => { saved.scroll = [ev.target.scrollLeft, ev.target.scrollTop]; vscode.setState(saved); } },
        h('div', { id: 'canvas', class: 'canvas' })),
        h('aside', {}, h('div', { id: 'inspector', class: 'inspector' }), h('ul', { id: 'problems', class: 'problems' }))));
    renderCanvas();
    renderInspector();
    renderProblems();
    const w = document.getElementById('wrap');
    w.scrollLeft = scroll[0];
    w.scrollTop = scroll[1];
    if (focused) {
      const el = document.getElementById(focused);
      if (el && el.focus) el.focus();
    }
  }

  // ---------------------------------------------------------------- messages from the extension

  window.addEventListener('message', (event) => {
    const m = event.data;
    if (m.type === 'document') {
      if (m.text === lastText && graph) return; // our own edit coming back
      lastText = m.text;
      try {
        const g = JSON.parse(m.text);
        if (!g || typeof g !== 'object' || Array.isArray(g)) throw new Error('The file must hold one JSON object, with "nodes" and "edges".');
        graph = normalise(g);
        parseError = null;
      } catch (e) {
        parseError = e.message;
      }
      renderAll();
    } else if (m.type === 'select') { // from the tests and the screenshot script: what a click on a node does
      const sel = m.selection;
      selected = sel && sel.kind === 'node' && node(sel.id) ? { kind: 'node', id: sel.id } : null;
      remember();
      renderAll();
    } else if (m.type === 'knowledgePicked') {
      const n = node(m.node);
      if (!n || n.type !== 'knowledge' || !Array.isArray(m.files)) return;
      const list = Array.isArray(n.files) ? n.files : [];
      const added = m.files.filter((f) => typeof f === 'string' && f && !list.includes(f));
      if (!added.length) return;
      n.files = list.concat(added);
      say(`Every agent will read ${added.length === 1 ? added[0] : `${added.length} more files`}.`);
      commit();
      renderAll();
    } else if (m.type === 'level') {
      switching = false;
      say(m.text || '');
      renderInspector();
    } else if (m.type === 'problems') {
      problems = m.problems;
      renderProblems();
    } else if (m.type === 'defaults') {
      defaults = m.defaults && typeof m.defaults === 'object' ? m.defaults : {};
      renderAll();
    } else if (m.type === 'providers') {
      providers = m.providers;
      if (selected && selected.kind === 'node') renderInspector();
    } else if (m.type === 'services') {
      services = Array.isArray(m.services) ? m.services : [];
      if (selected && selected.kind === 'node') renderInspector();
    } else if (m.type === 'models') {
      models[m.provider] = m.models || [];
      const list = document.getElementById('model-list');
      const n = selected && selected.kind === 'node' ? node(selected.id) : null;
      if (list && n && n.provider === m.provider) {
        list.replaceChildren(...models[m.provider].map((x) => h('option', { value: x.id, text: x.description ? shorten(x.description, 60) : null })));
      }
    }
  });

  // For the tests: the page's state and its actions.
  window.legionGraph = { get graph() { return graph; }, addNode, addEdge, removeSelected, toolError,
    select: (sel) => { selected = sel; renderAll(); } };
  vscode.postMessage({ type: 'ready' });
}());

// The chat panel. Built with DOM calls only (no innerHTML), so agent text can never become markup.
(function () {
  'use strict';
  const vscode = acquireVsCodeApi();
  const app = document.getElementById('app');
  const PALETTE = ['--vscode-charts-blue', '--vscode-charts-purple', '--vscode-charts-green',
    '--vscode-charts-orange', '--vscode-charts-yellow', '--vscode-charts-red'];
  let data = null;
  let sending = false;
  const saved = vscode.getState() || {};

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'color') el.style.setProperty('--seat', v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
    return el;
  }

  function seatColor(name) {
    if (!data) return 'var(--vscode-foreground)';
    if (name === 'human') return 'var(--vscode-textLink-foreground)';
    const i = data.run.team.findIndex((s) => s.name === name);
    return i < 0 ? 'var(--vscode-descriptionForeground)' : `var(${PALETTE[i % PALETTE.length]})`;
  }

  /** Message text with ``` blocks, `code` and **bold**; everything else stays plain text. */
  function formatted(text) {
    const out = [];
    const parts = String(text || '').split(/```[^\n]*\n?/);
    parts.forEach((part, i) => {
      if (i % 2 === 1) {
        out.push(h('pre', {}, h('code', { text: part.replace(/\n$/, '') })));
        return;
      }
      if (!part) return;
      const p = h('div', { class: 'text' });
      for (const piece of part.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
        if (/^`[^`]+`$/.test(piece)) p.append(h('code', { text: piece.slice(1, -1) }));
        else if (/^\*\*[^*]+\*\*$/.test(piece)) p.append(h('strong', { text: piece.slice(2, -2) }));
        else if (piece) p.append(document.createTextNode(piece));
      }
      out.push(p);
    });
    return out;
  }

  function time(ts) {
    const m = /T(\d\d:\d\d)/.exec(ts || '');
    return m ? m[1] : '';
  }

  function header() {
    const { run, state, watching } = data;
    const badge = h('span', { class: `badge state-${state.key}` },
      state.key === 'working' ? h('span', { class: 'dot' }) : null, state.text);
    const actions = h('div', { class: 'actions' },
      watching ? h('button', { class: 'secondary', onclick: () => vscode.postMessage({ type: 'log' }) }, 'Show log') : null,
      watching
        ? h('button', { class: 'secondary', onclick: () => vscode.postMessage({ type: 'stop' }) }, 'Stop')
        : !run.finished ? h('button', { onclick: () => vscode.postMessage({ type: 'resume' }) }, 'Resume') : null,
      h('button', { class: 'secondary', onclick: () => vscode.postMessage({ type: 'folder' }) }, 'Open folder'),
      data.toolsSize && (run.finished || !watching)
        ? h('button', { class: 'secondary', title: 'The GitHub tools downloaded for this run. You are asked first.',
          onclick: () => vscode.postMessage({ type: 'deleteTools' }) }, `Delete tools (${data.toolsText})`) : null);
    const seats = h('div', { class: 'seats' }, run.team.map((s) =>
      h('span', { class: 'seat', color: seatColor(s.name), title: `${s.provider}, ${s.modelWhy || s.model || 'its default model'}` },
        h('span', { class: 'swatch' }), h('b', { text: s.name }),
        h('span', { class: 'muted' }, `${s.provider} · `,
          h('span', { class: 'model', text: s.modelText || s.model || 'default model' }), ` · ${roleTitle(s.role)}`))));
    return h('header', {},
      h('div', { class: 'top' }, h('h1', { text: run.goal, title: run.goal }), badge),
      seats,
      run.kind === 'graph'
        ? h('div', { class: 'meta muted' }, 'graph: ', h('b', { text: run.graphName }),
          ` · ${run.turns} agent turn${run.turns === 1 ? '' : 's'}${run.maxTurns ? ' of ' + run.maxTurns : ''} · folder: ${run.workspace}`)
        : h('div', { class: 'meta muted' },
          `${run.turns} turn${run.turns === 1 ? '' : 's'}${run.maxTurns ? ' of ' + run.maxTurns : ''} · check: `,
          h('code', { text: run.checkCommand || 'none' }), ` · folder: ${run.workspace}`),
      actions);
  }

  function roleTitle(role) {
    const r = String(role || '');
    const t = r.includes(':') ? r.split(':')[0] : r;
    return t.length > 40 ? `${t.slice(0, 39)}…` : t;
  }

  /** The choice a graph run is waiting for is the newest "choose" note, while the run still waits. */
  function pendingChoice(m) {
    if (m.status !== 'choose' || !Array.isArray(m.options)) return false;
    if (!data.run.waiting.some((w) => w.kind === 'choose' && w.node === m.node)) return false;
    const notes = data.messages.filter((x) => x.status === 'choose' && x.node === m.node);
    return notes[notes.length - 1] === m;
  }

  function choices(m) {
    const open = pendingChoice(m);
    return h('div', { class: 'choices' }, m.options.map((o, i) => {
      const reply = data.messages.find((x) => x.id === o.msg);
      return h('div', { class: 'choice', color: seatColor(o.from) },
        h('div', { class: 'choice-head' }, h('b', { class: 'who', text: `${i + 1}. ${o.from}` }),
          h('span', { class: 'muted', text: reply ? ` #${reply.id}` : '' })),
        h('div', { class: 'text clamp', text: reply ? reply.content : '' }),
        h('div', { class: 'row' },
          open ? h('button', { onclick: (ev) => { ev.target.disabled = true; vscode.postMessage({ type: 'choose', number: i + 1 }); } }, 'Keep this one') : null,
          h('button', { class: 'secondary', title: o.folder, onclick: () => vscode.postMessage({ type: 'openBranch', folder: o.folder }) }, 'Open its folder')));
    }));
  }

  /** An agent asked to have commands run: still open while the run waits for your answer to it. */
  function answerTo(m) {
    return data.messages.find((x) => x.from === 'human' && x.permission && x.permission.ask === m.id);
  }

  function pendingAsk(m) {
    if (!Array.isArray(m.ask) || answerTo(m)) return false;
    if (data.run.kind === 'graph') return data.run.waiting.some((w) => w.kind === 'stuck' && w.msg === m.id);
    return data.messages[data.messages.length - 1] === m && m.to === 'human';
  }

  function askCard(m) {
    const open = pendingAsk(m);
    const answer = answerTo(m);
    const post = (allow, always) => (ev) => {
      for (const b of ev.target.parentElement.querySelectorAll('button')) b.disabled = true;
      vscode.postMessage({ type: 'ask', id: m.id, allow, always });
    };
    let said = null;
    if (m.to === 'system') said = 'Run without asking: you allowed it earlier in this run.';
    else if (answer) {
      said = !answer.permission.run ? 'You did not allow it.'
        : answer.permission.always ? 'You allowed it, and again whenever it asks in this run.' : 'You allowed it once.';
    } else if (!open) said = 'Not answered.';
    return h('div', { class: 'ask' },
      h('div', { class: 'muted', text: open
        ? `${m.from} asks the orchestrator to run ${m.ask.length === 1 ? 'this command' : 'these commands'} in its folder. Nothing runs unless you allow it:`
        : `${m.from} asked to run:` }),
      m.ask.map((line) => h('pre', {}, h('code', { text: line }))),
      open ? h('div', { class: 'row' },
        h('button', { onclick: post(true, false), title: 'Run it once, then give the output to the agent' }, 'Run it'),
        h('button', { class: 'secondary', onclick: post(true, true),
          title: 'Run it now, and run the same command again without asking whenever this agent asks for it in this run' },
        'Always run it in this run'),
        h('button', { class: 'secondary', onclick: post(false, false), title: 'The agent is told to go on without it' }, "Don't run it"))
        : h('div', { class: 'muted', text: said }));
  }

  function message(m) {
    const kind = m.from === 'system' ? 'system' : m.from === 'human' ? 'human' : 'agent';
    const who = m.from === 'system' ? 'orchestrator' : m.from;
    const withOptions = m.status === 'choose' && Array.isArray(m.options); // the cards below say the rest
    return h('article', { class: `msg ${kind} status-${m.status}${m.invalid ? ' invalid' : ''}`, color: seatColor(m.from) },
      h('div', { class: 'head' },
        h('span', { class: 'who', text: who }),
        m.model ? h('span', { class: 'model muted', title: `Written by ${m.model}`, text: m.modelText || m.model }) : null,
        h('span', { class: 'arrow', text: '→' }),
        h('span', { class: 'to', text: Array.isArray(m.to) ? (m.to.join(', ') || 'nobody') : (m.to || '?') }),
        m.outcome ? h('span', { class: 'pill outcome', text: m.outcome }) : null,
        Array.isArray(m.ask) ? h('span', { class: 'pill ask', text: 'asks to run' })
          : m.status !== 'continue' ? h('span', { class: `pill ${m.status}`, text: m.status === 'choose' ? 'your choice' : m.status }) : null,
        m.branch ? h('span', { class: 'branch muted', title: 'Worked in its own copy of the folder', text: `branch ${m.branch}` }) : null,
        m.invalid ? h('span', { class: 'pill stuck', text: 'not valid JSON' }) : null,
        h('span', { class: 'when muted', text: `#${m.id} ${time(m.ts)}` })),
      h('div', { class: 'body' }, m.id === 1 && kind === 'human' ? h('div', { class: 'text', text: m.content })
        : withOptions ? h('div', { class: 'text', text: String(m.content || '').split('\n')[0] }) : formatted(m.content)),
      withOptions ? choices(m) : null,
      Array.isArray(m.ask) ? askCard(m) : null);
  }

  function composer() {
    const seats = data.run.team.map((s) => s.name);
    const agents = data.messages.filter((m) => seats.includes(m.from));
    const stuck = (data.run.waiting || []).filter((w) => w.kind === 'stuck').map((w) => w.node);
    const defaultTo = stuck.length && seats.includes(stuck[0]) ? stuck[0]
      : saved.to && seats.includes(saved.to) ? saved.to : agents.length ? agents[agents.length - 1].from : seats[0];
    const select = h('select', { id: 'to', 'aria-label': 'Send to' }, seats.map((n) => h('option', { value: n, selected: n === defaultTo }, n)));
    const box = h('textarea', { id: 'text', rows: '2', placeholder: data.run.finished
      ? 'Ask for more; sending reopens the run (Ctrl+Enter)'
      : 'Message the team; sending resumes the run if it is paused (Ctrl+Enter)' });
    box.value = saved.draft || '';
    const send = () => {
      const text = box.value.trim();
      if (!text || sending) return;
      sending = true;
      button.disabled = true;
      vscode.postMessage({ type: 'send', to: select.value, text });
    };
    box.addEventListener('input', () => { saved.draft = box.value; vscode.setState(saved); });
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });
    select.addEventListener('change', () => { saved.to = select.value; vscode.setState(saved); });
    const button = h('button', { onclick: send, disabled: sending }, 'Send');
    return h('footer', {}, h('div', { class: 'row' }, h('label', { for: 'to', text: 'To' }), select), box, h('div', { class: 'row end' },
      h('span', { id: 'error', class: 'error' }), button));
  }

  function render() {
    const list = document.querySelector('main');
    const nearBottom = !list || list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    const focused = document.activeElement && document.activeElement.id;
    const caret = focused === 'text' ? document.getElementById('text').selectionStart : null;
    app.replaceChildren(header(), h('main', {}, data.messages.map(message),
      data.state.key === 'working' ? h('div', { class: 'typing muted' }, h('span', { class: 'dot' }), `${data.state.text}…`) : null),
    composer());
    const main = document.querySelector('main');
    if (nearBottom) main.scrollTop = main.scrollHeight;
    if (focused) {
      const el = document.getElementById(focused);
      if (el) {
        el.focus();
        if (caret !== null) el.setSelectionRange(caret, caret);
      }
    }
  }

  window.addEventListener('message', (event) => {
    const m = event.data;
    if (m.type === 'update') {
      data = m;
      render();
    } else if (m.type === 'sent') {
      sending = false;
      saved.draft = '';
      vscode.setState(saved);
      const box = document.getElementById('text');
      if (box) box.value = '';
      const button = document.querySelector('footer button');
      if (button) button.disabled = false;
    } else if (m.type === 'error') {
      sending = false;
      const button = document.querySelector('footer button');
      if (button) button.disabled = false;
      const err = document.getElementById('error');
      if (err) err.textContent = m.text;
    }
  });
  vscode.postMessage({ type: 'ready' });
}());

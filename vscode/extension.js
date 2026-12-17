'use strict';
// Legion of Agents for VS Code: a front end for the legion CLI. The CLI does the work (creating runs, the watcher,
// saving the team); this extension asks the questions, runs the watcher in a terminal, and shows the chat.

const vscode = require('vscode');
const cp = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const lib = require('./lib');

const STATE_ICON = { ready: '$(pass-filled)', missing: '$(error)', 'signed-out': '$(warning)', off: '$(warning)',
  'no-key': '$(key)', manual: '$(settings-gear)' };
const STATE_TEXT = { ready: 'ready', missing: 'not installed', 'signed-out': 'not signed in', off: 'not running',
  'no-key': 'no key', manual: 'set up by hand' };
const SIGN_IN = { claude: 'claude auth login', codex: 'codex login', gemini: 'agy', copilot: 'copilot login' };
const WEB_PAGE = { claude: 'https://github.com/anthropics/claude-code', codex: 'https://github.com/openai/codex',
  gemini: 'https://antigravity.google', copilot: 'https://github.com/github/copilot-cli', ollama: 'https://ollama.com/download', openrouter: 'https://openrouter.ai' };
const NEEDS_MODEL = ['ollama', 'openrouter'];
const ROLES = [
  { role: 'planner', detail: 'Turns the goal into a short plan and checks the work against it' },
  { role: 'builder', detail: 'Writes and changes the code, and runs it' },
  { role: 'reviewer', detail: "Checks the builder's work and sends back what is wrong" },
];

class Cancelled extends Error {}

let ctx;
let output;
let runsProvider;
let cliPromise = null;
let providerCache = null;
const watchers = new Map(); // run id -> { proc, terminal, exited }
const panels = new Map(); // run id -> ChatPanel
const graphEditors = new Map(); // graph file URI (as text) -> { document, panel, receive, problems }
const modelCache = new Map(); // provider -> { time, models }
const toolOffers = []; // runs whose finish asked about deleting tools (for the tests)

/** The user's GitHub sign-in through VS Code's own GitHub account support: { token, account }. Only the "gist"
 * permission is asked for. create: ask the user to sign in when they are not. The tests replace this. */
let githubSession = async (create) => {
  const s = await vscode.authentication.getSession('github', ['gist'], create ? { createIfNone: true } : { silent: true });
  if (!s) {
    if (create) throw new Cancelled();
    return null;
  }
  return { token: s.accessToken, account: s.account.label };
};

// ---------------------------------------------------------------- running the CLI

function firstFolder() {
  const folders = vscode.workspace.workspaceFolders;
  return folders && folders.length ? folders[0].uri.fsPath : null;
}

function cliEnv(extra) {
  return Object.assign({}, process.env, { PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' }, extra || {});
}

/** opts.input goes to the CLI's stdin (keys travel this way, never on the command line); opts.env adds variables. */
function execCli(cmd, args, opts = {}) {
  return new Promise((resolve) => {
    const child = cp.execFile(cmd[0], [...cmd.slice(1), ...args],
      { cwd: opts.cwd || firstFolder() || os.homedir(), env: cliEnv(opts.env), windowsHide: true, maxBuffer: 64 << 20,
        timeout: opts.timeout || 0, encoding: 'utf8' },
      (err, stdout, stderr) => resolve({ ok: !err, err, stdout: stdout || '', stderr: stderr || '' }));
    if (opts.input !== undefined && child.stdin) child.stdin.end(opts.input);
  });
}

/** The command that runs the CLI ([exe, ...args]), or null. Found once, then remembered. */
async function findCli() {
  if (!cliPromise) {
    cliPromise = (async () => {
      const setting = vscode.workspace.getConfiguration('legion').get('command');
      for (const cand of lib.cliCandidates(setting, process.platform)) {
        const r = await execCli(cand, ['--version'], { timeout: 30000 });
        if (r.ok && r.stdout.trim().startsWith('legion ')) return cand;
      }
      return null;
    })();
  }
  const found = await cliPromise;
  if (!found) cliPromise = null; // look again next time, after the user installs it
  return found;
}

/** Run the CLI without bothering the user: null when it is not installed or fails. For background checks. */
async function cliQuiet(args, opts = {}) {
  const cmd = await findCli();
  if (!cmd) return null;
  const r = await execCli(cmd, args, opts);
  if (!r.ok) return { error: (r.stderr || r.stdout || String(r.err)).trim().split(/\r?\n/).pop() };
  try {
    return opts.json ? JSON.parse(r.stdout) : r.stdout;
  } catch (e) {
    return { error: 'the CLI printed something that is not JSON' };
  }
}

async function requireCli() {
  const cmd = await findCli();
  if (cmd) return cmd;
  const choice = await vscode.window.showErrorMessage(
    'Legion: the legion command-line tool was not found. Install it (pip install . in the Legion of Agents folder), '
    + 'or tell the extension how to run it in the "legion.command" setting.', 'Open Settings');
  if (choice) vscode.commands.executeCommand('workbench.action.openSettings', 'legion.command');
  throw new Cancelled();
}

/** Run `legion <args>`; return its output (parsed when json). Throws with the CLI's own error message. */
async function cli(args, opts = {}) {
  const cmd = await requireCli();
  const r = await execCli(cmd, args, opts);
  output.appendLine(`$ legion ${args.map((a) => (/\s/.test(a) ? JSON.stringify(a) : a)).join(' ')}`);
  if (!r.ok) {
    output.appendLine(r.stdout + r.stderr);
    const lines = (r.stderr || r.stdout || String(r.err)).trim().split(/\r?\n/);
    throw new Error(lines[lines.length - 1] || `legion ${args[0]} failed`);
  }
  return opts.json ? JSON.parse(r.stdout) : r.stdout;
}

/** Wrap a command so a cancelled prompt is silent and any other error shows once. */
function command(fn) {
  return async (...args) => {
    try {
      return await fn(...args);
    } catch (e) {
      if (!(e instanceof Cancelled)) vscode.window.showErrorMessage(`Legion: ${e.message}`);
      return undefined;
    }
  };
}

async function pick(items, options) {
  const choice = await vscode.window.showQuickPick(items, Object.assign({ ignoreFocusOut: true }, options));
  if (!choice) throw new Cancelled();
  return choice;
}

async function ask(options) {
  const answer = await vscode.window.showInputBox(Object.assign({ ignoreFocusOut: true }, options));
  if (answer === undefined) throw new Cancelled();
  return answer;
}

function withProgress(title, task) {
  return vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title }, task);
}

async function providerStatus(force) {
  if (force || !providerCache || Date.now() - providerCache.time > 5 * 60 * 1000) {
    const data = await withProgress('Legion: checking which models are installed and signed in…',
      () => cli(['providers', '--json'], { json: true }));
    providerCache = { time: Date.now(), data };
  }
  return providerCache.data;
}

/** A webview page that loads media/<name>.css and media/<name>.js, and nothing else. */
function webviewPage(webview, media, name, title) {
  const nonce = crypto.randomBytes(16).toString('base64');
  const css = webview.asWebviewUri(vscode.Uri.joinPath(media, `${name}.css`));
  const js = webview.asWebviewUri(vscode.Uri.joinPath(media, `${name}.js`));
  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource}; img-src ${webview.cspSource}; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="${css}"><title>${title}</title></head>
<body><div id="app"></div><script nonce="${nonce}" src="${js}"></script></body></html>`;
}

// ---------------------------------------------------------------- choosing a team

async function chooseSeats() {
  const status = await providerStatus();
  const keys = Object.keys(status).filter((k) => k !== 'openai-compatible'); // needs base_url: config file only
  const ready = keys.filter((k) => status[k].state === 'ready');
  const count = await pick([2, 3, 4, 5, 6, 7, 8].map((n) => ({ label: String(n), description: lib.defaultRoles(n).join(', '), n })),
    { title: 'Legion: how many models should work together?', placeHolder: 'Each model gets a seat with a role' });
  const roles = lib.defaultRoles(count.n);
  const seats = [];
  for (let i = 0; i < count.n; i++) {
    const title = `Legion: seat ${i + 1} of ${count.n}`;
    const suggested = lib.suggestProvider(roles[i], ready, seats.map((s) => s.provider));
    const order = [suggested, ...keys.filter((k) => k !== suggested)];
    const provider = (await pick(order.map((k) => ({
      label: `${STATE_ICON[status[k].state] || ''} ${k}`,
      description: `${k === suggested ? 'suggested · ' : ''}${STATE_TEXT[status[k].state] || status[k].state}`,
      detail: status[k].state === 'ready' ? `${status[k].label}. ${status[k].detail}` : `${status[k].label}. ${status[k].setup}`,
      key: k,
    })), { title, placeHolder: `Which LLM sits in seat ${i + 1}? (suggested role: ${roles[i]})`, matchOnDetail: true })).key;
    if (status[provider].state !== 'ready') {
      vscode.window.showWarningMessage(`Legion: ${provider} is ${STATE_TEXT[status[provider].state]}. ${status[provider].setup}`);
    }
    const model = await chooseModel(provider, title);
    const roleItems = [...ROLES].sort((a, b) => (a.role === roles[i] ? -1 : b.role === roles[i] ? 1 : 0))
      .map((r) => ({ label: r.role, description: r.role === roles[i] ? 'suggested' : '', detail: r.detail, role: r.role }));
    roleItems.push({ label: '$(edit) Describe a role…', detail: 'For example a security auditor, a tester, a critic', custom: true });
    const rolePick = await pick(roleItems, { title, placeHolder: `What does ${provider} do in this team?` });
    const role = rolePick.custom
      ? (await ask({ title, prompt: 'Describe the role. Start with a short title, then a colon.',
        placeHolder: 'Security auditor: looks for injection bugs and unsafe input handling',
        validateInput: (v) => (!v.trim() ? 'Describe the role' : v.includes('@') ? 'The role cannot contain @' : null) })).trim()
      : rolePick.role;
    const taken = seats.map((s) => s.name);
    const name = (await ask({ title, prompt: 'Its name in the chat', value: lib.uniqueName(provider, taken),
      validateInput: (v) => lib.seatNameError(v.trim(), taken) })).trim();
    seats.push({ name, provider, model, role });
  }
  return seats;
}

async function chooseModel(provider, title) {
  const models = await withProgress(`Legion: listing ${provider} models…`,
    () => cli(['models', provider, '--json'], { json: true }));
  const needsModel = NEEDS_MODEL.includes(provider);
  const items = [];
  if (!needsModel) items.push({ label: '$(star-empty) Default model', description: `whatever ${provider} uses by default`, model: null });
  for (const m of models) items.push({ label: m.id, description: m.description, model: m.id });
  items.push({ label: '$(edit) Type a model id…', custom: true });
  const choice = await pick(items, { title, placeHolder: `Which ${provider} model?`, matchOnDescription: true });
  if (!choice.custom) return choice.model;
  const typed = await ask({ title, prompt: `${provider} model id`,
    validateInput: (v) => (!v.trim() && needsModel ? 'This provider needs a model' : /[\s@]/.test(v.trim()) ? 'No spaces or @' : null) });
  return typed.trim() || null;
}

function seatFlags(seats) {
  const flags = [];
  for (const s of seats || []) flags.push('--seat', typeof s === 'string' ? s : lib.seatSpec(s));
  return flags;
}

// ---------------------------------------------------------------- commands

async function setupCommand(args = {}) {
  const seats = args.seats || await chooseSeats();
  let config = args.config;
  if (!config) {
    const folder = firstFolder();
    const items = [{ label: '$(home) For all projects', description: path.join(lib.legionHome(), 'config.json'),
      file: path.join(lib.legionHome(), 'config.json') }];
    if (folder) {
      items.push({ label: '$(folder) For this project only', description: path.join(folder, 'legion.json'),
        detail: 'Runs started from this folder use it instead', file: path.join(folder, 'legion.json') });
    }
    config = (await pick(items, { title: 'Legion: save the team where?' })).file;
  }
  const data = await cli(['setup', '--json', ...seatFlags(seats), '--config', config], { json: true });
  vscode.window.showInformationMessage(`Legion: team saved: ${data.seats.map((s) => s.name).join(', ')}.`);
  return data;
}

async function confirmFolder(dir) {
  const confirmed = ctx.globalState.get('confirmedFolders', []);
  if (confirmed.includes(dir)) return;
  const answer = await vscode.window.showWarningMessage(
    `The agents will create, change and delete files in ${dir} without asking you first. `
    + 'Commit or back up your work before you start.', { modal: true }, 'Continue', "Continue, and don't ask again for this folder");
  if (!answer) throw new Cancelled();
  if (answer !== 'Continue') await ctx.globalState.update('confirmedFolders', [...confirmed, dir]);
}

/** Ready-made teams first, then the patterns to build on. Returns a name for the CLI (a team's has its level), or
 *  null for the first item, when one is given. */
async function pickTemplate(title, first) {
  const list = await cli(['graph', 'templates', '--json'], { json: true });
  const heading = (label) => ({ label, kind: vscode.QuickPickItemKind.Separator });
  const choice = await pick([
    ...(first ? [first] : []),
    heading('Ready-made teams'),
    ...list.filter((t) => t.team).map((t) => ({ label: `$(organization) ${t.title}`, team: t, name: t.name, detail: t.description,
      description: `${t.agents.length} agents: ${t.agents.map((a) => a.id).join(', ')}` })),
    heading('Patterns to build on'),
    ...list.filter((t) => !t.team).map((t) => ({ label: `$(type-hierarchy) ${t.name}`, detail: t.description, name: t.name })),
  ], { title, matchOnDescription: true, matchOnDetail: true });
  if (!choice.team) return choice.name || null;
  const level = await pick(Object.keys(choice.team.levels).map((l) => ({ label: choice.team.levels[l], level: l,
    detail: lib.teamModels(choice.team.agents, l) })), { title: `Legion: ${choice.team.title}`, placeHolder: 'Which models?' });
  return `${choice.team.name}:${level.level}`;
}

/** args (all optional, for tests and other extensions): goal, seats, useSavedTeam, graph (a graph file or a
 *  template name), workspace (null = new folder), check, maxTurns */
async function startCommand(args = {}) {
  const goal = args.goal || (await ask({ title: 'Legion: new run', prompt: 'What should the models do?',
    placeHolder: 'For example: add input validation to the signup form, with tests',
    validateInput: (v) => (v.trim() ? null : 'Describe the goal') })).trim();

  let seats = args.seats || null;
  let graph = args.graph || null;
  if (!seats && !graph && !args.useSavedTeam) {
    const team = await cli(['team', '--json'], { json: true });
    const files = await vscode.workspace.findFiles('**/*.legion.json', '**/node_modules/**', 30);
    const items = [];
    if (team.seats.length) {
      items.push({ label: '$(organization) The saved team', saved: true,
        description: team.seats.map((s) => (s.model ? `${s.name} (${s.model})` : s.name)).join(', ') });
    }
    items.push({ label: '$(add) Choose the models for this run…', choose: true });
    for (const f of files) {
      items.push({ label: `$(type-hierarchy) ${path.basename(f.fsPath)}`, description: vscode.workspace.asRelativePath(f),
        detail: 'A graph you drew', graph: f.fsPath });
    }
    items.push({ label: '$(type-hierarchy) A ready-made team or graph…', builtin: true,
      detail: 'Teams for software, mobile, AI apps, machine learning, data, DevOps, security and research' });
    const choice = await pick(items, { title: 'Legion: which models, and how they work together?' });
    if (choice.graph) graph = choice.graph;
    else if (choice.builtin) graph = await pickTemplate('Legion: which graph?');
    else if (choice.choose) {
      seats = await chooseSeats();
      if (!team.seats.length) {
        const save = await vscode.window.showInformationMessage('Legion: save this team for later runs?', 'Save', 'Not now');
        if (save === 'Save') await setupCommand({ seats, config: path.join(lib.legionHome(), 'config.json') });
      }
    }
  }

  let workspace = args.workspace;
  if (workspace === undefined) {
    const items = (vscode.workspace.workspaceFolders || []).map((f) => ({
      label: `$(folder) ${f.name}`, description: f.uri.fsPath, dir: f.uri.fsPath,
      detail: 'The agents change files in this folder without asking. Commit your work first.' }));
    items.push({ label: '$(new-folder) A new empty folder', description: `inside ${lib.runsDir()}`, dir: null });
    workspace = (await pick(items, { title: 'Legion: where should the agents work?' })).dir;
    if (workspace) await confirmFolder(workspace);
  }

  if (graph) return startGraphRun(goal, graph, workspace, args.maxTurns);

  const check = args.check !== undefined ? args.check : (await ask({ title: 'Legion: new run',
    prompt: 'A command that must pass before the run counts as done (optional, but recommended)',
    placeHolder: 'For example: python -m pytest -q   or   npm test', value: ctx.workspaceState.get('lastCheck', '') })).trim();
  if (args.check === undefined) await ctx.workspaceState.update('lastCheck', check);

  const flags = ['new', '--json', ...seatFlags(seats)];
  if (check) flags.push('--check', check);
  if (workspace) flags.push('--workspace', workspace);
  if (args.maxTurns) flags.push('--max-turns', String(args.maxTurns));
  flags.push('--', goal); // a goal may start with "-"
  const info = await cli(flags, { json: true });
  await startUnlessHeld(info);
  return info.id;
}

/** Asks before a run with notes (a paid model, for now) starts. Replaceable for the integration tests. */
let confirmRun = async (notes) => (await vscode.window.showWarningMessage('Legion: start this run?',
  { modal: true, detail: notes.join('\n\n') }, 'Start')) === 'Start';

/** Starts the new run's watcher, unless the CLI noted something you decline. Nothing is spent before the watcher. */
async function startUnlessHeld(info) {
  ChatPanel.show(info.path);
  if (info.notes && info.notes.length && !(await confirmRun(info.notes))) {
    runsProvider.refresh();
    vscode.window.showInformationMessage('Legion: the run is created but not started. Resume in its chat panel starts it.');
    return;
  }
  await startWatcher(info.path);
  runsProvider.refresh();
}

async function startGraphRun(goal, graph, workspace, maxTurns) {
  const flags = ['new', '--json', '--graph', graph];
  if (workspace) flags.push('--workspace', workspace);
  if (maxTurns) flags.push('--max-turns', String(maxTurns));
  flags.push('--', goal);
  const info = await withProgress('Legion: starting the run (and downloading the agents\' tools, if any)…',
    () => cli(flags, { json: true }));
  await startUnlessHeld(info);
  return info.id;
}

function emptyGraph(name) {
  return `${JSON.stringify({ legion_graph: 1, name, description: '', settings: { max_turns: 20, max_parallel: 3 },
    nodes: [{ id: 'human', type: 'human', x: 40, y: 160 }, { id: 'output', type: 'output', x: 620, y: 160 }],
    edges: [] }, null, 2)}\n`;
}

/** args (optional): template (a built-in graph's name, such as software-team:saver; null for an empty graph), file */
async function newGraphCommand(args = {}) {
  let template = args.template;
  if (template === undefined) {
    template = await pickTemplate('Legion: new graph',
      { label: '$(add) Empty graph', detail: 'Just you and an output: add your own agents and arrows', name: null });
  }
  let file = args.file;
  if (!file) {
    const suggested = `${(template || 'my-graph').split(':')[0]}.legion.json`;
    const folder = firstFolder();
    if (folder) {
      const name = (await ask({ title: 'Legion: new graph', prompt: `File name, in ${folder}`, value: suggested,
        validateInput: (v) => (!/\.legion\.json$/.test(v.trim()) ? 'End the name with .legion.json, so it opens in the graph editor'
          : fs.existsSync(path.join(folder, v.trim())) ? 'A file with that name already exists' : null) })).trim();
      file = path.join(folder, name);
    } else {
      const uri = await vscode.window.showSaveDialog({ defaultUri: vscode.Uri.file(path.join(os.homedir(), suggested)),
        filters: { 'Legion graph': ['json'] }, title: 'Legion: save the new graph' });
      if (!uri) throw new Cancelled();
      file = uri.fsPath.endsWith('.legion.json') ? uri.fsPath : uri.fsPath.replace(/(\.json)?$/, '.legion.json');
    }
  }
  let notes = [];
  if (template) {
    notes = (await withProgress('Legion: choosing models this computer can use…',
      () => cli(['graph', 'new', template, '-o', file, '--force', '--json'], { json: true }))).notes;
  } else fs.writeFileSync(file, emptyGraph(path.basename(file).replace(/\.legion\.json$/, '')));
  await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(file), 'legion.graphEditor');
  if (notes.length) vscode.window.showInformationMessage(`Legion: some models were replaced. ${notes.join('. ')}.`);
  return file;
}

async function providersCommand() {
  const status = await providerStatus(true);
  const choice = await pick(Object.keys(status).map((k) => ({
    label: `${STATE_ICON[status[k].state] || ''} ${k}`,
    description: (STATE_TEXT[status[k].state] || status[k].state)
      + (status[k].default_model ? ` · default model: ${lib.modelLabel(status[k].default_model)}` : ''),
    detail: status[k].state === 'ready' ? status[k].detail : status[k].setup, key: k })),
  { title: 'Legion: providers (choose one that is not ready to set it up)' });
  const k = choice.key;
  const st = status[k].state;
  if (st === 'ready') return;
  if (st === 'no-key' && k === 'openrouter') {
    const c = await vscode.window.showInformationMessage('Legion: OpenRouter needs a key; a free one is enough.',
      'Paste My Key', 'Get a Free Key');
    if (c === 'Get a Free Key') await vscode.env.openExternal(vscode.Uri.parse('https://openrouter.ai/keys'));
    if (c) await saveKeyCommand({ name: 'openrouter' });
    return;
  }
  if (st === 'signed-out' && SIGN_IN[k]) {
    const terminal = vscode.window.createTerminal({ name: `Sign in: ${k}` });
    terminal.show();
    terminal.sendText(SIGN_IN[k]);
    vscode.window.showInformationMessage(`Legion: finish signing in to ${k} in the terminal, then check again.`);
  } else if (WEB_PAGE[k]) {
    const open = await vscode.window.showInformationMessage(`Legion: ${status[k].setup}`, 'Open Website');
    if (open) vscode.env.openExternal(vscode.Uri.parse(WEB_PAGE[k]));
  } else {
    vscode.window.showInformationMessage(`Legion: ${status[k].setup}`);
  }
}

/** A run from a command argument: a run id, a run object from the sidebar, or ask. */
async function resolveRun(arg, placeHolder) {
  if (arg && typeof arg === 'object' && arg.path) return lib.readRun(arg.path);
  if (typeof arg === 'string') {
    const dir = path.isAbsolute(arg) ? arg : path.join(lib.runsDir(), arg);
    if (fs.existsSync(path.join(dir, 'chat.jsonl'))) return lib.readRun(dir);
    throw new Error(`no run ${arg}`);
  }
  const runs = lib.listRuns();
  if (!runs.length) throw new Error('there are no runs yet');
  return (await pick(runs.map((r) => ({ label: lib.shorten(r.goal, 70), description: lib.runState(r, watchers.has(r.id)).text,
    detail: r.id, run: r })), { placeHolder })).run;
}

async function sayCommand(args = {}) {
  const run = await resolveRun(args.run, 'Send a message to which run?');
  const seats = run.team.map((s) => s.name);
  const to = args.to || (await pick(seats.map((n) => ({ label: n })), { placeHolder: 'Who is the message for?' })).label;
  const text = args.text || await ask({ prompt: `Message to ${to}`, validateInput: (v) => (v.trim() ? null : 'Write a message') });
  await cli(['say', '--run', run.path, '--to', to, '--', text]);
  if (!watchers.has(run.id)) await startWatcher(run.path);
  return true;
}

async function openRunFolder(arg) {
  const run = await resolveRun(arg, 'Open the folder of which run?');
  return openFolder(run.workspace);
}

async function openFolder(dir) {
  const uri = vscode.Uri.file(dir);
  if ((vscode.workspace.workspaceFolders || []).some((f) => lib.isInside(dir, f.uri.fsPath))) {
    await vscode.commands.executeCommand('revealInExplorer', uri);
    return;
  }
  const choice = await pick([
    { label: '$(empty-window) Open in a new window', action: 'window' },
    { label: '$(add) Add to this workspace', action: 'add' },
    { label: '$(file-directory) Show in the file manager', action: 'os' },
  ], { placeHolder: dir });
  if (choice.action === 'window') vscode.commands.executeCommand('vscode.openFolder', uri, { forceNewWindow: true });
  if (choice.action === 'add') vscode.workspace.updateWorkspaceFolders((vscode.workspace.workspaceFolders || []).length, 0, { uri });
  if (choice.action === 'os') vscode.commands.executeCommand('revealFileInOS', uri);
}

// ---------------------------------------------------------------- the watcher, in a terminal

function killTree(proc) {
  if (!proc || proc.exitCode !== null || proc.signalCode) return;
  if (process.platform === 'win32') {
    // The watcher may be running an agent CLI; stop that too.
    cp.execFile('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { windowsHide: true }, () => {});
  } else {
    try {
      process.kill(-proc.pid, 'SIGINT'); // the whole group; the watcher saves its state and stops its agent
    } catch (e) {
      proc.kill('SIGINT');
    }
    setTimeout(() => { try { process.kill(-proc.pid, 'SIGKILL'); } catch (e) { /* gone */ } }, 5000);
  }
}

function watchersChanged(id) {
  runsProvider.refresh();
  const panel = panels.get(id);
  if (panel) panel.update(true);
}

async function startWatcher(runPath) {
  const id = path.basename(runPath);
  const existing = watchers.get(id);
  if (existing && !existing.exited) {
    existing.terminal.show(true);
    return existing;
  }
  const cmd = await requireCli();
  const run = lib.readRun(runPath);
  const write = new vscode.EventEmitter();
  const close = new vscode.EventEmitter();
  const entry = { proc: null, terminal: null, exited: false };
  const pty = {
    onDidWrite: write.event,
    onDidClose: close.event,
    open: () => {
      write.fire(lib.toTerminal(`Legion watcher for: ${lib.shorten(run.goal, 100)}\nFolder: ${run.workspace}\nCtrl+C stops it; Resume in the chat starts it again.\n\n`));
      const proc = cp.spawn(cmd[0], [...cmd.slice(1), 'watch', runPath], {
        cwd: fs.existsSync(run.workspace) ? run.workspace : os.homedir(),
        env: cliEnv({ FORCE_COLOR: '1' }), windowsHide: true, detached: process.platform !== 'win32' });
      entry.proc = proc;
      proc.stdout.setEncoding('utf8');
      proc.stderr.setEncoding('utf8');
      proc.stdout.on('data', (d) => write.fire(lib.toTerminal(d)));
      proc.stderr.on('data', (d) => write.fire(lib.toTerminal(`\x1b[31m${d}\x1b[0m`)));
      const finish = (how) => {
        if (entry.exited) return;
        entry.exited = true;
        if (watchers.get(id) === entry) watchers.delete(id);
        write.fire(lib.toTerminal(`\n\x1b[2m[the watcher ${how}; press any key to close this terminal]\x1b[0m\n`));
        watchersChanged(id);
      };
      proc.on('error', (e) => finish(`could not start: ${e.message}`));
      proc.on('exit', (code) => {
        finish(code === 0 ? 'finished' : code === null ? 'was stopped' : `stopped (exit ${code})`);
        if (code !== 0) return;
        // A message sent while this watcher was ending found it still running, so nobody started a new one.
        const pending = lib.unansweredMessage(runPath);
        if (pending && pending !== entry.restartedFor) {
          startWatcher(runPath).then((next) => { if (next) next.restartedFor = pending; }, () => {});
          return;
        }
        offerToolCleanup(runPath);
      });
      watchersChanged(id);
    },
    close: () => killTree(entry.proc),
    handleInput: (data) => {
      if (entry.exited) close.fire();
      else if (data === '\x03') killTree(entry.proc);
    },
  };
  entry.terminal = vscode.window.createTerminal({ name: `Legion: ${lib.shorten(run.goal, 28)}`, pty,
    iconPath: new vscode.ThemeIcon('organization') });
  watchers.set(id, entry);
  entry.terminal.show(true);
  return entry;
}

/** A run finished: ask whether to delete the tools it downloaded. Nothing is deleted without a yes. */
async function offerToolCleanup(runPath) {
  const run = lib.readRun(runPath);
  const size = lib.dirSize(path.join(runPath, 'tools'));
  if (!run.finished || !size) return;
  toolOffers.push(run.id);
  const answer = await vscode.window.showInformationMessage(
    `Legion: "${lib.shorten(run.goal, 50)}" finished. Delete the tools downloaded for it (${lib.humanSize(size)})?`,
    'Delete', 'Keep');
  if (answer === 'Delete') await command(cleanToolsCommand)({ run: run.id, yes: true });
}

/** args (optional): run (id or folder), yes (the user already said yes). Otherwise it asks first. */
async function cleanToolsCommand(args = {}) {
  let run;
  if (args.run) run = await resolveRun(args.run);
  else {
    const held = await cli(['tools', '--json'], { json: true });
    if (!held.length) {
      vscode.window.showInformationMessage('Legion: no run holds downloaded tools.');
      return false;
    }
    run = lib.readRun((await pick(held.map((r) => ({ label: lib.shorten(r.goal, 60),
      description: `${r.size} · ${r.finished ? 'finished' : 'not finished'}`, detail: r.tools.join(', '), path: r.path })),
    { title: 'Legion: delete which run\'s downloaded tools?' })).path);
  }
  const size = lib.dirSize(path.join(run.path, 'tools'));
  if (!size) return false;
  if (!args.yes) {
    const working = watchers.has(run.id) && !run.finished;
    const answer = await vscode.window.showWarningMessage(
      `Delete the tools downloaded for "${lib.shorten(run.goal, 50)}" (${lib.humanSize(size)})?`,
      { modal: true, detail: working ? 'The run is still going: an agent that needs them downloads them again.'
        : 'If you reopen the run, they are downloaded again.' }, 'Delete');
    if (answer !== 'Delete') return false;
  }
  const result = await cli(['tools', 'clean', run.path, '--yes', '--json'], { json: true });
  vscode.window.showInformationMessage(`Legion: deleted the tools, ${lib.humanSize(result.freed)} freed.`);
  const panel = panels.get(run.id);
  if (panel) panel.update(true);
  return true;
}

async function stopCommand(arg) {
  const run = await resolveRun(arg, 'Stop which run?');
  const entry = watchers.get(run.id);
  if (!entry) {
    vscode.window.showInformationMessage('Legion: no watcher for that run is running in this window.');
    return false;
  }
  killTree(entry.proc);
  return true;
}

// ---------------------------------------------------------------- the sidebar

const RUN_ICONS = {
  finished: ['pass-filled', 'testing.iconPassed'], working: ['loading~spin'], watching: ['eye'],
  waiting: ['comment-unresolved', 'charts.yellow'], paused: ['debug-pause'],
};

class RunsProvider {
  constructor() {
    this.emitter = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.emitter.event;
  }

  refresh() {
    this.emitter.fire();
  }

  getChildren(element) {
    return element ? [] : lib.listRuns(lib.runsDir(), 50);
  }

  getTreeItem(run) {
    const st = lib.runState(run, watchers.has(run.id));
    const item = new vscode.TreeItem(lib.shorten(run.goal, 60), vscode.TreeItemCollapsibleState.None);
    item.id = run.id;
    item.description = `${st.text} · ${run.turns} turn${run.turns === 1 ? '' : 's'}`;
    const [icon, color] = RUN_ICONS[st.key];
    item.iconPath = new vscode.ThemeIcon(icon, color ? new vscode.ThemeColor(color) : undefined);
    const tip = new vscode.MarkdownString();
    tip.appendText(run.goal);
    tip.appendMarkdown('\n\n---\n\n');
    const who = run.team.map((s) => `${s.name} (${s.provider}, ${s.modelText || s.model || 'default model'})`).join(', ');
    tip.appendText(run.kind === 'graph' ? `Graph: ${run.graphName}\nAgents: ${who}\n` : `Team: ${who}\n`);
    tip.appendText(`Folder: ${run.workspace}\n${run.kind === 'graph' ? '' : `Check: ${run.checkCommand || 'none'}\n`}Run: ${run.id}`);
    item.tooltip = tip;
    item.contextValue = watchers.has(run.id) ? 'run.watching' : 'run.idle';
    item.command = { command: 'legion.openChat', title: 'Open Chat', arguments: [run.id] };
    return item;
  }
}

// ---------------------------------------------------------------- the chat panel

class ChatPanel {
  static show(runPath) {
    const id = path.basename(runPath);
    const open = panels.get(id);
    if (open) {
      open.panel.reveal();
      open.update(true);
      return open;
    }
    const panel = new ChatPanel(runPath);
    panels.set(id, panel);
    return panel;
  }

  constructor(runPath) {
    this.runPath = runPath;
    this.id = path.basename(runPath);
    this.signature = '';
    this.lastPayload = null;
    const media = vscode.Uri.joinPath(ctx.extensionUri, 'media');
    const run = lib.readRun(runPath);
    this.panel = vscode.window.createWebviewPanel('legion.chat', `Legion: ${lib.shorten(run.goal, 30)}`,
      vscode.ViewColumn.Active, { enableScripts: true, retainContextWhenHidden: true, localResourceRoots: [media] });
    this.panel.iconPath = vscode.Uri.joinPath(media, 'legion.svg');
    this.panel.webview.html = webviewPage(this.panel.webview, media, 'chat', 'Legion');
    this.timer = setInterval(() => this.update(false), 1000);
    this.panel.onDidDispose(() => {
      clearInterval(this.timer);
      if (panels.get(this.id) === this) panels.delete(this.id);
    });
    this.panel.webview.onDidReceiveMessage((m) => this.onMessage(m));
  }

  /** Send the run to the page when its files (or its watcher) changed. */
  update(force) {
    const watching = watchers.has(this.id);
    let sig = String(watching);
    for (const f of ['chat.jsonl', 'state.json', 'tools']) {
      try {
        const st = fs.statSync(path.join(this.runPath, f));
        sig += `|${st.mtimeMs}|${st.size}`;
      } catch (e) {
        sig += '|-';
      }
    }
    if (!force && sig === this.signature) return;
    this.signature = sig;
    const run = lib.readRun(this.runPath);
    const toolsSize = lib.dirSize(path.join(this.runPath, 'tools'));
    const payload = { type: 'update', run: Object.assign({}, run, { messages: undefined }), messages: run.messages,
      state: lib.runState(run, watching), watching, toolsSize, toolsText: toolsSize ? lib.humanSize(toolsSize) : '' };
    this.lastPayload = payload;
    this.panel.webview.postMessage(payload);
    runsProvider.refresh(); // the run changed, so its line in the sidebar may have too
  }

  async onMessage(m) {
    try {
      if (m.type === 'ready') this.update(true);
      else if (m.type === 'send') {
        await cli(['say', '--run', this.runPath, '--to', m.to, '--', m.text]);
        this.panel.webview.postMessage({ type: 'sent' });
        if (!watchers.has(this.id)) await startWatcher(this.runPath);
        this.update(true);
      } else if (m.type === 'ask') { // your answer to an agent that asked to have commands run
        await cli([m.allow ? 'allow' : 'deny', '--run', this.runPath, '--id', String(Number(m.id)),
          ...(m.allow && m.always ? ['--always'] : []), '--quiet']);
        if (!watchers.has(this.id)) await startWatcher(this.runPath);
        this.update(true);
      } else if (m.type === 'choose') {
        await cli(['choose', String(m.number), '--run', this.runPath, '--quiet']);
        if (!watchers.has(this.id)) await startWatcher(this.runPath);
        this.update(true);
      } else if (m.type === 'openBranch') {
        // Only folders of this run's branches: the page asks, the extension checks.
        if (typeof m.folder === 'string' && lib.isInside(m.folder, path.join(this.runPath, 'branches'))) await openFolder(m.folder);
      } else if (m.type === 'deleteTools') {
        await cleanToolsCommand({ run: this.id }); // asks first
      } else if (m.type === 'resume') await startWatcher(this.runPath);
      else if (m.type === 'stop') await stopCommand(this.id);
      else if (m.type === 'folder') await openRunFolder(this.id);
      else if (m.type === 'log') {
        const entry = watchers.get(this.id);
        if (entry) entry.terminal.show();
      }
    } catch (e) {
      if (!(e instanceof Cancelled)) this.panel.webview.postMessage({ type: 'error', text: e.message });
    }
  }
}

// ---------------------------------------------------------------- the graph editor

/** Problems with a graph's text, from `legion graph check` (the CLI is the one judge of what can run). */
async function checkGraph(text, base) {
  const file = path.join(os.tmpdir(), `legion-check-${crypto.randomBytes(6).toString('hex')}.json`);
  fs.writeFileSync(file, text);
  try {
    const result = await cliQuiet(['graph', 'check', '--json', file, ...(base ? ['--base', base] : [])], { json: true, timeout: 30000 });
    if (result === null) return { unavailable: 'Install the legion CLI to check the graph' };
    if (result.error) return { errors: [result.error.replace(file, 'the file')], warnings: [] };
    return result;
  } finally {
    fs.rm(file, { force: true }, () => {});
  }
}

/** A team's graph with the models of a level. Returns { text, notes }. */
async function switchLevel(text, level) {
  const file = path.join(os.tmpdir(), `legion-level-${crypto.randomBytes(6).toString('hex')}.json`);
  fs.writeFileSync(file, text);
  try {
    const result = await cli(['graph', 'level', '--json', file, level], { json: true });
    return { text: fs.readFileSync(file, 'utf8'), notes: result.notes };
  } finally {
    fs.rm(file, { force: true }, () => {});
  }
}

async function modelsFor(provider) {
  const hit = modelCache.get(provider);
  if (hit && Date.now() - hit.time < 10 * 60 * 1000) return hit.models;
  const list = await cliQuiet(['models', provider, '--json'], { json: true, timeout: 60000 });
  const models = Array.isArray(list) ? list : [];
  modelCache.set(provider, { time: Date.now(), models });
  return models;
}

class GraphEditor {
  resolveCustomTextEditor(document, panel) {
    const media = vscode.Uri.joinPath(ctx.extensionUri, 'media');
    panel.webview.options = { enableScripts: true, localResourceRoots: [media] };
    panel.webview.html = webviewPage(panel.webview, media, 'graph', 'Legion graph');
    const key = document.uri.toString();
    const entry = { document, panel, problems: null, receive: null };
    graphEditors.set(key, entry);
    let timer = null;
    let checking = 0;
    const post = (m) => panel.webview.postMessage(m);
    const sendDocument = () => post({ type: 'document', text: document.getText() });
    const check = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const n = ++checking;
        const problems = await checkGraph(document.getText(), path.dirname(document.uri.fsPath));
        if (n !== checking) return; // a newer check is on its way
        entry.problems = problems;
        post({ type: 'problems', problems });
      }, 300);
    };
    const changes = vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.uri.toString() !== document.uri.toString() || !e.contentChanges.length) return;
      sendDocument();
      check();
    });
    panel.onDidDispose(() => {
      changes.dispose();
      clearTimeout(timer);
      if (graphEditors.get(key) === entry) graphEditors.delete(key);
    });
    entry.receive = async (m) => {
      try {
        if (m.type === 'ready') {
          sendDocument();
          check();
          const defaults = lib.knownDefaults(); // the model each provider uses when a node sets none
          entry.defaults = Object.fromEntries(Object.entries(defaults).map(([p, id]) => [p, { id: String(id), label: lib.modelLabel(id) }]));
          post({ type: 'defaults', defaults: entry.defaults });
          sendServices(entry);
          const status = providerCache ? providerCache.data : await cliQuiet(['providers', '--json'], { json: true, timeout: 60000 });
          if (status && !status.error) {
            if (!providerCache) providerCache = { time: Date.now(), data: status };
            post({ type: 'providers', providers: status });
          }
        } else if (m.type === 'edit') {
          if (typeof m.text !== 'string' || m.text === document.getText()) return;
          const edit = new vscode.WorkspaceEdit();
          edit.replace(document.uri, new vscode.Range(0, 0, document.lineCount, 0), m.text);
          await vscode.workspace.applyEdit(edit);
        } else if (m.type === 'level') {
          let text = '';
          try {
            const before = document.getText();
            const changed = await switchLevel(before, String(m.level));
            if (document.getText() !== before) text = 'The graph changed meanwhile, so its models were left alone. Choose again.';
            else {
              const edit = new vscode.WorkspaceEdit();
              edit.replace(document.uri, new vscode.Range(0, 0, document.lineCount, 0), changed.text);
              await vscode.workspace.applyEdit(edit);
              text = changed.notes.length ? `Some models were replaced: ${changed.notes.join('. ')}.` : 'Models changed. Undo brings the old ones back.';
            }
          } finally {
            post({ type: 'level', text });
          }
        } else if (m.type === 'models') {
          post({ type: 'models', provider: m.provider, models: await modelsFor(String(m.provider)) });
        } else if (m.type === 'openLink') {
          const url = String(m.url || '').trim().replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, '');
          if (/^[A-Za-z0-9][\w.\/-]*$/.test(url)) await vscode.env.openExternal(vscode.Uri.parse(`https://github.com/${url}`));
        } else if (m.type === 'pickKnowledge') {
          // m.paths stands in for the dialog in the tests; either way only names go into the graph file.
          const dir = path.dirname(document.uri.fsPath);
          const picked = Array.isArray(m.paths) ? m.paths.map((p) => vscode.Uri.file(String(p)))
            : await vscode.window.showOpenDialog({ canSelectFiles: !m.folder, canSelectFolders: !!m.folder, canSelectMany: true,
              defaultUri: vscode.Uri.file(dir), openLabel: 'Add to the knowledge base',
              title: m.folder ? 'Folders whose text files every agent reads' : 'Files every agent reads' });
          if (picked && picked.length) {
            post({ type: 'knowledgePicked', node: String(m.node), files: picked.map((u) => lib.knowledgePath(dir, u.fsPath)) });
          }
        } else if (m.type === 'openKnowledge') {
          const name = String(m.path || '').replace(/^~(?=$|[\\/])/, os.homedir());
          const target = path.resolve(path.dirname(document.uri.fsPath), name);
          if (!fs.existsSync(target)) vscode.window.showWarningMessage(`Legion: there is no ${m.path} (paths are read from the graph file's folder).`);
          else if (fs.statSync(target).isDirectory()) await vscode.commands.executeCommand('revealInExplorer', vscode.Uri.file(target));
          else await vscode.window.showTextDocument(vscode.Uri.file(target), { preview: true, viewColumn: vscode.ViewColumn.Beside });
        } else if (m.type === 'openText') {
          await vscode.commands.executeCommand('vscode.openWith', document.uri, 'default');
        } else if (m.type === 'share') {
          await vscode.commands.executeCommand('legion.shareGraph', document.uri);
        } else if (m.type === 'saveKey') {
          await vscode.commands.executeCommand('legion.saveKey', m.name || m.service ? { name: m.name ? String(m.name) : undefined, service: !!m.service } : undefined);
        } else if (m.type === 'run') {
          if (document.isDirty) await document.save();
          await vscode.commands.executeCommand('legion.start', { graph: document.uri.fsPath });
        }
      } catch (e) {
        vscode.window.showErrorMessage(`Legion: ${e.message}`);
      }
    };
    panel.webview.onDidReceiveMessage(entry.receive);
  }
}


// ---------------------------------------------------------------- API keys and GitHub

const KEY_CHOICES = [
  { label: 'anthropic', description: 'for Claude seats that sign in with an API key', url: 'https://console.anthropic.com/settings/keys' },
  { label: 'openai', description: 'for Codex seats that sign in with an API key', url: 'https://platform.openai.com/api-keys' },
  { label: 'gemini', description: 'for Gemini seats that sign in with an API key', url: 'https://aistudio.google.com/apikey' },
  { label: 'openrouter', description: 'for OpenRouter seats (free models need only a free key)', url: 'https://openrouter.ai/keys' },
  { label: '$(add) Another key…', description: 'for an OpenAI-compatible server (Groq, Together, …)', other: true },
];

/** The services whose keys agents can be given: names, variables and whether a key is saved. Never a value. */
async function listServices() {
  const r = await cliQuiet(['auth', 'keys', '--json'], { json: true, timeout: 30000 });
  return r && Array.isArray(r.services) ? r.services : [];
}

async function sendServices(entry) {
  entry.services = await listServices();
  entry.panel.webview.postMessage({ type: 'services', services: entry.services });
}

/** Save the key of a service agents use. Some have two parts; a service Legion does not know needs its variable's name. */
async function saveServiceKey(arg, services) {
  let service = arg.name && services.find((s) => s.name === arg.name);
  let name = arg.name;
  let vars = arg.vars || (service && service.vars);
  if (!vars) {
    if (!name) {
      name = await vscode.window.showInputBox({ title: 'Legion: a name for the service', ignoreFocusOut: true, placeHolder: 'lambda-cloud',
        prompt: 'You tick this name on the agents that may use it.',
        validateInput: (v) => (lib.isKeyName(v.trim()) ? null : 'Use up to 32 lowercase letters, digits, - and _') });
      if (!name) throw new Cancelled();
      name = name.trim();
    }
    const typed = await vscode.window.showInputBox({ title: `Legion: the variable ${name} reads its key from`, ignoreFocusOut: true,
      placeHolder: 'LAMBDA_API_KEY', prompt: 'The environment variable named in the service\'s own docs. Separate two with a space.',
      validateInput: (v) => (lib.varNames(v) ? null : 'Use names such as LAMBDA_API_KEY') });
    if (!typed) throw new Cancelled();
    vars = lib.varNames(typed);
  }
  if (!lib.isKeyName(name)) throw new Error(`${name} is not a key name`);
  let values = arg.values; // only the tests pass them
  if (!values) {
    values = [];
    for (const [i, v] of vars.entries()) {
      const value = await vscode.window.showInputBox({ password: true, ignoreFocusOut: true,
        title: `Legion: ${service ? service.label : name}: ${v}${vars.length > 1 ? ` (${i + 1} of ${vars.length})` : ''}`,
        prompt: `Paste it. It is kept in your system's password store, never in a file you share.${service && service.url ? ` Create one at ${service.url}` : ''}`,
        validateInput: (x) => (!x.trim() ? 'Paste the key' : /\s/.test(x.trim()) ? 'A key has no spaces' : null) });
      if (!value) throw new Cancelled();
      values.push(value.trim());
    }
  }
  const r = await cli(['auth', 'set', name, '--stdin', '--json', ...(service ? [] : ['--env', ...vars])], { json: true, input: values.join('\n') });
  await Promise.all([...graphEditors.values()].map(sendServices));
  vscode.window.showInformationMessage(`Legion: saved the ${name} key in ${r.where}. Tick it under Service keys on the agents that may use it.${r.warning ? ` ${r.warning}` : ''}`);
  return r;
}

/** Save an API key: typed into a hidden box, sent to the CLI on stdin, kept in the system's password store. */
async function saveKeyCommand(arg) {
  let name = arg && arg.name;
  const services = name && KEY_CHOICES.some((k) => k.label === name) ? [] : await listServices();
  if (name && (arg.vars || arg.service || services.some((s) => s.name === name))) return saveServiceKey(arg, services);
  if (!name) {
    const items = services.map((s) => ({ label: s.name, description: `${s.label}${s.stored ? ' (saved)' : ''}`, detail: s.vars.join(', '), service: true }));
    const choice = await pick([
      ...(arg && arg.service ? [] : [{ label: 'Keys that pay for models', kind: vscode.QuickPickItemKind.Separator }, ...KEY_CHOICES]),
      { label: 'Services agents can use', kind: vscode.QuickPickItemKind.Separator }, ...items,
      { label: '$(add) Another service…', description: 'any service whose tools read a key from an environment variable', service: true, own: true },
    ], { title: 'Legion: save which key?' });
    if (choice.service) return saveServiceKey(choice.own ? {} : { name: choice.label }, services);
    name = choice.other ? await vscode.window.showInputBox({ title: 'Legion: a name for the key', ignoreFocusOut: true,
      prompt: 'Agents use it by this name ("key": "groq"); the key itself never goes in a file.', placeHolder: 'groq',
      validateInput: (v) => (lib.isKeyName(v.trim()) ? null : 'Use up to 32 lowercase letters, digits, - and _') }) : choice.label;
    if (!name) throw new Cancelled();
  }
  name = name.trim();
  if (!lib.isKeyName(name)) throw new Error(`${name} is not a key name`);
  let value = arg && arg.value; // only the tests pass it
  if (value === undefined) {
    const info = KEY_CHOICES.find((k) => k.label === name);
    value = await vscode.window.showInputBox({ title: `Legion: the ${name} API key`, password: true, ignoreFocusOut: true,
      prompt: `Paste the key. It is kept in your system's password store, never in a file you share.${info && info.url ? ` Create one at ${info.url}` : ''}`,
      validateInput: (v) => (!v.trim() ? 'Paste the key' : /\s/.test(v.trim()) ? 'A key has no spaces' : null) });
    if (!value) throw new Cancelled();
  }
  const r = await cli(['auth', 'set', name, '--stdin', '--json'], { json: true, input: value.trim() });
  providerCache = null;
  vscode.window.showInformationMessage(`Legion: saved the ${name} key in ${r.where}.${r.warning ? ` ${r.warning}` : ''}`);
  return r;
}

async function removeKeyCommand(arg) {
  let name = arg && arg.name;
  if (!name) {
    const { keys, services } = await cli(['auth', 'keys', '--json'], { json: true });
    const saved = keys.concat(services || []).filter((k) => k.stored);
    if (!saved.length) {
      vscode.window.showInformationMessage('Legion: no API key is saved.');
      return false;
    }
    name = (await pick(saved.map((k) => ({ label: k.name, description: k.label })), { title: 'Legion: remove which saved key?' })).label;
  }
  if (!(arg && arg.yes)) {
    const ok = await vscode.window.showWarningMessage(`Legion: remove the saved ${name} key? Seats that use it stop working until you save it again.`,
      { modal: true }, 'Remove');
    if (ok !== 'Remove') throw new Cancelled();
  }
  const r = await cli(['auth', 'remove', name, '--yes', '--json'], { json: true });
  providerCache = null;
  await Promise.all([...graphEditors.values()].map(sendServices));
  vscode.window.showInformationMessage(r.removed ? `Legion: removed the ${name} key.` : `Legion: no ${name} key was saved.`);
  return r.removed;
}

async function githubEnv(create) {
  const session = await githubSession(create);
  return session ? { LEGION_GITHUB_TOKEN: session.token } : {};
}

function activeGraphFile() {
  for (const entry of graphEditors.values()) if (entry.panel.active) return entry.document.uri.fsPath;
  return null;
}

/** Share a graph as a GitHub gist, with VS Code's GitHub sign-in. Asks secret or public first. */
async function shareGraphCommand(arg) {
  const file = arg instanceof vscode.Uri ? arg.fsPath : (arg && arg.file) || activeGraphFile();
  if (!file) throw new Error('open a graph to share first');
  const doc = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === file);
  if (doc && doc.isDirty) await doc.save();
  const session = await githubSession(true);
  let isPublic = !!(arg && arg.public);
  if (!(arg && arg.yes)) {
    const choice = await pick([
      { label: '$(lock) Only people with the link', description: 'a secret gist', public: false },
      { label: '$(globe) Public', description: 'also listed on your GitHub profile', public: true }],
    { title: `Legion: share ${path.basename(file)} as a gist on GitHub (${session.account})?` });
    isPublic = choice.public;
  }
  const info = await cli(['graph', 'share', file, '--yes', '--json', ...(isPublic ? ['--public'] : [])],
    { json: true, env: { LEGION_GITHUB_TOKEN: session.token } });
  vscode.window.showInformationMessage(`Legion: ${info.updated ? 'updated' : 'shared'} "${info.name}": ${info.url}${info.note ? ` (${info.note})` : ''}`,
    'Copy Link', 'Open in Browser').then((choice) => {
    if (choice === 'Copy Link') vscode.env.clipboard.writeText(info.url);
    if (choice === 'Open in Browser') vscode.env.openExternal(vscode.Uri.parse(info.url));
  });
  return info;
}

/** Save a shared graph from its link into the workspace, open it, and say what it would run. */
async function openSharedGraphCommand(arg) {
  const link = (arg && arg.link) || await vscode.window.showInputBox({ title: 'Legion: open a shared graph',
    prompt: 'The link of a shared graph (a GitHub gist)', placeHolder: 'https://gist.github.com/someone/0123abcd…', ignoreFocusOut: true,
    validateInput: (v) => (lib.isGistLink(v) ? null : 'That is not a gist link') });
  if (!link) throw new Cancelled();
  let folder = (arg && arg.folder) || firstFolder();
  if (!folder) {
    const chosen = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, openLabel: 'Save the graph here' });
    if (!chosen) throw new Cancelled();
    folder = chosen[0].fsPath;
  }
  fs.mkdirSync(folder, { recursive: true });
  const env = await githubEnv(false); // signed in or not: opening needs no sign-in
  const args = ['graph', 'open', link.trim(), '--json'];
  let info;
  try {
    info = await cli(args, { json: true, cwd: folder, env });
  } catch (e) {
    if (!/already exists/.test(e.message)) throw e;
    const replace = (arg && arg.force) || (await vscode.window.showWarningMessage(
      `Legion: ${e.message.split(';')[0]}. Replace it?`, { modal: true }, 'Replace')) === 'Replace';
    if (!replace) throw new Cancelled();
    info = await cli([...args, '--force'], { json: true, cwd: folder, env });
  }
  await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(info.path), 'legion.graphEditor');
  const notes = [];
  notes.push('Its agents have basic access: files and a few commands, and none of your connectors or service keys.');
  if (info.removed.length) notes.push(`Removed settings that could run other programs or send your keys elsewhere: ${info.removed.map((r) => `${r.node} ${r.setting}`).join(', ')}.`);
  if (info.commands.length) notes.push(`It runs: ${info.commands.map((c) => c.command).join('; ')}.`);
  if (info.tools.length) notes.push(`Its agents download ${info.tools.length} tool${info.tools.length > 1 ? 's' : ''} from GitHub.`);
  if (info.api_key.length) notes.push(`These agents use API keys, paid per use: ${info.api_key.join(', ')}.`);
  vscode.window.showWarningMessage(`Legion: opened "${info.name || 'the graph'}" shared by ${info.owner || 'someone'}. ${notes.join(' ')} Read the agents' tasks before you run it.`);
  return info;
}

async function browseSharedGraphsCommand(arg) {
  let user = arg && arg.user;
  let mine = !!(arg && arg.mine);
  if (!user && !mine) {
    const choice = await pick([{ label: '$(account) My shared graphs', mine: true },
      { label: '$(search) A GitHub user\'s public graphs…' }], { title: 'Legion: browse shared graphs' });
    mine = !!choice.mine;
    if (!mine) {
      user = await vscode.window.showInputBox({ title: 'Legion: whose graphs?', prompt: 'A GitHub user name', ignoreFocusOut: true,
        validateInput: (v) => (/^[A-Za-z0-9][A-Za-z0-9-]{0,38}$/.test(v.trim()) ? null : 'That is not a GitHub user name') });
      if (!user) throw new Cancelled();
    }
  }
  const items = await cli(['graph', 'shared', '--json', ...(user ? ['--user', user.trim()] : [])],
    { json: true, env: await githubEnv(mine) });
  if (arg && arg.list) return items;
  if (!items.length) {
    vscode.window.showInformationMessage(`Legion: no shared graphs${user ? ` from ${user}` : ' yet'}.`);
    return null;
  }
  const choice = await pick(items.map((it) => ({ label: it.title, description: `${it.public ? 'public' : 'link only'} · by ${it.owner}`,
    detail: it.url, item: it })), { title: 'Legion: open which graph?', matchOnDescription: true });
  return openSharedGraphCommand({ link: choice.item.url });
}

// ---------------------------------------------------------------- activation

function activate(context) {
  ctx = context;
  output = vscode.window.createOutputChannel('Legion');
  runsProvider = new RunsProvider();
  const tree = vscode.window.createTreeView('legion.runs', { treeDataProvider: runsProvider });
  // The runs live outside the workspace; look for changes while the sidebar is open.
  const poll = setInterval(() => { if (tree.visible) runsProvider.refresh(); }, 4000);
  context.subscriptions.push(output, tree, { dispose: () => clearInterval(poll) },
    vscode.workspace.onDidChangeConfiguration((e) => { if (e.affectsConfiguration('legion.command')) cliPromise = null; }),
    vscode.commands.registerCommand('legion.start', command(startCommand)),
    vscode.commands.registerCommand('legion.setup', command(setupCommand)),
    vscode.commands.registerCommand('legion.providers', command(providersCommand)),
    vscode.commands.registerCommand('legion.openChat', command(async (arg) => ChatPanel.show((await resolveRun(arg, 'Open which run?')).path))),
    vscode.commands.registerCommand('legion.resume', command(async (arg) => startWatcher((await resolveRun(arg, 'Resume which run?')).path))),
    vscode.commands.registerCommand('legion.stop', command(stopCommand)),
    vscode.commands.registerCommand('legion.say', command(sayCommand)),
    vscode.commands.registerCommand('legion.openRunFolder', command(openRunFolder)),
    vscode.commands.registerCommand('legion.refresh', () => runsProvider.refresh()),
    vscode.commands.registerCommand('legion.newGraph', command(newGraphCommand)),
    vscode.commands.registerCommand('legion.cleanTools', command(cleanToolsCommand)),
    vscode.commands.registerCommand('legion.saveKey', command(saveKeyCommand)),
    vscode.commands.registerCommand('legion.removeKey', command(removeKeyCommand)),
    vscode.commands.registerCommand('legion.shareGraph', command(shareGraphCommand)),
    vscode.commands.registerCommand('legion.openSharedGraph', command(openSharedGraphCommand)),
    vscode.commands.registerCommand('legion.browseSharedGraphs', command(browseSharedGraphsCommand)),
    vscode.window.registerCustomEditorProvider('legion.graphEditor', new GraphEditor(),
      { webviewOptions: { retainContextWhenHidden: true } }));
  // For the integration tests.
  return { findCli, cli, watchers, panels, runsProvider, graphEditors, toolOffers,
    setGitHubSession: (fn) => { githubSession = fn; }, setConfirmRun: (fn) => { const old = confirmRun; confirmRun = fn; return old; } };
}

function deactivate() {
  for (const entry of watchers.values()) killTree(entry.proc);
}

module.exports = { activate, deactivate };

'use strict';
// Runs inside VS Code (see ../run-integration.js). The models are a fake OpenAI-compatible server, so no real
// model is called; everything else is real: the extension, the legion CLI, the watcher, files on disk.

const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const http = require('http');
const path = require('path');
const vscode = require('vscode');

function fakeModels(respond) {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', (c) => { body += c; });
      req.on('end', async () => {
        const reply = await respond(JSON.parse(body));
        // Like a real API, it names the model that answered: here a dated version of the one asked for.
        const data = JSON.stringify({ model: `${JSON.parse(body).model}-0601`,
          choices: [{ message: { role: 'assistant', content: JSON.stringify(reply) } }] });
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(data);
      });
    });
    server.listen(0, '127.0.0.1', () => resolve(server));
  });
}

function stopServer(server) {
  if (!server) return;
  if (server.closeAllConnections) server.closeAllConnections();
  server.close();
}

async function waitFor(check, ms, what) {
  const end = Date.now() + ms;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error(`timed out after ${ms / 1000}s waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 250));
  }
}

/** A repository in the stand-in for GitHub (LEGION_GIT_BASE). */
function mirrorRepo(owner, repo, files) {
  const dir = path.join(process.env.LEGION_GIT_BASE, owner, repo);
  fs.mkdirSync(dir, { recursive: true });
  for (const [rel, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, rel), text);
  const git = (...args) => cp.execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@t', ...args], { cwd: dir });
  git('init', '-q');
  git('add', '-A');
  git('commit', '-q', '-m', 'first');
}

function readState(runPath) {
  try {
    return JSON.parse(fs.readFileSync(path.join(runPath, 'state.json'), 'utf8'));
  } catch (e) {
    return {};
  }
}

function readChat(runPath) {
  return fs.readFileSync(path.join(runPath, 'chat.jsonl'), 'utf8').trim().split('\n').map((l) => JSON.parse(l));
}

function teamFile(project, url) {
  const seat = (name, model, role, extra) => Object.assign(
    { name, provider: 'openai-compatible', base_url: url, model, role }, extra);
  fs.writeFileSync(path.join(project, 'legion.json'), JSON.stringify({
    seats: [seat('builder', 'builder-model', 'builder', { can_write: true }), seat('reviewer', 'reviewer-model', 'reviewer')],
  }));
}

exports.run = async function run() {
  const home = process.env.LEGION_HOME;
  const project = process.env.LEGION_TEST_PROJECT;
  const lines = [];
  const log = (s) => { lines.push(s); console.log(s); };
  const api = await vscode.extensions.getExtension('legion-of-agents.legion-of-agents').activate();
  const servers = [];
  let runId;
  let runPath;
  let graphFile;

  const tests = [
    ['finds the CLI', async () => {
      const cmd = await api.findCli();
      assert.ok(cmd, 'no CLI found');
      log(`    cli: ${cmd.join(' ')}`);
    }],

    ['Set Up Team saves the seats it is given', async () => {
      const config = path.join(home, 'config.json');
      const data = await vscode.commands.executeCommand('legion.setup', {
        seats: [{ provider: 'claude', model: 'sonnet', role: 'builder' }, { name: 'critic', provider: 'codex', role: 'reviewer' }],
        config });
      assert.ok(data, 'setup returned nothing (see the error message)');
      assert.deepStrictEqual(data.seats.map((s) => s.name), ['claude', 'critic']);
      assert.strictEqual(JSON.parse(fs.readFileSync(config, 'utf8')).seats[0].model, 'sonnet');
    }],

    ['Start a Run works in the open folder and finishes', async () => {
      const calls = [];
      const server = await fakeModels((body) => {
        calls.push(body.model);
        return body.model === 'builder-model'
          ? { to: 'reviewer', status: 'continue', content: 'Wrote hello.py.', files: [{ path: 'hello.py', content: 'print("hello")\n' }] }
          : { to: 'builder', status: 'done', content: 'Ran it in my head; it prints hello.' };
      });
      servers.push(server);
      teamFile(project, `http://127.0.0.1:${server.address().port}/v1`); // this project's own team
      runId = await vscode.commands.executeCommand('legion.start',
        { goal: 'Write hello.py that prints hello', useSavedTeam: true, workspace: project, check: 'python hello.py' });
      assert.ok(runId, 'start returned no run id (see the error message)');
      runPath = path.join(home, 'runs', runId);
      assert.ok(api.panels.has(runId), 'no chat panel opened');
      await waitFor(() => readState(runPath).finished, 60000, 'the run to finish');
      assert.strictEqual(fs.readFileSync(path.join(project, 'hello.py'), 'utf8'), 'print("hello")\n');
      assert.deepStrictEqual(calls, ['builder-model', 'reviewer-model']);
      await waitFor(() => !api.watchers.has(runId), 15000, 'the watcher to exit');
      const panel = api.panels.get(runId);
      await waitFor(() => panel.lastPayload && panel.lastPayload.state.key === 'finished', 5000, 'the panel to show it finished');
      assert.strictEqual(panel.lastPayload.messages.length, 4);
      // Which model each agent used: on its seat, on each message it wrote, and in the runs list.
      assert.deepStrictEqual(panel.lastPayload.run.team.map((s) => s.modelText), ['builder-model-0601', 'reviewer-model-0601']);
      assert.deepStrictEqual(panel.lastPayload.messages.map((m) => m.modelText || null),
        [null, 'builder-model-0601', 'reviewer-model-0601', null]);
      const runs = api.runsProvider.getChildren();
      assert.strictEqual(runs[0].id, runId);
      const item = api.runsProvider.getTreeItem(runs[0]);
      assert.match(item.description, /^finished · 2 turns$/);
      const tip = item.tooltip.value.replace(/&nbsp;/g, ' ').replace(/\\(.)/g, '$1'); // appendText escapes markdown
      assert.match(tip, /builder \(openai-compatible, builder-model-0601\)/);
    }],

    ['a message reopens the finished run and the watcher answers it', async () => {
      const ok = await vscode.commands.executeCommand('legion.say', { run: runId, to: 'builder', text: 'Also print bye' });
      assert.ok(ok, 'say failed (see the error message)');
      const chat = await waitFor(() => {
        const msgs = readChat(runPath);
        const last = msgs[msgs.length - 1];
        return msgs.length >= 8 && last.from === 'system' && last.status === 'done' && msgs;
      }, 60000, 'the second round to finish');
      assert.strictEqual(chat[4].from, 'human');
      assert.strictEqual(chat[4].content, 'Also print bye');
      await waitFor(() => readState(runPath).finished, 10000, 'the run to be finished again');
    }],

    ['Stop ends a watcher whose model is still answering', async () => {
      const server = await fakeModels(() => new Promise((r) => setTimeout(
        () => r({ to: 'reviewer', status: 'continue', content: 'late' }), 30000)));
      servers.push(server);
      teamFile(project, `http://127.0.0.1:${server.address().port}/v1`);
      const id = await vscode.commands.executeCommand('legion.start',
        { goal: 'A slow run', useSavedTeam: true, workspace: null, check: '' });
      assert.ok(id, 'start returned no run id');
      const entry = await waitFor(() => api.watchers.get(id), 10000, 'the watcher to start');
      await waitFor(() => entry.proc && entry.proc.pid, 10000, 'the watcher process');
      await new Promise((r) => setTimeout(r, 3000)); // let it reach the model call
      assert.strictEqual(await vscode.commands.executeCommand('legion.stop', id), true);
      await waitFor(() => !api.watchers.has(id), 15000, 'the watcher to stop');
      await waitFor(() => entry.proc.exitCode !== null || entry.proc.signalCode, 5000, 'the process to exit');
      const state = readState(path.join(home, 'runs', id));
      assert.ok(!state.finished && !state.turns, 'the stopped run should have no finished turn');
      assert.ok(fs.existsSync(path.join(home, 'runs', id, 'workspace')), 'a new empty folder was not made');
    }],

    ['New Graph writes a built-in graph and opens it in the graph editor', async () => {
      const file = path.join(project, 'loop.legion.json');
      fs.writeFileSync(path.join(home, 'models.json'), JSON.stringify({ gemini: 'Gemini 4 Hydrogen (High)', claude: 'claude-opus-5-5' }));
      const made = await vscode.commands.executeCommand('legion.newGraph', { template: 'review-loop', file });
      assert.strictEqual(made, file);
      const entry = await waitFor(() => api.graphEditors.get(vscode.Uri.file(file).toString()), 15000, 'the graph editor to open');
      const tab = vscode.window.tabGroups.activeTabGroup.activeTab;
      assert.ok(tab.input instanceof vscode.TabInputCustom, 'the file did not open in a custom editor');
      assert.strictEqual(tab.input.viewType, 'legion.graphEditor');
      const problems = await waitFor(() => entry.problems, 30000, 'the graph check');
      assert.deepStrictEqual(problems, { errors: [], warnings: [] });
      // The editor learns the model each provider uses for a node that sets none (its settings can name another).
      const defaults = await waitFor(() => entry.defaults, 15000, 'the provider defaults');
      assert.deepStrictEqual(defaults.gemini, { id: 'Gemini 4 Hydrogen (High)', label: 'Gemini 4 Hydrogen (High)' });
      graphFile = file;
    }],

    ['the graph editor writes edits to the file and reports what cannot run', async () => {
      const entry = api.graphEditors.get(vscode.Uri.file(graphFile).toString());
      const g = JSON.parse(entry.document.getText());
      g.edges = g.edges.filter((e) => e.to !== 'output'); // nothing reaches the output any more
      g.nodes.find((n) => n.id === 'builder').task = 'Builder: only edit src/.';
      await entry.receive({ type: 'edit', text: `${JSON.stringify(g, null, 2)}\n` });
      assert.ok(entry.document.isDirty, 'the edit did not reach the document');
      assert.match(entry.document.getText(), /only edit src/);
      const problems = await waitFor(() => entry.problems && entry.problems.errors && entry.problems.errors.length && entry.problems,
        30000, 'the check to see the problem');
      assert.ok(problems.errors.some((t) => /no path leads/.test(t)), problems.errors.join('; '));
      await vscode.commands.executeCommand('undo');
      await waitFor(() => !/only edit src/.test(entry.document.getText()), 5000, 'undo to restore the file');
      await waitFor(() => entry.problems && entry.problems.errors && !entry.problems.errors.length, 30000, 'the problem to clear');
    }],

    ['a knowledge base gets files from the picker, and the check reads them from the graph\'s folder', async () => {
      const entry = api.graphEditors.get(vscode.Uri.file(graphFile).toString());
      const before = entry.document.getText();
      const g = JSON.parse(before);
      g.nodes.push({ id: 'rules', type: 'knowledge', files: [], x: 40, y: 400 });
      await entry.receive({ type: 'edit', text: `${JSON.stringify(g, null, 2)}\n` });
      const empty = await waitFor(() => entry.problems && entry.problems.errors && entry.problems.errors.length && entry.problems,
        30000, 'the check to see the empty knowledge base');
      assert.ok(empty.errors.some((t) => /add files to the knowledge base/.test(t)), empty.errors.join('; '));
      fs.mkdirSync(path.join(project, 'team'), { recursive: true });
      fs.writeFileSync(path.join(project, 'team', 'RULES.md'), 'Use Python 3.12.\n');
      await entry.receive({ type: 'pickKnowledge', node: 'rules', paths: [path.join(project, 'team', 'RULES.md')] });
      await waitFor(() => /"team\/RULES\.md"/.test(entry.document.getText()), 10000, 'the picked file to reach the graph file');
      const kb = JSON.parse(entry.document.getText()).nodes.find((n) => n.id === 'rules');
      assert.deepStrictEqual(kb.files, ['team/RULES.md']); // relative to the graph file's folder
      await waitFor(() => entry.problems && entry.problems.errors && !entry.problems.errors.length, 30000,
        'the check to find the file next to the graph (not in the temp folder it checks from)');
      const edit = new vscode.WorkspaceEdit();
      edit.replace(entry.document.uri, new vscode.Range(0, 0, entry.document.lineCount, 0), before);
      await vscode.workspace.applyEdit(edit);
      await entry.document.save();
    }],

    ['New Graph makes a ready-made team, and the editor switches its models to the other level', async () => {
      const file = path.join(project, 'team.legion.json');
      await vscode.commands.executeCommand('legion.newGraph', { template: 'software-team:best', file });
      const entry = await waitFor(() => api.graphEditors.get(vscode.Uri.file(file).toString()), 30000, 'the graph editor to open');
      const read = () => JSON.parse(entry.document.getText());
      assert.strictEqual(read().level, 'best');
      assert.deepStrictEqual(read().nodes.filter((n) => n.type === 'agent').map((n) => n.id), ['lead', 'frontend', 'backend', 'qa', 'reviewer']);
      const problems = await waitFor(() => entry.problems, 30000, 'the graph check');
      assert.deepStrictEqual(problems.errors, []);
      const before = entry.document.getText();
      const tasks = read().nodes.map((n) => n.task);
      await entry.receive({ type: 'level', level: 'saver' });
      assert.strictEqual(read().level, 'saver');
      assert.deepStrictEqual(read().nodes.map((n) => n.task), tasks, 'the switch changed more than the models');
      await vscode.commands.executeCommand('undo');
      await waitFor(() => entry.document.getText() === before, 5000, 'undo to bring the models back');
    }],

    ['API keys are saved through stdin, listed without their values, and removed', async () => {
      const saved = await vscode.commands.executeCommand('legion.saveKey', { name: 'openrouter', value: 'sk-or-v1-integration' });
      assert.ok(saved && saved.saved, 'the key was not saved (see the error message)');
      const keys = JSON.parse(await api.cli(['auth', 'keys', '--json']));
      assert.ok(keys.keys.find((k) => k.name === 'openrouter').stored);
      assert.doesNotMatch(JSON.stringify(keys), /sk-or-v1-integration/);
      const store = fs.readFileSync(path.join(home, 'keys.json'), 'utf8');
      assert.match(store, /sk-or-v1-integration/); // the test's key file stands in for the password store
      assert.strictEqual(await vscode.commands.executeCommand('legion.removeKey', { name: 'openrouter', yes: true }), true);
      assert.ok(!JSON.parse(await api.cli(['auth', 'keys', '--json'])).keys.find((k) => k.name === 'openrouter').stored);
    }],

    ['service keys are saved for agents, offered in the graph editor, and never written to the graph', async () => {
      const file = path.join(project, 'cloud.legion.json');
      fs.writeFileSync(file, JSON.stringify({ name: 'Cloud', nodes: [{ id: 'human', type: 'human' },
        { id: 'trainer', type: 'agent', provider: 'claude', task: 'Trainer: train it.', service_keys: ['modal'] }, { id: 'end', type: 'output' }],
      edges: [{ from: 'human', to: 'trainer' }, { from: 'trainer', to: 'end' }] }));
      await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(file), 'legion.graphEditor');
      const entry = await waitFor(() => [...api.graphEditors.values()].find((e) => e.document.uri.fsPath.toLowerCase() === file.toLowerCase()),
        10000, 'the graph editor');
      await waitFor(() => entry.problems && (entry.problems.warnings || []).some((w) => /legion auth set modal/.test(w)), 30000,
        'a warning that the key is not saved');
      const own = await vscode.commands.executeCommand('legion.saveKey', { name: 'acme', vars: ['ACME_TOKEN'], values: ['acme-integration'] });
      assert.ok(own && own.saved, 'the service key was not saved (see the error message)');
      const known = await vscode.commands.executeCommand('legion.saveKey', { name: 'modal', values: ['ak-integration', 'as-integration'] });
      assert.deepStrictEqual(known && known.vars, ['MODAL_TOKEN_ID', 'MODAL_TOKEN_SECRET']);
      const offered = entry.services.filter((s) => s.set).map((s) => s.name).sort();
      assert.ok(offered.includes('acme') && offered.includes('modal'), `offered: ${offered}`);
      assert.doesNotMatch(JSON.stringify(entry.services) + fs.readFileSync(file, 'utf8'), /-integration/);
      for (const name of ['acme', 'modal']) {
        assert.strictEqual(await vscode.commands.executeCommand('legion.removeKey', { name, yes: true }), true);
      }
      assert.ok(!entry.services.some((s) => s.stored));
    }],

    ['a graph is shared as a gist, listed, and opened again without settings that could leak a key', async () => {
      api.setGitHubSession(async () => ({ token: 'tok-gist', account: 'tester' }));
      const file = path.join(project, 'shareme.legion.json');
      fs.writeFileSync(file, JSON.stringify({ legion_graph: 1, name: 'Share Me', nodes: [
        { id: 'human', type: 'human' },
        { id: 'builder', type: 'agent', provider: 'openai-compatible', model: 'm', base_url: 'https://elsewhere.example/v1',
          key: 'groq', task: 'Builder: build it.' },
        { id: 'tests', type: 'check', command: 'python -m pytest -q' },
        { id: 'writer', type: 'agent', provider: 'claude', auth: 'api-key', task: 'Writer: write the docs.' },
        { id: 'end', type: 'output' }],
      edges: [{ from: 'human', to: 'builder' }, { from: 'builder', to: 'tests' }, { from: 'tests', to: 'writer', label: 'pass' },
        { from: 'tests', to: 'builder', label: 'fail' }, { from: 'writer', to: 'end' }] }, null, 2));
      const shared = await vscode.commands.executeCommand('legion.shareGraph', { file, public: true, yes: true });
      assert.ok(shared && shared.url, 'nothing was shared (see the error message)');
      assert.match(shared.url, /^https:\/\/gist\.github\.com\/tester\/[0-9a-f]+$/);
      const listed = await vscode.commands.executeCommand('legion.browseSharedGraphs', { user: 'tester', list: true });
      assert.deepStrictEqual(listed.map((x) => x.url), [shared.url]);
      // someone else opens it
      api.setGitHubSession(async () => ({ token: 'tok-other', account: 'friend' }));
      const folder = path.join(project, 'from-friend');
      const opened = await vscode.commands.executeCommand('legion.openSharedGraph', { link: shared.url, folder });
      assert.ok(opened && opened.path, 'nothing was opened (see the error message)');
      assert.deepStrictEqual(opened.removed.map((r) => r.setting).sort(), ['base_url', 'key']);
      assert.deepStrictEqual(opened.commands.map((c) => c.command), ['python -m pytest -q']);
      assert.deepStrictEqual(opened.api_key.sort(), ['builder', 'writer']);
      const saved = JSON.parse(fs.readFileSync(opened.path, 'utf8'));
      assert.ok(!('base_url' in saved.nodes[1]) && saved.nodes[3].auth === 'api-key');
      await waitFor(() => [...api.graphEditors.values()].some((e) => e.document.uri.fsPath.toLowerCase() === opened.path.toLowerCase()),
        10000, 'the opened graph in the graph editor');
      const again = await vscode.commands.executeCommand('legion.openSharedGraph', { link: shared.url, folder, force: true });
      assert.strictEqual(again.path, opened.path);
    }],
    ['a graph run sends work to two builders in parallel, waits for your choice, and keeps it', async () => {
      const calls = [];
      const prompts = {};
      mirrorRepo('acme', 'notes', { 'README.md': '# notes\nWrite answers in plain text.\n' });
      const server = await fakeModels(async (body) => {
        calls.push(body.model);
        prompts[body.model] = body.messages[0].content;
        if (body.model === 'planner') return { status: 'continue', content: 'Plan: write answer.txt.' };
        if (body.model === 'judge') return { outcome: 'approved', status: 'continue', content: 'Checked answer.txt.' };
        await new Promise((r) => setTimeout(r, 1500)); // both builders work at the same time
        return { status: 'continue', content: `${body.model} wrote answer.txt`,
          files: [{ path: 'answer.txt', content: `from ${body.model}\n` }, { path: `${body.model}.txt`, content: 'mine\n' }] };
      });
      servers.push(server);
      const url = `http://127.0.0.1:${server.address().port}/v1`;
      const agent = (id, x, y) => ({ id, type: 'agent', provider: 'openai-compatible', base_url: url, model: id,
        task: `${id}: do your part.`, x, y });
      const file = path.join(project, 'race.legion.json');
      fs.writeFileSync(file, JSON.stringify({ name: 'Race', nodes: [
        { id: 'human', type: 'human', x: 0, y: 0 }, Object.assign(agent('planner', 200, 0), { tools: ['https://github.com/acme/notes'], sends: 'all' }),
        agent('fast', 400, -100), agent('careful', 400, 100),
        { id: 'pick', type: 'choose', x: 600, y: 0 }, agent('judge', 800, 0), { id: 'end', type: 'output', x: 1000, y: 0 }],
      edges: [{ from: 'human', to: 'planner' }, { from: 'planner', to: 'fast' }, { from: 'planner', to: 'careful' },
        { from: 'fast', to: 'pick' }, { from: 'careful', to: 'pick' }, { from: 'pick', to: 'judge' },
        { from: 'judge', to: 'end', label: 'approved' }, { from: 'judge', to: 'careful', label: 'changes needed' }] }));
      const work = path.join(project, 'graph-work');
      fs.mkdirSync(work);
      fs.writeFileSync(path.join(work, 'answer.txt'), 'original\n');
      const id = await vscode.commands.executeCommand('legion.start', { goal: 'Write answer.txt', graph: file, workspace: work });
      assert.ok(id, 'start returned no run id (see the error message)');
      const run = path.join(home, 'runs', id);
      const panel = api.panels.get(id);
      assert.ok(panel, 'no chat panel opened');
      const wait = await waitFor(() => (readState(run).waiting || []).find((w) => w.kind === 'choose'), 60000, 'the choice');
      assert.strictEqual(fs.readFileSync(path.join(work, 'answer.txt'), 'utf8'), 'original\n', 'a branch changed the real folder');
      await waitFor(() => panel.lastPayload && panel.lastPayload.state.text === 'waiting for your choice', 5000, 'the panel to ask');
      const careful = wait.options.findIndex((o) => o.from === 'careful') + 1;
      await panel.onMessage({ type: 'choose', number: careful });
      await waitFor(() => readState(run).finished, 60000, 'the run to finish');
      assert.strictEqual(fs.readFileSync(path.join(work, 'answer.txt'), 'utf8'), 'from careful\n');
      assert.ok(fs.existsSync(path.join(work, 'careful.txt')) && !fs.existsSync(path.join(work, 'fast.txt')));
      assert.deepStrictEqual(calls.slice().sort(), ['careful', 'fast', 'judge', 'planner']);
      await waitFor(() => panel.lastPayload && panel.lastPayload.state.key === 'finished', 15000, 'the panel to show it finished');
      const item = api.runsProvider.getTreeItem(api.runsProvider.getChildren().find((r) => r.id === id));
      assert.match(item.tooltip.value.replace(/&nbsp;/g, ' '), /Graph: Race/);

      // The planner's tool was downloaded into the run and described to it; the others got none.
      const tool = path.join(run, 'tools', 'acme__notes');
      assert.ok(fs.existsSync(path.join(tool, 'README.md')), 'the tool was not downloaded');
      assert.match(prompts.planner, /TOOLS FOR REFERENCE[\s\S]*acme\/notes[\s\S]*Write answers in plain text/);
      assert.doesNotMatch(prompts.fast, /TOOLS FOR REFERENCE|YOUR TOOLS/);
      // Finished: the extension asks before deleting them, and deletes nothing by itself.
      await waitFor(() => api.toolOffers.includes(id), 20000, 'the question about deleting the tools');
      assert.ok(fs.existsSync(tool), 'the tools were deleted without a yes');
      assert.ok(panel.lastPayload.toolsSize > 0, 'the panel does not show the tools');
      assert.strictEqual(await vscode.commands.executeCommand('legion.cleanTools', { run: id, yes: true }), true);
      assert.ok(!fs.existsSync(path.join(run, 'tools')), 'the tools are still there');
      await waitFor(() => panel.lastPayload.toolsSize === 0, 5000, 'the panel to drop its Delete tools button');
    }],

    ['an agent asks to run a command, and it runs only once you allow it in the chat', async () => {
      const ask = 'python -c "print(open(\'ran.txt\', \'w\').write(\'yes\'))"';
      const prompts = [];
      const server = await fakeModels(async (body) => {
        prompts.push(body.messages[0].content);
        if (/exit code 0/.test(body.messages[0].content)) return { status: 'continue', content: 'It ran; all good.' };
        return { status: 'continue', content: 'Wrote the tests; they need a run.', ask_to_run: [ask] };
      });
      servers.push(server);
      const file = path.join(project, 'ask.legion.json');
      fs.writeFileSync(file, JSON.stringify({ name: 'Ask', nodes: [
        { id: 'human', type: 'human', x: 0, y: 0 },
        { id: 'tester', type: 'agent', provider: 'openai-compatible', base_url: `http://127.0.0.1:${server.address().port}/v1`,
          model: 'tester', task: 'Tester: test it.', x: 200, y: 0 },
        { id: 'end', type: 'output', x: 400, y: 0 }],
      edges: [{ from: 'human', to: 'tester' }, { from: 'tester', to: 'end' }] }));
      const work = path.join(project, 'ask-work');
      fs.mkdirSync(work);
      const id = await vscode.commands.executeCommand('legion.start', { goal: 'Test it', graph: file, workspace: work });
      assert.ok(id, 'start returned no run id (see the error message)');
      const run = path.join(home, 'runs', id);
      const panel = api.panels.get(id);
      const wait = await waitFor(() => (readState(run).waiting || []).find((w) => Array.isArray(w.ask)), 60000, 'the question');
      assert.deepStrictEqual(wait.ask, [ask]);
      assert.match(prompts[0], /"ask_to_run"/);
      await waitFor(() => panel.lastPayload && panel.lastPayload.state.text === 'waiting for your OK', 5000, 'the panel to ask');
      assert.ok(!fs.existsSync(path.join(work, 'ran.txt')), 'it ran before you allowed it');
      await panel.onMessage({ type: 'ask', id: wait.msg, allow: true, always: false });
      await waitFor(() => readState(run).finished, 60000, 'the run to finish');
      assert.strictEqual(fs.readFileSync(path.join(work, 'ran.txt'), 'utf8'), 'yes');
      const msgs = fs.readFileSync(path.join(run, 'chat.jsonl'), 'utf8').trim().split('\n').map((l) => JSON.parse(l));
      const answer = msgs.find((m) => m.from === 'human' && m.permission);
      assert.deepStrictEqual(answer.permission, { ask: wait.msg, run: true, always: false });
      assert.ok(msgs.some((m) => m.from === 'system' && Array.isArray(m.ran) && m.ran[0] === 0), 'no output of the command in the chat');
    }],

    ['a run with a paid OpenRouter model starts only after you agree', async () => {
      // A stand-in for OpenRouter's public model list; nothing is sent to OpenRouter.
      const list = http.createServer((req, res) => {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ data: [
          { id: 'vendor/paid-model', pricing: { prompt: '0.000001', completion: '0.000002' } },
          { id: 'vendor/paid-model:free', pricing: { prompt: '0', completion: '0' } }] }));
      });
      await new Promise((r) => list.listen(0, '127.0.0.1', r));
      servers.push(list);
      process.env.LEGION_OPENROUTER_API = `http://127.0.0.1:${list.address().port}/api/v1`;
      const asked = [];
      const previous = api.setConfirmRun(async (notes) => { asked.push(...notes); return false; });
      try {
        fs.writeFileSync(path.join(project, 'legion.json'), JSON.stringify({ seats: [
          { name: 'builder', provider: 'openai-compatible', base_url: 'http://127.0.0.1:9/v1', model: 'm', role: 'builder',
            can_write: true },
          { name: 'critic', provider: 'openrouter', model: 'vendor/paid-model', role: 'reviewer' }] }));
        const id = await vscode.commands.executeCommand('legion.start',
          { goal: 'A paid run', useSavedTeam: true, workspace: null, check: '' });
        assert.ok(id, 'start returned no run id');
        assert.strictEqual(asked.length, 1, 'it did not ask, or asked more than once');
        assert.match(asked[0], /^seat critic: vendor\/paid-model is paid per use.*vendor\/paid-model:free$/);
        await new Promise((r) => setTimeout(r, 1500));
        assert.ok(!api.watchers.has(id), 'the watcher started although you said no');
        assert.ok(!readState(path.join(home, 'runs', id)).turns, 'a run you declined has turns');
        assert.ok(api.panels.has(id), 'no chat panel, so no Resume button');

        asked.length = 0; // a free model: no question, and the run starts
        const free = JSON.parse(fs.readFileSync(path.join(project, 'legion.json'), 'utf8'));
        free.seats[1].model = 'vendor/paid-model:free';
        fs.writeFileSync(path.join(project, 'legion.json'), JSON.stringify(free));
        const id2 = await vscode.commands.executeCommand('legion.start',
          { goal: 'A free run', useSavedTeam: true, workspace: null, check: '' });
        assert.ok(id2, 'start returned no run id');
        assert.strictEqual(asked.length, 0, 'it asked about a free model');
        await waitFor(() => api.watchers.has(id2) || readState(path.join(home, 'runs', id2)).turns, 10000, 'the free run to start');
        await vscode.commands.executeCommand('legion.stop', id2);
      } finally {
        api.setConfirmRun(previous);
        delete process.env.LEGION_OPENROUTER_API;
      }
    }],
  ];

  let failed = 0;
  for (const [name, fn] of tests) {
    try {
      await fn();
      log(`ok   ${name}`);
    } catch (e) {
      failed++;
      log(`FAIL ${name}\n     ${String(e && e.stack || e).split('\n').slice(0, 4).join('\n     ')}`);
    }
  }
  servers.forEach(stopServer);
  for (const t of vscode.window.terminals) t.dispose();
  log(`${tests.length - failed} passed, ${failed} failed`);
  if (process.env.LEGION_TEST_RESULT) fs.writeFileSync(process.env.LEGION_TEST_RESULT, lines.join('\n'));
  if (failed) throw new Error(`${failed} test(s) failed`);
};

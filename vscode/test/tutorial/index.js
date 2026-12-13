'use strict';
// Runs the README's VS Code tutorial in a real VS Code window, with real models, and saves screenshots for the
// README (see ../run-tutorial.js). TUTORIAL_MODE=setup stops before the run, so no model is called.
// It does what the tutorial's steps do, through the same commands and editor messages a click sends; the only
// thing it cannot do is type into VS Code's own input boxes, so it passes the goal and folder to Start a Run.

const cp = require('child_process');
const fs = require('fs');
const path = require('path');
const vscode = require('vscode');

const folder = process.env.TUTORIAL_FOLDER;
const shots = process.env.TUTORIAL_SHOTS;
const mode = process.env.TUTORIAL_MODE || 'full';
const cropTop = process.env.TUTORIAL_CROP_TOP || '0';
const progress = path.join(shots, 'progress.log');

const GOAL = 'Build a command-line to-do list in todo.py. "python todo.py add <text>" adds a task, '
  + '"python todo.py list" shows the tasks numbered, and "python todo.py done <number>" marks one done. '
  + 'Add tests in test_todo.py.';
const RULES = `# Team rules
- Python 3.10 or newer, standard library only: nothing to install.
- Keep the tasks in todo.json, in the folder the program runs in.
- Tests use the unittest module, live in test_todo.py, and must pass with: python -m unittest -q
- Every function gets a one-line docstring. Keep each file under 200 lines.
`;
const MORE_RULES = 'Print a friendly message when a task number does not exist.';
const TRY = ['python todo.py add "Buy milk"', 'python todo.py add "Write the report"', 'python todo.py done 1',
  'python todo.py list', 'python -m unittest -q'];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const run = (command, ...args) => vscode.commands.executeCommand(command, ...args);

function log(text) {
  fs.appendFileSync(progress, `[${new Date().toISOString().slice(11, 19)}] ${text}\n`);
}

async function waitFor(check, ms, what) {
  const end = Date.now() + ms;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error(`timed out after ${ms / 1000}s waiting for ${what}`);
    await sleep(500);
  }
}

async function shot(name) {
  await run('notifications.clearAll');
  await sleep(500);
  await new Promise((resolve) => {
    const out = path.join(shots, `${name}.png`);
    cp.execFile('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path.join(__dirname, 'capture.ps1'),
      '-UserDir', process.env.TUTORIAL_USER_DIR, '-Out', out, '-CropTop', cropTop], { timeout: 60000 }, (err, stdout, stderr) => {
      log(`shot ${name}: ${err ? `failed: ${(stderr || err.message).trim()}` : stdout.trim()}`);
      resolve();
    });
  });
}

async function editGraph(entry, change) {
  const g = JSON.parse(entry.document.getText());
  change(g);
  await entry.receive({ type: 'edit', text: `${JSON.stringify(g, null, 2)}\n` });
}

function select(entry, id) {
  entry.panel.webview.postMessage({ type: 'select', selection: id ? { kind: 'node', id } : null });
  return sleep(1500);
}

async function steps() {
  const api = await vscode.extensions.getExtension('legion-of-agents.legion-of-agents').activate();
  await run('workbench.action.closeAllEditors');
  await run('workbench.action.closePanel');
  await sleep(4000);

  // Step 2: the Legion view, and Check Providers.
  await run('workbench.view.extension.legion');
  await sleep(2000);
  run('legion.providers').then(() => {}, () => {}); // a quick pick; closed below
  await sleep(Number(process.env.TUTORIAL_PROVIDERS_WAIT || 60000)); // it asks every provider whether it is ready
  await shot('step2-providers');
  await run('workbench.action.closeQuickOpen');

  // Step 3: the rules file.
  const rules = path.join(folder, 'RULES.md');
  fs.writeFileSync(rules, RULES);
  await run('workbench.view.explorer');
  await vscode.window.showTextDocument(vscode.Uri.file(rules));
  await sleep(2000);
  await shot('step3-rules');
  await run('workbench.action.closeAllEditors');

  // Step 4: New Graph, lead-and-team.
  const file = path.join(folder, 'lead-and-team.legion.json');
  await run('legion.newGraph', { template: 'lead-and-team', file });
  const entry = await waitFor(() => api.graphEditors.get(vscode.Uri.file(file).toString()), 20000, 'the graph editor');
  await waitFor(() => entry.problems, 60000, 'the graph check');
  await run('workbench.action.closeSidebar');
  await sleep(3000);
  await shot('step4-graph');

  // Step 5: the lead's panel.
  await select(entry, 'lead');
  await shot('step5-lead');

  // Step 6: + Knowledge, Add files… (RULES.md), and a rule written in it.
  await editGraph(entry, (g) => g.nodes.push({ id: 'knowledge', type: 'knowledge', files: [], x: 280, y: 420 }));
  await sleep(1000);
  await entry.receive({ type: 'pickKnowledge', node: 'knowledge', paths: [rules] });
  await waitFor(() => /"RULES\.md"/.test(entry.document.getText()), 10000, 'RULES.md in the graph');
  await editGraph(entry, (g) => { g.nodes.find((n) => n.id === 'knowledge').text = MORE_RULES; });
  await select(entry, 'knowledge');
  await waitFor(() => entry.problems && entry.problems.errors && !entry.problems.errors.length && /RULES/.test(entry.document.getText()),
    60000, 'the graph to be ready to run');
  await sleep(2000);
  await shot('step6-knowledge');
  await entry.document.save();
  log(`graph ready: ${JSON.stringify(entry.problems)}`);
  if (mode === 'setup') return;

  // Step 7: Run (the goal and the folder are what you would type and choose).
  await run('workbench.action.closeAllEditors');
  const id = await run('legion.start', { graph: file, goal: GOAL, workspace: folder });
  log(`run ${id} started`);
  const panel = await waitFor(() => api.panels.get(id), 30000, 'the chat panel');

  // Step 8: watch. Step 9: if it waits for you, the screenshot shows that; an answer comes from `legion say`.
  const end = Date.now() + Number(process.env.TUTORIAL_MINUTES || 90) * 60000;
  let seen = '';
  let working = false;
  let waiting = false;
  for (;;) {
    await sleep(5000);
    const p = panel.lastPayload;
    if (!p) continue;
    const now = `${p.messages.length} messages, ${p.state.text}`;
    if (now !== seen) {
      seen = now;
      const last = p.messages[p.messages.length - 1];
      log(`${now}; last: ${last.from} -> ${[].concat(last.to).join(', ')}: ${String(last.content).replace(/\s+/g, ' ').slice(0, 160)}`);
    }
    if (!working && p.messages.length >= 4 && p.state.key === 'working') {
      working = true;
      await shot('step8-working');
    }
    if (!waiting && p.state.key === 'waiting') {
      waiting = true;
      await shot('step9-waiting');
    }
    if (p.state.key === 'finished') break;
    if (Date.now() > end) {
      log('out of time');
      return;
    }
  }
  await run('workbench.action.closePanel'); // the whole chat, without the log
  await sleep(4000);
  await shot('step8-finished');

  // Step 10: try what they built.
  await run('workbench.action.closeAllEditors');
  await run('workbench.view.explorer');
  if (fs.existsSync(path.join(folder, 'todo.py'))) await vscode.window.showTextDocument(vscode.Uri.file(path.join(folder, 'todo.py')));
  const term = vscode.window.createTerminal({ name: 'todo', cwd: folder });
  term.show();
  await sleep(4000);
  term.sendText(TRY.join('; '));
  await sleep(15000);
  await shot('step10-try');
}

exports.run = async function () {
  fs.mkdirSync(shots, { recursive: true });
  log(`tutorial in ${folder}, mode ${mode}`);
  try {
    await steps();
    log('done');
  } catch (e) {
    log(`failed: ${e.stack || e.message}`);
  }
};

'use strict';
// Run with: node --test test/unit
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const lib = require('../../lib');

test('parseChat follows the watcher: ids by position, partial last line skipped, bad lines kept', () => {
  const text = [
    '{"from":"human","to":"claude","status":"continue","content":"goal"}',
    '',
    'not json',
    '{"content":"hand written","to":" Codex "}',
    '{"from":"claude","to":"cod', // still being written
  ].join('\n');
  const msgs = lib.parseChat(text, 'claude');
  assert.deepStrictEqual(msgs.map((m) => m.id), [1, 2, 3]);
  assert.strictEqual(msgs[1].invalid, true);
  assert.strictEqual(msgs[1].content, 'not json');
  assert.strictEqual(msgs[2].to, 'codex');
  assert.strictEqual(msgs[2].from, 'human');
  assert.strictEqual(lib.parseChat('{"content":"x"}', 'gemini')[0].to, 'gemini'); // complete last line, no newline
  assert.deepStrictEqual(lib.parseChat(''), []);
});

test('readRun, listRuns and runState read a run folder', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'orch-'));
  const runs = path.join(home, 'runs');
  const mk = (name, meta, state, lines) => {
    const dir = path.join(runs, name);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify(meta));
    if (state) fs.writeFileSync(path.join(dir, 'state.json'), JSON.stringify(state));
    fs.writeFileSync(path.join(dir, 'chat.jsonl'), lines.map((l) => JSON.stringify(l)).join('\n') + '\n');
    return dir;
  };
  const team = [{ name: 'claude', provider: 'claude' }, { name: 'codex', provider: 'codex' }];
  mk('20261212-100000-old', { goal: 'old goal', team, workspace: null }, { turns: 3, finished: true },
    [{ from: 'human', to: 'claude', content: 'old goal' }]);
  mk('20261212-110000-new', { goal: 'new goal', team, workspace: 'D:/proj' }, null,
    [{ from: 'human', to: 'claude', content: 'new goal' }]);
  fs.mkdirSync(path.join(runs, 'not-a-run'));

  const list = lib.listRuns(runs);
  assert.deepStrictEqual(list.map((r) => r.id), ['20261212-110000-new', '20261212-100000-old']);
  assert.strictEqual(list[0].workspace, 'D:/proj');
  assert.strictEqual(list[0].ownFolder, false);
  assert.strictEqual(list[1].workspace, path.join(runs, '20261212-100000-old', 'workspace'));
  assert.strictEqual(lib.runState(list[1], false).key, 'finished');
  assert.deepStrictEqual(lib.runState(list[0], true), { key: 'working', text: 'claude is working', seat: 'claude' });
  assert.strictEqual(lib.runState(list[0], false).key, 'paused');
  const waiting = Object.assign({}, list[0], { messages: [{ id: 2, from: 'claude', to: 'human' }] });
  assert.strictEqual(lib.runState(waiting, true).key, 'waiting');
  assert.deepStrictEqual(lib.listRuns(path.join(home, 'missing')), []);
  assert.strictEqual(lib.listRuns(runs, 1).length, 1);
});

test('each seat shows the model it used, else the one set for it, else its provider\'s default', () => {
  for (const [id, label] of [['claude-opus-5-5', 'Opus 5.5'], ['claude-sonnet-5-5-20261001', 'Sonnet 5.5'],
    ['claude-haiku-5-5[1m]', 'Haiku 5.5'], ['opus', 'Opus'], ['gpt-6.2-sol', 'gpt-6.2-sol'], [null, '']]) {
    assert.strictEqual(lib.modelLabel(id), label);
  }
  // Defaults: a CLI's settings win over the model Legion saw it use last (as in providers.py).
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'orch-'));
  const legion = path.join(home, '.legion');
  fs.mkdirSync(path.join(home, '.codex'));
  fs.mkdirSync(legion);
  fs.writeFileSync(path.join(legion, 'models.json'), JSON.stringify({ codex: 'gpt-6.2-astra', gemini: 'Gemini 4 Hydrogen (High)' }));
  const env = { LEGION_HOME: legion };
  assert.deepStrictEqual(lib.knownDefaults(env, home), { codex: 'gpt-6.2-astra', gemini: 'Gemini 4 Hydrogen (High)' });
  fs.writeFileSync(path.join(home, '.codex', 'config.toml'), 'model = "gpt-6.2-sol"\n\n[profiles.fast]\nmodel = "gpt-6-luna"\n');
  const defaults = lib.knownDefaults(Object.assign({ ANTHROPIC_MODEL: 'claude-sonnet-5-5' }, env), home);
  assert.deepStrictEqual(defaults, { codex: 'gpt-6.2-sol', gemini: 'Gemini 4 Hydrogen (High)', claude: 'claude-sonnet-5-5' });

  const team = [{ name: 'lead', provider: 'claude' }, { name: 'tester', provider: 'codex' },
    { name: 'critic', provider: 'openrouter', model: 'openrouter/auto' }, { name: 'helper', provider: 'copilot' }];
  const messages = [{ from: 'human', content: 'goal' }, { from: 'lead', model: 'claude-opus-5-5' },
    { from: 'critic', model: 'vendor/picked' }];
  const seats = lib.seatModels(team, messages, defaults);
  assert.deepStrictEqual(seats.map((s) => [s.name, s.modelText]),
    [['lead', 'Opus 5.5'], ['tester', 'gpt-6.2-sol'], ['critic', 'vendor/picked'], ['helper', 'default model']]);
  assert.match(seats[0].modelWhy, /^claude-opus-5-5: the model its last turn used/);
  assert.match(seats[1].modelWhy, /codex's default/);
  assert.strictEqual(team[0].used, undefined); // the run's own team is left as it was

  // readRun puts the same on the run it reads, and a label on each message that names its model.
  const dir = path.join(legion, 'runs', '20261213-100000-x');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify({ goal: 'x', team }));
  fs.writeFileSync(path.join(dir, 'chat.jsonl'), messages.map((m) => JSON.stringify(m)).join('\n') + '\n');
  const run = lib.readRun(dir, defaults);
  assert.strictEqual(run.team[0].modelText, 'Opus 5.5');
  assert.strictEqual(run.messages[1].modelText, 'Opus 5.5');
  assert.strictEqual(run.messages[0].modelText, undefined);
});

test('seatSpec builds what the CLI parses', () => {
  assert.strictEqual(lib.seatSpec({ provider: 'claude' }), 'claude');
  assert.strictEqual(lib.seatSpec({ provider: 'claude', model: 'opus', role: 'builder' }), 'claude:opus@builder');
  assert.strictEqual(
    lib.seatSpec({ name: 'critic', provider: 'openrouter', model: 'vendor/m:free', role: 'Critic: argues back' }),
    'critic=openrouter:vendor/m:free@Critic: argues back');
});

test('team helpers match the Python CLI', () => {
  assert.deepStrictEqual(lib.defaultRoles(2), ['builder', 'reviewer']);
  assert.deepStrictEqual(lib.defaultRoles(4), ['planner', 'builder', 'reviewer', 'reviewer']);
  assert.strictEqual(lib.uniqueName('codex', ['codex', 'codex-2']), 'codex-3');
  assert.strictEqual(lib.uniqueName('openai-compatible', []), 'openai');
  assert.strictEqual(lib.seatNameError('good-name_1'), null);
  assert.match(lib.seatNameError('Bad Name'), /lowercase/);
  assert.match(lib.seatNameError('human'), /reserved/);
  assert.match(lib.seatNameError('a', ['a']), /already/);
  assert.strictEqual(lib.suggestProvider('reviewer', ['claude', 'codex'], []), 'codex');
  assert.strictEqual(lib.suggestProvider('reviewer', ['claude', 'codex'], ['codex']), 'claude');
  assert.strictEqual(lib.suggestProvider('builder', [], []), 'claude');
});

test('cliCandidates: setting first, then the usual commands', () => {
  assert.deepStrictEqual(lib.cliCandidates(['py', '-m', 'legion_of_agents'], 'win32'), [['py', '-m', 'legion_of_agents']]);
  assert.deepStrictEqual(lib.cliCandidates([], 'win32'),
    [['legion'], ['python', '-m', 'legion_of_agents'], ['py', '-m', 'legion_of_agents']]);
  assert.deepStrictEqual(lib.cliCandidates(undefined, 'linux')[2], ['python3', '-m', 'legion_of_agents']);
});

test('small text helpers', () => {
  assert.strictEqual(lib.shorten('a  b\nc', 10), 'a b c');
  assert.strictEqual(lib.shorten('abcdefghij', 5), 'abcd…');
  assert.strictEqual(lib.toTerminal('a\nb\r\nc'), 'a\r\nb\r\nc');
  assert.ok(lib.isInside('/x/y/z', '/x/y'));
  assert.ok(lib.isInside('/x/y', '/x/y'));
  assert.ok(!lib.isInside('/x/yz', '/x/y'));
});

test('tool folder sizes, as the CLI prints them', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'legion-size-'));
  fs.mkdirSync(path.join(dir, 'a', 'b'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'a', 'x'), 'x'.repeat(1000));
  fs.writeFileSync(path.join(dir, 'a', 'b', 'y'), 'y'.repeat(2000));
  assert.strictEqual(lib.dirSize(dir), 3000);
  assert.strictEqual(lib.dirSize(path.join(dir, 'missing')), 0);
  assert.strictEqual(lib.humanSize(3000), '2.9 KB');
  assert.strictEqual(lib.humanSize(5 * 1024 * 1024), '5.0 MB');
  fs.rmSync(dir, { recursive: true, force: true });
});

test('a graph run reads its state: who is working, and what waits for you', () => {
  const run = { kind: 'graph', finished: false, messages: [], team: [], waiting: [], paused: false,
    running: [{ node: 'a' }, { node: 'b' }] };
  assert.strictEqual(lib.runState(run, true).text, 'a, b are working');
  assert.strictEqual(lib.runState(Object.assign({}, run, { running: [], waiting: [{ kind: 'choose' }] }), true).text, 'waiting for your choice');
  assert.strictEqual(lib.runState(Object.assign({}, run, { running: [], paused: true }), false).key, 'waiting');
  assert.strictEqual(lib.runState(Object.assign({}, run, { running: [] }), false).key, 'paused');
});

test('variable names for a service key', () => {
  assert.deepStrictEqual(lib.varNames('LAMBDA_API_KEY'), ['LAMBDA_API_KEY']);
  assert.deepStrictEqual(lib.varNames(' ACME_ID, ACME_SECRET '), ['ACME_ID', 'ACME_SECRET']);
  for (const bad of ['', '  ', 'two words!', '1ABC', 'A-B', 'OK_NAME bad-name']) assert.strictEqual(lib.varNames(bad), null, bad);
});

test('key names and gist links, as the CLI accepts them', () => {
  for (const ok of ['openrouter', 'my-groq', 'a_1']) assert.ok(lib.isKeyName(ok), ok);
  for (const bad of ['Bad', '', '-x', 'x y', 'x'.repeat(33), '../x']) assert.ok(!lib.isKeyName(bad), bad);
  const id = '0123456789abcdef0123456789abcdef';
  for (const ok of [id, `https://gist.github.com/someone/${id}`, `gist.github.com/${id}#file-a`,
    `https://gist.githubusercontent.com/someone/${id}/raw/x/a.json`, `https://api.github.com/gists/${id}`]) {
    assert.ok(lib.isGistLink(ok), ok);
  }
  for (const bad of ['https://github.com/owner/repo', 'hello', `https://evil.example/${id}`]) assert.ok(!lib.isGistLink(bad), bad);
});

test('a message you sent that nobody answered yet', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'legion-unanswered-'));
  const write = (...msgs) => fs.writeFileSync(path.join(dir, 'chat.jsonl'), msgs.map((m) => JSON.stringify(m)).join('\n') + '\n');
  assert.strictEqual(lib.unansweredMessage(dir), null);
  write({ id: 1, from: 'human', to: 'builder', status: 'continue', content: 'go' });
  assert.strictEqual(lib.unansweredMessage(dir), 1);
  write({ id: 1, from: 'human', to: 'builder', content: 'go' }, { id: 2, from: 'system', to: 'human', status: 'done', content: 'done' });
  assert.strictEqual(lib.unansweredMessage(dir), null);
  write({ id: 1, from: 'human', to: ['a', 'b'], content: 'go' });
  assert.strictEqual(lib.unansweredMessage(dir), 1);
  fs.rmSync(dir, { recursive: true, force: true });
});

test('a knowledge base names files inside the graph folder relative to it, others in full', () => {
  const dir = path.resolve(os.tmpdir(), 'project');
  assert.strictEqual(lib.knowledgePath(dir, path.join(dir, 'RULES.md')), 'RULES.md');
  assert.strictEqual(lib.knowledgePath(dir, path.join(dir, 'docs', 'team', 'limits.md')), 'docs/team/limits.md');
  assert.strictEqual(lib.knowledgePath(dir, dir), '.');
  const outside = path.resolve(os.tmpdir(), 'elsewhere', 'rules.md');
  assert.strictEqual(lib.knowledgePath(dir, outside), outside);
  assert.strictEqual(lib.knowledgePath(dir, path.resolve(os.tmpdir(), 'project-two', 'a.md')), path.resolve(os.tmpdir(), 'project-two', 'a.md'));
});

test('who uses which model in a ready-made team', () => {
  const agents = [{ id: 'lead', best: 'Opus', saver: 'gpt-6.2-sol' }, { id: 'backend', best: 'gpt-6.3-astra', saver: 'gpt-6.2-sol' },
    { id: 'qa', best: 'Opus', saver: 'Sonnet' }];
  assert.strictEqual(lib.teamModels(agents, 'best'), 'Opus: lead, qa · gpt-6.3-astra: backend');
  assert.strictEqual(lib.teamModels(agents, 'saver'), 'gpt-6.2-sol: lead, backend · Sonnet: qa');
});

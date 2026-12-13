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

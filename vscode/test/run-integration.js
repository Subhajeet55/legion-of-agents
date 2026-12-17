'use strict';
// Runs test/integration inside a real VS Code with a throwaway profile, then exits with its result.
// Usage: node test/run-integration.js   (set VSCODE_EXE if VS Code is not in the usual place)
// It needs the legion Python package: from this repository, through PYTHONPATH.

const cp = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const extDir = path.resolve(__dirname, '..');
const repo = path.resolve(extDir, '..');

function findCode() {
  if (process.env.VSCODE_EXE) return process.env.VSCODE_EXE;
  const candidates = process.platform === 'win32'
    ? [path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Microsoft VS Code', 'Code.exe'),
      'C:\\Program Files\\Microsoft VS Code\\Code.exe']
    : process.platform === 'darwin'
      ? ['/Applications/Visual Studio Code.app/Contents/MacOS/Electron']
      : ['/usr/share/code/code', '/usr/bin/code', '/snap/code/current/usr/share/code/code'];
  return candidates.find((p) => fs.existsSync(p));
}

const code = findCode();
if (!code) {
  console.error('VS Code was not found; set VSCODE_EXE to its executable.');
  process.exit(2);
}
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'legion-vscode-test-'));
const project = path.join(tmp, 'project');
fs.mkdirSync(project);
const resultFile = path.join(tmp, 'result.txt');

// A stand-in for GitHub's gist API (tests/fake_github.py), so sharing graphs sends nothing to GitHub.
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const fakeGitHub = cp.spawn(python, [path.join(repo, 'tests', 'fake_github.py')], { stdio: ['pipe', 'pipe', 'inherit'] });
const githubUrl = new Promise((resolve, reject) => {
  let text = '';
  fakeGitHub.stdout.on('data', (d) => {
    text += d;
    if (text.includes('\n')) resolve(text.split('\n')[0].trim());
  });
  fakeGitHub.on('exit', () => reject(new Error('the stand-in for GitHub did not start')));
});

const env = Object.assign({}, process.env, {
  LEGION_HOME: path.join(tmp, 'home'),
  LEGION_TEST_PROJECT: project,
  LEGION_TEST_RESULT: resultFile,
  // "GitHub" for the agents' tools is a folder of local repositories, so nothing is downloaded. Git must be told
  // to trust them on drives that record no owners (FAT, exFAT); this applies to the test's git commands only.
  LEGION_GIT_BASE: path.join(tmp, 'mirror'),
  GIT_CONFIG_COUNT: '1', GIT_CONFIG_KEY_0: 'safe.directory', GIT_CONFIG_VALUE_0: '*',
  LEGION_KEYSTORE: 'file', // keys go to a file in the scratch home, never the real password store
  PYTHONPATH: [repo, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
});
delete env.ELECTRON_RUN_AS_NODE;
delete env.LEGION_CONFIG;
for (const k of ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CODEX_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY',
  'GOOGLE_API_KEY', 'OPENROUTER_API_KEY', 'LEGION_GITHUB_TOKEN', 'MODAL_TOKEN_ID', 'MODAL_TOKEN_SECRET']) delete env[k];

const args = [project, `--extensionDevelopmentPath=${extDir}`,
  `--extensionTestsPath=${path.join(extDir, 'test', 'integration', 'index.js')}`,
  `--user-data-dir=${path.join(tmp, 'user')}`, `--extensions-dir=${path.join(tmp, 'extensions')}`,
  '--disable-extensions', '--disable-workspace-trust', '--skip-welcome', '--skip-release-notes', '--new-window'];
console.log(`VS Code: ${code}\nScratch folder: ${tmp}`);
githubUrl.then((url) => {
  env.LEGION_GITHUB_API = url;
  const child = cp.spawn(code, args, { env, stdio: 'inherit' });
  child.on('exit', (status) => {
    fakeGitHub.stdin.end();
    fakeGitHub.kill();
    if (fs.existsSync(resultFile)) console.log(fs.readFileSync(resultFile, 'utf8'));
    else console.log('(the tests wrote no result file)');
    console.log(`VS Code exited with ${status}`);
    process.exit(status === null ? 1 : status);
  });
}, (e) => {
  console.error(e.message);
  process.exit(2);
});

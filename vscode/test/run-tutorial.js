'use strict';
// Runs the README's VS Code tutorial (test/tutorial) in a real VS Code window with a throwaway profile, and saves
// screenshots for the README. On Windows only (the screenshots use the Windows screen).
//
//   node test/run-tutorial.js [--setup] [--folder DIR] [--home DIR] [--shots DIR]
//
// --setup stops before the run, so no model is called. Without it, the run uses your real providers and their
// plans (Claude, Codex and Gemini in the lead-and-team graph): one request per agent turn.
// --folder is the project folder (default C:\demo\todo; it must be empty or missing), --home the Legion home for
// the run (default C:\demo\.legion, so your own runs list is left alone), --shots where the screenshots go.

const cp = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const extDir = path.resolve(__dirname, '..');
const repo = path.resolve(extDir, '..');
const argv = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = argv.indexOf(name);
  return i >= 0 && argv[i + 1] ? path.resolve(argv[i + 1]) : fallback;
};
const folder = opt('--folder', 'C:\\demo\\todo');
const home = opt('--home', path.join(path.dirname(folder), '.legion'));
const shots = opt('--shots', path.join(os.tmpdir(), 'legion-tutorial-shots'));
const code = process.env.VSCODE_EXE || path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Microsoft VS Code', 'Code.exe');
if (process.platform !== 'win32' || !fs.existsSync(code)) {
  console.error('This needs Windows and VS Code (set VSCODE_EXE to Code.exe if it is somewhere else).');
  process.exit(2);
}
if (fs.existsSync(folder) && fs.readdirSync(folder).some((f) => f !== '.git')) {
  console.error(`${folder} is not empty; the tutorial starts from an empty folder.`);
  process.exit(2);
}
fs.mkdirSync(folder, { recursive: true });
fs.mkdirSync(shots, { recursive: true });
cp.execFileSync('git', ['init', '-q'], { cwd: folder }); // step 1: Initialize Repository

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'legion-tutorial-'));
const userDir = path.join(tmp, 'user');
fs.mkdirSync(path.join(userDir, 'User'), { recursive: true });
fs.writeFileSync(path.join(userDir, 'User', 'settings.json'), JSON.stringify({
  'workbench.startupEditor': 'none', 'workbench.tips.enabled': false, 'extensions.ignoreRecommendations': true,
  'workbench.quickOpen.closeOnFocusLost': false, 'window.commandCenter': false, 'chat.commandCenter.enabled': false,
  'chat.disableAIFeatures': true, 'workbench.secondarySideBar.defaultVisibility': 'hidden',
  'workbench.layoutControl.enabled': false, 'git.openRepositoryInParentFolders': 'never', 'telemetry.telemetryLevel': 'off',
  'update.mode': 'none', 'editor.minimap.enabled': false, 'window.restoreWindows': 'none',
}, null, 2));

const env = Object.assign({}, process.env, {
  LEGION_HOME: home,
  TUTORIAL_FOLDER: folder,
  TUTORIAL_SHOTS: shots,
  TUTORIAL_USER_DIR: userDir,
  TUTORIAL_MODE: argv.includes('--setup') ? 'setup' : 'full',
  TUTORIAL_CROP_TOP: '39', // the title bar, which says [Extension Development Host]
  PYTHONPATH: [repo, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
});
delete env.ELECTRON_RUN_AS_NODE;
delete env.LEGION_CONFIG;
for (const k of ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CODEX_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY',
  'GOOGLE_API_KEY', 'OPENROUTER_API_KEY', 'LEGION_GITHUB_TOKEN']) delete env[k];

const args = [folder, `--extensionDevelopmentPath=${extDir}`,
  `--extensionTestsPath=${path.join(__dirname, 'tutorial', 'index.js')}`,
  `--user-data-dir=${userDir}`, `--extensions-dir=${path.join(tmp, 'extensions')}`,
  '--disable-workspace-trust', '--skip-welcome', '--skip-release-notes', '--new-window'];
console.log(`Project: ${folder}\nLegion home: ${home}\nScreenshots: ${shots}\nProgress: ${path.join(shots, 'progress.log')}`);
const child = cp.spawn(code, args, { env, stdio: 'ignore' });
child.on('exit', (status) => {
  console.log(fs.existsSync(path.join(shots, 'progress.log')) ? fs.readFileSync(path.join(shots, 'progress.log'), 'utf8') : '(no progress log)');
  console.log(`VS Code exited with ${status}`);
  process.exit(status === null ? 1 : status);
});

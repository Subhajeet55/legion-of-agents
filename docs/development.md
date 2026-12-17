# Development

```
python -m unittest discover -s tests      # the CLI
cd vscode && node --test test/unit        # the extension's helpers
cd vscode && node test/run-integration.js # the extension inside a real VS Code (opens a window with a throwaway profile)
```

The tests use fake chat servers and never call a real model.

The README's demo shows that focus timer run. Its first half was photographed while the agents worked. The screen then switched off, so the second half shows the run's saved messages again in the same chat panel. The computer also slept for 80 minutes in the middle, which the 22 minutes leave out.

The tutorial's screenshots come from `cd vscode && node test/run-tutorial.js` (Windows only). It does the tutorial's steps in a real VS Code window with a throwaway profile, using your real providers and their plans, and saves a screenshot at each step. With `--setup` it stops before the run, so no model is called.

The CI workflow (`.github/workflows/ci.yml`) runs all three on Linux and Windows and the CLI tests on macOS, and builds both packages. See [CONTRIBUTING.md](../CONTRIBUTING.md) and [SECURITY.md](../SECURITY.md).

## What has been tested

This is an early version. The automated tests run on Windows, macOS and Linux with Python 3.10 to 3.14, against stand-ins for the models' apps. Runs with the real apps have only been done on Windows 11 so far.

- Live runs, all with the check passing: two Codex seats; Claude building and Codex reviewing (Codex found real Unicode bugs twice, Claude fixed them); Gemini planning, Claude building and Codex reviewing; and a team made with `legion setup` with a chosen model in every seat (the logs confirm each CLI ran the model it was given).
- The lower-cost `software-team`, on a small tip calculator: two builders in parallel, their work combined, tested and reviewed in about six minutes. The same team also built the focus timer in the README's demo, in 7 agent turns and about 22 minutes: its tester found a real failure on Python 3.10, the backend agent fixed it, and the reviewer approved. The other ready-made teams have not had a live run yet.
- The VS Code extension, tested inside VS Code 1.149: setting up a team, a run in the open folder through to a passing check, reopening it with a message, and stopping a watcher in the middle of a model call.
- OpenRouter: a live run with Claude building and an OpenRouter model reviewing. Ollama seats are tested against fake servers only so far.

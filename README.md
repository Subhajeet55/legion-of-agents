# Legion of Agents

**Draw a team of AI agents as a graph in VS Code. Claude, Codex, Gemini and GitHub Copilot do the work together, signed in with the subscriptions you already have.**

![Picking the software team, its graph, typing a goal, the agents working in turn, and the focus timer they built](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/images/demo.gif)

*A real run of the lower-cost software team, sped up from 22 minutes. The tester (Gemini) found that the backend's tests failed on Python 3.10 and sent them back to the backend agent (Codex), which fixed them.*

- **Start with a ready-made team.** Nine teams for software, mobile, AI apps, machine learning, data, DevOps, security and research. Each job has a model chosen from public tests, in a best-results and a lower-cost version.
- **You decide where each result goes.** Arrows hand work on, send it back for changes, or split it between agents that work in parallel in their own copies of the folder.
- **Agents keep their own tools.** Each one runs in its own app, with its web search, shell, MCP servers and skills.
- **You can step in.** Watch the conversation live, message any agent, or stop the run.
- **Open models too,** through OpenRouter, Ollama or any OpenAI-compatible API.

## Install

You need Python 3.10 or newer. No other Python packages are needed. [Tools from GitHub](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/graphs.md#tools-from-github), which the ready-made teams use, also need Git.

```
python -m pip install legion-of-agents
```

That gives you the `legion` command. Check it with `legion --version`. To update later, run `python -m pip install --upgrade legion-of-agents`.

- On macOS with Homebrew's Python, and on recent Linux, pip may refuse with *externally-managed-environment*. Then install [pipx](https://pipx.pypa.io) and run `pipx install legion-of-agents`. It puts `legion` on your PATH too.
- If your terminal says `legion` is not found, pip put it in a folder that is not on your PATH (pip's warning names the folder). Add that folder to PATH, or use `python -m legion_of_agents` in place of `legion`.
- For the newest code, before it is released: `python -m pip install git+https://github.com/Subhajeet55/legion-of-agents`.

Next, `legion providers` shows which LLM tools you already have. You need at least one, signed in: [Providers](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/providers.md#providers) says how to install each.

### The VS Code extension

It is not on the Marketplace yet. Get the `.vsix` file in one of two ways:

- **Download it** from the [latest release](https://github.com/Subhajeet55/legion-of-agents/releases/latest), under **Assets**.
- **Build it.** This needs [Node.js](https://nodejs.org) 18 or newer, and a copy of the repository:
  ```
  cd vscode
  npx @vscode/vsce@3 package --no-dependencies
  ```

Then install it: in VS Code, open the **Extensions** view (Ctrl+Shift+X), click **…** at the top of the view, choose **Install from VSIX…**, and pick the file. Or, in a terminal: `code --install-extension legion-of-agents-0.1.1.vsix`.

The extension runs the `legion` command, so install that first. If VS Code cannot find `legion` on your PATH, the extension tries `python -m legion_of_agents`. The `legion.command` setting overrides both. To work on the extension itself, open the `vscode` folder in VS Code and press F5 to run it in a development window.

## Quick start

**In VS Code:** open a folder, run **Legion: New Graph** from the command palette, and pick a team. Click **Run** and type your goal. The [tutorial](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/tutorial.md) goes through it step by step.

**In a terminal:**

```
legion providers                                                        # which model apps are ready
legion start "A booking page for my salon" --graph software-team:saver  # run a ready-made team
```

## Ready-made teams

| Team | Agents | Who |
|---|---|---|
| `software-team` | 5 | lead → frontend and backend together → qa → reviewer |
| `bugfix-team` | 3 | investigator → fixer → verifier |
| `mobile-team` | 3 | designer → developer → tester |
| `ai-app-team` | 4 | architect → builder and evaluator together → reviewer |
| `ml-team` | 4 | lead → data → modeler → evaluator |
| `data-team` | 4 | lead → engineer → analyst → checker |
| `platform-team` | 4 | lead → infra and delivery together → reviewer |
| `security-team` | 5 | lead → two auditors together → validator ↔ fixer |
| `research-team` | 6 | lead → three researchers together → writer → checker |

Leave out `:saver` for the strongest model for each job. Legion uses the models your computer has, and tells you what it replaced. [Why these sizes and models](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/teams.md).

## Before you run it

- **Agents change files without asking.** Commit your work first.
- **By default they have everything their own app has,** including the accounts you connected to it. Each app's automatic review checks risky actions, but it can be wrong. [What each agent may use and do](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/access.md).
- **A team uses several times as much of your plan as one agent.** For a small job, use one agent.

## Documentation

| Page | What is in it |
|---|---|
| [Tutorial](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/tutorial.md) | Your first project in VS Code, with pictures |
| [Graphs](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/graphs.md) | Kinds of node, parallel work, knowledge base, tools from GitHub, sharing |
| [Teams](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/teams.md) | Every team, model and tool, and the research behind them |
| [Providers, keys and costs](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/providers.md) | Setting up each model app, API keys, what a run costs |
| [Access](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/access.md) | What agents may do, and when they ask you |
| [Reference](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/reference.md) | Commands, the config file, how a run works |
| [Development](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/development.md) | Running the tests, and what has been tested |

## Status

This is an early version. The automated tests run on Windows, macOS and Linux, but runs with the real model apps have only been done on Windows 11 so far. If something breaks for you, please [open an issue](https://github.com/Subhajeet55/legion-of-agents/issues).

## License

Apache License 2.0: see [LICENSE](https://github.com/Subhajeet55/legion-of-agents/blob/main/LICENSE). You may use, change and share Legion of Agents, including in commercial work, as long as you keep the license and copyright notices. The license gives no right to use the name "Legion of Agents" for your own versions.

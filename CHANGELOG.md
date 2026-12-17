# Changelog

## 0.1.1 (not released yet)

- VS Code no longer underlines **Combine** nodes as an error in a graph file. It also describes the newer settings there: `job`, `access`, `effort`, `lean` and `level`.
- A shorter README with a demo. The details moved to pages in `docs/`.

## 0.1.0 (2026-12-17)

The first version, under the name Legion of Agents (it was called orchestra while it was being built).

- Teams of seats: Claude, Codex, Gemini and GitHub Copilot through their own command-line tools and subscriptions, and open models through OpenRouter, Ollama or any OpenAI-compatible API.
- Graphs: agents, checks, choices and outputs. An agent with several arrows picks one each time, and an agent with no arrow out reports back to the one that gave it work, so a lead can run a team (the `lead-and-team` template). Agents set to send to all work in parallel branches, in their own copies of the folder. A knowledge node gives every agent your files and written rules, read once when the run starts.
- Nine ready-made teams for software, bug fixing, mobile, AI apps, machine learning, data, DevOps, security and research. Each has a job, a task and GitHub tools for every agent, and two sets of models: best results or lower cost (`legion graph new software-team:saver`, `legion graph level`, and the **Models** box in the graph editor). `docs/teams.md` explains the sizes and the model choices.
- A **Combine** node puts the work of parallel agents together. Changes to different places are merged, and where two agents changed the same lines both versions are kept for the next agent to settle.
- Tools from GitHub for each agent, downloaded into the run and deleted after asking. A link can name an exact commit, and one folder of a large repository is fetched without the rest.
- Agents ask you with `ask_to_run` before a command that costs money, or one they cannot run themselves. The run waits, and the command runs in the agent's folder only if you allow it (`legion allow`/`legion deny`, or the buttons in the chat panel), once or for the rest of the run.
- Each agent message records the model that wrote it (Opus 5.5, gpt-6.2-astra, Gemini 4 Hydrogen and so on), as its CLI or API reports it. The chat panel, the runs list, the graph editor and `legion show` show it, and a seat with no model set shows its provider's default.
- Signing in with a subscription or an API key per seat; keys kept in the system's password store.
- An **Effort** box for each Claude, Codex, Gemini and Copilot agent in the graph editor, with the levels its CLI takes; the node shows the level.
- Claude, Codex, Gemini and Copilot agents have everything their own app gives you: web access, the shell, and your MCP servers, connectors and skills. The app's own automatic review checks risky actions, and agents are told to ask you before spending money. **Basic** access limits an agent to files and a few commands, and makes a short Claude turn cost about a tenth as much. Agents of a graph opened from someone else start with it. Claude agents can also have the full toolset without your MCP servers and skills.
- Agents with full access may install what their task needs, inside the project's folder. Programs installed there are found first by the next agent and by checks.
- Service keys: save the key of any cloud or web service in the system's password store, and choose which agents get it. Other agents do not see it, and a key an agent prints is hidden in the run's files.
- The README prices a run at API rates and lists what makes it cheaper.
- Sharing graphs as GitHub gists.
- A VS Code extension: runs, a live chat panel, a team setup, and a graph editor.

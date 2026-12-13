# Changelog

## 0.1.0 (not released yet)

The first version, under the name Legion of Agents (it was called orchestra while it was being built).

- Teams of seats: Claude, Codex, Gemini and GitHub Copilot through their own command-line tools and subscriptions, and open models through OpenRouter, Ollama or any OpenAI-compatible API.
- Graphs: agents, checks, choices and outputs. An agent with several arrows picks one each time, and an agent with no arrow out reports back to the one that gave it work, so a lead can run a team (the `lead-and-team` template). Agents set to send to all work in parallel branches, in their own copies of the folder. A knowledge node gives every agent your files and written rules, read once when the run starts.
- Tools from GitHub for each agent, downloaded into the run and deleted after asking.
- Agents that cannot run a command themselves (Gemini, chat-API models, or Claude and Copilot for programs outside their list) ask you with `ask_to_run`. The run waits, and the command runs in the agent's folder only if you allow it (`legion allow`/`legion deny`, or the buttons in the chat panel), once or for the rest of the run.
- Each agent message records the model that wrote it (Opus 5.5, gpt-6.2-astra, Gemini 4 Hydrogen and so on), as its CLI or API reports it. The chat panel, the runs list, the graph editor and `legion show` show it, and a seat with no model set shows its provider's default.
- Signing in with a subscription or an API key per seat; keys kept in the system's password store.
- An **Effort** box for each Claude, Codex, Gemini and Copilot agent in the graph editor, with the levels its CLI takes; the node shows the level.
- Lean Claude seats: only the built-in tools the work needs, none of your MCP servers or skills, and a system prompt the API can read from its cache on the next turn. A short turn costs about a tenth as much (`"lean": false` keeps your whole setup). The README prices a run at API rates and lists what makes it cheaper.
- Sharing graphs as GitHub gists.
- A VS Code extension: runs, a live chat panel, a team setup, and a graph editor.

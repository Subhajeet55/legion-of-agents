# Legion of Agents for VS Code

Let Claude, Codex, Gemini, GitHub Copilot and open models work on one goal together, with no human relaying messages between them. One plans, one builds, one reviews, or any mix you choose. Or draw the flow as a graph, with branches that run in parallel.

This extension is a front end for the Legion of Agents command-line tool, `legion`, which does the work. Install that first: see [Install](https://github.com/Subhajeet55/legion-of-agents#install) in the main README.

New to it? The [tutorial](https://github.com/Subhajeet55/legion-of-agents#tutorial-your-first-project-in-vs-code) builds a small app with a team of models, step by step.

## What you get

- **Runs** view in the activity bar: every run, with what it is doing now (working, waiting for you, finished).
- **Legion: Start a Run**: the goal, the models (your saved team, or choose them seat by seat), where they work (the open folder, or a new empty one), and a check command that must pass before the run counts as done.
- **Chat panel**: the conversation, live. Message the team, resume a paused run, stop one, open its folder.
- **Legion: Set Up Team**: how many models, and for each seat the provider, model, role and name, picked from the models you actually have. Saved for all projects, or for the open project only (`legion.json`).
- **Legion: New Graph**: a canvas for `.legion.json` files. Add agents (each with one task), checks that run your tests, choose nodes and an output; drag from a node's dot to another node to connect them. An agent with several arrows picks one each time, like a lead handing out tasks, and an agent with no arrow out reports back to it (start from the **lead-and-team** graph). Labeled arrows (like `approved` and `changes needed`) name the choices. Set **Hands its result to: All of them at once** to run agents in parallel instead, each in its own copy of the folder. A **+ Choose** node then lets you keep the best result, and a **+ Combine** node puts all of them together. **+ Knowledge** adds a knowledge base: files (picked with **Add files…** or **Add a folder…**) and written rules that every agent reads on every turn, such as your team's rules and limits. Problems show in the side panel as you edit, and **Run** starts the graph. It is an ordinary file, so undo, save and git work as usual; **Edit as JSON** opens the text.
- **Ready-made teams**: **New Graph** offers nine teams (software, bug fixing, mobile, AI apps, machine learning, data, DevOps, security and research), with a job, a task and GitHub tools for every agent. Choose **Best results** or **Lower cost**, and switch later with the **Models** box in the graph's panel. Legion picks models this computer can use. [The teams, and why they look like this](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/teams.md).
- **Tools from GitHub**: each agent can list GitHub links (a repository, or one folder such as a skill). They are downloaded into the run when it starts. When the run finishes, VS Code asks whether to delete them; the chat panel also has a **Delete tools** button, and **Legion: Delete a Run's Downloaded Tools** does the same from the palette or the Runs view.
- **Choices in the chat**: when parallel branches finish, the chat panel shows each result with **Keep this one** and **Open its folder**.
- **What each agent can use**: in the graph editor, **Can use** gives a Claude, Codex, Gemini or Copilot agent everything its own app has (the default): web access, its shell, and the MCP servers, connectors and skills you set up in it. The app's own automatic review checks risky actions. These agents may also install what their task needs, inside the project's folder. A Claude agent can have **its own tools, without my MCP servers and skills**, which costs less. **Basic** limits an agent to files and a few commands.
- **Service keys**: save the key of a cloud or web service (Runpod, Modal, Vultr, AWS or any other) and tick it on the agents that may use it. Only those agents get it. They can spend money on that account, so set a spending limit there.
- **Effort**: in the graph editor, Claude, Codex, Gemini and Copilot agents have an **Effort** box with the levels their CLI takes (Codex: low to ultra; Claude: low to max). Leave it on the default, or lower it where the work is simple, since higher effort uses more tokens. The node shows the level you chose.
- **Which model each agent uses**: the chat shows the provider and model next to each agent (for example claude · Opus 5.5) and on each message, the runs list shows them in each run's tooltip, and the graph editor shows each agent's model, or the default it will get when you leave the model empty.
- **Commands you allow**: an agent asks before a command that costs money, or one it cannot run itself (such as a model from OpenRouter or Ollama). The chat shows the exact command with **Run it**, **Always run it in this run** and **Don't run it**. Nothing runs until you answer. If you allow it, Legion runs it in the agent's folder and gives the agent the output.
- **Paid models**: a run with a paid OpenRouter model waits until you choose **Start**, so nothing is spent unless you agree. A model name OpenRouter does not list exactly stops the run, with the exact names to use.
- **Legion: Check Providers**: which providers are installed and signed in, with a shortcut to sign in to the ones that are not.
- **API keys**: **Legion: Save an API Key** takes a key in a hidden box and keeps it in your system's password store (Windows Credential Manager, or the Keychain or Secret Service through the CLI). In the graph editor, Claude, Codex and Gemini agents have **Signs in with**: your subscription, or an API key (paid per use). Keys never go in a graph file. **Legion: Remove a Saved API Key** deletes one, after asking.
- **Sharing graphs**: **Share** in the graph editor makes the graph a GitHub gist in your account, using VS Code's own GitHub sign-in with only the gist permission. You choose link-only or public each time. **Legion: Open a Shared Graph** takes a link, saves the graph in your folder and says what it would run: its check commands, the tools it downloads, and which agents use API keys. Settings that could run other programs or send your keys elsewhere are removed, and its agents start with basic access. **Legion: Browse Shared Graphs** lists yours, or a GitHub user's public ones.

The watcher runs in a VS Code terminal named after the run, so every step is visible. Closing that terminal, or pressing Ctrl+C in it, stops the run; Resume starts it again where it stopped.

When the agents work in your open folder, they change files without asking. The extension warns you the first time for each folder. Commit your work first.

## Settings

- `legion.command`: how to run the CLI, as a list, for example `["python", "-m", "legion_of_agents"]`. Empty (the default) tries `legion`, then `python -m legion_of_agents`.

## Tests

```
node --test test/unit
node test/run-integration.js
```

The second opens VS Code with a throwaway profile and runs the extension against a fake model server.

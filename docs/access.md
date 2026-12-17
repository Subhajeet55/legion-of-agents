# What each agent may use and do

## Everything its own app has (the default)

Claude, Codex, Gemini and Copilot agents work as they do when you use them yourself: all their built-in tools, the shell, web search and page fetching, and the MCP servers, connectors, plugins and skills you set up in them. What that includes depends on the app. Copilot, for one, fetches pages but has no search tool.

When you use them yourself, they ask you before risky actions. In a run nobody is there to answer, so each app's own automatic review decides instead:

| Agent | Review | Legion runs it with |
|---|---|---|
| Claude | Claude Code's auto mode | `--permission-mode auto` |
| Codex | A reviewer for anything outside the `workspace-write` sandbox | `--approve-for-me` |
| Gemini | Antigravity's auto mode | `--mode auto` |
| Copilot | Copilot's safety judge | `--assisted-approval` |

Legion never adds the options that skip every check.

- **Know what this means.** A reviewer is a model, and it can be wrong. These agents can act through the accounts you connected to their apps, such as your mail or files. Use basic access where the work does not need them.
- **Each agent is told to ask you first** before anything that costs money, sends or publishes something, or changes something outside its folder, unless you already told it to do exactly that. This is an instruction it follows, not a lock.
- **An older CLI without such a review** gets basic access, and the watcher says so. Update the CLI for the rest.

**They may install what the job needs.** These agents can install any program or library without asking you. They are told to keep it in the project's folder (Python packages in `.venv`, npm packages in the project) and never in your computer's own Python, to check the name and the source first, and to say what they installed. Legion puts the project's own programs first, so the next agent, and a Check node's command, find them. An agent with basic access, or a chat-API model, has to ask you to run the install.

**Claude can leave out what you set up yourself.** Under **Can use**, choose **Its own tools, without my MCP servers and skills** (in the file: `"access": "full", "lean": true`). It keeps the shell, the web and its automatic review. In our test a five-step turn that installed and used a package cost $0.06 with Sonnet, because nothing of your own setup is in its prompt.

## Basic access

Choose **Basic** under **Can use** in the graph editor, or set `"access": "basic"`. It costs less with Claude, and it is what the agents of a [shared graph](graphs.md#sharing-graphs) start with. Each agent's prompt says which commands it may run, so it does not waste its turn on refused ones:

- **Claude**: edits files (`--permission-mode acceptEdits`) and runs only the shell commands in `allowed_tools` (by default `python`, `py`, `pytest` and `node`). Anything else is refused, and the watcher prints a note for each refused call. Its PowerShell tool is turned off so every command goes through that allowlist. Allowing `python` lets it run any Python code. It gets none of your MCP servers or skills, and only the built-in tools a coding agent needs.
- **Codex**: `--sandbox workspace-write`, so it writes only inside the shared folder and its commands have no network, with no approvals.
- **Gemini (agy)**: `--mode accept-edits` edits files in the shared folder; shell commands are refused, since nobody can approve them. agy then ends the agent's turn with no reply, so the agent is told this in its prompt, and if it tries anyway it gets one retry that names the refused command. agy ignores allow rules given for one session (`--settings`) when it runs headless, so Gemini runs commands only by asking you (below).
- **Copilot**: edits files (`--allow-tool write`) and runs only the shell commands its `allow_tools` allow (by default `python`, `py`, `pytest` and `node`), plus commands Copilot knows only read. Anything else is refused, Copilot carries on without it, and the watcher prints a note for each refused call. Its built-in GitHub tools are turned off (`--disable-builtin-mcps`), since they would act as your own GitHub account. Short prompts go on the command line; a prompt too long for one goes into a temporary file that Copilot reads, deleted after the turn.

Chat-API seats (OpenRouter, Ollama and others) have no tools at all, so `access` does not apply to them. They see the folder only as pasted text and change it only through the watcher's path checks.

Codex runs are `--ephemeral`, so they do not fill your Codex history.

Every call counts against that account's limits. Keep `max_turns` low until you trust a setup.

## When an agent asks to run a command

An agent can ask you to run a command: one its app's review refused, one that costs money, or any command for an agent that cannot run it itself (a chat-API model, or an agent with basic access; Codex with basic access does not ask). The agent adds `"ask_to_run": ["python -m unittest -q"]` to its reply, and the run pauses:

- The chat panel shows the exact command lines with three buttons: **Run it**, **Always run it in this run** and **Don't run it**. The badge says *waiting for your OK*. In a terminal, use `legion allow` or `legion deny`.
- **Nothing runs until you answer.** If you allow it, the watcher runs those exact lines in the agent's folder, or in its branch's copy. It runs them one at a time, without a shell, with the check timeout. The environment holds the service keys you gave that agent, and no others. The output goes into the chat and to the agent, which then takes its next turn. Running them is not an agent turn.
- **Always run it in this run** remembers those exact lines for that agent, so the next time it asks for one of them it runs without asking. Nothing is remembered after the run.
- **Don't run it** tells the agent to finish without it and to say what should be run.
- Only what the agent asked for can run. Each entry must be one simple command that starts with a program's name: lines with `&&`, `;`, `|`, redirection or `$(...)` are refused, and the agent is told so. At most three lines at a time.

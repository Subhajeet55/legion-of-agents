# Reference

The command line, the config file, and how a run works.

## Your own team in a terminal

Without a graph, a team is a list of seats, and each agent picks who goes next.

```
legion providers          # which LLMs are installed and signed in, and how to set up the rest
legion setup              # choose how many models work together and which LLM each one is
legion start "your goal" --check "python -m pytest -q"
```

`setup` asks how many seats you want (2 to 8), then for each seat: the provider, the model (it lists them), the role and a name. It saves the team to `~/.legion/config.json`, and every `start` uses it.

The check command is how a run ends: when an agent says the goal is met, the watcher runs the check in the shared folder. If it passes, the run is finished. If it fails, the output goes back to that agent and the work goes on.

By default each run gets a new empty folder. To have the agents work on a project you already have, add `--here` (the current folder) or `--workspace PATH`. They change files there without asking, so commit your work first.

## Choosing seats on the command line

Skip the saved team for one run with `--seat`, once per seat, in turn order:

```
--seat [NAME=]PROVIDER[:MODEL][@ROLE]
```

```
legion start "Port utils.js to TypeScript" --seat claude:opus@builder --seat codex@reviewer
legion start "Design a rate limiter" --seat gemini@planner --seat claude@builder --seat codex@reviewer --seat critic=openrouter:nvidia/nemotron-3.5-super-vl:free@reviewer
legion start "Two Codex models argue it out" --seat codex:gpt-6.2-sol@builder --seat codex:gpt-6-luna@reviewer
```

Leave out the model to use that CLI's own default. Leave out the role and you get builder and reviewer for two seats, or planner, builder, then reviewers for three or more. A seat's name is the provider's name unless you give one (`critic=...`); two seats with the same provider become `codex` and `codex-2`.

`legion models <provider>` lists the models you can use.

### Which model each agent uses

Every agent message in the chat records the model that wrote it, as its CLI reports it:

- Claude names the model in its result.
- Codex prints it before it starts.
- Copilot names it in its events, including the model its auto mode chose.
- Gemini's `agy` names it only in its log. Legion has agy write that log to a temporary file and deletes the file once it has read the model, because the log also names your account.
- Chat APIs (OpenRouter, Ollama, OpenAI-compatible) return it with each answer. OpenRouter's auto router returns the model it picked.

The chat panel shows the model on each message and next to each agent's name, the runs list shows it in each run's tooltip, and `legion show` prints it after the sender.

A seat with no model set uses its CLI's default. `legion providers`, `legion team`, `legion models <provider>`, **Check Providers** and the graph editor name that default: the model the CLI's own settings name (`model` in `~/.codex/config.toml`; `model` in `~/.claude/settings.json`, or `ANTHROPIC_MODEL`), or else the model Legion saw that provider use on its last turn with no model set, kept in `~/.legion/models.json`. Until a provider's first turn, its default may be unknown; then it says *default model*.

## Commands

| Command | What it does |
|---|---|
| `legion setup` | Interactive: number of seats, provider, model, role and name for each, turn limit. With `--seat` flags it saves those seats without asking. |
| `legion providers` | Status of every provider, and how to set up the ones that are not ready. |
| `legion auth` / `auth set NAME` / `auth remove NAME` | Sign-ins and saved API keys / save a key (typed hidden, or `--stdin`) / delete one (asks first). `auth keys` lists only the keys. |
| `legion auth login github` / `auth logout github` | Sign in to GitHub for sharing graphs / forget that sign-in. |
| `legion models <provider>` | The models one provider offers (`--all` adds OpenRouter's paid models). |
| `legion team` | The saved team. |
| `legion start "goal"` | Create a run and watch it. Options: `--seat` (repeat), `--check`, `--here` or `--workspace PATH` (work in an existing folder), `--to SEAT` (who goes first), `--max-turns`, `--name`. |
| `legion new "goal"` | Create a run without watching it. |
| `legion watch [run]` | Run or resume the watcher (default: the newest run). |
| `legion say "text" [--to SEAT]` | Add your own message to a run. |
| `legion show [run] [--full]` | Print a run's chat. |
| `legion runs` | List recent runs. |
| `legion start "goal" --graph FILE` | Run a graph instead of a team: a `.legion.json` file, or a built-in name such as `software-team:saver`. |
| `legion graph templates` / `graph new NAME -o FILE` | The [ready-made teams](graphs.md#ready-made-teams) and other built-in graphs, and a copy of one to edit. |
| `legion graph level FILE best` / `graph level FILE saver` | Switch a ready-made team's models: best results, or lower cost. |
| `legion graph check FILE` / `graph show FILE` | What would stop a graph from running / the graph as text. |
| `legion choose N [--run RUN]` | Keep parallel result N when a graph run waits for your choice. |
| `legion allow [--always] [--id N] [--run RUN]` | Run the commands an agent asked for, in its folder, and give it the output. `--always` runs the same commands again without asking for the rest of the run. |
| `legion deny [--id N] [--run RUN]` | Do not run them. The agent is told to go on without them. |
| `legion graph share FILE [--public]` / `graph open LINK` / `graph shared [--user NAME]` | Share a graph as a gist (asks first) / save a shared graph and see what it runs / list shared graphs. |
| `legion tools` / `tools clean RUN` | Runs that still hold downloaded GitHub tools / delete a run's tools (asks first; `--finished` for every finished run). |

`Ctrl+C` stops the watcher, and `legion watch` resumes where it stopped. Only one watcher can run per run. A message from you to a finished run reopens it.

`setup`, `providers`, `models`, `team`, `runs`, `new`, `graph templates` and `graph check` take `--json` for scripts (the VS Code extension uses it).

## How it works

```
chat.jsonl ──(new line)──► watcher
                             │ newest message is for an agent and not yet handled
                             ▼
                  run that agent with its role, the goal and the chat so far
                             │ reply
                             ▼
                  pull out the JSON → check it → retry once if it is broken
                             │
                             ▼
                  append {id, from, to, status, content, ts} ──► watcher sees the new line
```

Each run is a folder in `~/.legion/runs/`:

```
<date>-<name>/
  chat.jsonl    the conversation, one message per line
  workspace/    the shared folder every agent works in (not made when the run uses an existing folder)
  turns/        the exact prompt and raw output of every agent call (read these when something goes wrong)
  run.json      the goal, the team and the settings for this run
  state.json    which message the watcher handled last, and the turn count
```

A message:

```json
{"id": 7, "from": "claude", "to": "codex", "status": "continue", "content": "Parser done; test_parser.py passes. Please review.", "ts": "2026-12-12T10:31:04+05:30", "model": "claude-opus-5-5"}
```

An agent writes only `to`, `status` and `content`; the watcher adds `id`, `from`, `ts` and `model` (the model that wrote it). Every provider is held to this shape by its own structured-output option, and the watcher checks it again. A reply that still does not fit gets one retry, and then the run pauses for you.

`status` is one of:

- `continue`: the watcher runs whoever `to` names.
- `done`: the watcher runs the check command. If it passes, the run ends. If it fails, the output goes back to that agent. With no check command, `done` ends the run, marked as not verified.
- `stuck`: the run pauses for you.

You can also add a line to `chat.jsonl` by hand. Missing fields get defaults (`from` human, `to` the first seat). A message you add while an agent is working is seen by the next agent, not the one already working.

### The watcher pauses for you when

- a message is addressed to `human` (reply with `legion say`);
- an agent asked to run commands it cannot run itself (answer with `legion allow` or `legion deny`, or in the chat panel);
- `max_turns` agent turns have run (any message from you grants another `max_turns`);
- no file in the shared folder changed for `stall_turns` turns in a row (set it to 0 for discussion-only goals);
- an agent's CLI failed or timed out, or its reply was malformed twice. The reason is written into the chat.

### Chat-API seats have no tools

OpenRouter, Ollama and other chat APIs answer a message and nothing more: the model cannot open files or run commands. So the watcher pastes the shared folder's text files into its prompt (binary files are listed, not shown) and tells the model so. A seat with `"can_write": true` (the default for a builder) may send whole files back, and the watcher writes them. Only plain relative paths inside the shared folder are allowed: no `..`, no absolute paths, nothing in `.git` or `node_modules`, at most 500 KB a file. It cannot run tests itself, but it can ask you to have them run (see [When an agent asks to run a command](access.md#when-an-agent-asks-to-run-a-command)), and you can pair it with a seat that can run them, or rely on the check command.

## The config file

`legion setup` writes `~/.legion/config.json`. A `legion.json` in the current folder takes its place, which is handy for a team per project; `--config PATH` and the `LEGION_CONFIG` variable work too. `LEGION_HOME` moves the whole `~/.legion` folder.

```json
{
  "seats": [
    {"name": "gemini", "provider": "gemini", "role": "planner"},
    {"name": "claude", "provider": "claude", "model": "sonnet", "role": "builder"},
    {"name": "codex", "provider": "codex", "role": "reviewer", "effort": "medium"}
  ],
  "max_turns": 20,
  "stall_turns": 6,
  "turn_timeout_seconds": 1800,
  "check_command": null
}
```

The first seat goes first. A role is `planner`, `builder`, `reviewer`, a path to your own `.md` file, or a sentence ("Security auditor: looks for injection bugs and unsafe input handling"). Its first line is how the other agents see that seat. Each run keeps a copy of its team, so changing the config does not affect runs already started.

Optional settings per seat (each provider has working defaults):

| Key | Provider | Meaning |
|---|---|---|
| `model` | all | Model id; leave it out for the CLI's default. |
| `auth`, `key` | `auth`: claude, codex, gemini; `key`: all | `subscription` (default) or `api-key`; the name of the saved key to use (default: the provider's). |
| `access` | claude, codex, gemini, copilot | `full` (the default): everything the CLI has. `basic`: files and a few commands. A seat that sets any of the permission options below, and no `access`, gets `basic`. |
| `service_keys` | all | The services whose saved keys this agent's commands get, such as `["runpod"]`. |
| `exe`, `extra_args` | CLIs | Commands or paths to try (first found wins); extra arguments for that CLI. |
| `allowed_tools`, `disallowed_tools`, `permission_mode` | claude | Tool permission rules, such as `Bash(python:*)`. |
| `lean`, `builtin_tools`, `effort` | claude | `true` for none of your MCP servers and skills, and only the built-in tools a coding agent needs (the default with basic access); the built-in tools it gets, as a list or `"default"` for all; `--effort`. |
| `sandbox`, `auto_review`, `effort` | codex | `--sandbox` mode (default `workspace-write`); whether Codex reviews what may run outside it (`--approve-for-me`); reasoning effort (default `high`). |
| `allow_tools`, `deny_tools`, `auto_review`, `builtin_mcps`, `effort` | copilot | `--allow-tool` and `--deny-tool` rules, such as `shell(python:*)` or `write`; `--assisted-approval`; its built-in GitHub tools; `--reasoning-effort`. |
| `mode`, `effort`, `settings` | gemini | `--mode` (default `auto`; `accept-edits` with basic access), `--effort`, and an agy settings object for that call only. |
| `host`, `options`, `think` | ollama | Server address; model options such as `num_ctx`; thinking on or off. |
| `base_url`, `api_key_env`, `response_format`, `extra_body`, `headers`, `temperature` | openrouter, openai-compatible | API address; a variable holding the key (used before the saved key); `json_schema`, `json_object` or `none`; extra request fields and headers. |
| `can_write`, `snapshot_chars` | chat APIs | Whether the model may write files; how much of the folder goes into its prompt. |

`setup` and `--seat` pick the right `response_format` for each OpenRouter model from OpenRouter's model list.

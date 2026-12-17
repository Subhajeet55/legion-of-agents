# Graphs: you decide where each result goes

A team passes messages in a circle, and each agent picks who goes next. A graph lets you draw the flow instead: which agent gets the goal, where each one's result goes, where the tests run, and where you step in. Each agent in a graph has one job, written as its task, so its prompt stays small.

```
legion graph templates                               # the ready-made teams and other built-in graphs
legion graph new best-of-two -o best.legion.json     # a copy you can edit
legion start "Add a slugify helper with tests" --graph best.legion.json --here
```

In VS Code you draw it: **Legion: New Graph** opens a `.legion.json` file in a canvas where you add nodes, drag arrows between them, and write each agent's task in a side panel.

A graph has seven kinds of node:

| Node | What it does |
|---|---|
| **human** | You. The goal starts here; its arrows say which agents start. |
| **agent** | A model with one task: provider, model, task, what it sees (`inputs`: only what is sent to it and its own replies; `full`: the whole run on its line of work), and optional tools from GitHub. |
| **check** | Runs a command in the folder, such as your tests. Exit code 0 follows its `pass` arrows, anything else its `fail` arrows. With no `fail` arrow, the work goes back to whoever sent it. |
| **choose** | Waits for parallel branches, and you keep the best result. For agents that tried the same task. |
| **combine** | Waits for parallel branches, and puts everything they changed together. For agents that did different parts. |
| **output** | The end of the run. |
| **knowledge** | Files and written rules that every agent reads: your rules, limits and facts. It takes no arrows. See [Knowledge base](#knowledge-base). |

Arrows decide where work goes:

- **An agent with several arrows picks one each time**, like a lead handing out tasks. Its reply names the choice, and only that arrow fires. A labeled arrow's choice is called by its label: a reviewer with `approved` and `changes needed` arrows makes a review loop. An unlabeled arrow's choice is called by the node it points to.
- **An agent with no arrow out reports back** to the agent that gave it the work. So a lead with arrows to a builder, a tester and the output hands out one task at a time, reads each report, and decides what comes next; that is the `lead-and-team` template. When a worker gets stuck and you answer it, its result still goes back to the lead.
- **To run agents in parallel**, set the agent's `"sends": "all"` (in VS Code: **Hands its result to: All of them at once**). Its unlabeled arrows then all fire, and the targets work **in parallel**, each in **its own copy of the folder**, so they cannot overwrite each other's files. When the branches reach a choose or output node, the run waits, shows you each branch's result, and you keep one (`legion choose N`, or the buttons in the VS Code chat panel). The kept branch's files are written into the real folder, and the others stay in the run's `branches/` folder for you to compare. Two or more arrows from the human node always start in parallel.
- **A combine node puts parallel work together** without asking you. Files only one branch changed are taken as they are, and changes in different places of the same file are merged. If two branches changed the same lines, the folder keeps one version, the other is saved next to it as `<file>.from-<agent>`, and the next agent is told to settle it first. The next agent gets every branch's result.

A small graph file:

```json
{
  "name": "Review loop",
  "nodes": [
    {"id": "human", "type": "human"},
    {"id": "builder", "type": "agent", "provider": "claude", "task": "Builder: write the code and run its tests."},
    {"id": "reviewer", "type": "agent", "provider": "codex", "task": "Reviewer: approve only what you checked."},
    {"id": "end", "type": "output"}
  ],
  "edges": [
    {"from": "human", "to": "builder"},
    {"from": "builder", "to": "reviewer"},
    {"from": "reviewer", "to": "builder", "label": "changes needed"},
    {"from": "reviewer", "to": "end", "label": "approved"}
  ]
}
```

## Ready-made teams

Nine graphs that split work the way real teams do. Every agent has a job, a task, and tools from GitHub for that job.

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

Each one comes with two sets of models:

```
legion graph new software-team -o app.legion.json         # best results: the strongest model for each job
legion graph new software-team:saver -o app.legion.json   # lower cost
legion graph level app.legion.json best                   # switch an existing file
legion start "A booking page for my salon" --graph software-team:saver --here    # or run one as it is
```

In VS Code, **New Graph** asks for the team and then the models, and the graph's panel has a **Models** box to switch.

- **It uses what you have.** Each job has a list of models, best first, and Legion takes the first one that is installed, signed in and in your model list. With one subscription, a team still works, and you are told what was replaced.
- **They are ordinary graphs.** Change any task, model, tool or arrow. Switching the level changes only the models.
- **A team costs more than one agent.** For a small task, use one agent or the `review-loop` graph.

**[docs/teams.md](teams.md)** has the model for every job and why, the research behind the team sizes, and every tool with its link.

## Knowledge base

A knowledge node holds what the whole team must know: coding rules, limits, the project's facts. Every agent gets it in its prompt, on every turn, so it does not need an arrow.

```json
{"id": "rules", "type": "knowledge", "files": ["RULES.md", "docs/limits.md", "docs/team"],
 "text": "Use Python 3.12 and the standard library only."}
```

- **`files`** are text files (`.md`, `.txt`, `.json`, code), read from the graph file's folder, or given with a full path. A folder means the text files in it, skipping hidden folders and `node_modules`. **`text`** is rules you write in the graph itself.
- **They are read once, when the run starts.** The run keeps that copy in its folder (`knowledge.md`, which shows exactly what the agents read), so changing a file during a run, whether you do it or an agent does, changes nothing until the next run.
- **Agents are told to follow it** in everything they do. Above 20,000 characters you get a warning, because every agent reads all of it on every turn, which uses your plan limits faster. Above 120,000 characters the graph cannot run.
- **It is checked like the rest of the graph:** a missing file, a file that is not text (a PDF or an image), or a file that looks like it holds a key or token stops the run before any model is called.
- **Sharing a graph uploads the written rules, but only the names of the files**, never their contents or the folders they are in. Whoever opens the graph puts their own copies next to it.

In VS Code, **+ Knowledge** adds the node. In its panel, **Add files…** and **Add a folder…** open VS Code's own file picker, and **Rules written here** takes the text.

## Tools from GitHub

Any agent node can list GitHub repositories as tools, for example a command-line program, a library, or one skill folder from a collection:

```json
{"id": "builder", "type": "agent", "provider": "claude", "task": "Builder: turn the PDFs into Markdown.",
 "tools": ["https://github.com/owner/pdf-tool", "https://github.com/owner/skills/tree/main/skills/pdf"]}
```

- **When the run starts**, each tool is downloaded into the run's own `tools/` folder. It is pinned to the commit it got and has no git history. To get the same version in every run, put the full commit in the link: `…/tree/<40-character commit>/skills/pdf`. A link that cannot be downloaded stops the run before any model is called.
- **The agent is told** where each tool is and what its README (or `SKILL.md`) says. It gets read access to the tools folder, through `--add-dir` for Claude, Codex and Antigravity. Chat-API agents (Ollama, OpenRouter) cannot run programs, so they get the README as reference.
- **Legion of Agents installs and runs nothing itself.** The agent decides how to use a tool, within the same limits it has without tools (see [What each agent may use and do](access.md#what-each-agent-may-use-and-do)).
- **When the run finishes, you are asked** whether to delete the downloaded tools: in the terminal as a yes/no question, and in VS Code as Delete/Keep. Nothing is deleted without a yes. If you reopen the run later, the tools are downloaded again. `legion tools` lists the runs that still hold tools, and `legion tools clean RUN` (or `--finished`) deletes them, after asking.

Only public repositories work, and git 2.25 or newer must be installed. A link with a branch name that contains `/` is not supported. Add only repositories you trust: the agent reads their instructions and may run their code.

`legion graph check FILE` lists what would stop a graph from running. The graph's `settings` take `max_turns` (agent turns before the run pauses for you), `max_parallel` (models working at once) and `share_dependency_folders`. By default, branch copies link to `node_modules` and `.venv` instead of copying them. On drives without links (FAT and exFAT), those folders are copied instead.

## Sharing graphs

A graph can be shared as a GitHub gist in your own GitHub account. There is no Legion of Agents server, and nothing else is uploaded.

```
legion auth login github                  sign in (once)
legion graph share my.legion.json      share it; only people with the link can open it
legion graph share my.legion.json --public   also list it on your GitHub profile
legion graph open LINK                    save someone's graph here, and see what it would run
legion graph shared [--user NAME]         your shared graphs, or someone's public ones
```

- **Signing in**: Legion of Agents uses the GitHub CLI's sign-in when `gh` is installed and signed in. Otherwise `auth login github` asks for a token that may only create gists, and keeps it like an API key. In VS Code, the editor's own GitHub sign-in is used.
- **Sharing asks first** (or takes `--yes`), and refuses a graph with problems or anything that looks like a key. Sharing the same file again updates its gist. GitHub cannot turn a secret gist public, so `--public` on a graph shared secretly makes a new link.
- **Opening someone's graph runs nothing.** It saves the file and lists the commands its checks run, the tools its agents download, and the agents that use API keys. Settings that could run other programs or send your keys elsewhere (`exe`, `extra_args`, permissions, `service_keys`, `base_url`, `host`, `headers`, `key` and the like) are removed, unless you open it with `--keep-settings`. Its agents get basic access, so a stranger's instructions do not reach your MCP servers and connectors; change that in the graph editor for an agent whose task you have read. Read the agents' tasks before you run it: they are prompts written by someone else.

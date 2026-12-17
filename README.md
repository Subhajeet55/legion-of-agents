# Legion of Agents

Let Claude, Codex, Gemini, GitHub Copilot and open models work on one goal together, with no human relaying messages between them.

You pick how many models take part and which LLM sits in each seat. One plans, one builds, one reviews, or any mix you like. Or draw the flow as a graph: which model's result goes to which, with branches that run in parallel in their own copies of the folder, so you keep the best one. They talk through a shared chat file, and a watcher program passes each message to the model it is addressed to. Claude, Codex and Gemini run through their own command-line tools, signed in with the subscriptions you already have, so there are no per-token API bills. Open models come in through OpenRouter's free tier, Ollama, or any OpenAI-compatible API.

A real run, with a team made in `legion setup` (the summaries are cut to one line; `legion show` prints the whole chat):

```
$ legion start "Create wordcount.py with a function count_words(text) ... Add unit tests in test_wordcount.py." --check "python -m unittest -q"
Team for this run
  1. gemini         gemini             gemini-4-hydrogen-low                  Planner  (goes first)
  2. claude         claude             sonnet                                 Builder
  3. critic         codex              gpt-6-luna                             Reviewer
  max 12 turns, 1800s per turn, check: python -m unittest -q

[20:24:35] gemini is working on #1 …
[20:24:54] #2 gemini -> claude [continue] 19s  Plan: 1. Create `wordcount.py` with `count_words(text)` returning a dict mapping each lowercase word to its c…
[20:24:54] claude is working on #2 …
[20:25:19] note: claude was refused 1 tool call(s): cat > wordcount.py <<'EOF'
[20:25:19] #3 claude -> critic [continue] 25s  I created wordcount.py and test_wordcount.py in the shared folder. I ran `python -m unittest -q` there, and i…
[20:25:19] critic is working on #3 …
[20:25:41] #4 critic -> gemini [done] 22s  Reviewed `wordcount.py` and `test_wordcount.py` and ran `python -m unittest -q`; all 10 tests pass. `count_wo…
[20:25:41] running check: python -m unittest -q
[20:25:41] run finished. `legion show` prints the whole chat.
```

(The refused call comes from [basic access](#basic-access), which this run used: Claude may then run only a few commands, so it wrote the file with its edit tool instead.)

New to it? The [tutorial](#tutorial-your-first-project-in-vs-code) builds a small app with a team of models, step by step, in VS Code.

## Install

You need Python 3.10 or newer. No other Python packages are needed. [Tools from GitHub](#tools-from-github), which the ready-made teams use, also need Git.

```
python -m pip install legion-of-agents
```

That gives you the `legion` command. Check it with `legion --version`. To update later, run `python -m pip install --upgrade legion-of-agents`.

- On macOS with Homebrew's Python, and on recent Linux, pip may refuse with *externally-managed-environment*. Then install [pipx](https://pipx.pypa.io) and run `pipx install legion-of-agents`. It puts `legion` on your PATH too.
- If your terminal says `legion` is not found, pip put it in a folder that is not on your PATH (pip's warning names the folder). Add that folder to PATH, or use `python -m legion_of_agents` in place of `legion`.
- For the newest code, before it is released: `python -m pip install git+https://github.com/Subhajeet55/legion-of-agents`.

Next, `legion providers` shows which LLM tools you already have. You need at least one, signed in: [Providers](#providers) says how to install each.

### The VS Code extension

It is not on the Marketplace yet. Get the `.vsix` file in one of two ways:

- **Download it** from the [latest release](https://github.com/Subhajeet55/legion-of-agents/releases/latest), under **Assets**.
- **Build it.** This needs [Node.js](https://nodejs.org) 18 or newer, and a copy of the repository:
  ```
  cd vscode
  npx @vscode/vsce@3 package --no-dependencies
  ```

Then install it: in VS Code, open the **Extensions** view (Ctrl+Shift+X), click **…** at the top of the view, choose **Install from VSIX…**, and pick the file. Or, in a terminal: `code --install-extension legion-of-agents-0.1.0.vsix`.

The extension runs the `legion` command, so install that first. If VS Code cannot find `legion` on your PATH, the extension tries `python -m legion_of_agents`. The `legion.command` setting overrides both. To work on the extension itself, open the `vscode` folder in VS Code and press F5 to run it in a development window.

## Quick start

```
legion providers          # which LLMs are installed and signed in, and how to set up the rest
legion setup              # choose how many models work together and which LLM each one is
legion start "your goal" --check "python -m pytest -q"
```

`setup` asks how many seats you want (2 to 8), then for each seat: the provider, the model (it lists them), the role and a name. It saves the team to `~/.legion/config.json`, and every `start` uses it.

The check command is how a run ends: when an agent says the goal is met, the watcher runs the check in the shared folder. If it passes, the run is finished. If it fails, the output goes back to that agent and the work goes on.

By default each run gets a new empty folder. To have the agents work on a project you already have, add `--here` (the current folder) or `--workspace PATH`. They change files there without asking, so commit your work first.

## In VS Code

The extension in [`vscode/`](https://github.com/Subhajeet55/legion-of-agents/tree/main/vscode) puts the same thing in the editor:

- A **Runs** view in the activity bar lists your runs, with what each one is doing.
- **Legion: Start a Run** asks for the goal, the models (your saved team, or pick them seat by seat), the folder (the open project, or a new empty one) and a check command.
- A **chat panel** shows the conversation live, colored by seat. Type a message to the team, resume a paused run, or stop it.
- **Legion: Set Up Team** picks the number of seats and the provider, model, role and name for each, from lists of the models you actually have. It saves the team for all projects, or as `legion.json` for the open project only.
- The watcher runs in a VS Code terminal, so you can see every step.
- **Legion: New Graph** opens a graph editor: add agents, checks and choose nodes, drag arrows between them, and write each agent's task in a side panel. **Run** starts it; when parallel branches finish, the chat panel shows each result with a **Keep this one** button.

[Install](#the-vs-code-extension) says how to get and install it.

## Tutorial: your first project in VS Code

In this tutorial a small team of models builds a to-do list app that you run in a terminal. You do everything in the VS Code window. The team has three agents:

- **lead** plans the work and hands out one task at a time. It writes no code itself.
- **builder** writes the code it is given.
- **tester** tests what it is given and reports what passed and what failed.

You give them a rules file that all three must follow, start the run, and watch them work. It takes about 10 minutes. When we ran it, the team's own part took under 5 minutes and 5 agent turns. The screenshots below are from that run.

### Before you start

You need:

- VS Code, and Python 3.10 or newer.
- The `legion` command and the VS Code extension (see [Install](#install) and [The VS Code extension](#the-vs-code-extension)).
- At least one of these, signed in with your subscription: Claude Code (`claude`), Codex (`codex`), Antigravity for Gemini (`agy`), or the GitHub Copilot CLI (`copilot`). [Providers](#providers) says how to install each one. One is enough: step 5 shows how to use it for all three agents.

### Step 1: Make a folder for the project

1. Make an empty folder, for example `C:\demo\todo` on Windows or `~/demo/todo` on macOS and Linux.
2. In VS Code, choose **File > Open Folder…** and open it.
3. Recommended: open the **Source Control** view (Ctrl+Shift+G) and click **Initialize Repository**. Then you can see every file the agents change, and undo any of it.

### Step 2: Check which models are ready

1. Click the **Legion** icon in the activity bar on the left. The **Runs** view opens.
2. Click **Check Providers** (in the view, or in the view's **…** menu).
3. The list shows each provider as ready, not installed, or not signed in. Choose one that is not ready to see how to set it up.

Note which providers are ready. You choose among them in step 5.

![The Legion view in the activity bar, with the Check Providers list open: claude, codex, gemini, copilot, ollama and openrouter are ready](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step2-check-providers.png)

### Step 3: Write the team's rules

Rules that every agent must follow go in a file. Create a file called `RULES.md` in the folder (**File > New File…**), paste this in, and save it:

```markdown
# Team rules
- Python 3.10 or newer, standard library only: nothing to install.
- Keep the tasks in todo.json, in the folder the program runs in.
- Tests use the unittest module, live in test_todo.py, and must pass with: python -m unittest -q
- Every function gets a one-line docstring. Keep each file under 200 lines.
```

### Step 4: Make the team's graph

A graph is a drawing of the team: who gets the goal, and where each result goes.

1. In the **Runs** view, click **New Graph**. (Or press Ctrl+Shift+P and type **Legion: New Graph**.)
2. Choose **lead-and-team**.
3. Keep the suggested file name and press Enter.

The graph editor opens with this team:

![The lead-and-team graph: You, then lead, with arrows to builder, tester and output](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step4-graph.png)

- **lead** shows **picks 1 of 3**: each time a result comes back, it decides who works next.
- **builder** and **tester** show **reports back**: they have no arrow out, so their result goes back to lead.
- Under each name are the agent's provider and model. An agent with no model set shows its provider's default, for example **claude · Opus 5.5 (default)**, once Legion knows it (see [Which model each agent uses](#which-model-each-agent-uses)).
- Drag a node to move it. Click a node or an arrow to see its settings in the panel on the right.

### Step 5: Choose a model for each agent

Click **lead**. In the panel on the right:

- **Model provider** is the program that runs this agent. The list shows which providers are ready.
- **Model**: leave it empty for the provider's default, or pick one from the list. The empty box names the default when Legion knows it.
- **Effort** (Claude, Codex, Gemini and Copilot agents): how long the model thinks before it answers. Leave it on the default, or pick a level. Higher is better on hard work but uses more tokens. The node then shows it, for example **codex · gpt-6.2-astra · medium effort**.
- **Can use**: everything the agent's own app has (the default), or basic: files and a few commands. See [What each agent may use and do](#what-each-agent-may-use-and-do).
- **Task** says what this agent does. The template's tasks already fit this tutorial, so read them but leave them as they are.

![The lead's panel: Model provider claude (ready), Model left empty for claude's default, Signs in with your subscription, and its task](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step5-lead-panel.png)

Do the same for **builder** and **tester**. The template starts with claude for lead, gemini for builder and codex for tester. If only one provider is ready, choose it for all three: one model in three roles still works, because each agent gets its own task.

The tester has to run the tests. Claude, Codex, Gemini and Copilot run programs themselves, so any of them makes a good tester. Models from OpenRouter or Ollama cannot. If one of them is the tester, it asks you in the chat, and the run runs the command for it once you allow it (see [When an agent asks to run a command](#when-an-agent-asks-to-run-a-command)).

### Step 6: Add the knowledge base

1. Click **+ Knowledge** in the toolbar. A Knowledge node appears. It needs no arrows.
2. In its panel, click **Add files…** and choose `RULES.md`.
3. Optional: type more rules in **Rules written here**, for example `Print a friendly message when a task number does not exist.`

Every agent now gets these rules in its prompt on every turn.

![The Knowledge node below the lead, with RULES.md in its Files list and a rule written in its panel; the toolbar says Ready to run](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step6-knowledge.png)

Now look at the toolbar. It should say **Ready to run**. If it says there are problems to fix, the list at the bottom of the panel says what they are, for example a provider that is not installed.

### Step 7: Start the run

1. Click **▶ Run**. This saves the graph and starts.
2. **What should the models do?** Type the goal and press Enter:
   ```
   Build a command-line to-do list in todo.py. "python todo.py add <text>" adds a task, "python todo.py list" shows the tasks numbered, and "python todo.py done <number>" marks one done. Add tests in test_todo.py.
   ```
3. **Where should the agents work?** Choose your `todo` folder.
4. VS Code warns that the agents will change files in the folder without asking. Click **Continue**.

### Step 8: Watch the team work

A chat panel opens, and the run's log opens in a terminal at the bottom.

- Each message shows who sent it, the model that wrote it, who it is for, and what it says. Each agent has its own color.
- The top of the panel lists the agents with their provider and model, for example **lead** claude · Opus 5.5. Hover over one to see the model's full name and where Legion learned it.
- You will see lead hand a task to builder, builder report back, lead hand a test task to tester, and so on, until lead sends the finished work to output.
- The badge at the top says what is happening, for example *tester is working*. A turn usually takes from 20 seconds to a minute or two.
- **Show log** opens the terminal with every step. **Stop** stops the run. **Resume** continues a stopped run.

![The chat panel while the tester works: the team and its colors at the top, the lead's task for the tester, and the log below](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step8-working.png)

Each agent turn uses one request of that provider's plan. This graph pauses after 30 turns, and a message from you lets it go on. To change the limit, click an empty spot of the canvas and edit **Turn limit**.

### Step 9: Step in when you want to

- If an agent gets stuck, for example because it needs a decision, the run waits and the badge says *waiting for you*. The agent's question is in the chat. Type your answer in the box at the bottom and click **Send** (or press Ctrl+Enter). The agent's result still goes back to lead afterwards.
- You can message the team at any time. Choose an agent in **To**, type, and send. For example, tell lead: `Also add a "remove <number>" command.`

### Step 10: Try what they built

When lead sends the work to output, the badge says *finished*, and the last message is the lead's summary of what was built and how it was checked.

![The finished run: the lead's summary of todo.py and test_todo.py, and how they were checked](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step8-finished.png)

Open a terminal in the folder (**Terminal > New Terminal**) and try the app:

```
python todo.py add "Buy milk"
python todo.py add "Write the report"
python todo.py done 1
python todo.py list
python -m unittest -q
```

You should see something like this. The exact words are up to the team:

![todo.py open in the editor, and the terminal: two tasks added, task 1 marked done, the list, and 10 tests passing](https://raw.githubusercontent.com/Subhajeet55/legion-of-agents/main/docs/tutorial/step10-try-it.png)

The **Source Control** view shows every file the agents made or changed. To ask for more, type it in the chat box and send it; this reopens the run. For example: `Add a "clear" command that removes the tasks that are done.`

Each run also keeps a record in its own folder, under `~/.legion/runs` (on Windows, `C:\Users\<you>\.legion\runs`). The record holds the chat, every prompt and reply (in `turns/`), and `knowledge.md`, the copy of the rules the agents read.

### What to try next

- **Let the tests decide.** Click **+ Check** and set its command to `python -m unittest -q`. Drag an arrow from builder to the check, then from the check to lead (it becomes the **pass** arrow). Now builder's work goes back to builder until the tests pass, and only then reaches lead.
- **Add a review loop.** Add a reviewer agent with an arrow to output and an arrow back to builder. Click each arrow and give it a **Label**: `approved` for output, `changes needed` for builder. The reviewer picks one each time.
- **Work in parallel.** Give an agent arrows to two builders, and set its **Hands its result to** to **All of them at once**. Each builder works in its own copy of the folder. If both did the same task, draw arrows from both to a **+ Choose** node: when both finish, the chat panel shows each result with a **Keep this one** button. If they did different parts, use a **+ Combine** node: it puts both parts together.
- **Start from a ready-made team.** **New Graph** offers nine, for software, mobile, AI apps, machine learning, data, DevOps, security and research. See [Ready-made teams](#ready-made-teams).
- **Start from scratch.** **New Graph > Empty graph** gives you only yourself and an output. Add agents, and drag from the dot on a node's right edge to another node to connect them.
- **Share your graph.** The **Share** button uploads the graph to a gist in your GitHub account, after asking. The knowledge base's files are not uploaded, only their names.

### If something goes wrong

| What you see | What to do |
|---|---|
| A provider says *not installed* or *not signed in* | Click **Check Providers** and choose it to see how to set it up, or pick a ready provider in the agent's panel. |
| **Run** is greyed out | Fix the problems listed at the bottom of the panel first. |
| *there is no file or folder RULES.md* | Keep `RULES.md` in the same folder as the graph file, or remove it with **×** and add it again with **Add files…**. |
| The badge says *paused* | The run reached its turn limit or was stopped. Send a message, or click **Resume**. |
| An agent says a command was refused | Its own app's review refused it, or the agent has basic access. See [What each agent may use and do](#what-each-agent-may-use-and-do). |
| The badge says *waiting for your OK* | An agent asked to run a command. Read it in the chat, then click **Run it**, **Always run it in this run** or **Don't run it**. |

## Graphs: you decide where each result goes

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

### Ready-made teams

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

**[docs/teams.md](https://github.com/Subhajeet55/legion-of-agents/blob/main/docs/teams.md)** has the model for every job and why, the research behind the team sizes, and every tool with its link.

### Knowledge base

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

### Tools from GitHub

Any agent node can list GitHub repositories as tools, for example a command-line program, a library, or one skill folder from a collection:

```json
{"id": "builder", "type": "agent", "provider": "claude", "task": "Builder: turn the PDFs into Markdown.",
 "tools": ["https://github.com/owner/pdf-tool", "https://github.com/owner/skills/tree/main/skills/pdf"]}
```

- **When the run starts**, each tool is downloaded into the run's own `tools/` folder. It is pinned to the commit it got and has no git history. To get the same version in every run, put the full commit in the link: `…/tree/<40-character commit>/skills/pdf`. A link that cannot be downloaded stops the run before any model is called.
- **The agent is told** where each tool is and what its README (or `SKILL.md`) says. It gets read access to the tools folder, through `--add-dir` for Claude, Codex and Antigravity. Chat-API agents (Ollama, OpenRouter) cannot run programs, so they get the README as reference.
- **Legion of Agents installs and runs nothing itself.** The agent decides how to use a tool, within the same limits it has without tools (see [What each agent may use and do](#what-each-agent-may-use-and-do)).
- **When the run finishes, you are asked** whether to delete the downloaded tools: in the terminal as a yes/no question, and in VS Code as Delete/Keep. Nothing is deleted without a yes. If you reopen the run later, the tools are downloaded again. `legion tools` lists the runs that still hold tools, and `legion tools clean RUN` (or `--finished`) deletes them, after asking.

Only public repositories work, and git 2.25 or newer must be installed. A link with a branch name that contains `/` is not supported. Add only repositories you trust: the agent reads their instructions and may run their code.

`legion graph check FILE` lists what would stop a graph from running. The graph's `settings` take `max_turns` (agent turns before the run pauses for you), `max_parallel` (models working at once) and `share_dependency_folders`. By default, branch copies link to `node_modules` and `.venv` instead of copying them. On drives without links (FAT and exFAT), those folders are copied instead.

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

## Providers

| Provider | What it runs | What you need | Free account? |
|---|---|---|---|
| `claude` | `claude -p` (Claude Code) | [Claude Code](https://github.com/anthropics/claude-code) (`npm install -g @anthropic-ai/claude-code`), signed in: `claude auth login` | No. Claude Code needs a paid Claude plan (Pro or higher) or API billing. |
| `codex` | `codex exec` (Codex CLI) | The Codex CLI (`npm install -g @openai/codex`) or the Codex desktop app, signed in with ChatGPT: `codex login` | Unclear. ChatGPT Free has a small Codex allowance, but reports differ on whether it covers the CLI. Paid plans (Plus and up) work. |
| `gemini` | `agy -p` (Antigravity CLI) | The [Antigravity CLI](https://antigravity.google); run `agy` once to sign in with Google. `agy usage` shows your quota. | Yes, with a weekly quota. |
| `copilot` | `copilot -p` (GitHub Copilot CLI) | The [Copilot CLI](https://github.com/github/copilot-cli) (`winget install GitHub.Copilot`, `brew install --cask copilot-cli` or `npm install -g @github/copilot`), signed in: `copilot login` | Depends on your Copilot plan. Each turn uses one request from its monthly allowance. |
| `openrouter` | OpenRouter's chat API | An [OpenRouter](https://openrouter.ai) key: `legion auth set openrouter` (below) | Yes: models ending in `:free`, within daily limits. |
| `ollama` | Your Ollama server | [Ollama](https://ollama.com) running | Downloaded models: yes, on your own hardware. `:cloud` models need an Ollama plan. |
| `openai-compatible` | Any OpenAI-style chat API | Set `base_url` and `model` on the seat, save its key with `legion auth set NAME`, and give the seat `"key": "NAME"`. Works with Groq, Together, LM Studio and others. | Depends on the service. |

**An all-free team** is possible: Gemini through agy, plus OpenRouter's free models (and Codex, if your free ChatGPT account has Codex access). For example: `--seat gemini@builder --seat openrouter:nvidia/nemotron-3.5-super-vl:free@reviewer`. Free tiers have small quotas, and each agent turn uses one request, so keep `max_turns` low.

Gemini goes through the Antigravity CLI because Google retired Gemini CLI's personal "Sign in with Google" in June 2026.

Copilot's models come from your Copilot plan. Leave the model out and Copilot picks among the ones your plan includes; to see them, run `copilot` and type `/model`. `legion providers` can only check that the Copilot CLI starts, since it has no sign-in check that costs nothing; a turn that fails because you are signed out says to run `copilot login`. There is no seat for Microsoft's consumer Copilot app: Microsoft offers no API for personal accounts. GitHub Models, GitHub's free model API, was retired in July 2026.

## Signing in and API keys

Claude, Codex and Gemini each sign in **with your subscription** (the default: their own CLI's sign-in, as above) or **with an API key**, paid per use. Choose per seat: `--seat claude+key:sonnet@builder`, `"auth": "api-key"` in the config or on a graph agent, or the question `legion setup` asks. OpenRouter and other chat APIs always use a key.

```
legion auth                     what is signed in, and which keys are saved
legion auth set openrouter      save a key (typed hidden; or pipe it in with --stdin)
legion auth remove openrouter   delete a saved key (asks first)
```

The names are `anthropic`, `openai`, `gemini`, `openrouter`, or one of your own for an OpenAI-compatible server (`legion auth set groq`, then `"key": "groq"` on the seat).

- **Keys are kept in the system's password store**: Windows Credential Manager, or on macOS and Linux the Keychain or Secret Service when the `keyring` package is installed. Without it, they go in `~/.legion/keys.json`, readable only by you.
- **An environment variable comes first**, for CI and for keys you already set: `ANTHROPIC_API_KEY`, `CODEX_API_KEY` or `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or a seat's own `api_key_env`.
- **A key reaches only the program that signs in with it**, through that program's environment, never its command line. It is never written to a config, graph, run or log file. A config or graph that contains something that looks like a key is refused.
- **Subscription seats never see API keys.** The agent CLIs get none of the key variables above, even when they are set in your environment. Claude Code, for one, would otherwise quietly switch to billing your API key. The single exception is the key an API-key seat signs in with.
- **Which variable each CLI reads**: Claude Code `ANTHROPIC_API_KEY`; Codex `CODEX_API_KEY`; Antigravity `GEMINI_API_KEY`, in its Gemini API mode (`modelProvider: "gemini"`, set for that call only).

### Keys for the services agents use

Agents can also work with cloud and web services: rent a GPU, deploy a site, download a dataset. Save the service's key once, then choose which agents get it.

```
legion auth set runpod                        asks for RUNPOD_API_KEY
legion auth set modal                         asks for MODAL_TOKEN_ID and MODAL_TOKEN_SECRET
legion auth set acme --env ACME_API_KEY       any other service, with the variable its tools read
legion auth keys                              what is saved, never the values
```

- **Any service works.** Legion knows the variable names for Runpod, Modal, Vultr, AWS, DigitalOcean, Hetzner, Cloudflare, Fly.io, Netlify, Hugging Face, Replicate, Weights & Biases and Kaggle. For any other, give the name from its docs with `--env`.
- **Give it to an agent** by ticking it under **Service keys** in the graph editor, or with `"service_keys": ["runpod"]` on a graph agent or team seat. Only the name goes in the file. The agent's commands, and the ones you allow for it, run with the key in their environment.
- **Agents you did not give it to do not see it**, even when the variable is already set in your environment. This covers environment variables only: a service you signed in to with its own tool (such as `modal token set`, which writes `~/.modal.toml`) works for any agent that can run that tool.
- **If an agent prints a key**, Legion replaces it with `[RUNPOD_API_KEY hidden]` in the chat and the run's files. Files the agent writes are not checked.
- **An agent with a key can spend that account's money.** It is told to ask you first, but that is an instruction, not a lock. Set a spending limit at the service, or use a key with few permissions.
- The service's command-line tool or library has to be installed on your computer.

OpenRouter's free models allow 20 requests a minute, and 50 a day until the account has bought 10 credits (then 1,000 a day). Each agent turn is one request. `legion providers` shows how many free requests you have left today.

Use OpenRouter model IDs exactly as `legion models openrouter` prints them, `:free` included. OpenRouter answers a name it does not list exactly with a model it picks, which can be the paid version, so a run or `setup` with such a name stops and suggests the exact IDs. A paid model gets a note before the run (in VS Code, the run waits until you choose Start), and each paid turn prints what it cost.

### What a run costs, and how to spend less

With API keys you pay per token; with subscriptions the same tokens count against your plan's limits. Priced at API list rates (December 2026), one agent turn in the example runs cost about:

| Seat | One turn |
|---|---|
| Claude, Opus 5.5, with everything its app has | $0.20 to $0.47 |
| Claude, Opus 5.5, with basic access | about $0.02 for a short turn |
| Codex, gpt-6.2-astra at `high` effort | $0.40 to $0.70 (estimated: Codex prints only a total) |
| Gemini 4 Hydrogen | $0.07 to $0.15 |
| A small OpenRouter model | under $0.001 |

A five-turn run (a lead, a builder and a tester) came to about $1.25. What brings the cost down:

- **Basic access for Claude agents that need no more.** Each Claude turn is a new Claude Code session. With everything it has, it loads the descriptions of every MCP server, skill and built-in tool you use (about 330 tools here) and writes around 20K tokens or more to the prompt cache every turn, the largest part of its cost. With basic access it gets only `Read`, `Edit`, `Write`, `Glob`, `Grep` and `Bash`, so nearly all of its prompt is read from the cache. Measured on Opus 5.5, a short turn cost $0.017 instead of $0.19. An agent that only plans, or writes and tests code, rarely needs the rest.
- **A cheaper model where it is enough.** Per million tokens, gpt-6.2-astra costs $8 in and $40 out, gpt-6.2-sol $2 and $10; Claude Sonnet 5.5 costs half of Opus 5.5. A lead that only hands out work and reads reports rarely needs the largest model.
- **Lower effort.** Reasoning tokens are billed as output. Codex seats default to `high`; `"effort": "medium"` or `"low"` uses fewer. Claude, Gemini and Copilot seats take `effort` too. In the graph editor, it is each agent's **Effort** box.
- **Less history.** Each turn resends the conversation: the last `history_full_messages` messages (default 30) in full, older ones cut to 300 characters. In a 33-message run, 8 instead of 30 cut the lead's history by 39%, but the agent then sees less of what happened earlier.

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
| `legion graph templates` / `graph new NAME -o FILE` | The [ready-made teams](#ready-made-teams) and other built-in graphs, and a copy of one to edit. |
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

OpenRouter, Ollama and other chat APIs answer a message and nothing more: the model cannot open files or run commands. So the watcher pastes the shared folder's text files into its prompt (binary files are listed, not shown) and tells the model so. A seat with `"can_write": true` (the default for a builder) may send whole files back, and the watcher writes them. Only plain relative paths inside the shared folder are allowed: no `..`, no absolute paths, nothing in `.git` or `node_modules`, at most 500 KB a file. It cannot run tests itself, but it can ask you to have them run (see [When an agent asks to run a command](#when-an-agent-asks-to-run-a-command)), and you can pair it with a seat that can run them, or rely on the check command.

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

## What each agent may use and do

### Everything its own app has (the default)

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

### Basic access

Choose **Basic** under **Can use** in the graph editor, or set `"access": "basic"`. It costs less with Claude, and it is what the agents of a [shared graph](#sharing-graphs) start with. Each agent's prompt says which commands it may run, so it does not waste its turn on refused ones:

- **Claude**: edits files (`--permission-mode acceptEdits`) and runs only the shell commands in `allowed_tools` (by default `python`, `py`, `pytest` and `node`). Anything else is refused, and the watcher prints a note for each refused call. Its PowerShell tool is turned off so every command goes through that allowlist. Allowing `python` lets it run any Python code. It gets none of your MCP servers or skills, and only the built-in tools a coding agent needs.
- **Codex**: `--sandbox workspace-write`, so it writes only inside the shared folder and its commands have no network, with no approvals.
- **Gemini (agy)**: `--mode accept-edits` edits files in the shared folder; shell commands are refused, since nobody can approve them. agy then ends the agent's turn with no reply, so the agent is told this in its prompt, and if it tries anyway it gets one retry that names the refused command. agy ignores allow rules given for one session (`--settings`) when it runs headless, so Gemini runs commands only by asking you (below).
- **Copilot**: edits files (`--allow-tool write`) and runs only the shell commands its `allow_tools` allow (by default `python`, `py`, `pytest` and `node`), plus commands Copilot knows only read. Anything else is refused, Copilot carries on without it, and the watcher prints a note for each refused call. Its built-in GitHub tools are turned off (`--disable-builtin-mcps`), since they would act as your own GitHub account. Short prompts go on the command line; a prompt too long for one goes into a temporary file that Copilot reads, deleted after the turn.

Chat-API seats (OpenRouter, Ollama and others) have no tools at all, so `access` does not apply to them. They see the folder only as pasted text and change it only through the watcher's path checks.

Codex runs are `--ephemeral`, so they do not fill your Codex history.

Every call counts against that account's limits. Keep `max_turns` low until you trust a setup.

### When an agent asks to run a command

An agent can ask you to run a command: one its app's review refused, one that costs money, or any command for an agent that cannot run it itself (a chat-API model, or an agent with basic access; Codex with basic access does not ask). The agent adds `"ask_to_run": ["python -m unittest -q"]` to its reply, and the run pauses:

- The chat panel shows the exact command lines with three buttons: **Run it**, **Always run it in this run** and **Don't run it**. The badge says *waiting for your OK*. In a terminal, use `legion allow` or `legion deny`.
- **Nothing runs until you answer.** If you allow it, the watcher runs those exact lines in the agent's folder, or in its branch's copy. It runs them one at a time, without a shell, with the check timeout. The environment holds the service keys you gave that agent, and no others. The output goes into the chat and to the agent, which then takes its next turn. Running them is not an agent turn.
- **Always run it in this run** remembers those exact lines for that agent, so the next time it asks for one of them it runs without asking. Nothing is remembered after the run.
- **Don't run it** tells the agent to finish without it and to say what should be run.
- Only what the agent asked for can run. Each entry must be one simple command that starts with a program's name: lines with `&&`, `;`, `|`, redirection or `$(...)` are refused, and the agent is told so. At most three lines at a time.

## Development

```
python -m unittest discover -s tests      # the CLI
cd vscode && node --test test/unit        # the extension's helpers
cd vscode && node test/run-integration.js # the extension inside a real VS Code (opens a window with a throwaway profile)
```

The tests use fake chat servers and never call a real model.

The tutorial's screenshots come from `cd vscode && node test/run-tutorial.js` (Windows only). It does the tutorial's steps in a real VS Code window with a throwaway profile, using your real providers and their plans, and saves a screenshot at each step. With `--setup` it stops before the run, so no model is called.

The CI workflow (`.github/workflows/ci.yml`) runs all three on Linux and Windows and the CLI tests on macOS, and builds both packages. See [CONTRIBUTING.md](https://github.com/Subhajeet55/legion-of-agents/blob/main/CONTRIBUTING.md) and [SECURITY.md](https://github.com/Subhajeet55/legion-of-agents/blob/main/SECURITY.md).

## Status

This is an early version. The automated tests run on Windows, macOS and Linux with Python 3.10 to 3.14, against stand-ins for the models' apps. Runs with the real apps have only been done on Windows 11 so far.

- Live runs, all with the check passing: two Codex seats; Claude building and Codex reviewing (Codex found real Unicode bugs twice, Claude fixed them); Gemini planning, Claude building and Codex reviewing; and the run above, a team made with `legion setup` with a chosen model in every seat (the logs confirm each CLI ran the model it was given).
- The lower-cost `software-team`, on a small tip calculator: two builders in parallel, their work combined, tested and reviewed in about six minutes. The other ready-made teams have not had a live run yet.
- The VS Code extension, tested inside VS Code 1.149: setting up a team, a run in the open folder through to a passing check, reopening it with a message, and stopping a watcher in the middle of a model call.
- OpenRouter: a live run with Claude building and an OpenRouter model reviewing. Ollama seats are tested against fake servers only so far.

## License

Apache License 2.0: see [LICENSE](https://github.com/Subhajeet55/legion-of-agents/blob/main/LICENSE). You may use, change and share Legion of Agents, including in commercial work, as long as you keep the license and copyright notices. The license gives no right to use the name "Legion of Agents" for your own versions.

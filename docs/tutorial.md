# Tutorial: your first project in VS Code

In this tutorial a small team of models builds a to-do list app that you run in a terminal. You do everything in the VS Code window. The team has three agents:

- **lead** plans the work and hands out one task at a time. It writes no code itself.
- **builder** writes the code it is given.
- **tester** tests what it is given and reports what passed and what failed.

You give them a rules file that all three must follow, start the run, and watch them work. It takes about 10 minutes. When we ran it, the team's own part took under 5 minutes and 5 agent turns. The screenshots below are from that run.

## Before you start

You need:

- VS Code, and Python 3.10 or newer.
- The `legion` command and the VS Code extension (see [Install](../README.md#install) and [The VS Code extension](../README.md#the-vs-code-extension)).
- At least one of these, signed in with your subscription: Claude Code (`claude`), Codex (`codex`), Antigravity for Gemini (`agy`), or the GitHub Copilot CLI (`copilot`). [Providers](providers.md#providers) says how to install each one. One is enough: step 5 shows how to use it for all three agents.

## Step 1: Make a folder for the project

1. Make an empty folder, for example `C:\demo\todo` on Windows or `~/demo/todo` on macOS and Linux.
2. In VS Code, choose **File > Open Folder…** and open it.
3. Recommended: open the **Source Control** view (Ctrl+Shift+G) and click **Initialize Repository**. Then you can see every file the agents change, and undo any of it.

## Step 2: Check which models are ready

1. Click the **Legion** icon in the activity bar on the left. The **Runs** view opens.
2. Click **Check Providers** (in the view, or in the view's **…** menu).
3. The list shows each provider as ready, not installed, or not signed in. Choose one that is not ready to see how to set it up.

Note which providers are ready. You choose among them in step 5.

![The Legion view in the activity bar, with the Check Providers list open: claude, codex, gemini, copilot, ollama and openrouter are ready](tutorial/step2-check-providers.png)

## Step 3: Write the team's rules

Rules that every agent must follow go in a file. Create a file called `RULES.md` in the folder (**File > New File…**), paste this in, and save it:

```markdown
# Team rules
- Python 3.10 or newer, standard library only: nothing to install.
- Keep the tasks in todo.json, in the folder the program runs in.
- Tests use the unittest module, live in test_todo.py, and must pass with: python -m unittest -q
- Every function gets a one-line docstring. Keep each file under 200 lines.
```

## Step 4: Make the team's graph

A graph is a drawing of the team: who gets the goal, and where each result goes.

1. In the **Runs** view, click **New Graph**. (Or press Ctrl+Shift+P and type **Legion: New Graph**.)
2. Choose **lead-and-team**.
3. Keep the suggested file name and press Enter.

The graph editor opens with this team:

![The lead-and-team graph: You, then lead, with arrows to builder, tester and output](tutorial/step4-graph.png)

- **lead** shows **picks 1 of 3**: each time a result comes back, it decides who works next.
- **builder** and **tester** show **reports back**: they have no arrow out, so their result goes back to lead.
- Under each name are the agent's provider and model. An agent with no model set shows its provider's default, for example **claude · Opus 5.5 (default)**, once Legion knows it (see [Which model each agent uses](reference.md#which-model-each-agent-uses)).
- Drag a node to move it. Click a node or an arrow to see its settings in the panel on the right.

## Step 5: Choose a model for each agent

Click **lead**. In the panel on the right:

- **Model provider** is the program that runs this agent. The list shows which providers are ready.
- **Model**: leave it empty for the provider's default, or pick one from the list. The empty box names the default when Legion knows it.
- **Effort** (Claude, Codex, Gemini and Copilot agents): how long the model thinks before it answers. Leave it on the default, or pick a level. Higher is better on hard work but uses more tokens. The node then shows it, for example **codex · gpt-6.2-astra · medium effort**.
- **Can use**: everything the agent's own app has (the default), or basic: files and a few commands. See [What each agent may use and do](access.md#what-each-agent-may-use-and-do).
- **Task** says what this agent does. The template's tasks already fit this tutorial, so read them but leave them as they are.

![The lead's panel: Model provider claude (ready), Model left empty for claude's default, Signs in with your subscription, and its task](tutorial/step5-lead-panel.png)

Do the same for **builder** and **tester**. The template starts with claude for lead, gemini for builder and codex for tester. If only one provider is ready, choose it for all three: one model in three roles still works, because each agent gets its own task.

The tester has to run the tests. Claude, Codex, Gemini and Copilot run programs themselves, so any of them makes a good tester. Models from OpenRouter or Ollama cannot. If one of them is the tester, it asks you in the chat, and the run runs the command for it once you allow it (see [When an agent asks to run a command](access.md#when-an-agent-asks-to-run-a-command)).

## Step 6: Add the knowledge base

1. Click **+ Knowledge** in the toolbar. A Knowledge node appears. It needs no arrows.
2. In its panel, click **Add files…** and choose `RULES.md`.
3. Optional: type more rules in **Rules written here**, for example `Print a friendly message when a task number does not exist.`

Every agent now gets these rules in its prompt on every turn.

![The Knowledge node below the lead, with RULES.md in its Files list and a rule written in its panel; the toolbar says Ready to run](tutorial/step6-knowledge.png)

Now look at the toolbar. It should say **Ready to run**. If it says there are problems to fix, the list at the bottom of the panel says what they are, for example a provider that is not installed.

## Step 7: Start the run

1. Click **▶ Run**. This saves the graph and starts.
2. **What should the models do?** Type the goal and press Enter:
   ```
   Build a command-line to-do list in todo.py. "python todo.py add <text>" adds a task, "python todo.py list" shows the tasks numbered, and "python todo.py done <number>" marks one done. Add tests in test_todo.py.
   ```
3. **Where should the agents work?** Choose your `todo` folder.
4. VS Code warns that the agents will change files in the folder without asking. Click **Continue**.

## Step 8: Watch the team work

A chat panel opens, and the run's log opens in a terminal at the bottom.

- Each message shows who sent it, the model that wrote it, who it is for, and what it says. Each agent has its own color.
- The top of the panel lists the agents with their provider and model, for example **lead** claude · Opus 5.5. Hover over one to see the model's full name and where Legion learned it.
- You will see lead hand a task to builder, builder report back, lead hand a test task to tester, and so on, until lead sends the finished work to output.
- The badge at the top says what is happening, for example *tester is working*. A turn usually takes from 20 seconds to a minute or two.
- **Show log** opens the terminal with every step. **Stop** stops the run. **Resume** continues a stopped run.

![The chat panel while the tester works: the team and its colors at the top, the lead's task for the tester, and the log below](tutorial/step8-working.png)

Each agent turn uses one request of that provider's plan. This graph pauses after 30 turns, and a message from you lets it go on. To change the limit, click an empty spot of the canvas and edit **Turn limit**.

## Step 9: Step in when you want to

- If an agent gets stuck, for example because it needs a decision, the run waits and the badge says *waiting for you*. The agent's question is in the chat. Type your answer in the box at the bottom and click **Send** (or press Ctrl+Enter). The agent's result still goes back to lead afterwards.
- You can message the team at any time. Choose an agent in **To**, type, and send. For example, tell lead: `Also add a "remove <number>" command.`

## Step 10: Try what they built

When lead sends the work to output, the badge says *finished*, and the last message is the lead's summary of what was built and how it was checked.

![The finished run: the lead's summary of todo.py and test_todo.py, and how they were checked](tutorial/step8-finished.png)

Open a terminal in the folder (**Terminal > New Terminal**) and try the app:

```
python todo.py add "Buy milk"
python todo.py add "Write the report"
python todo.py done 1
python todo.py list
python -m unittest -q
```

You should see something like this. The exact words are up to the team:

![todo.py open in the editor, and the terminal: two tasks added, task 1 marked done, the list, and 10 tests passing](tutorial/step10-try-it.png)

The **Source Control** view shows every file the agents made or changed. To ask for more, type it in the chat box and send it; this reopens the run. For example: `Add a "clear" command that removes the tasks that are done.`

Each run also keeps a record in its own folder, under `~/.legion/runs` (on Windows, `C:\Users\<you>\.legion\runs`). The record holds the chat, every prompt and reply (in `turns/`), and `knowledge.md`, the copy of the rules the agents read.

## What to try next

- **Let the tests decide.** Click **+ Check** and set its command to `python -m unittest -q`. Drag an arrow from builder to the check, then from the check to lead (it becomes the **pass** arrow). Now builder's work goes back to builder until the tests pass, and only then reaches lead.
- **Add a review loop.** Add a reviewer agent with an arrow to output and an arrow back to builder. Click each arrow and give it a **Label**: `approved` for output, `changes needed` for builder. The reviewer picks one each time.
- **Work in parallel.** Give an agent arrows to two builders, and set its **Hands its result to** to **All of them at once**. Each builder works in its own copy of the folder. If both did the same task, draw arrows from both to a **+ Choose** node: when both finish, the chat panel shows each result with a **Keep this one** button. If they did different parts, use a **+ Combine** node: it puts both parts together.
- **Start from a ready-made team.** **New Graph** offers nine, for software, mobile, AI apps, machine learning, data, DevOps, security and research. See [Ready-made teams](graphs.md#ready-made-teams).
- **Start from scratch.** **New Graph > Empty graph** gives you only yourself and an output. Add agents, and drag from the dot on a node's right edge to another node to connect them.
- **Share your graph.** The **Share** button uploads the graph to a gist in your GitHub account, after asking. The knowledge base's files are not uploaded, only their names.

## If something goes wrong

| What you see | What to do |
|---|---|
| A provider says *not installed* or *not signed in* | Click **Check Providers** and choose it to see how to set it up, or pick a ready provider in the agent's panel. |
| **Run** is greyed out | Fix the problems listed at the bottom of the panel first. |
| *there is no file or folder RULES.md* | Keep `RULES.md` in the same folder as the graph file, or remove it with **×** and add it again with **Add files…**. |
| The badge says *paused* | The run reached its turn limit or was stopped. Send a message, or click **Resume**. |
| An agent says a command was refused | Its own app's review refused it, or the agent has basic access. See [What each agent may use and do](access.md#what-each-agent-may-use-and-do). |
| The badge says *waiting for your OK* | An agent asked to run a command. Read it in the chat, then click **Run it**, **Always run it in this run** or **Don't run it**. |

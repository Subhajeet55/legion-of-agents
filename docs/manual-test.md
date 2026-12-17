# Manual test checklist

A hands-on check of Legion of Agents with real models, to do before a release. Sections 2 to 5 use your Claude, ChatGPT and Google plans, a few minutes each. Section 6 is optional and publishes a real gist.

Open a **new** terminal first, so it finds the `legion` command, and work in an empty folder:

```powershell
mkdir D:\legion-test
cd D:\legion-test
```

## 1. Installed and signed in (no model calls)

| Run | Expect |
|---|---|
| `legion --version` | `legion 0.1.1` |
| `legion providers` | claude, codex and gemini **ready**; ollama running; openrouter **no key** |
| `legion auth` | the three subscriptions ready, no API keys saved, GitHub signed in through `gh` |
| `legion team` | your saved team: gemini plans, claude builds, codex reviews |
| `legion graph templates` | four templates, from best-of-two to tested-build |

## 2. A team run

```powershell
legion start "Create hello.py with a function greet(name) that returns 'Hello, NAME!', and test_hello.py with unittest tests for it" --check "python -m unittest -q" --max-turns 8
```

- Each turn prints a line: gemini, then claude, then codex. It ends with the check passing and `run finished`.
- `legion runs` lists it; `legion show` prints the whole chat.
- The files land in a new empty folder: `workspace`, inside the run folder that `legion start` prints after `created`. `D:\legion-test` stays empty.

Then reopen it with a message, and watch the team answer:

```powershell
legion say "Also make greet('') return 'Hello, stranger!'" --to claude
legion watch
```

## 3. Parallel branches, and you choose

```powershell
legion graph new best-of-two -o best.legion.json
legion graph check best.legion.json
legion start "Write fizz.py that prints FizzBuzz from 1 to 15" --graph best.legion.json --here
```

- Claude and Codex each build in their own copy of the folder; `D:\legion-test` stays unchanged until you choose.
- The run stops and shows both results. Keep one with `legion choose 1` (or `2`), then `legion watch` to let the reviewer finish.
- Only the chosen `fizz.py` appears in `D:\legion-test`.

## 4. A tool from GitHub

Open `best.legion.json` and add this to the `builder-a` node:

```json
"tools": ["https://github.com/tartley/colorama"]
```

Run the graph again with a goal that uses the tool, for example "Read the first line of colorama's LICENSE.txt in the tools folder and write it to first_line.txt".

- The graph printed at the start shows `(+1 tool)` on builder-a, and the builder's reply uses the file from the tool.
- When the run finishes, it asks whether to delete the downloaded tools. Answer **n** once, so you can try the commands: `legion tools` lists the run, and `legion tools clean <run>` deletes them after asking.

## 5. VS Code

Restart VS Code and open `D:\legion-test`.

- The **Legion** icon in the activity bar shows the **Runs** view, with the runs from sections 2 to 4.
- Click a run: the **chat panel** shows its conversation. Send a message from there.
- **Legion: Check Providers** (Ctrl+Shift+P) shows the same states as `legion providers`.
- **Legion: Start a Run**: a short goal, your saved team, "a new empty folder". The watcher runs in a terminal named after the run.
- Open `best.legion.json`: the **graph editor** opens. Drag a node, click one to see its task, press **Run**. When the branches finish, the chat panel shows **Keep this one** for each.
- After a run with tools, VS Code asks whether to delete them.

## 6. Sharing a graph (optional: publishes a gist)

```powershell
legion graph share best.legion.json
legion graph open <the link it printed>
```

- `share` asks before uploading, and makes a link-only gist in your GitHub account.
- `open` saves a copy and lists what it would run.
- Delete the gist afterwards at https://gist.github.com.

## 7. GitHub

- https://github.com/Subhajeet55/legion-of-agents/actions: every run of **CI** is green.
- **Release → Run workflow** does a dry run: the full test matrix and both packages, publishing nothing. Each run uses about 58 of your 2,000 monthly CI minutes.

## If something is wrong

Note the run's name (`legion runs`) and what you expected. `legion show <run> --full` holds the whole conversation, and the run's folder in `%USERPROFILE%\.legion\runs` keeps every turn's log.

## Undo the test setup

```powershell
pip uninstall legion-of-agents
code --uninstall-extension legion-of-agents.legion-of-agents
```

The install is linked to `D:\orchestra`: if you rename or move that folder, run `pip install -e .` in its new place.

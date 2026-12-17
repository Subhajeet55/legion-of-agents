"""Writes docs/teams.md from the ready-made teams and their model table, so the page cannot drift from what runs.

    python scripts/teams_doc.py

A test fails when the page is out of date.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from legion_of_agents import presets  # noqa: E402

# How each team is put together, and why it has that many agents.
SHAPES = {
    "software-team": ("lead → frontend and backend at the same time → combine → qa → reviewer",
                      "A product squad without its managers: one person plans, two build, one tests and one reviews. The two builders can work "
                      "at the same time because the lead gives each its own files and a contract between them."),
    "bugfix-team": ("investigator → fixer → verifier",
                    "One bug has one cause, so nothing can be split. Three agents keep the one who finds the cause, the one who fixes it and "
                    "the one who checks the fix apart."),
    "mobile-team": ("designer → developer → tester",
                    "The screens of one app share their code and their navigation, so one developer builds them all."),
    "ai-app-team": ("architect → builder and evaluator at the same time → combine → reviewer",
                    "The evaluator writes the tests from the specification, without seeing the builder's code, so the tests do not copy the app's "
                    "mistakes."),
    "ml-team": ("lead → data → modeler → evaluator",
                "Each step needs the result of the one before it, so nothing runs in parallel. The evaluator scores the model again with its own "
                "code."),
    "data-team": ("lead → engineer → analyst → checker",
                  "The report needs the pipeline's tables, so the steps follow each other. The checker works the numbers out a second time."),
    "platform-team": ("lead → infra and delivery at the same time → combine → reviewer",
                      "Infrastructure and the release pipeline are separate files with a small contract between them."),
    "security-team": ("lead → code-auditor and dependency-auditor at the same time → combine → validator ↔ fixer",
                      "Two auditors look at different things. The validator removes what is not real before anything is changed, and checks every "
                      "fix."),
    "research-team": ("lead → three researchers at the same time → combine → writer → checker",
                      "The only team with three in parallel: reading is the work that splits best. Each researcher uses another provider's search."),
}

INTRO = """# Ready-made teams

<!-- Written by scripts/teams_doc.py. Change the teams or the script, not this page. -->

Nine graphs that work the way real teams do. Every agent has one job, a task that says what it hands on, and tools from GitHub for that job. Each team comes with two sets of models: **best results** and **lower cost**.

```
legion graph new software-team -o app.legion.json        # best results
legion graph new software-team:saver -o app.legion.json  # lower cost
legion graph level app.legion.json best                  # switch later
legion start "A booking page for my salon" --graph app.legion.json --here
```

In VS Code: **Legion: New Graph**, then a team, then the models. In the graph editor, click an empty spot and use **Models** to switch.

A team is a starting point. Change a task, a model or a tool like in any other graph.

## The teams
"""

SIZES = """## Why three to six agents

More agents do not mean better work. What the research says:

- **Returns stop early.** A study of 180 agent setups by Google and MIT found that beyond three or four agents, each one has too little left to reason with when the budget is fixed. Where the work splits well, a central lead helped by 81%. Where each step needs the one before it, every team did 39% to 70% worse than one agent. [Towards a Science of Scaling Agent Systems](https://arxiv.org/html/2512.08296v2)
- **The makers of these tools say the same.** Anthropic suggests [3 to 5 teammates](https://code.claude.com/docs/en/agent-teams) for coding, and used [3 to 5 subagents](https://www.anthropic.com/engineering/multi-agent-research-system) at a time for research.
- **A lead and separate files matter.** In Vals AI's test, teams of four without a lead or roles ended where one agent did, 1.2 to 1.3 times sooner, for three times the tokens. They overwrote each other's files. [Vals Swarm Speed](https://www.vals.ai/benchmarks/swarm_speed)
- **Checking is a job of its own.** Missing or weak checks are one of the three groups of failures found in [a study of why agent teams fail](https://arxiv.org/abs/2503.13657). Different models also [find partly different bugs](https://arxiv.org/pdf/2610.01471), and a strong reviewer matters most.

So in these teams:

- Every team has one lead or a fixed order, and between three and six agents.
- Agents work at the same time only where their parts are separate, at most three at once. Each has its own copy of the folder, and a **Combine** node puts the parts together.
- The last agent checks, and work goes back until it passes.
- The first to check is a different model from the one that did the work.

**One agent is cheaper for a small job.** A team costs several times as much as one agent. Use a team when the work has separate parts, or when a mistake would cost more than the check.

## Which model does which job

Read on {as_of}. Legion takes the first model in each list that this computer can use, so a team also works with one or two subscriptions. It tells you what it replaced.

**Scores change every few weeks.** They were mostly measured at each model's highest effort; the teams use medium to xhigh. Costs are what the same work costs through an API. On a subscription, they show how fast you use up your limits.
"""

TOOLS = """## The tools

Each tool is a skill: a folder with instructions, and sometimes scripts, that the agent reads before it works. The links name an exact commit, so your agents get the version that was read for this page, not what the repository holds later. To update one, replace the commit in the link.

The agents can also install any other program or library the job needs. See [What each agent may use and do](../README.md#what-each-agent-may-use-and-do).

| Tool | Used by |
|---|---|
"""


def label(seat):
    name = presets.name_of(seat)
    m = re.fullmatch(r"gemini-4-hydrogen-(\w+)", seat.get("model") or "")
    if m:
        return f"Gemini 4 Hydrogen ({m[1]})"
    m = re.fullmatch(r"gpt-([\d.]+)-(\w+)", seat.get("model") or "")
    name = f"GPT-{m[1]} {m[2].capitalize()}" if m else name if not seat.get("model") else f"Claude {name}"
    return f"{name} ({seat['effort']})" if seat.get("effort") else name


def page():
    table, out, tools = presets.models(), [INTRO], {}
    for name in SHAPES:
        shape, why = SHAPES[name]
        s, g = presets.summary(name), presets.team(name)
        out.append(f"### {s['title']} (`{name}`, {len(s['agents'])} agents)\n\n{s['description']}\n\n`{shape}`\n\n{why}\n\n"
                   "| Agent | Job | Best results | Lower cost |\n|---|---|---|---|")
        for n in presets.agents(g):
            best, saver = (label(presets.candidates(n, level, table)[0]) for level in presets.LEVELS)
            out.append(f"| {n['id']} | {table['jobs'][n['job']]['title']} | {best} | {saver} |")
            for link in n.get("tools") or []:
                tools.setdefault(link, []).append(f"{name}: {n['id']}")
        out.append("")
    out.append(SIZES.format(as_of=table["as_of"]))
    for job in table["jobs"].values():
        out.append(f"### {job['title']}\n")
        for level in presets.LEVELS:
            names = [label(x) for x in job[level]]
            rest = f" Then: {', '.join(names[1:])}." if names[1:] else ""
            out.append(f"- **{table['levels'][level]}: {names[0]}.** {job['why'][level]}{rest}")
        out.append("")
    out.append("**Sources:** " + ", ".join(f"[{n}]({u})" for n, u in table["sources"].items()) + ". Some figures on BenchLM come from the "
               "models' makers. Kodus tested 30 pull requests, with answers prepared by Claude Opus 5.5, and puts its own uncertainty near 20 "
               "points.\n")
    out.append(TOOLS.rstrip("\n"))
    for link, users in sorted(tools.items(), key=lambda x: x[0].lower()):
        repo, sub = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/tree/[0-9a-f]{40}/(.+)", link).groups()
        out.append(f"| [{repo}: {sub.split('/')[-1]}]({link}) | {', '.join(users)} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    (ROOT / "docs" / "teams.md").write_text(page(), encoding="utf-8")
    print("wrote docs/teams.md")

# Ready-made teams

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

### Software team (`software-team`, 5 agents)

Plans a feature or an app, builds its frontend and backend at the same time, tests it in a browser and reviews it.

`lead → frontend and backend at the same time → combine → qa → reviewer`

A product squad without its managers: one person plans, two build, one tests and one reviews. The two builders can work at the same time because the lead gives each its own files and a contract between them.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| frontend | Building user interfaces | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| backend | Writing code | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| qa | Testing | Claude Opus (high) | Gemini 4 Hydrogen (high) |
| reviewer | Finding problems in code | GPT-6.3 Astra (high) | Claude Sonnet (high) |

### Bug fix team (`bugfix-team`, 3 agents)

Reproduces a bug with a failing test, finds its cause, fixes it, and has a different model check the fix.

`investigator → fixer → verifier`

One bug has one cause, so nothing can be split. Three agents keep the one who finds the cause, the one who fixes it and the one who checks the fix apart.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| investigator | Finding problems in code | GPT-6.3 Astra (high) | Claude Sonnet (high) |
| fixer | Writing code | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| verifier | Testing | Claude Opus (high) | Gemini 4 Hydrogen (high) |

### Mobile app team (`mobile-team`, 3 agents)

Designs the screens of a phone app, builds them with Expo and React Native, and tests them.

`designer → developer → tester`

The screens of one app share their code and their navigation, so one developer builds them all.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| designer | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| developer | Building user interfaces | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| tester | Testing | Claude Opus (high) | Gemini 4 Hydrogen (high) |

### AI app team (`ai-app-team`, 4 agents)

Builds an app on a language model (a chatbot, search over documents, an agent) together with tests that measure its answers.

`architect → builder and evaluator at the same time → combine → reviewer`

The evaluator writes the tests from the specification, without seeing the builder's code, so the tests do not copy the app's mistakes.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| architect | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| builder | Writing code | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| evaluator | Checking facts and results | Claude Opus (high) | Gemini 4 Hydrogen (high) |
| reviewer | Finding problems in code | GPT-6.3 Astra (high) | Claude Sonnet (high) |

### Machine learning team (`ml-team`, 4 agents)

Turns data into a trained model: frames the problem, prepares the data, trains, and has the result checked independently.

`lead → data → modeler → evaluator`

Each step needs the result of the one before it, so nothing runs in parallel. The evaluator scores the model again with its own code.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| data | Data engineering and analysis | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| modeler | Training models | Claude Opus (high) | GPT-6.2 Sol (high) |
| evaluator | Checking facts and results | GPT-6.3 Astra (high) | Claude Sonnet (high) |

### Data team (`data-team`, 4 agents)

Builds a data pipeline with tests, answers the question with it, and has the numbers worked out a second time.

`lead → engineer → analyst → checker`

The report needs the pipeline's tables, so the steps follow each other. The checker works the numbers out a second time.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| engineer | Data engineering and analysis | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| analyst | Data engineering and analysis | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| checker | Checking facts and results | Claude Opus (high) | Claude Sonnet (high) |

### Platform and DevOps team (`platform-team`, 4 agents)

Writes a project's infrastructure, CI/CD and monitoring as code, checks it without deploying, and reviews it for security.

`lead → infra and delivery at the same time → combine → reviewer`

Infrastructure and the release pipeline are separate files with a small contract between them.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| infra | Writing code | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| delivery | Writing code | GPT-6.3 Astra (high) | GPT-6.2 Sol (medium) |
| reviewer | Finding problems in code | Claude Opus (high) | Claude Sonnet (high) |

### Security team (`security-team`, 5 agents)

Audits your own code and its dependencies, proves which findings are real, and fixes them.

`lead → code-auditor and dependency-auditor at the same time → combine → validator ↔ fixer`

Two auditors look at different things. The validator removes what is not real before anything is changed, and checks every fix.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| code-auditor | Finding and fixing security flaws | GPT-6 Sol (high) | GPT-6 Luna (xhigh) |
| dependency-auditor | Finding and fixing security flaws | Claude Haiku (high) | Claude Haiku (high) |
| validator | Finding and fixing security flaws | Gemini 4 Hydrogen (xhigh) | Gemini 4 Hydrogen (high) |
| fixer | Finding and fixing security flaws | GPT-6 Sol (high) | Claude Haiku (high) |

### Research team (`research-team`, 6 agents)

Answers a technical question from papers, documentation and code: three researchers at once, one report, every claim checked.

`lead → three researchers at the same time → combine → writer → checker`

The only team with three in parallel: reading is the work that splits best. Each researcher uses another provider's search.

| Agent | Job | Best results | Lower cost |
|---|---|---|---|
| lead | Planning and leading | Claude Opus (high) | GPT-6.2 Sol (high) |
| researcher-1 | Researching | Claude Opus (high) | GPT-6.2 Sol (medium) |
| researcher-2 | Researching | GPT-6.3 Astra (high) | Gemini 4 Hydrogen (high) |
| researcher-3 | Researching | Gemini 4 Hydrogen (xhigh) | Claude Haiku (high) |
| writer | Writing | GPT-6.3 Astra (high) | Gemini 4 Hydrogen (high) |
| checker | Checking facts and results | Claude Opus (high) | GPT-6.2 Sol (high) |

## Why three to six agents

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

Read on 2026-12-17. Legion takes the first model in each list that this computer can use, so a team also works with one or two subscriptions. It tells you what it replaced.

**Scores change every few weeks.** They were mostly measured at each model's highest effort; the teams use medium to xhigh. Costs are what the same work costs through an API. On a subscription, they show how fast you use up your limits.

### Planning and leading

- **Best results: Claude Opus (high).** Claude Opus 5.5 is second on Agent Arena (1,361). Claude Fable 5.2 is first (1,433), but Claude plans can ask for usage credits for it, so choose it yourself if yours includes it. Then: GPT-6.3 Astra (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (high).** GPT-6.2 Sol scores 55 on the Artificial Analysis index at high effort, against 59 for Claude Opus 5.5 at its highest, for about a tenth of the cost. Then: Gemini 4 Hydrogen (high), Claude Sonnet (high), copilot's default model.

### Writing code

- **Best results: GPT-6.3 Astra (high).** GPT-6.3 Astra is first on Vals AI's Vibe Code Bench (85%) and Terminal-Bench 4.1 (72%), and costs less than half as much per task as Claude Opus 5.5 (78% and 62%). Then: Claude Opus (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (medium).** In Vals AI's test of the labs' own apps, GPT-6.2 Sol in Codex did as well as Claude Opus 5.5 in Claude Code (59% each, both at medium effort), for $1.61 a task against $26.29. Then: Gemini 4 Hydrogen (high), Claude Sonnet (high), copilot's default model.

### Building user interfaces

- **Best results: GPT-6.3 Astra (high).** GPT-6.3 Astra leads the WebDev arena (1,949), 131 points ahead of Claude Opus 5.5. Then: Claude Opus (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (medium).** GPT-6.2 Sol builds web apps as well as Claude Opus 5.5 on Vals AI's Vibe Code Bench (79% and 78%), for $3.23 an app against $35.77. Then: Claude Sonnet (high), Gemini 4 Hydrogen (high), copilot's default model.

### Testing

- **Best results: Claude Opus (high).** Claude Opus 5.5 is first on Vals AI's CUA-bench Work (44%, the next one 30%), which tests using real programs by screen, mouse and keyboard. It is also not the model that wrote the code. Then: GPT-6.3 Astra (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: Gemini 4 Hydrogen (high).** Gemini 4 Hydrogen scores 78% on OSWorld 2.1 (using a computer) and built an app in 14 minutes where GPT-6.2 Sol took 48. It is also not the model that wrote the code. Then: Claude Sonnet (high), GPT-6.2 Sol (medium), copilot's default model.

### Finding problems in code

- **Best results: GPT-6.3 Astra (high).** GPT-6.3 Astra found 59% of the bugs in Kodus's review benchmark. Claude Opus 5.5 found 30%. Then: Claude Opus (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: Claude Sonnet (high).** Claude Sonnet 5.5 cost $0.25 for each bug it found there, the least of the models that found a useful share, and 84% of its reports were right. It is also not the model that wrote the code. Then: GPT-6.1 Sol (high), Gemini 4 Hydrogen (high), copilot's default model.

### Finding and fixing security flaws

- **Best results: GPT-6 Sol (high).** GPT-6 Sol (78%) and Claude Haiku 5.5 (75%) are second and sixth of 50 on Vals AI's CyberBench. Newer, larger models refuse part of this work: Claude Opus 5.5 scores 55% there and GPT-6.1 Sol 39%. Then: Claude Haiku (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6 Luna (xhigh).** GPT-6 Luna scores 76% on CyberBench for $0.13 a task. Then: Claude Haiku (high), Gemini 4 Hydrogen (high), copilot's default model.

### Researching

- **Best results: Claude Opus (high).** Claude Opus 5.5 is first on Vals AI's Web Search Index among models using their own search (54%). The other researchers run on other providers, so each looks with a different search tool. Then: GPT-6.3 Astra (high), Gemini 4 Hydrogen (xhigh).
- **Lower cost: GPT-6.2 Sol (medium).** GPT-6.1 Sol, the version before it, scores 43% on the same index for $0.62 a question, against $3.48 for Claude Opus 5.5. Then: Gemini 4 Hydrogen (high), Claude Haiku (high).

### Writing

- **Best results: GPT-6.3 Astra (high).** GPT-6.3 Astra leads the Text arena (1,549). Then: Claude Opus (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: Gemini 4 Hydrogen (high).** Gemini 4 Hydrogen is 15th of 430 in the Text arena (1,495), 9 points behind Claude Opus 5.5, at less than 40% of its price per token. Then: GPT-6.2 Sol (medium), Claude Sonnet (high), copilot's default model.

### Checking facts and results

- **Best results: Claude Opus (high).** Claude Opus 5.5 is first on Vals AI's Web Search Index among models using their own search (54%). Where Claude did the work that is checked, GPT-6.3 Astra checks it. Then: GPT-6.3 Astra (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (high).** GPT-6.2 Sol scores 55 on the Artificial Analysis index at high effort, the best for its price. Where it did the work that is checked, Claude Sonnet 5.5 or Gemini 4 Hydrogen checks it. Then: Claude Sonnet (high), Gemini 4 Hydrogen (high), copilot's default model.

### Data engineering and analysis

- **Best results: GPT-6.3 Astra (high).** GPT-6.3 Astra is first on Vals AI's Terminal-Bench-Science (81%), which tests the data work of scientists. Claude Opus 5.5 scores 50%. Then: Claude Opus (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (medium).** GPT-6.2 Sol is fifth of 52 there (67%), for $2.53 a task against $15.19 for GPT-6.3 Astra. Then: Gemini 4 Hydrogen (high), Claude Sonnet (high), copilot's default model.

### Training models

- **Best results: Claude Opus (high).** Claude Opus 5.5 is second on Vals AI's RSI Index (0.37), which tests training language models on one GPU. Claude Fable 5.2 is level (0.38) and GPT-6.2 Astra behind (0.29). GPT-6.3 Astra was not tested. Then: GPT-6.3 Astra (high), Gemini 4 Hydrogen (xhigh), copilot's default model.
- **Lower cost: GPT-6.2 Sol (high).** GPT-6.1 Sol, the version before it, scores 0.27 on the same index, close to GPT-6.2 Astra at a quarter of the price per token. Then: Gemini 4 Hydrogen (high), Claude Sonnet (high), copilot's default model.

**Sources:** [Vals AI Vibe Code Bench](https://www.vals.ai/benchmarks/vibe-code-v1-1-1), [Vals AI Terminal-Bench 4.1](https://www.vals.ai/benchmarks/terminal-bench-4-1), [Vals AI Harness Benchmark](https://www.vals.ai/benchmarks/harness-benchmark), [Vals AI CUA-bench Work](https://www.vals.ai/benchmarks/cua_work), [Vals AI CyberBench](https://www.vals.ai/benchmarks/cyber), [Vals AI Terminal-Bench-Science](https://www.vals.ai/benchmarks/terminal-bench-science), [Vals AI RSI Index](https://www.vals.ai/benchmarks/rsi_index), [Vals AI Web Search Index](https://www.vals.ai/benchmarks/web_search), [Kodus code review](https://kodus.io/en/best-llms-for-code-review/), [Agent Arena](https://arena.ai/leaderboard/agent), [WebDev arena](https://arena.ai/leaderboard/code/webdev), [Text arena](https://arena.ai/leaderboard/text), [Artificial Analysis Intelligence Index 5.0.2](https://artificialanalysis.ai/leaderboards/models), [OSWorld 2.1 (BenchLM)](https://benchlm.ai/compare/claude-opus-5-5-vs-gemini-4-hydrogen). Some figures on BenchLM come from the models' makers. Kodus tested 30 pull requests, with answers prepared by Claude Opus 5.5, and puts its own uncertainty near 20 points.

## The tools

Each tool is a skill: a folder with instructions, and sometimes scripts, that the agent reads before it works. The links name an exact commit, so your agents get the version that was read for this page, not what the repository holds later. To update one, replace the commit in the link.

The agents can also install any other program or library the job needs. See [What each agent may use and do](../README.md#what-each-agent-may-use-and-do).

| Tool | Used by |
|---|---|
| [addyosmani/agent-skills: accessibility-engineering](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/accessibility-engineering) | mobile-team: tester |
| [addyosmani/agent-skills: api-and-interface-design](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/api-and-interface-design) | software-team: backend |
| [addyosmani/agent-skills: ci-cd-and-automation](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/ci-cd-and-automation) | platform-team: delivery |
| [addyosmani/agent-skills: code-review-and-quality](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/code-review-and-quality) | software-team: reviewer, bugfix-team: verifier |
| [addyosmani/agent-skills: observability-and-instrumentation](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/observability-and-instrumentation) | platform-team: delivery |
| [addyosmani/agent-skills: planning-and-task-breakdown](https://github.com/addyosmani/agent-skills/tree/57d90c8b288b6d87787e6451f24af6e095ef4488/skills/planning-and-task-breakdown) | software-team: lead, ai-app-team: architect, platform-team: lead |
| [anthropics/skills: frontend-design](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design) | software-team: frontend |
| [anthropics/skills: mcp-builder](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/mcp-builder) | ai-app-team: builder |
| [anthropics/skills: webapp-testing](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/webapp-testing) | software-team: qa |
| [dbt-labs/dbt-agent-skills: adding-dbt-unit-test](https://github.com/dbt-labs/dbt-agent-skills/tree/b8facde20b7a92c40ce3e6b86b71c4b92aa44040/skills/dbt/skills/adding-dbt-unit-test) | data-team: checker |
| [dbt-labs/dbt-agent-skills: using-dbt-for-analytics-engineering](https://github.com/dbt-labs/dbt-agent-skills/tree/b8facde20b7a92c40ce3e6b86b71c4b92aa44040/skills/dbt/skills/using-dbt-for-analytics-engineering) | data-team: engineer |
| [duckdb/duckdb-skills: read-file](https://github.com/duckdb/duckdb-skills/tree/44dfbbb414e54187964a2212eae28495f6ae21d9/skills/read-file) | data-team: engineer |
| [expo/skills: expo-data-fetching](https://github.com/expo/skills/tree/c97d6a84c8aac50ce6ba7a61749bccdacfdbfe60/plugins/expo/skills/expo-data-fetching) | mobile-team: developer |
| [expo/skills: expo-design-system](https://github.com/expo/skills/tree/c97d6a84c8aac50ce6ba7a61749bccdacfdbfe60/plugins/expo/skills/expo-design-system) | mobile-team: designer |
| [expo/skills: expo-native-ui](https://github.com/expo/skills/tree/c97d6a84c8aac50ce6ba7a61749bccdacfdbfe60/plugins/expo/skills/expo-native-ui) | mobile-team: developer |
| [expo/skills: expo-project-structure](https://github.com/expo/skills/tree/c97d6a84c8aac50ce6ba7a61749bccdacfdbfe60/plugins/expo/skills/expo-project-structure) | mobile-team: designer |
| [expo/skills: expo-router](https://github.com/expo/skills/tree/c97d6a84c8aac50ce6ba7a61749bccdacfdbfe60/plugins/expo/skills/expo-router) | mobile-team: developer |
| [getsentry/skills: gha-security-review](https://github.com/getsentry/skills/tree/c6bfe453920f579a497019f3b03e8adbf182c32d/skills/gha-security-review) | platform-team: reviewer, security-team: dependency-auditor |
| [hamelsmu/evals-skills: evaluate-rag](https://github.com/hamelsmu/evals-skills/tree/22418da2bfb159f28a1b0dcf64e969e14ae56c99/skills/evaluate-rag) | ai-app-team: evaluator |
| [hamelsmu/evals-skills: write-judge-prompt](https://github.com/hamelsmu/evals-skills/tree/22418da2bfb159f28a1b0dcf64e969e14ae56c99/skills/write-judge-prompt) | ai-app-team: evaluator |
| [hashicorp/agent-skills: terraform-style-guide](https://github.com/hashicorp/agent-skills/tree/5e30fa5c867ba6777c37e4206babfd08049c396f/plugins/terraform/skills/terraform-style-guide) | platform-team: infra |
| [hashicorp/agent-skills: terraform-test](https://github.com/hashicorp/agent-skills/tree/5e30fa5c867ba6777c37e4206babfd08049c396f/plugins/terraform/skills/terraform-test) | platform-team: infra |
| [huggingface/skills: huggingface-datasets](https://github.com/huggingface/skills/tree/a36995947892afcd42e27f168c9d9962f54ff273/skills/huggingface-datasets) | ml-team: data |
| [huggingface/skills: huggingface-trackio](https://github.com/huggingface/skills/tree/a36995947892afcd42e27f168c9d9962f54ff273/skills/huggingface-trackio) | ml-team: modeler |
| [huggingface/skills: trl-training](https://github.com/huggingface/skills/tree/a36995947892afcd42e27f168c9d9962f54ff273/skills/trl-training) | ml-team: modeler |
| [K-Dense-AI/scientific-agent-skills: citation-management](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/citation-management) | research-team: checker |
| [K-Dense-AI/scientific-agent-skills: exploratory-data-analysis](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/exploratory-data-analysis) | ml-team: data |
| [K-Dense-AI/scientific-agent-skills: paper-lookup](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/paper-lookup) | research-team: researcher-1, research-team: researcher-2, research-team: researcher-3 |
| [K-Dense-AI/scientific-agent-skills: scientific-writing](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/scientific-writing) | research-team: writer |
| [K-Dense-AI/scientific-agent-skills: scikit-learn](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/scikit-learn) | ml-team: modeler |
| [K-Dense-AI/scientific-agent-skills: statistical-analysis](https://github.com/K-Dense-AI/scientific-agent-skills/tree/157fc7be3a4b6784821be0b58fa19d69b26990e0/skills/statistical-analysis) | ml-team: evaluator, data-team: analyst |
| [microsoft/playwright-cli: playwright-cli](https://github.com/microsoft/playwright-cli/tree/d959ce0253a77c2d3762a7d723991c27b42911b4/skills/playwright-cli) | software-team: qa, mobile-team: tester |
| [obra/superpowers: systematic-debugging](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/skills/systematic-debugging) | bugfix-team: investigator |
| [obra/superpowers: test-driven-development](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/skills/test-driven-development) | bugfix-team: fixer, security-team: fixer |
| [openai/skills: jupyter-notebook](https://github.com/openai/skills/tree/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/jupyter-notebook) | data-team: analyst |
| [openai/skills: security-threat-model](https://github.com/openai/skills/tree/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/security-threat-model) | security-team: lead |
| [semgrep/skills: code-security](https://github.com/semgrep/skills/tree/68177b8830f96cd9d10dacbb14dde2566360503d/skills/code-security) | software-team: reviewer |
| [semgrep/skills: llm-security](https://github.com/semgrep/skills/tree/68177b8830f96cd9d10dacbb14dde2566360503d/skills/llm-security) | ai-app-team: reviewer |
| [semgrep/skills: semgrep](https://github.com/semgrep/skills/tree/68177b8830f96cd9d10dacbb14dde2566360503d/skills/semgrep) | security-team: code-auditor |
| [supabase/agent-skills: supabase-postgres-best-practices](https://github.com/supabase/agent-skills/tree/c9be0e931b7930f7d02126d04774d904c381e7d7/skills/supabase-postgres-best-practices) | software-team: backend |
| [trailofbits/skills: fp-check](https://github.com/trailofbits/skills/tree/c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5/plugins/fp-check/skills/fp-check) | security-team: validator |
| [trailofbits/skills: sharp-edges](https://github.com/trailofbits/skills/tree/c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5/plugins/sharp-edges/skills/sharp-edges) | security-team: code-auditor |
| [trailofbits/skills: supply-chain-risk-auditor](https://github.com/trailofbits/skills/tree/c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5/plugins/supply-chain-risk-auditor/skills/supply-chain-risk-auditor) | security-team: dependency-auditor |
| [vercel-labs/agent-skills: react-best-practices](https://github.com/vercel-labs/agent-skills/tree/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/react-best-practices) | software-team: frontend |

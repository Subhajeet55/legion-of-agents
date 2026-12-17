# Providers, keys and costs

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

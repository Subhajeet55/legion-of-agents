"""The LLM providers a seat can use: how to call each one, how to tell whether it is ready, and its models.

Agent CLIs (claude, codex, gemini via agy, copilot) work in the shared folder with their own tools.
Chat services (ollama, openrouter, any OpenAI-compatible API) have no tools; the watcher pastes the folder
into their prompt and writes back the files they send (see core.NO_TOOLS).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import keystore

from .util import TurnError, home, one_line, read_json, say_line, tail, write_atomic

# ---------------------------------------------------------------- the registry

# How much an agent CLI's seat may use ("access"):
#   full   everything the CLI gives you when you use it yourself: all its built-in tools, web search, your MCP servers,
#          connectors and skills. Nobody is there to answer its questions, so the CLI's own automatic review does.
#   basic  files, and a short list of commands; any other command has to be asked for. Cheaper, and what a graph
#          opened from someone else gets.
# "defaults" are the settings of full access; "basic" replaces some of them.
ACCESS_MODES = ("full", "basic")
PROVIDERS = {
    "claude": {
        "label": "Claude, through the Claude Code CLI",
        "kind": "claude",
        "defaults": {"exe": ["claude"], "permission_mode": "auto", "allowed_tools": [], "disallowed_tools": [],
                     "lean": False, "effort": None, "extra_args": []},
        "basic": {"permission_mode": "acceptEdits", "lean": True, "disallowed_tools": ["PowerShell"],
                  "allowed_tools": ["Bash(python:*)", "Bash(py:*)", "Bash(pytest:*)", "Bash(node:*)"]},
        "setup": "Install Claude Code (npm install -g @anthropic-ai/claude-code; needs a paid Claude plan), then run: claude auth login",
    },
    "codex": {
        "label": "OpenAI models, through the Codex CLI",
        "kind": "codex",
        "defaults": {"exe": ["codex", "~/.codex/plugins/.plugin-appserver/codex.exe"],
                     "sandbox": "workspace-write", "auto_review": True, "effort": "high", "extra_args": []},
        "basic": {"auto_review": False},
        "setup": "npm install -g @openai/codex, then run: codex login",
    },
    "gemini": {
        "label": "Gemini, through the Antigravity CLI (agy)",
        "kind": "antigravity",
        "defaults": {"exe": ["agy", "~/AppData/Local/agy/bin/agy.exe", "~/.local/bin/agy"],
                     "mode": "auto", "effort": None, "settings": None, "extra_args": []},
        "basic": {"mode": "accept-edits"},
        "setup": "Install the Antigravity CLI (see https://antigravity.google), then run agy once to sign in with Google",
    },
    "copilot": {
        "label": "GitHub Copilot's models, through the Copilot CLI",
        "kind": "copilot",
        "defaults": {"exe": ["copilot", "~/AppData/Local/GitHubCopilotCLI/copilot.exe"],
                     "auto_review": True, "builtin_mcps": True, "allow_tools": ["write"], "deny_tools": [],
                     "effort": None, "extra_args": []},
        "basic": {"auto_review": False, "builtin_mcps": False,
                  "allow_tools": ["write", "shell(python:*)", "shell(py:*)", "shell(pytest:*)", "shell(node:*)"]},
        "setup": "Install the Copilot CLI (winget install GitHub.Copilot, brew install --cask copilot-cli, or "
                 "npm install -g @github/copilot; needs a Copilot plan), then run: copilot login",
    },
    "ollama": {
        "label": "Open models through Ollama (downloaded, or :cloud with an Ollama plan)",
        "kind": "ollama",
        "defaults": {"host": "http://127.0.0.1:11434", "options": {"num_ctx": 32768, "temperature": 0.2},
                     "think": None, "can_write": False, "snapshot_chars": 60000},
        "setup": "Install Ollama (https://ollama.com) and start it",
    },
    "openrouter": {
        "label": "Open models through OpenRouter (free ones need only a free key)",
        "kind": "openai",
        "defaults": {"base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY", "key": "openrouter",
                     "response_format": "json_schema", "extra_body": {"provider": {"require_parameters": True}},
                     "temperature": 0.2, "can_write": False, "snapshot_chars": 60000},
        "setup": "Create a free key at https://openrouter.ai/keys, then run: legion auth set openrouter",
    },
    "openai-compatible": {
        "label": "Any OpenAI-compatible API (Groq, Together, LM Studio, ...)",
        "kind": "openai",
        "defaults": {"base_url": None, "api_key_env": None, "key": None, "response_format": "json_schema",
                     "temperature": 0.2, "can_write": False, "snapshot_chars": 60000},
        "setup": "Set base_url and model on the seat, and save its key with: legion auth set NAME (then \"key\": \"NAME\")",
    },
}
ALIASES = {"agy": "gemini", "antigravity": "gemini", "claude-code": "claude", "github-copilot": "copilot",
           "openai": "openai-compatible"}
NO_TOOL_KINDS = ("ollama", "openai")
AUTH_MODES = ("subscription", "api-key")
# Agent CLIs that can run on an API key instead of a subscription: (saved key name, variable the CLI reads,
# variables removed from a subscription seat's environment so a stray key cannot switch it to paid API use).
AGENT_KEYS = {"claude": ("anthropic", "ANTHROPIC_API_KEY", ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")),
              "codex": ("openai", "CODEX_API_KEY", ("CODEX_API_KEY", "OPENAI_API_KEY")),
              "antigravity": ("gemini", "GEMINI_API_KEY", ("GEMINI_API_KEY", "GOOGLE_API_KEY"))}
# No agent CLI sees any of these (agents run commands, which could spend the keys), except the one key an
# API-key seat signs in with.
KEY_VARS = {v for _, _, names in AGENT_KEYS.values() for v in names} | {"OPENROUTER_API_KEY", "LEGION_GITHUB_TOKEN"}


def canonical(name):
    name = (name or "").strip().lower()
    name = ALIASES.get(name, name)
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}; choose from: {', '.join(PROVIDERS)}")
    return name


# A seat that sets any of these was given its own limits, so full access is never assumed for it.
LIMIT_KEYS = ("permission_mode", "allowed_tools", "disallowed_tools", "lean", "builtin_tools", "sandbox", "auto_review",
              "mode", "settings", "allow_tools", "deny_tools", "builtin_mcps")


def access_of(seat):
    return seat.get("access") or ("basic" if any(k in seat for k in LIMIT_KEYS) else "full")


def resolve(seat):
    """A seat from the config ({name, provider, model, role, ...overrides}) merged over its provider's defaults."""
    key = canonical(seat.get("provider"))
    merged = json.loads(json.dumps(PROVIDERS[key]["defaults"]))
    if PROVIDERS[key]["kind"] not in NO_TOOL_KINDS:
        merged["access"] = access_of(seat)
        if merged["access"] != "full":
            merged.update(json.loads(json.dumps(PROVIDERS[key]["basic"])))
    for k, v in seat.items():
        if k not in ("name", "provider", "role", "access"):
            merged[k] = v
    merged["kind"], merged["provider"] = PROVIDERS[key]["kind"], key
    return merged


def reviews_itself(seat):
    """Whether a resolved seat relies on its CLI's automatic review of what the agent does."""
    kind = seat.get("kind")
    if kind == "claude":
        return seat.get("permission_mode") == "auto"
    if kind == "antigravity":
        return seat.get("mode") == "auto"
    if kind == "codex":  # the review decides what may run outside the workspace-write sandbox
        return bool(seat.get("auto_review")) and seat.get("sandbox") == "workspace-write"
    return kind == "copilot" and bool(seat.get("auto_review"))


def ready(seat):
    """A seat as it will run on this computer. A CLI too old to review its agent's actions gets basic access: without
    the review, the agent would be refused most of its tools."""
    merged = resolve(seat)
    if not reviews_itself(merged):
        return merged
    exe = resolve_exe(merged.get("exe"))
    if not exe or has_review(merged["kind"], exe):  # with no program, the turn says so
        return merged
    say_line(f"note: this {merged['provider']} CLI cannot review its agent's actions by itself, so the agent has basic "
             "access; update the CLI to give it all its tools")
    return resolve({**{k: v for k, v in seat.items() if k not in ("permission_mode", "mode", "auto_review")}, "access": "basic"})


# ---------------------------------------------------------------- which model a seat uses

CLAUDE_ID_RE = re.compile(r"^claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?(?:\[[^\]]*\])?$")


def model_label(model):
    """A model as people name it: claude-opus-5-5 is Opus 5.5. Other providers' names stay as they give them."""
    model = str(model or "").strip()
    m = CLAUDE_ID_RE.match(model)
    if m:
        return f"{m.group(1).capitalize()} {m.group(2)}.{m.group(3)}"
    return model.capitalize() if model in ("opus", "sonnet", "haiku", "fable") else model


def configured_model(provider):
    """The default model a CLI's own settings name, if they name one."""
    try:
        if provider == "codex":
            folder = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
            top = re.split(r"(?m)^\s*\[", Path(folder, "config.toml").read_text(encoding="utf-8"), maxsplit=1)[0]
            m = re.search(r'(?m)^\s*model\s*=\s*"([^"]+)"', top)
            return m.group(1) if m else None
        if provider == "claude":
            if os.environ.get("ANTHROPIC_MODEL"):
                return os.environ["ANTHROPIC_MODEL"]
            cfg = json.loads(Path(os.path.expanduser("~/.claude/settings.json")).read_text(encoding="utf-8"))
            return cfg.get("model") if isinstance(cfg, dict) and isinstance(cfg.get("model"), str) else None
    except (OSError, ValueError):
        return None
    return None


def models_file():
    return home() / "models.json"


def remember_model(provider, model):
    """The model a provider's CLI chose for a seat with no model set: shown as its default until it changes."""
    if not model:
        return
    seen = read_json(models_file(), {}) or {}
    if seen.get(provider) != model:
        seen[provider] = model
        write_atomic(models_file(), json.dumps(seen, indent=2))


def default_model(provider):
    """(model, where that comes from) for a seat with no model set: its CLI's settings, else what it used last."""
    model = configured_model(provider)
    if model:
        return model, "its settings"
    seen = (read_json(models_file(), {}) or {}).get(provider)
    return (seen, "its last turn") if seen else (None, None)


def used_model(ctx, model):
    """An adapter tells the run which model answered."""
    if model:
        ctx["model_used"] = str(model)


# ---------------------------------------------------------------- running things

def resolve_exe(candidates):
    for c in candidates or []:
        c = os.path.expanduser(c)
        if "/" in c or "\\" in c:
            if os.path.isfile(c):
                return c
        else:
            found = shutil.which(c)
            if found:
                return found
    return None


def hide_keys(text, env):
    """text without the keys that env holds, so an agent that prints one does not put it in the run's files."""
    secret = KEY_VARS | keystore.service_vars()
    for var, value in (env or {}).items():
        if var.upper() in secret and len(value) >= 8 and text:
            text = text.replace(value, f"[{var} hidden]")
    return text


def project_env(env, folder):
    """env with the programs installed in the project first on its PATH (.venv and node_modules), so a check, or the
    next agent, uses what an agent installed."""
    env = dict(os.environ if env is None else env)
    bins = [Path(folder, d, "Scripts" if os.name == "nt" else "bin") for d in (".venv", "venv")]
    bins.append(Path(folder, "node_modules", ".bin"))
    found = [str(p.resolve()) for p in bins if p.is_dir()]
    if found:
        name = next((k for k in env if k.upper() == "PATH"), "PATH")
        env[name] = os.pathsep.join(found + [env[name]] if env.get(name) else found)
    return env


def run_process(cmd, stdin_text, cwd, timeout, env=None):
    started = time.time()
    env = project_env(env, cwd) if cwd else env
    try:
        p = subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", cwd=str(cwd) if cwd else None, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise TurnError(f"no answer within {timeout}s")
    except OSError as e:
        raise TurnError(f"could not start {cmd[0]}: {e}")
    return p.returncode, hide_keys(p.stdout, env), hide_keys(p.stderr, env), time.time() - started


def error_text(body):
    """The readable part of an error body such as {"error": {"message": ...}} or {"error": "..."}."""
    try:
        data = json.loads(body)
    except ValueError:
        return tail(body, 400)
    err = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(err, dict):
        err = err.get("message") or err
    return str(err)[:400]


def http_json(url, body=None, headers=None, timeout=30, who="server", local=False):
    """GET (body None) or POST JSON; return (parsed reply, seconds). Every failure becomes a TurnError."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    # A local server is reached directly; remote services go through the system's proxy settings, if any.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if local else urllib.request.build_opener()
    started = time.time()
    try:
        with opener.open(request, timeout=timeout) as response:
            out = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        hint = " (rate limit)" if e.code == 429 else ""
        raise TurnError(f"{who} {e.code}{hint}: {error_text(e.read().decode('utf-8', 'replace'))}")
    except TimeoutError:
        raise TurnError(f"no answer within {timeout}s")
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise TurnError(f"no answer within {timeout}s")
        raise TurnError(f"{who} is not reachable at {url} ({e.reason})" + ("; start the Ollama app" if local else ""))
    secs = time.time() - started
    try:
        parsed = json.loads(out)
    except ValueError:
        raise TurnError(f"{who} returned no JSON: {tail(out, 400)}")
    if isinstance(parsed, dict) and parsed.get("error"):
        raise TurnError(f"{who}: {error_text(out)}")
    return parsed, secs


def get_api_key(name):
    """An API key from an environment variable (see keystore.env_value)."""
    return keystore.env_value(name) if name else None


def seat_key(seat):
    """The key a chat-API seat sends: its api_key_env variable, else the saved key it names."""
    if seat.get("api_key_env"):
        value = keystore.env_value(seat["api_key_env"])
        if value:
            return value
    if seat.get("key"):
        return keystore.get(seat["key"])[0]
    return None


def missing_key_text(seat):
    parts = []
    if seat.get("key"):
        parts.append(f"no {seat['key']} key is saved (run  legion auth set {seat['key']})")
    if seat.get("api_key_env"):
        parts.append(f"the environment variable {seat['api_key_env']} is not set")
    return " and ".join(parts)


def auth_error(seat):
    """Why a seat's sign-in settings cannot work, or None."""
    provider = canonical(seat.get("provider"))
    auth = seat.get("auth")
    if auth is not None and auth not in AUTH_MODES:
        return f'"auth" must be "subscription" or "api-key", not {auth!r}'
    if auth == "api-key" and PROVIDERS[provider]["kind"] not in AGENT_KEYS:
        return f'"auth" is only for claude, codex and gemini, not {provider}'
    if seat.get("key") is not None and keystore.name_error(seat["key"]):
        return f'"key" names a saved key: {keystore.name_error(seat["key"])}'
    if seat.get("access") is not None and seat["access"] not in ACCESS_MODES:
        return f'"access" must be "full" or "basic", not {seat["access"]!r}'
    names = seat.get("service_keys")
    if names is not None and (not isinstance(names, list)
                              or any(not isinstance(n, str) or keystore.name_error(n) for n in names)):
        return '"service_keys" must be a list of services whose keys are saved, such as ["runpod"]'
    return None


def missing_services(seat):
    """The services a seat names whose key is not saved on this computer."""
    known = keystore.services()
    return [n for n in seat.get("service_keys") or [] if n not in known or keystore.service_values(n)[1]]


def secret_text(found):
    return (f"{', '.join(found)} looks like an API key or token. Keys never go in these files: save it with  "
            f"legion auth set NAME  and give the seat only the name (\"key\": \"NAME\")")


def clean_env():
    """This process's environment without the API and service keys Legion knows (agents run commands, which could
    spend them)."""
    hidden = KEY_VARS | keystore.service_vars()
    return {k: v for k, v in os.environ.items() if k.upper() not in hidden and k != "CLAUDECODE"}


def command_env(seat):
    """clean_env, plus the keys of the services this seat was given."""
    env = clean_env()
    for name in seat.get("service_keys") or []:
        found, missing, _ = keystore.service_values(name)
        if missing or not found:
            raise TurnError(f"this agent uses the {name} key, which is not saved on this computer: run  legion auth set {name}")
        env.update(found)
    return env


def agent_env(seat, kind):
    """The environment for an agent CLI: the keys of the services the seat was given, and of the model API keys
    none at all for a subscription seat, so it cannot switch to paid API use by accident; an API-key seat gets its
    own, and only that one."""
    env = command_env(seat)
    if kind not in AGENT_KEYS:
        return env
    key_name, var, _ = AGENT_KEYS[kind]
    if seat.get("auth") == "api-key":
        name = seat.get("key") or key_name
        value, _ = keystore.get(name)
        if not value:
            raise TurnError(f"this seat signs in with an API key, but no {name} key is saved: run  legion auth set {name}")
        env[var] = value
    return env


def is_local(url):
    return (urllib.parse.urlparse(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


# ---------------------------------------------------------------- adapters: one agent turn
# Each takes (seat, prompt, ctx) and returns (reply object or text, raw output for the log, seconds).
# ctx: workspace, turn_dir, tag, schema, timeout.

# A Claude seat with basic access is lean: only the built-in tools that work needs, and none of your own Claude Code
# setup (MCP servers, skills). With full access, "lean": true leaves out that setup and keeps the shell and the web. Every Claude seat has the per-machine parts of the system prompt moved into the first
# message (STEADY_FLAG): each turn is a new Claude Code session, and this keeps its prompt prefix the same, so the API
# reads it from the prompt cache instead of writing it again. Measured on Opus 5.5: a repeat call of a lean seat wrote
# 549 tokens to the cache instead of 17,947, and cost $0.007 instead of $0.15 at API prices.
LEAN_CLAUDE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash"]
STEADY_FLAG = "--exclude-dynamic-system-prompt-sections"
LEAN_CLAUDE_FLAGS = ["--strict-mcp-config", "--disable-slash-commands", STEADY_FLAG]
_cli_help, _cli_flags = {}, {}


def cli_help(exe, *command):
    """What a CLI's --help says (asked once per program), so an older version never gets an option it lacks."""
    key = (exe, *command)
    if key not in _cli_help:
        try:
            p = subprocess.run([exe, *command, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=60, env=clean_env(), stdin=subprocess.DEVNULL)
            _cli_help[key] = p.stdout + p.stderr
        except (OSError, subprocess.SubprocessError):
            _cli_help[key] = ""
    return _cli_help[key]


def cli_flags(exe):
    if exe not in _cli_flags:
        _cli_flags[exe] = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", cli_help(exe)))
    return _cli_flags[exe]


def has_review(kind, exe):
    """Whether this version of an agent CLI can review its agent's actions by itself."""
    if kind == "claude":
        m = re.search(r"--permission-mode\b(.*?)(?=\n\s*--?[a-z]|\Z)", cli_help(exe), re.S)  # only this option's text
        return bool(m and '"auto"' in m.group(1))
    if kind == "codex":
        return "--approve-for-me" in cli_help(exe, "exec")
    if kind == "antigravity":
        m = re.search(r"--mode\b([^\n]*)", cli_help(exe))
        return bool(m and re.search(r"\bauto\b", m.group(1)))
    return "--assisted-approval" in cli_help(exe)


def claude_lean_args(seat, flags):
    """The options that set a Claude seat's tools (see LEAN_CLAUDE_TOOLS), as far as this CLI version has them."""
    allowed = [str(t) for t in seat.get("allowed_tools") or []]
    lean = seat.get("lean", True)
    wanted = [STEADY_FLAG]
    if lean:  # a seat that allows an MCP tool keeps your MCP servers
        wanted = LEAN_CLAUDE_FLAGS[1:] if any(t.startswith("mcp__") for t in allowed) else LEAN_CLAUDE_FLAGS
    args = [f for f in wanted if f in flags]
    builtin = seat.get("builtin_tools")
    if builtin is None and lean:  # the lean set, plus any built-in tool the seat's permission rules name
        names = [re.match(r"[A-Za-z]+", t).group(0) for t in allowed if re.match(r"[A-Za-z]+", t) and not t.startswith("mcp__")]
        web = ["WebSearch", "WebFetch"] if reviews_itself(dict(seat, kind="claude")) else []
        builtin = list(dict.fromkeys(LEAN_CLAUDE_TOOLS + web + names))
    if builtin and "--tools" in flags:
        args += ["--tools", builtin if isinstance(builtin, str) else ",".join(builtin)]
    if seat.get("effort") and "--effort" in flags:
        args += ["--effort", seat["effort"]]
    return args


def call_claude(seat, prompt, ctx):
    exe = resolve_exe(seat.get("exe"))
    if not exe:
        raise TurnError("the claude command was not found")
    cmd = [exe, "-p", "--output-format", "json",
           "--json-schema", json.dumps(ctx["schema"], separators=(",", ":")),
           "--permission-mode", seat.get("permission_mode", "acceptEdits")]
    cmd += claude_lean_args(seat, cli_flags(exe))
    if ctx.get("extra_dirs"):
        cmd += ["--add-dir", *ctx["extra_dirs"]]  # variadic: ends at the next option
    if seat.get("model"):
        cmd += ["--model", seat["model"]]
    cmd += seat.get("extra_args") or []
    if seat.get("disallowed_tools"):
        cmd += ["--disallowedTools", *seat["disallowed_tools"]]  # variadic: ends at the next option
    if seat.get("allowed_tools"):
        cmd += ["--allowedTools", *seat["allowed_tools"]]  # variadic, so it goes last
    env = agent_env(seat, "claude")  # also lets it start when the watcher runs inside Claude Code (no CLAUDECODE)
    rc, out, err, secs = run_process(cmd, prompt, ctx["workspace"], ctx["timeout"], env)
    raw = f"command: {subprocess.list2cmdline(cmd)}\n\n{out}\n--- stderr ---\n{err}"
    try:
        data = json.loads(out)
    except ValueError:
        raise TurnError(f"claude printed no JSON (exit {rc}): {tail(out + err, 600)}")
    if data.get("is_error"):
        raise TurnError(f"claude: {data.get('result') or data.get('subtype')}")
    usage = data.get("modelUsage") if isinstance(data.get("modelUsage"), dict) else {}
    if usage:  # the model that wrote the most, not a small helper model it used on the side
        used_model(ctx, max(usage, key=lambda k: ((usage[k] or {}).get("outputTokens") or 0)))
    denied = data.get("permission_denials") or []
    if denied:  # not fatal, but a sign that allowed_tools is missing something
        said = [str((d.get("tool_input") or {}).get("command") or d.get("tool_name")) for d in denied]
        say_line(f"note: claude was refused {len(denied)} tool call(s): " + " | ".join(one_line(s, 80) for s in said))
    structured = data.get("structured_output")
    if not isinstance(structured, dict):  # older CLI versions: take any reply-shaped object
        structured = next((v for v in data.values() if isinstance(v, dict) and "content" in v and "status" in v), None)
    return (structured if isinstance(structured, dict) else data.get("result", "")), raw, secs


def strict_schema(schema):
    """A reply schema as OpenAI's strict mode wants it: every property required. An optional list may be empty, and
    any other optional property null."""
    out = json.loads(json.dumps(schema))
    props, required = out.get("properties") or {}, out.get("required") or []
    for name, p in props.items():
        if name not in required and p.get("type") not in ("array", None):
            p["type"] = [p["type"], "null"]
    if props:
        out["required"] = list(props)
    return out


def call_codex(seat, prompt, ctx):
    exe = resolve_exe(seat.get("exe"))
    if not exe:
        raise TurnError("the codex command was not found")
    schema_file = ctx["turn_dir"] / f"{ctx['tag']}.schema.json"
    schema_file.write_text(json.dumps(strict_schema(ctx["schema"])), encoding="utf-8")
    last_file = ctx["turn_dir"] / f"{ctx['tag']}.last.txt"
    # The automatic review comes with the workspace-write sandbox, and decides what may run outside it.
    limits = ["--approve-for-me"] if reviews_itself(seat) else ["-s", seat.get("sandbox", "workspace-write")]
    cmd = [exe, "exec", "--ephemeral", "--skip-git-repo-check", "--color", "never", *limits, "-C", str(ctx["workspace"]),
           "--output-schema", str(schema_file), "-o", str(last_file)]
    if seat.get("model"):
        cmd += ["-m", seat["model"]]
    if seat.get("effort"):
        cmd += ["-c", f'model_reasoning_effort="{seat["effort"]}"']
    for d in ctx.get("extra_dirs") or []:
        cmd += ["--add-dir", d]
    cmd += seat.get("extra_args") or []
    cmd.append("-")  # read the prompt from stdin
    env = agent_env(seat, "codex")
    rc, out, err, secs = run_process(cmd, prompt, ctx["workspace"], ctx["timeout"], env)
    raw = f"command: {subprocess.list2cmdline(cmd)}\n\n{out}\n--- stderr ---\n{err}"
    text = last_file.read_text(encoding="utf-8") if last_file.exists() else out
    if hide_keys(text, env) != text:  # Codex wrote this file itself
        text = hide_keys(text, env)
        last_file.write_text(text, encoding="utf-8")
    header = re.search(r"(?m)^model:\s*(\S+)", err + "\n" + out)  # codex prints its settings before it starts
    used_model(ctx, header.group(1) if header else seat.get("model"))
    if not text.strip():
        raise TurnError(f"codex gave no final message (exit {rc}): {tail(err, 600)}")
    return text, raw, secs


class Refused(TurnError):
    """The CLI ended the turn early because the agent tried something it may not do unattended. A retry that
    says so can work, so it carries the output for the turn log."""

    def __init__(self, message, raw="", secs=0.0):
        super().__init__(message)
        self.raw, self.secs = raw, secs


def allowed_commands(seat):
    """Command prefixes an agent CLI may run unattended: [] for none, None when it is not limited."""
    kind = seat.get("kind")
    if reviews_itself(seat):
        return None
    if kind == "claude":
        tools_ = seat.get("allowed_tools") or []
        if "Bash" in tools_ or seat.get("permission_mode") == "bypassPermissions":
            return None
        return [m.group(1).strip() for t in tools_ for m in [re.match(r"^Bash\(([^:)]+)(?::\*)?\)$", str(t))] if m]
    if kind == "antigravity":
        rules = (((seat.get("settings") or {}).get("permissions") or {}).get("allow")) or []
        if "command(*)" in rules:
            return None
        return [r[len("command("):-1].strip() for r in rules if isinstance(r, str) and r.startswith("command(") and r.endswith(")")]
    if kind == "copilot":
        rules = [str(r) for r in seat.get("allow_tools") or []]
        if "shell" in rules or {"--allow-all-tools", "--allow-all", "--yolo"} & set(seat.get("extra_args") or []):
            return None
        return [m.group(1).strip() for r in rules for m in [re.match(r"^shell\(([^:)]+)(?::\*)?\)$", r)] if m]
    return None


def limits_note(seat):
    """What an agent CLI may not do unattended, for its prompt, so it does not lose its turn trying."""
    services = service_note(seat)
    if reviews_itself(seat):
        what = LEAN_TOOLS if seat.get("kind") == "claude" and seat.get("lean") else ALL_TOOLS
        return FULL_NOTE.format(what=what) + ASK_NOTE + services
    allowed = allowed_commands(seat)
    if allowed is None:
        return services
    ends = ", and trying one ends your turn with no reply" if seat.get("kind") == "antigravity" else ""
    # Copilot runs commands it knows only read without asking; the others refuse even those.
    even, nor = ("", "") if seat.get("kind") == "copilot" else (" (even one that only lists or reads files)",
                                                                 ", not even to list or read files")
    if allowed:
        return (f"\n\nCOMMANDS YOU MAY RUN: only commands that start with {', '.join(allowed)}. Any other command"
                f"{even} is refused{ends}. Use your file tools for files.{ASK_NOTE}{services}")
    return (f"\n\nCOMMANDS: you cannot run shell commands here{nor}: they are refused{ends}. "
            f"Use your file tools to list, read and write files.{ASK_NOTE}{services}")


FULL_NOTE = ("\n\nYOUR TOOLS: you have {what}. Use what the task needs. Nobody is at the keyboard: your app checks risky "
             "actions itself and may refuse one. Then do it another way, or ask the human.\n"
             "INSTALLING: you may install any program or library your task needs, without asking. Check the exact name first, "
             "and take it from its official source. Keep it in your folder: Python packages in a virtual environment named "
             ".venv (never in the computer's own Python), npm packages in the project, uvx or npx for a tool you need once. "
             "Only a program that cannot live there goes into your user account. Put what the project needs in its "
             "dependency file (requirements.txt, package.json), and say in your message what you installed.\n"
             "ASK FIRST, unless the human already told you to do exactly that: anything that costs money (starting a cloud "
             "machine or a paid job), that needs administrator rights, that sends or publishes something outside this "
             "computer, or that deletes or changes something outside your folder (installing as above is fine). If it is a "
             "command, ask with \"ask_to_run\" as below; if not, send status \"stuck\" and say what you want to do.")
ALL_TOOLS = ("everything your own app gives you on this computer: its built-in tools, web search and page fetching where it "
             "has them, and the MCP servers, connectors and skills that are set up here")
LEAN_TOOLS = "your app's file tools, its shell, web search and page fetching"


def service_note(seat):
    """Which service keys an agent has, by variable name."""
    known = keystore.services()
    have = [f"{n} ({', '.join(known.get(n) or ['not set up'])})" for n in seat.get("service_keys") or []]
    if not have:
        return ""
    who = "Commands the human allows for you run" if seat.get("kind") in NO_TOOL_KINDS else "Your commands run"
    return (f"\n\nSERVICE KEYS: {who} with the keys of these services in environment variables: {'; '.join(have)}. The "
            "services' own command-line tools and libraries read them there. Never print a key, or write it into a file or "
            "a message.")


# Any agent that cannot run a command itself may ask the human to have the orchestrator run it.
ASK_NOTE = ('\nIf your task needs a command you cannot run (to run the tests or install a library, say), do what you can without it '
            'first, then add "ask_to_run": ["<the whole command>"] to your JSON object (at most 3 entries). The human '
            'is asked; if they allow it, the orchestrator runs it in your folder and you get another turn with its '
            'output. Ask only for what your task needs. Each entry is one simple command that starts with the '
            'program\'s name, with no "&&", ";", "|" or redirection.')


def call_antigravity(seat, prompt, ctx):
    """Gemini through the Antigravity CLI (agy). Plain text on stdin is ignored by agy, so the prompt
    goes in as one stream-json message, and the reply is the final "result" event."""
    exe = resolve_exe(seat.get("exe"))
    if not exe:
        raise TurnError("the agy command was not found")
    schema_file = ctx["turn_dir"] / f"{ctx['tag']}.schema.json"
    schema_file.write_text(json.dumps(ctx["schema"]), encoding="utf-8")
    cmd = [exe, "-p", "", "--input-format", "stream-json", "--output-format", "stream-json",
           "--json-schema", str(schema_file), "--mode", seat.get("mode", "accept-edits"),
           "--print-timeout", f"{max(60, ctx['timeout'] - 30)}s"]
    if seat.get("model"):
        cmd += ["--model", seat["model"]]
    if seat.get("effort"):
        cmd += ["--effort", seat["effort"]]
    settings = dict(seat.get("settings") or {})
    if seat.get("auth") == "api-key":
        settings["modelProvider"] = "gemini"  # agy's Gemini API mode, with GEMINI_API_KEY
    if settings:
        cmd += ["--settings", json.dumps(settings)]  # this session only, never saved
    for d in ctx.get("extra_dirs") or []:
        cmd += ["--add-dir", d]
    # agy names the model it chose only in its log. The log also names the account, so it goes to a temporary
    # file that is deleted here, never into the run folder (which sits in your project).
    fd, log_name = tempfile.mkstemp(prefix="legion-agy-", suffix=".log")
    os.close(fd)
    log_file = Path(log_name)
    cmd += ["--log-file", str(log_file)]
    cmd += seat.get("extra_args") or []
    message = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    try:
        rc, out, err, secs = run_process(cmd, message, ctx["workspace"], ctx["timeout"], agent_env(seat, "antigravity"))
        chosen = re.findall(r'selected model override to backend: label="([^"]+)"',
                            log_file.read_text(encoding="utf-8", errors="replace"))
    finally:
        try:
            log_file.unlink(missing_ok=True)
        except OSError:  # agy still holds it after a timeout; the system's temp cleanup takes it later
            pass
    used_model(ctx, chosen[-1] if chosen else seat.get("model"))
    raw = f"command: {subprocess.list2cmdline(cmd)}\n\n{out}\n--- stderr ---\n{err}"
    result, refused = None, []
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "result":
            result = event.get("result") or {}
        step = event.get("step_update") or {}
        info = step.get("tool_info") or {}
        error = str((info.get("error") or {}).get("message") or "")
        if step.get("state") == "ERROR" and "denied permission" in error:
            refused.append((info.get("parameters") or {}).get("CommandLine") or info.get("name") or "?")
    if result is None:
        raise TurnError(f"agy gave no result (exit {rc}): {tail(err or out, 600)}")
    if result.get("status") != "SUCCESS":
        raise TurnError(f"agy: {result.get('status')}: {result.get('error') or tail(err, 400)}")
    structured = result.get("structured_output")
    if not isinstance(structured, dict) and not str(result.get("response") or "").strip() and \
            (result.get("denied_actions") or refused):
        what = "; ".join(dict.fromkeys(refused)) if refused else "an action that needs approval"
        raise Refused(f"it tried to run a command this seat may not run unattended ({one_line(what, 120)}), "
                      "and agy ended its turn", raw, secs)
    return (structured if isinstance(structured, dict) else result.get("response", "")), raw, secs


COPILOT_LINE_LIMIT = 30000  # Windows allows 32,767 characters for a whole command line


def fits_command_line(cmd):
    """Whether cmd, whose last item is the prompt, can be passed as it is. A .cmd or .bat wrapper (an npm install
    on Windows) goes through cmd.exe, which would mangle the prompt's quotes and newlines."""
    if os.name == "nt":
        if cmd[0].lower().endswith((".cmd", ".bat")):
            return False
        return len(subprocess.list2cmdline(cmd).encode("utf-16-le")) // 2 < COPILOT_LINE_LIMIT
    return len(cmd[-1].encode("utf-8")) < 100_000  # Linux allows 128 KiB for one argument


def call_copilot(seat, prompt, ctx):
    """GitHub Copilot's models, through the Copilot CLI. It does not read its prompt from stdin, so the prompt goes
    on the command line, or into a file in the temp folder (which Copilot may read without asking) when it is too
    long for one. The reply is the final answer in its JSON event stream."""
    exe = resolve_exe(seat.get("exe"))
    if not exe:
        raise TurnError("the copilot command was not found")
    cmd = [exe, "--output-format", "json", "--no-color", "--no-ask-user"]
    if not seat.get("builtin_mcps"):  # its GitHub tools act as the user's own GitHub account
        cmd.append("--disable-builtin-mcps")
    if reviews_itself(seat):
        cmd.append("--assisted-approval")
    if seat.get("model"):
        cmd.append(f"--model={seat['model']}")
    if seat.get("effort"):
        cmd.append(f"--reasoning-effort={seat['effort']}")
    cmd += [f"--allow-tool={t}" for t in seat.get("allow_tools") or []]
    cmd += [f"--deny-tool={t}" for t in seat.get("deny_tools") or []]
    cmd += [f"--add-dir={d}" for d in ctx.get("extra_dirs") or []]
    cmd += seat.get("extra_args") or []
    prompt_file = None
    if fits_command_line(cmd + ["-p", prompt]):
        args, shown = ["-p", prompt], ["-p", "<the prompt above>"]
    else:
        fd, prompt_file = tempfile.mkstemp(prefix="legion-prompt-", suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(prompt)
        args = ["-p", f"Your instructions for this turn are in the file {prompt_file}. Read all of it first, "
                      "then do exactly what it says."]
        shown = args
    try:
        rc, out, err, secs = run_process(cmd + args, "", ctx["workspace"], ctx["timeout"], agent_env(seat, "copilot"))
    finally:
        if prompt_file:
            try:
                os.unlink(prompt_file)
            except OSError:
                pass
    final, last, kept, started, denied, errors, used = None, "", [], {}, [], [], None
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            kept.append(line)
            continue
        if not isinstance(event, dict):
            continue
        kind, data = str(event.get("type") or ""), event.get("data") or {}
        if not kind.endswith("_delta"):  # the streamed pieces repeat what the whole messages say
            kept.append(line)
        if data.get("model") and kind in ("assistant.message", "model.call_start"):
            used_model(ctx, data["model"])
        elif kind == "session.auto_mode_resolved" and data.get("chosenModel"):
            used_model(ctx, data["chosenModel"])
        if kind == "assistant.message" and str(data.get("content") or "").strip():
            last = data["content"]
            if data.get("phase") == "final_answer":
                final = data["content"]
        elif kind == "tool.execution_start":
            arguments = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
            started[data.get("toolCallId")] = arguments.get("command") or data.get("toolName") or "?"
        elif kind == "tool.execution_complete" and not data.get("success") and \
                (data.get("error") or {}).get("code") == "denied":
            denied.append(str(started.get(data.get("toolCallId"), "?")))
        elif kind == "result":
            used = (event.get("usage") or {}).get("premiumRequests")
        elif "error" in kind:
            errors.append(str(data.get("message") or data))
    raw = f"command: {subprocess.list2cmdline(cmd + shown)}\n\n" + "\n".join(kept) + f"\n--- stderr ---\n{err}"
    if denied:  # not fatal: Copilot carries on without the command
        say_line(f"note: copilot was refused {len(denied)} tool call(s): " + " | ".join(one_line(s, 80) for s in denied))
    if isinstance(used, (int, float)) and used > 1:
        say_line(f"note: this copilot turn used {used:g} requests from your Copilot allowance")
    reply = final if final is not None else last
    if not reply.strip():
        if denied:
            raise Refused(f"it tried to run commands this seat may not run unattended ({one_line(denied[0], 120)}) "
                          "and gave no answer", raw, secs)
        detail = "; ".join(errors) or tail(err or out, 600)
        hint = " (if you are signed out, run: copilot login)" if re.search(r"auth|log ?in|401|token", detail, re.I) else ""
        raise TurnError(f"copilot gave no answer (exit {rc}): {detail}{hint}")
    return reply, raw, secs


def call_ollama(seat, prompt, ctx):
    """Any model the Ollama server can run: downloaded ones, and ":cloud" ones it runs remotely."""
    if not seat.get("model"):
        raise TurnError("this Ollama seat has no model set (see: legion models ollama)")
    host = (seat.get("host") or "http://127.0.0.1:11434").rstrip("/")
    body = {"model": seat["model"], "messages": [{"role": "user", "content": prompt}],
            "stream": False, "format": ctx["schema"]}
    for key in ("options", "think", "keep_alive"):
        if seat.get(key) is not None:
            body[key] = seat[key]
    data, secs = http_json(host + "/api/chat", body, {}, ctx["timeout"], "ollama", local=is_local(host))
    message = data.get("message") or {}
    used_model(ctx, data.get("model") or seat["model"])
    return message.get("content", ""), json.dumps(data, ensure_ascii=False, indent=1), secs


def call_openai(seat, prompt, ctx):
    """Any OpenAI-compatible chat API: OpenRouter by default; Groq, Together, LM Studio and others too."""
    if not seat.get("model"):
        raise TurnError("this seat has no model set")
    if not seat.get("base_url"):
        raise TurnError("this seat has no base_url set")
    base = seat["base_url"].rstrip("/")
    who = urllib.parse.urlparse(base).hostname or base
    headers = dict(seat.get("headers") or {})
    if seat.get("api_key_env") or seat.get("key"):
        key = seat_key(seat)
        if not key:
            raise TurnError(missing_key_text(seat))
        headers["Authorization"] = f"Bearer {key}"
    body = {"model": seat["model"], "messages": [{"role": "user", "content": prompt}]}
    if seat.get("temperature") is not None:
        body["temperature"] = seat["temperature"]
    mode = seat.get("response_format", "json_schema")
    if mode == "json_schema":
        schema = json.loads(json.dumps(ctx["schema"]))
        if "files" in schema["properties"]:
            schema["required"].append("files")  # strict mode wants every field required; [] means no files
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "reply", "strict": True, "schema": schema}}
    elif mode == "json_object":
        body["response_format"] = {"type": "json_object"}
    extra = dict(seat.get("extra_body") or {})
    if mode != "json_schema" and isinstance(extra.get("provider"), dict):
        extra["provider"] = {k: v for k, v in extra["provider"].items() if k != "require_parameters"}
    body.update(extra)
    data, secs = http_json(base + "/chat/completions", body, headers, ctx["timeout"], who, local=is_local(base))
    cost = (data.get("usage") or {}).get("cost")  # OpenRouter reports what each call cost
    if isinstance(cost, (int, float)) and cost > 0:
        say_line(f"note: {who} charged ${cost:.6f} for this turn ({data.get('model') or seat['model']})")
    used_model(ctx, data.get("model") or seat["model"])
    choices = data.get("choices") or []
    if not choices:
        raise TurnError(f"{who} returned no answer: {tail(json.dumps(data), 400)}")
    message = choices[0].get("message") or {}
    return message.get("content") or "", json.dumps(data, ensure_ascii=False, indent=1), secs


ADAPTERS = {"claude": call_claude, "codex": call_codex, "antigravity": call_antigravity, "copilot": call_copilot,
            "ollama": call_ollama, "openai": call_openai}


# ---------------------------------------------------------------- is it ready?
# Each returns (state, detail). state: ready | missing | signed-out | off | no-key | manual.

def _quick(cmd, timeout=30):
    """Run a status command. API-key variables are left out, so it reports the subscription sign-in."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env={k: v for k, v in os.environ.items() if k != "CLAUDECODE" and k.upper() not in KEY_VARS})
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def detect_claude():
    exe = resolve_exe(PROVIDERS["claude"]["defaults"]["exe"])
    if not exe:
        return "missing", "claude command not found"
    rc, out = _quick([exe, "auth", "status"])
    try:
        data = json.loads(out[out.find("{"):])
    except ValueError:
        data = {}
    if data.get("loggedIn"):
        return "ready", "signed in" + (f" ({data['subscriptionType']} plan)" if data.get("subscriptionType") else "")
    return "signed-out", "run: claude auth login"


def detect_codex():
    exe = resolve_exe(PROVIDERS["codex"]["defaults"]["exe"])
    if not exe:
        return "missing", "codex command not found"
    rc, out = _quick([exe, "login", "status"])
    if rc == 0 and "logged in" in out.lower():
        return "ready", one_line(out, 60).lower()
    return "signed-out", "run: codex login"


def detect_gemini():
    exe = resolve_exe(PROVIDERS["gemini"]["defaults"]["exe"])
    if not exe:
        return "missing", "agy command not found"
    rc, out = _quick([exe, "usage"])
    if rc != 0:
        return "signed-out", "run agy once to sign in"
    left = [line.split("\t") for line in out.splitlines() if "Remaining" in line]
    detail = ", ".join(f"{p[1].replace(' Limit Remaining', '').lower()} quota {p[2]}" for p in left if len(p) >= 3)
    return "ready", detail or "signed in"


def detect_copilot():
    """Copilot has no command that reports its sign-in without spending a request, so this only checks that it
    starts. A signed-out turn fails with a hint to run copilot login."""
    exe = resolve_exe(PROVIDERS["copilot"]["defaults"]["exe"])
    if not exe:
        return "missing", "copilot command not found"
    rc, out = _quick([exe, "--version"], timeout=60)
    if rc != 0:
        return "missing", f"copilot did not start: {one_line(out, 60)}"
    version = re.search(r"\d+\.\d+\.\d+", out)
    return "ready", (f"v{version.group(0)}, " if version else "") + "sign-in not checked (copilot login)"


def detect_ollama():
    host = PROVIDERS["ollama"]["defaults"]["host"]
    try:
        data, _ = http_json(host + "/api/version", timeout=3, who="ollama", local=True)
    except TurnError:
        return "off", "Ollama is not running (start the Ollama app)"
    return "ready", f"running v{data.get('version', '?')}; :cloud models need an Ollama plan"


def detect_openrouter():
    d = PROVIDERS["openrouter"]["defaults"]
    key = seat_key(d)
    if not key:
        return "no-key", "run: legion auth set openrouter (a free key from https://openrouter.ai/keys)"
    try:
        data, _ = http_json(d["base_url"] + "/key", headers={"Authorization": f"Bearer {key}"}, timeout=10,
                            who="openrouter")
    except TurnError as e:
        if " 401" in str(e) or " 403" in str(e):
            return "no-key", "the saved OpenRouter key was rejected; save a new one: legion auth set openrouter"
        return "ready", f"key set (could not check it: {one_line(str(e), 60)})"
    free = (data.get("data") or {}).get("free_model_daily_requests") or {}
    if isinstance(free, dict) and free.get("limit") is not None:
        return "ready", f"key set; free requests left today: {free.get('remaining')}/{free.get('limit')}"
    return "ready", "key set"


DETECTORS = {"claude": detect_claude, "codex": detect_codex, "gemini": detect_gemini, "copilot": detect_copilot,
             "ollama": detect_ollama, "openrouter": detect_openrouter,
             "openai-compatible": lambda: ("manual", "configure base_url, api_key_env and model by hand")}


def detect_all():
    """{provider: (state, detail)}, checked in parallel."""
    with ThreadPoolExecutor(max_workers=len(DETECTORS)) as pool:
        futures = {name: pool.submit(fn) for name, fn in DETECTORS.items()}
        return {name: f.result() for name, f in futures.items()}


# ---------------------------------------------------------------- which models

def models_claude():
    return [("opus", "alias for the latest Opus"), ("sonnet", "alias for the latest Sonnet"),
            ("haiku", "alias for the latest Haiku"), ("fable", "alias for the latest Fable; may need usage credits")]


def models_codex():
    seen, out = set(), []
    for name in ("models_cache.json", "models_cache.codex_work_desktop.json"):
        try:
            data = json.loads((Path.home() / ".codex" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for m in data.get("models") or []:
            if isinstance(m, dict) and m.get("visibility") == "list" and m.get("slug") not in seen:
                seen.add(m["slug"])
                out.append((m["slug"], m.get("description") or m.get("display_name") or ""))
    return out


def models_gemini():
    exe = resolve_exe(PROVIDERS["gemini"]["defaults"]["exe"])
    if not exe:
        return []
    rc, out = _quick([exe, "models"], timeout=60)
    rows = [line.split("\t", 1) for line in out.splitlines() if "\t" in line]
    return [(r[0].strip(), r[1].strip()) for r in rows]


def models_copilot():
    """Copilot lists the models a plan includes only inside its own session (/model)."""
    return [("auto", "Copilot picks among the models your plan includes (its default)")]


def cloud_name(name):
    """Ollama's name for a cloud model: gpt-oss:20b -> gpt-oss:20b-cloud, glm-5.4 -> glm-5.4:cloud."""
    return f"{name}-cloud" if ":" in name else f"{name}:cloud"


def models_ollama():
    out = []
    try:
        data, _ = http_json(PROVIDERS["ollama"]["defaults"]["host"] + "/api/tags", timeout=5, who="ollama", local=True)
        for m in data.get("models") or []:
            if m.get("remote_host") or str(m.get("name", "")).endswith("cloud"):
                continue
            size = m.get("size") or 0
            out.append((m["name"], f"downloaded, {size / 1e9:.1f} GB, runs on this computer"))
    except TurnError:
        pass
    try:
        data, _ = http_json("https://ollama.com/api/tags", timeout=15, who="ollama.com")
        for m in data.get("models") or []:
            name = m.get("name") or m.get("model")
            if name:
                out.append((cloud_name(name), "runs on Ollama's servers; needs an Ollama plan"))
    except TurnError:
        pass
    return out


_OPENROUTER_CACHE = {}


def openrouter_catalog():
    """OpenRouter's public model list. LEGION_OPENROUTER_API points elsewhere (the VS Code tests use a fake)."""
    if "models" not in _OPENROUTER_CACHE:
        base = (os.environ.get("LEGION_OPENROUTER_API") or PROVIDERS["openrouter"]["defaults"]["base_url"]).rstrip("/")
        data, _ = http_json(base + "/models", timeout=20, who="openrouter")
        _OPENROUTER_CACHE["models"] = data.get("data") or []
    return _OPENROUTER_CACHE["models"]


def is_free(m):
    p = m.get("pricing") or {}
    return m["id"].endswith(":free") or (str(p.get("prompt")) in ("0", "0.0") and str(p.get("completion")) in ("0", "0.0"))


def openrouter_format(model_id):
    """The strongest reply format this OpenRouter model supports: json_schema, json_object or none."""
    try:
        m = next((m for m in openrouter_catalog() if m["id"] == model_id), None)
    except TurnError:
        return None
    if not m:
        return None
    params = m.get("supported_parameters") or []
    return "json_schema" if "structured_outputs" in params else "json_object" if "response_format" in params else "none"


def models_openrouter(show_all=False):
    try:
        catalog = openrouter_catalog()
    except TurnError:
        return []
    chosen = [m for m in catalog if show_all or is_free(m)]
    def writes_text_only(m):  # skip music and image generators
        out = (m.get("architecture") or {}).get("output_modalities") or ["text"]
        return "text" in out and not ({"audio", "image"} & set(out))
    chosen = [m for m in chosen if writes_text_only(m)]
    out = []
    for m in sorted(chosen, key=lambda m: (not is_free(m), m["id"])):
        fmt = openrouter_format(m["id"])
        note = {"json_schema": "enforced JSON", "json_object": "JSON mode", "none": "JSON from text"}.get(fmt, "")
        out.append((m["id"], f"{'free, ' if is_free(m) else ''}{(m.get('context_length') or 0) // 1000}K context, {note}"))
    return out


def list_models(provider, show_all=False):
    provider = canonical(provider)
    return {"claude": models_claude, "codex": models_codex, "gemini": models_gemini, "copilot": models_copilot,
            "ollama": models_ollama,
            "openrouter": lambda: models_openrouter(show_all), "openai-compatible": lambda: []}[provider]()


def openrouter_check(seat):
    """(error, warning) about an OpenRouter seat's model, from OpenRouter's public list; (None, None) if all is well
    or it cannot tell. OpenRouter answers a name it does not list exactly with some model it picks, which can be
    the paid version of a free one, so an inexact name is an error."""
    if canonical(seat.get("provider") or "") != "openrouter" or not seat.get("model"):
        return None, None
    default = PROVIDERS["openrouter"]["defaults"]["base_url"].rstrip("/")
    if (seat.get("base_url") or default).rstrip("/") != default:
        return None, None  # another server, whose models OpenRouter's list does not cover
    try:
        catalog = {m["id"]: m for m in openrouter_catalog() if m.get("id")}
    except TurnError:
        return None, None
    model = seat["model"]
    if model in catalog:
        if is_free(catalog[model]):
            return None, None
        free = f"{model}:free" if f"{model}:free" in catalog else None
        return None, (f"{model} is paid per use, from your OpenRouter credits"
                      + (f"; the free version is {free}" if free else ""))
    short = model.split("/")[-1].removesuffix(":free")
    similar = sorted((i for i in catalog if i.split("/")[-1].removesuffix(":free") == short),
                     key=lambda i: (not is_free(catalog[i]), i))[:4]
    hint = (". Did you mean " + " or ".join(f"{i} ({'free' if is_free(catalog[i]) else 'paid'})" for i in similar)
            + "?" if similar else ".")
    return f"OpenRouter has no model called {model}{hint} `legion models openrouter` lists the free ones.", None


def seat_extras(provider, model):
    """Settings a seat needs because of the model chosen (only OpenRouter's reply format, for now)."""
    if canonical(provider) == "openrouter" and model:
        fmt = openrouter_format(model)
        if fmt and fmt != "json_schema":
            return {"response_format": fmt}
    return {}

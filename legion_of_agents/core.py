"""The conversation engine: the chat file, runs, prompts, one agent turn, and the watcher loop.

A run lives in <home>/runs/<run-id>/:
  chat.jsonl   the conversation, one JSON message per line (the only shared state)
  workspace/   the shared folder every agent works in (unless the run was given an existing folder)
  turns/       the exact prompt and raw output of every agent call, for debugging
  run.json     the goal, the team and the settings this run uses
  state.json   what the watcher has already handled (lets it resume after a crash)
"""
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import keystore, providers
from .util import (HUMAN, PACKAGE_DIR, SKIP_DIRS, STATUSES, SYSTEM, TurnError, now, one_line, read_json,
                   runs_dir, say_line, tail, write_atomic)

DEFAULT_SETTINGS = {"max_turns": 20, "poll_seconds": 1.0, "turn_timeout_seconds": 1800,
                    "history_full_messages": 30, "stall_turns": 6, "check_command": None,
                    "check_timeout_seconds": 600}
RESERVED_NAMES = {HUMAN, SYSTEM, "orchestrator"}


# ---------------------------------------------------------------- team and roles

def builtin_roles():
    return sorted(p.stem for p in (PACKAGE_DIR / "roles").glob("*.md"))


def role_text(role):
    """A role is a built-in name (planner, builder, reviewer), a path to a .md file, or the text itself."""
    if not role:
        return "Participant: helps reach the goal."
    builtin = PACKAGE_DIR / "roles" / f"{role}.md"
    if builtin.is_file():
        return builtin.read_text(encoding="utf-8").strip()
    path = Path(os.path.expanduser(str(role)))
    if path.suffix.lower() in (".md", ".txt") and path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return str(role).strip()


def seat_name_error(name, taken=()):
    """Why a seat name cannot be used, or None if it can."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name or ""):
        return f"seat name {name!r}: use up to 32 lowercase letters, digits, - and _"
    if name in RESERVED_NAMES:
        return f"seat name {name!r} is reserved"
    if name in taken:
        return f"two seats are named {name!r}"
    return None


def check_team(team):
    """Raise ValueError if the team cannot run."""
    if len(team) < 2:
        raise ValueError("a team needs at least 2 seats, so the models have someone to talk to")
    taken = []
    for s in team:
        error = seat_name_error(s.get("name"), taken)
        if error:
            raise ValueError(error)
        taken.append(s["name"])
        providers.canonical(s.get("provider"))
        error = providers.auth_error(s)
        if error:
            raise ValueError(f"seat {s['name']}: {error}")
        found = keystore.scan(s)
        if found:
            raise ValueError(f"seat {s['name']}: {providers.secret_text(found)}")


def seat_names(team):
    return [s["name"] for s in team]


def seat_by_name(team, name):
    return next(s for s in team if s["name"] == name)


def load_config(path):
    """{"seats": [...], settings...} from a config file, or None if there is none."""
    cfg = read_json(path)
    if cfg is None:
        return None
    if isinstance(cfg.get("seats"), dict):  # the early format: {"name": {...}}
        cfg["seats"] = [dict(v, name=k, provider=v.get("provider") or v.get("kind"))
                        for k, v in cfg["seats"].items() if v.get("enabled", True)]
    cfg["seats"] = [s for s in cfg.get("seats") or [] if s.get("enabled", True)]
    return cfg


def settings_from(cfg):
    return {k: (cfg or {}).get(k, v) for k, v in DEFAULT_SETTINGS.items()}


# ---------------------------------------------------------------- the chat file

class FileLock:
    """Exclusive lock through a lock file, so the watcher and `say` never write at the same time."""

    def __init__(self, path, timeout=30.0):
        self.path, self.timeout = Path(path), timeout

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 60:  # left behind by a crash
                        self.path.unlink()
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError(f"chat is locked: {self.path}")
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class Chat:
    def __init__(self, run_dir):
        self.path = Path(run_dir) / "chat.jsonl"
        self.lock = Path(run_dir) / "chat.lock"

    def signature(self):
        try:
            st = self.path.stat()
            return (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return None

    def read(self, default_to=None):
        """All complete messages. The id of a message is its position (1-based) among non-blank lines."""
        if not self.path.exists():
            return []
        data = self.path.read_text(encoding="utf-8")
        lines = data.split("\n")
        if lines and lines[-1].strip():
            # A last line without its newline: hand-written (keep it) or still being written (skip it).
            try:
                json.loads(lines[-1])
            except ValueError:
                lines = lines[:-1]
        msgs = []
        for raw in lines:
            if not raw.strip():
                continue
            pos = len(msgs) + 1
            try:
                obj = json.loads(raw)
            except ValueError:
                msgs.append({"id": pos, "from": HUMAN, "to": None, "status": "continue",
                             "content": raw, "ts": "", "invalid": True})
                continue
            if not isinstance(obj, dict):
                obj = {"content": str(obj)}
            obj["id"] = pos
            obj.setdefault("from", HUMAN)
            obj.setdefault("to", default_to)
            obj.setdefault("status", "continue")
            obj.setdefault("content", "")
            obj.setdefault("ts", "")
            if isinstance(obj["to"], str):
                obj["to"] = obj["to"].strip().lower()
            msgs.append(obj)
        return msgs

    def append(self, sender, to, status, content, **extra):
        """Add one message; extra fields (outcome, branch, ...) are stored with it. Returns the record."""
        with FileLock(self.lock):
            msgs = self.read()
            rec = {"id": len(msgs) + 1, "from": sender, "to": to, "status": status,
                   "content": content, "ts": now(), **extra}
            with open(self.path, "a+", encoding="utf-8", newline="\n") as f:
                f.seek(0, os.SEEK_END)
                if f.tell() > 0:
                    f.seek(f.tell() - 1)
                    if f.read(1) != "\n":  # a hand-written last line without its newline
                        f.write("\n")
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


# ---------------------------------------------------------------- runs and state

def list_runs():
    base = runs_dir()
    return sorted(d for d in base.iterdir() if (d / "chat.jsonl").exists()) if base.exists() else []


def find_run(ref=None):
    if ref:
        p = Path(ref)
        if p.is_dir() and (p / "chat.jsonl").exists():
            return p.resolve()
        matches = [d for d in list_runs() if d.name == ref] or [d for d in list_runs() if ref in d.name]
        if len(matches) == 1:
            return matches[0]
        raise SystemExit(f"no single run matches {ref!r}" + (f": {[m.name for m in matches]}" if matches else ""))
    runs = list_runs()
    if not runs:
        raise SystemExit('no runs yet; start one with: legion start "your goal"')
    return runs[-1]


def workspace_of(run_dir, meta):
    """The shared folder: the existing folder the run was given, or the run's own workspace/ folder."""
    return Path(meta["workspace"]) if (meta or {}).get("workspace") else Path(run_dir) / "workspace"


def new_run_dir(goal, name=None, workspace=None):
    """Make an empty run folder; return (run folder, the existing workspace resolved, or None)."""
    if workspace is not None:
        workspace = Path(workspace).expanduser().resolve()
        if not workspace.is_dir():
            raise ValueError(f"the folder {workspace} does not exist")
    slug = re.sub(r"[^a-z0-9]+", "-", (name or goal).lower()).strip("-")[:32] or "run"
    stamp = f"{dt.datetime.now():%Y%m%d-%H%M%S}"
    run_dir = runs_dir() / f"{stamp}-{slug}"
    n = 2
    while run_dir.exists():  # two runs started in the same second
        run_dir, n = runs_dir() / f"{stamp}-{slug}-{n}", n + 1
    run_dir.mkdir(parents=True)
    if workspace is None:
        (run_dir / "workspace").mkdir()
    (run_dir / "turns").mkdir()
    return run_dir, workspace


def create_run(goal, team, settings, start=None, check=None, name=None, workspace=None):
    """Make a run folder and post the goal. workspace: an existing folder to work in (default: a new empty one)."""
    check_team(team)
    start = (start or team[0]["name"]).lower()
    if start not in seat_names(team):
        raise ValueError(f"--to {start!r} is not a seat on this team {seat_names(team)}")
    run_dir, workspace = new_run_dir(goal, name, workspace)
    settings = dict(settings, check_command=check if check is not None else settings.get("check_command"))
    meta = {"goal": goal, "created": now(), "team": team, "settings": settings,
            "check_command": settings["check_command"], "workspace": str(workspace) if workspace else None}
    write_atomic(run_dir / "run.json", json.dumps(meta, indent=2))
    Chat(run_dir).append(HUMAN, start, "continue", goal)
    return run_dir


def load_state(run_dir):
    state = {"dispatched": 0, "turns": 0, "budget": None, "stall": 0, "finished": False}
    state.update(read_json(Path(run_dir) / "state.json", {}) or {})
    return state


def save_state(run_dir, state):
    write_atomic(Path(run_dir) / "state.json", json.dumps(state, indent=2))


def fingerprint(folder):
    """Changes whenever a file in the shared folder is added, removed or modified."""
    h = hashlib.sha1()
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            try:
                st = p.stat()
            except OSError:
                continue
            h.update(f"{p.relative_to(folder).as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


# ---------------------------------------------------------------- prompts and replies

PROMPT = """You are "{seat}", one of several AI agents working together on one goal. No human watches each step: you hand work to each other through a shared chat that an orchestrator program relays.

PARTICIPANTS
{roster}

YOUR ROLE
{role}

SHARED FOLDER
Your current working directory is the shared folder. Every participant reads and edits files there. Keep all work inside it.{existing}

GOAL
{goal}

CHAT SO FAR (oldest first)
{history}

YOUR TURN
Message #{last_id} is addressed to you. Do your part of the work with your tools, then end your reply with exactly one JSON object and nothing after it:
{{"to": "<one of: {choices}>", "status": "continue" | "done" | "stuck", "content": "<your message>"}}

- "to": who acts next. Never yourself.
- "status": "continue" hands the work on. "done" means the whole goal is met; {check_line}. "stuck" means only the human can unblock you; send it to "human".
- "content": what you did and what the next participant should do. Be specific: file names, the commands you ran and their results, defects with line numbers. Do not paste whole files; everyone can read the folder.
- Do not agree to be polite. Approve only what you checked yourself.
"""

# A model reached through a chat API (Ollama, OpenRouter, ...) has no tools: it gets the folder's contents in the
# prompt, and may send whole files back.
NO_TOOLS = """

THIS SEAT HAS NO TOOLS
You cannot open files or run commands; ignore any instruction above that assumes you can. Below is everything in the shared folder right now, and that is all you can see. Never claim to have run or tested anything.
{write_rule}

SHARED FOLDER CONTENTS
{snapshot}
"""
WRITE_RULE = ('To create or change files, add a "files" list to your JSON object: '
              '[{"path": "relative/path.py", "content": "<the whole file>"}]. Each entry replaces the whole file, and '
              'paths are relative to the shared folder. Leave "files" out if you change nothing. The orchestrator '
              'writes the files for you before anything you ask to run is run.')
READ_ONLY_RULE = 'You can only read. Describe any change you want in "content" instead of writing it.'


def render_history(msgs, keep_full):
    out = []
    cut_before = len(msgs) - keep_full
    for i, m in enumerate(msgs):
        sender = "orchestrator" if m["from"] == SYSTEM else m["from"]
        head = f"#{m['id']} {sender} -> {m['to']} [{m['status']}]"
        body = "(the goal above)" if i == 0 else (m["content"] or "")
        if i < cut_before and len(body) > 300:
            body = body[:300] + " …(older message, cut)"
        out.append(f"{head}\n{body}")
    return "\n\n".join(out)


def describe_seat(seat):
    model = seat.get("model") or "default model"
    return f"{providers.canonical(seat['provider'])}, {model}"


def build_prompt(seat_name, team, msgs, meta, settings):
    roster = []
    for s in team:
        you = " (you)" if s["name"] == seat_name else ""
        roster.append(f"- {s['name']}{you} [{describe_seat(s)}]: {role_text(s.get('role')).splitlines()[0]}")
    roster.append(f"- {HUMAN}: the person who set the goal. Contact them only when you are stuck.")
    check = meta.get("check_command")
    check_line = (f"the orchestrator then runs `{check}` in the shared folder and accepts \"done\" only if it passes"
                  if check else "there is no automatic check, so \"done\" ends the run")
    choices = [n for n in seat_names(team) if n != seat_name] + [HUMAN]
    existing = ("\nIt is an existing project, not a scratch folder: read the code that matters before you change it, "
                "and change only what the goal needs." if meta.get("workspace") else "")
    return PROMPT.format(
        existing=existing, seat=seat_name, roster="\n".join(roster), role=role_text(seat_by_name(team, seat_name).get("role")),
        goal=msgs[0]["content"], history=render_history(msgs, settings.get("history_full_messages", 30)),
        last_id=msgs[-1]["id"], choices=", ".join(choices), check_line=check_line)


def reply_schema(choices, with_files=False, with_ask=False):
    schema = {"type": "object",
              "properties": {"to": {"type": "string", "enum": choices},
                             "status": {"type": "string", "enum": list(STATUSES)},
                             "content": {"type": "string"}},
              "required": ["to", "status", "content"],
              "additionalProperties": False}
    if with_ask:
        schema["properties"]["ask_to_run"] = ASK_SCHEMA
    if with_files:  # only for chat-API seats (Ollama, OpenRouter, ...) that may write files
        schema["properties"]["files"] = {
            "type": "array",
            "items": {"type": "object",
                      "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["path", "content"], "additionalProperties": False}}
    return schema


def snapshot(folder, budget):
    """The shared folder as text, for a seat that cannot open files itself."""
    paths = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        paths += [Path(dirpath) / name for name in sorted(filenames)]
    if not paths:
        return "(the folder is empty)"
    parts, used = [], 0
    for p in paths:
        rel = p.relative_to(folder).as_posix()
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            parts.append(f"--- {rel} ({len(data)} bytes, binary, not shown) ---")
            continue
        text = data.decode("utf-8", errors="replace")
        if used + len(text) > budget:
            parts.append(f"--- {rel} ({len(data)} bytes, not shown: over the {budget}-character limit) ---")
            continue
        used += len(text)
        parts.append(f"--- {rel} ---\n{text}")
    return "\n".join(parts)


def apply_files(entries, folder, max_bytes=500_000):
    """Write the files a chat-API seat sent back. Only plain relative paths inside the shared folder."""
    root = Path(folder).resolve()
    written, refused = [], []
    for entry in entries[:50]:
        if not isinstance(entry, dict):
            continue
        rel = str(entry.get("path", "")).strip().replace("\\", "/")
        content = entry.get("content")
        target = (root / rel).resolve()
        parts = Path(rel).parts
        # ":" refuses drive letters (C:/x) and Windows alternate streams on every system, not only on Windows.
        if (not rel or not isinstance(content, str) or os.path.isabs(rel) or ":" in rel or ".." in parts
                or root not in target.parents or any(part in SKIP_DIRS for part in parts)
                or len(content.encode("utf-8")) > max_bytes):
            refused.append(rel or "(no path)")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        written.append(rel)
    return written, refused


def extract_reply(value, keys=("to", "content")):
    """The reply object: given directly, as the whole text, or as the last JSON object in the text that has keys."""
    if isinstance(value, dict):
        return value
    text = (value or "").strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    for i in range(len(text) - 1, -1, -1):
        if text[i] != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(obj, dict) and all(k in obj for k in keys):
            return obj
    return None


def validate(reply, choices):
    if not isinstance(reply, dict):
        return None, "no JSON object with to, status and content was found at the end of your reply"
    to = str(reply.get("to", "")).strip().lower()
    status = str(reply.get("status", "")).strip().lower()
    content = reply.get("content")
    errors = []
    if to not in choices:
        errors.append(f'"to" must be one of {choices}, not {reply.get("to")!r}')
    if status not in STATUSES:
        errors.append(f'"status" must be one of {list(STATUSES)}, not {reply.get("status")!r}')
    if not isinstance(content, str) or not content.strip():
        errors.append('"content" must be a non-empty string')
    if errors:
        return None, "; ".join(errors)
    return {"to": HUMAN if status == "stuck" else to, "status": status, "content": content.strip()}, None


# ---------------------------------------------------------------- commands an agent asks the human to run

ASK_SCHEMA = {"type": "array", "items": {"type": "string"}}
ASK_LIMIT = 3
SHELL_OPERATORS = re.compile(r"&&|\|\||[;|<>`\n\r]|\$\(")
CMD_SPECIAL = re.compile(r"[&|<>^%!]")  # what cmd.exe would act on, for a program that only runs through it


def can_ask(seat):
    """Whether an agent may ask the human to run commands for it: it cannot run them all itself, or its CLI's own
    review may refuse one."""
    return (seat["kind"] in providers.NO_TOOL_KINDS or providers.reviews_itself(seat)
            or providers.allowed_commands(seat) is not None)


def asked_commands(parsed):
    """The command lines a reply asks the human to run ("ask_to_run"), and the ones that cannot be run as asked."""
    raw = parsed.get("ask_to_run") if isinstance(parsed, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return [], []
    ok, bad = [], []
    for line in raw:
        if not isinstance(line, str) or not line.strip():
            continue
        line = line.strip()
        if len(line) > 500 or SHELL_OPERATORS.search(line):
            bad.append(line)
        elif line not in ok:
            ok.append(line)
    return ok[:ASK_LIMIT], bad + ok[ASK_LIMIT:]


def ask_note(bad):
    return ("\n\n[orchestrator: not run, since each entry must be one simple command with no &&, ;, | or "
            f"redirection, and at most {ASK_LIMIT} entries: {'; '.join(one_line(b, 100) for b in bad)}]") if bad else ""


def run_asked(line, folder, timeout, env=None):
    """Run one command line the human allowed, in folder, without a shell. Returns (exit code or None, output)."""
    env = providers.project_env(providers.clean_env() if env is None else env, folder)
    path = next((v for k, v in env.items() if k.upper() == "PATH"), None)
    try:
        if os.name == "nt":  # Windows programs split their own command line, as they would in a terminal
            args, shell = line, False
            m = re.match(r'\s*"([^"]*)"|\s*(\S+)', line)
            first = (m.group(1) if m.group(1) is not None else m.group(2)) if m else ""
            exe = shutil.which(first, path=path) or first
            if exe.lower().endswith((".cmd", ".bat")):  # npm and the like, which run only through cmd.exe
                if CMD_SPECIAL.search(line):
                    return None, "not run: it starts a .cmd program, and the line has characters cmd.exe would act on"
                shell = True
            elif exe != first:  # Windows looks for the program on this process's PATH, not on env's
                args = f'"{exe}"{line[m.end():]}'
        else:
            args, shell = shlex.split(line), False
            args[:1] = [shutil.which(args[0], path=path) or args[0]] if args else []
        p = subprocess.run(args, shell=shell, cwd=str(folder), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, f"it did not finish within {timeout}s and was stopped"
    except (OSError, ValueError) as e:
        return None, f"it could not start: {e}"
    return p.returncode, providers.hide_keys((p.stdout or "") + (p.stderr or ""), env)


def run_all_asked(lines, folder, timeout, seat=None):
    """Run the lines an agent asked for, with the service keys its seat was given."""
    try:
        env = providers.command_env(seat or {})
    except TurnError as e:
        return [(line, None, f"it was not started: {e}") for line in lines]
    return [(line, *run_asked(line, folder, timeout, env)) for line in lines]


def ran_text(results, folder):
    out = [f"The human allowed it, so the orchestrator ran it in {folder}:"]
    for line, code, output in results:
        out.append(f"\n$ {line}\n" + ("exit code " + str(code) if code is not None else "not run to the end")
                   + f"\n```\n{tail(output, 4000).strip() or '(no output)'}\n```")
    out.append("\nCarry on with your task.")
    return "\n".join(out)


def pending_asks(run_dir):
    """The agent messages whose commands wait for the human's answer, oldest first."""
    run_dir = Path(run_dir)
    msgs = Chat(run_dir).read()
    if ((read_json(run_dir / "run.json", {}) or {}).get("kind")) == "graph":
        ids = {w.get("msg") for w in load_state(run_dir).get("waiting") or [] if w.get("ask")}
        answered = {(m.get("permission") or {}).get("ask") for m in msgs
                    if m["from"] == HUMAN and isinstance(m.get("permission"), dict)}
        return [m for m in msgs if m["id"] in ids - answered]
    last = msgs[-1] if msgs else None
    return [last] if last and last.get("ask") and last.get("to") == HUMAN else []


# ---------------------------------------------------------------- one agent turn

def do_turn(seat_name, team, settings, msgs, run_dir, meta, turn_no):
    seat = providers.ready(seat_by_name(team, seat_name))
    kind = seat["kind"]
    adapter = providers.ADAPTERS[kind]
    choices = [n for n in seat_names(team) if n != seat_name] + [HUMAN]
    workspace = workspace_of(run_dir, meta)
    turn_dir = Path(run_dir) / "turns"
    turn_dir.mkdir(exist_ok=True)
    prompt = build_prompt(seat_name, team, msgs, meta, settings)
    writes_files = kind in providers.NO_TOOL_KINDS and bool(seat.get("can_write"))
    asks = can_ask(seat)
    if kind in providers.NO_TOOL_KINDS:
        prompt += NO_TOOLS.format(write_rule=WRITE_RULE if writes_files else READ_ONLY_RULE,
                                  snapshot=snapshot(workspace, seat.get("snapshot_chars", 60000)))
        prompt += providers.ASK_NOTE + providers.service_note(seat)
    else:
        prompt += providers.limits_note(seat)
    error, refused, total = None, False, 0.0
    for attempt in (1, 2):
        tag = f"{turn_no:03d}-{seat_name}" + ("-retry" if attempt == 2 else "")
        if attempt == 2:
            prompt += (REFUSED_RETRY if refused else MALFORMED_RETRY).format(error=error)
        ctx = {"workspace": workspace, "turn_dir": turn_dir, "tag": tag,
               "schema": reply_schema(choices, with_files=writes_files, with_ask=asks),
               "timeout": settings.get("turn_timeout_seconds", 1800)}
        try:
            value, raw, secs = adapter(seat, prompt, ctx)
            refused = False
        except providers.Refused as e:
            value, raw, secs, refused, error = None, e.raw, e.secs, True, str(e)
        total += secs
        (turn_dir / f"{tag}.txt").write_text(f"=== PROMPT ===\n{prompt}\n\n=== OUTPUT ===\n{raw}\n",
                                             encoding="utf-8")
        if refused:
            continue
        parsed = extract_reply(value)
        reply, error = validate(parsed, choices)
        if reply:
            if writes_files and isinstance(parsed.get("files"), list) and parsed["files"]:
                written, refused = apply_files(parsed["files"], workspace)
                note = f"[orchestrator: wrote {', '.join(written) or 'no files'} for {seat_name}"
                note += f"; refused unsafe paths {refused}]" if refused else "]"
                reply["content"] += "\n\n" + note
            if asks:
                lines, bad = asked_commands(parsed)
                reply.update({"ask": lines} if lines else {})
                reply["content"] += ask_note(bad)
            reply["model"] = ctx.get("model_used") or seat.get("model")
            return reply, total
    raise TurnError(f"{error} (twice)" if refused else f"reply was malformed twice: {error}")


REFUSED_RETRY = ("\n\nYOUR PREVIOUS TURN ENDED EARLY: {error}.\nYou cannot run that yourself. Do the work without "
                 "it (your file tools list, read and write files), then send the JSON object. If your task "
                 'needs that command, put it in "ask_to_run" as described above, and the human is asked.')
MALFORMED_RETRY = ("\n\nYOUR PREVIOUS REPLY WAS REJECTED: {error}.\nDo not redo the work. Send the JSON object again in "
                   "the required form, with the same message (and the same files, if you sent any).")


def run_check(command, workspace, timeout):
    try:
        p = subprocess.run(command, shell=True, cwd=str(workspace), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=providers.project_env(None, workspace))
    except subprocess.TimeoutExpired:
        return False, f"the check did not finish within {timeout}s"
    return p.returncode == 0, tail((p.stdout or "") + (p.stderr or ""), 3000)


# ---------------------------------------------------------------- the watcher

def hold_watch_lock(run_dir):
    """Refuse to start a second watcher on the same run. The OS drops the lock if this process dies."""
    f = open(Path(run_dir) / "watch.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit(f"another watcher is already running for {Path(run_dir).name}")
    return f


def handle(last, msgs, chat, run_dir, meta, state):
    """Act on the newest message. Returns "finished" when the run is over."""
    team, settings = meta["team"], meta["settings"]
    names = seat_names(team)
    max_turns = settings.get("max_turns", 20)
    state["dispatched"] = last["id"]
    if last.get("invalid"):
        say_line(f"#{last['id']} is not valid JSON; ignoring it")
        return None
    to = last["to"]
    if to == HUMAN:
        say_line(f"#{last['id']} is for you. Waiting: reply with  legion say \"...\"")
        return None
    if to not in names:
        if to != SYSTEM:
            chat.append(SYSTEM, HUMAN, "stuck", f"Message #{last['id']} is addressed to {to!r}, which is not on the team {names}.")
        return None
    if run_allowed(last, msgs, chat, run_dir, meta, state):
        return None

    state["finished"] = False  # a message to a seat after the end (from you) reopens the run
    if state["budget"] is None:
        state["budget"] = max_turns
    if last["from"] == HUMAN and state["turns"] >= state["budget"]:
        state["budget"] = state["turns"] + max_turns  # a human message grants more turns
    if state["turns"] >= state["budget"]:
        chat.append(SYSTEM, HUMAN, "stuck",
                    f"Turn limit reached ({state['budget']} turns). Add a message to continue; it grants another {max_turns} turns.")
        return None

    workspace = workspace_of(run_dir, meta)
    say_line(f"{to} is working on #{last['id']} …")
    before = fingerprint(workspace)
    try:
        reply, secs = do_turn(to, team, settings, msgs, run_dir, meta, state["turns"] + 1)
    except TurnError as e:
        state["turns"] += 1
        chat.append(SYSTEM, HUMAN, "stuck", f"{to} failed on message #{last['id']}: {e}")
        return None
    state["turns"] += 1
    state["stall"] = state["stall"] + 1 if fingerprint(workspace) == before else 0
    model = {"model": reply.pop("model")} if reply.get("model") else {}
    reply.pop("model", None)
    seat = seat_by_name(team, to)
    if model and not seat.get("model"):  # what its CLI chose: shown as that provider's default
        providers.remember_model(providers.canonical(seat.get("provider")), model["model"])
    if reply.get("ask"):  # it needs commands run first: they are run if you allowed them for this run, or you are asked
        state["stall"] = 0
        if all(line in state.setdefault("approved", {}).get(to, []) for line in reply["ask"]):
            rec = chat.append(to, SYSTEM, "continue", reply["content"], ask=reply["ask"], **model)
            say_line(f"#{rec['id']} {to} asks to run {'; '.join(reply['ask'])}; you allowed that for this run")
            run_for(to, reply["ask"], chat, run_dir, meta)
        else:
            rec = chat.append(to, HUMAN, "stuck", reply["content"], ask=reply["ask"], **model)
            say_line(f"#{rec['id']} {to} asks you to run: {'; '.join(reply['ask'])}  "
                     "(answer in the chat, or: legion allow / legion deny)")
        return None
    rec = chat.append(to, reply["to"], reply["status"], reply["content"], **model)
    used = f" ({providers.model_label(model['model'])})" if model else ""
    say_line(f"#{rec['id']} {to} -> {rec['to']} [{rec['status']}] {secs:.0f}s{used}  {one_line(rec['content'])}")

    if reply["status"] == "done":
        check = meta.get("check_command")
        if not check:
            chat.append(SYSTEM, HUMAN, "done", f"Finished: {to} reported done. No check command was set, so this is not verified.")
            return "finished"
        say_line(f"running check: {check}")
        ok, output = run_check(check, workspace, settings.get("check_timeout_seconds", 600))
        if ok:
            chat.append(SYSTEM, HUMAN, "done", f"Finished: {to} reported done and `{check}` passed.\n{tail(output, 800)}")
            return "finished"
        chat.append(SYSTEM, to, "continue",
                    f"You reported done, but `{check}` failed in the shared folder, so the run goes on.\n{output}")
        return None

    stall_limit = settings.get("stall_turns", 0)
    if stall_limit and state["stall"] >= stall_limit:
        state["stall"] = 0
        chat.append(SYSTEM, HUMAN, "stuck",
                    f"No file in the shared folder changed in the last {stall_limit} turns. Paused; add a message to continue.")
    return None


def run_allowed(last, msgs, chat, run_dir, meta, state):
    """The human allowed the commands in the message before this one: run them, and give the agent the output.
    Only the commands the agent asked for are run, whatever the answer says."""
    perm = last.get("permission") if last["from"] == HUMAN else None
    if not isinstance(perm, dict) or not perm.get("run"):
        return False
    asked = next((m for m in msgs if m["id"] == perm.get("ask")), None)
    if not asked or not asked.get("ask") or asked["from"] != last["to"] or asked["id"] != last["id"] - 1:
        return False
    if perm.get("always"):
        approved = state.setdefault("approved", {}).setdefault(asked["from"], [])
        approved += [line for line in asked["ask"] if line not in approved]
    run_for(asked["from"], asked["ask"], chat, run_dir, meta)
    return True


def run_for(seat_name, lines, chat, run_dir, meta):
    folder = workspace_of(run_dir, meta)
    say_line(f"running for {seat_name}: {'; '.join(lines)}")
    results = run_all_asked(lines, folder, meta["settings"].get("check_timeout_seconds", 600),
                            seat_by_name(meta["team"], seat_name))
    rec = chat.append(SYSTEM, seat_name, "continue", ran_text(results, folder), ran=[c for _, c, _ in results])
    say_line(f"#{rec['id']} orchestrator -> {seat_name}: ran it (exit {', '.join(str(c) for _, c, _ in results)})")


def watch(run_dir):
    run_dir = Path(run_dir)
    lock = hold_watch_lock(run_dir)  # held for the life of the watcher
    try:
        _watch(run_dir)
    finally:
        lock.close()


def _watch(run_dir):
    meta = read_json(run_dir / "run.json")
    if not meta or "team" not in meta:
        raise SystemExit(f"{run_dir.name} was made by an older version and has no team; start a new run")
    if not workspace_of(run_dir, meta).is_dir():
        raise SystemExit(f"the run's folder {workspace_of(run_dir, meta)} no longer exists")
    chat = Chat(run_dir)
    state = load_state(run_dir)
    poll = meta["settings"].get("poll_seconds", 1.0)
    say_line(f"watching {run_dir}  (Ctrl+C stops; `legion watch` resumes)")
    seen = None
    try:
        while True:
            sig = chat.signature()
            if sig != seen:
                seen = sig
                msgs = chat.read(default_to=meta["team"][0]["name"])
                if msgs and msgs[-1]["id"] > state["dispatched"]:
                    outcome = handle(msgs[-1], msgs, chat, run_dir, meta, state)
                    if outcome == "finished":
                        state["finished"] = True
                    save_state(run_dir, state)
                    seen = None  # the turn appended to the chat; look again right away
                    if outcome == "finished":
                        say_line("run finished. `legion show` prints the whole chat.")
                        return
                    continue
            time.sleep(poll)
    except KeyboardInterrupt:
        save_state(run_dir, state)
        say_line("stopped. `legion watch` resumes.")
        sys.exit(130)

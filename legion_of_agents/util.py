"""Small shared helpers: paths, text, terminal output."""
import datetime as dt
import json
import os
import sys
from pathlib import Path

HUMAN = "human"
SYSTEM = "system"
STATUSES = ("continue", "done", "stuck")
SKIP_DIRS = {".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
             "node_modules", ".venv", "venv"}
PACKAGE_DIR = Path(__file__).resolve().parent


class TurnError(Exception):
    """An agent call failed in a way a retry with the same prompt will not fix."""


# ---------------------------------------------------------------- where things live

def home():
    """Config and runs live here: $LEGION_HOME, or ~/.legion."""
    return Path(os.environ.get("LEGION_HOME") or Path.home() / ".legion")


def runs_dir():
    return home() / "runs"


def config_path(explicit=None):
    """--config, then $LEGION_CONFIG, then ./legion.json if present, then <home>/config.json."""
    if explicit:
        return Path(explicit)
    if os.environ.get("LEGION_CONFIG"):
        return Path(os.environ["LEGION_CONFIG"])
    local = Path.cwd() / "legion.json"
    return local if local.is_file() else home() / "config.json"


# ---------------------------------------------------------------- text

def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def tail(text, limit=3000):
    text = text or ""
    return text if len(text) <= limit else "...(cut)...\n" + text[-limit:]


def one_line(text, limit=110):
    """The start of a text on one line: line breaks and runs of spaces become single spaces."""
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


# ---------------------------------------------------------------- terminal

def _color_on():
    """Colors when NO_COLOR is unset and the output is a terminal, or FORCE_COLOR is set (the VS Code extension)."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if not hasattr(sys.stdout, "isatty") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")  # turns on ANSI colors in the Windows console
    return True


COLOR = _color_on()


def paint(text, code):
    # Checked on every call: output captured into a file or a test buffer gets no color codes.
    on = COLOR and (bool(os.environ.get("FORCE_COLOR")) or getattr(sys.stdout, "isatty", lambda: False)())
    return f"\033[{code}m{text}\033[0m" if on else text


def green(t): return paint(t, "32")
def yellow(t): return paint(t, "33")
def red(t): return paint(t, "31")
def dim(t): return paint(t, "2")
def bold(t): return paint(t, "1")


def say_line(text):
    print(f"{dim(dt.datetime.now().strftime('[%H:%M:%S]'))} {text}", flush=True)


def ask(prompt, default=None):
    """input() with a default. Raises SystemExit cleanly on Ctrl+C or end of input."""
    shown = f"{prompt} [{default}]: " if default not in (None, "") else f"{prompt}: "
    try:
        answer = input(shown).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit("cancelled")
    return answer if answer else (default if default is not None else "")

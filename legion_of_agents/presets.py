"""Ready-made teams: graphs modelled on how real teams split their work, each with a job for every agent, tasks, and
tools from GitHub for that job.

A team file (teams/<name>.json) is a graph whose agents have a "job" ("lead", "reviewer", ...) and no model.
teams/models.json says which model does each job, at two levels: "best" for the best results, "saver" for a lower cost.
Each job lists its models in order of preference, and the first one this computer can use is taken, so a team also works
with one or two subscriptions. A finished graph keeps the jobs, so its models can be switched to the other level later.

The tools are links to exact commits (see tools.py), so what your agents read is what was reviewed here.
"""
import json
from concurrent.futures import ThreadPoolExecutor

from . import providers
from .util import PACKAGE_DIR, read_json

LEVELS = ("best", "saver")
SEAT_KEYS = ("provider", "model", "effort", "access", "lean")  # what a level sets on an agent
AGENT_CLIS = ("claude", "codex", "gemini", "copilot")


def teams_dir():
    return PACKAGE_DIR / "teams"


def names():
    return sorted(p.stem for p in teams_dir().glob("*.json") if p.stem != "models")


def models():
    return read_json(teams_dir() / "models.json")


def team(name):
    return read_json(teams_dir() / f"{name}.json")


def agents(graph):
    return [n for n in graph.get("nodes") or [] if isinstance(n, dict) and n.get("type") == "agent"]


def candidates(node, level, table):
    """The models for an agent's job, best first. "variant" (a number, or one for each level) starts at another one, so
    that agents side by side use different models, and an agent that checks work is not the model that did it."""
    wanted, start = table["jobs"][node["job"]][level], node.get("variant")
    if isinstance(start, dict):
        start = start.get(level)
    start = (start - 1) % len(wanted) if isinstance(start, int) else 0
    return wanted[start:] + wanted[:start]


class Computer:
    """Which agent CLIs and models this computer can use. Each is looked up once, when it is needed."""

    def __init__(self):
        self._ready, self._models = None, {}

    def ready(self):
        if self._ready is None:
            with ThreadPoolExecutor(max_workers=len(AGENT_CLIS)) as pool:
                states = dict(zip(AGENT_CLIS, pool.map(lambda p: providers.DETECTORS[p]()[0], AGENT_CLIS)))
            self._ready = {p for p, state in states.items() if state in ("ready", "manual")}
        return self._ready

    def has(self, seat):
        if seat["provider"] not in self.ready():
            return False
        if not seat.get("model"):
            return True
        if seat["provider"] not in self._models:
            self._models[seat["provider"]] = {mid for mid, _ in providers.list_models(seat["provider"])}
        known = self._models[seat["provider"]]
        return not known or seat["model"] in known  # with no list to look in, let the CLI decide


def assign(graph, level, computer=None):
    """Give every agent that has a job the model for it. Returns notes about models that were replaced.
    computer=None takes the first choice for every job, without looking at what is installed."""
    if level not in LEVELS:
        raise ValueError(f"the level must be one of {', '.join(LEVELS)}, not {level!r}")
    table, notes = models(), []
    mine = [n for n in agents(graph) if n.get("job") in table["jobs"]]
    if not mine:
        raise ValueError("no agent in this graph has a job from a ready-made team, so there are no models to switch")
    for node in mine:
        wanted = candidates(node, level, table)
        seat = wanted[0]
        if computer:
            seat = next((s for s in wanted if computer.has(s)), None)
            if not seat:  # none of them: the default model of a CLI that is ready, else the first choice
                usable = [p for p in AGENT_CLIS if p in computer.ready()]
                seat = {"provider": usable[0], "model": None} if usable else wanted[0]
            if seat is not wanted[0]:
                notes.append(f"{node['id']}: {name_of(wanted[0])} is not available on this computer, so it uses {name_of(seat)}")
            elif seat["provider"] not in computer.ready():
                notes.append(f"{node['id']}: {seat['provider']} is not ready on this computer (see: legion providers)")
        for key in SEAT_KEYS:
            node.pop(key, None)
        node.update({k: seat[k] for k in SEAT_KEYS if k in seat})
    graph["level"] = level
    return notes


def name_of(seat):
    return f"{seat['provider']}'s default model" if not seat.get("model") else providers.model_label(seat["model"])


def load(name, level=None, computer=None):
    """(a ready-made team as a graph with its models filled in, notes)"""
    graph = team(name)
    if not graph:
        raise ValueError(f"no ready-made team {name!r}; choose from: {', '.join(names())}")
    notes = assign(graph, level or "best", computer)
    # The settings that matter most come first in each node, as in a graph drawn by hand.
    order = ("id", "type", *SEAT_KEYS, "job", "variant", "task", "context", "sends", "tools", "command", "x", "y")
    graph["nodes"] = [{k: n[k] for k in (*[k for k in order if k in n], *[k for k in n if k not in order])} for n in graph["nodes"]]
    return json.loads(json.dumps(graph)), notes


def split_ref(ref):
    """(name, level) when ref names a ready-made team, as software-team or software-team:saver; else (None, None)."""
    name, _, level = str(ref).partition(":")
    return (name, level or None) if name in names() else (None, None)


def who(graph):
    """Each agent with the model it has, for showing after the models are set."""
    table = models()["jobs"]
    return [{"id": n["id"], "job": (table.get(n.get("job")) or {}).get("title", ""), "provider": n.get("provider"),
             "model": n.get("model"), "effort": n.get("effort"), "label": name_of(n)} for n in agents(graph)]


def summary(name):
    """A team for a list: its title, what it is for, and who does what at each level."""
    table, graph = models(), team(name)
    rows = [{"id": n["id"], "job": table["jobs"][n["job"]]["title"],
             **{level: name_of(candidates(n, level, table)[0]) for level in LEVELS},
             "tools": len(n.get("tools") or [])} for n in agents(graph)]
    return {"name": name, "title": graph["name"], "description": graph["description"], "agents": rows,
            "levels": table["levels"]}

"""Graph runs: you draw the team as a directed graph, and the work flows along your arrows.

Nodes
  human   you. The goal starts here; its arrows say who gets it first. Exactly one, with the id "human".
  agent   a model with one specialised task (provider, model, task, context).
  check   runs a command in the folder; its arrows are labeled "pass" and "fail".
  choose  waits for the parallel branches that reach it, and you keep the best result.
  combine waits for the parallel branches that reach it, and puts all their files together in the folder, for
          agents that did different parts. What comes next gets every branch's result.
  output  the end of the run.
  knowledge  files and written rules every agent reads (rules, limits, facts): "files" (paths relative to the
          graph file's folder, or absolute; a folder means the text files in it) and "text". No arrows. The
          files are read once, when a run starts, and go into every agent's prompt on every turn.

Arrows
  An agent with several arrows hands its result to one of them and decides which each time, like a lead
  handing out tasks ("sends": "one", the default). An arrow's label, if it has one, names that choice; that is
  how review loops work: a reviewer has an "approved" arrow and a "changes needed" arrow. With "sends": "all"
  its unlabeled arrows all fire instead, and the targets work in parallel, each in its own copy of the folder
  (a branch); its labeled arrows are then still a choice. The human, choose and combine nodes always send to all.
  An agent with no arrow out reports back to the agent that gave it the work, so a lead gets its results back.

Branches
  A branch works in a copy of its parent's folder (dependency folders such as node_modules are linked, not
  copied). When the branches of one split reach a choose or output node, the run waits for all of them, you
  keep one, and its files are written back into the parent folder. Only then does the real folder change. A
  combine node waits the same way, then writes back what every branch changed.
"""
import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import core, keystore, providers, tools
from .util import HUMAN, PACKAGE_DIR, SYSTEM, TurnError, now, one_line, read_json, say_line, tail, write_atomic

NODE_TYPES = ("human", "agent", "check", "choose", "combine", "output", "knowledge")
JOINS = ("choose", "combine")  # nodes that wait for parallel branches
CONTEXTS = ("inputs", "full")
SENDS = ("one", "all")  # an agent's arrows: it picks one each time, or all fire at once (in parallel)
NODE_ONLY_KEYS = {"id", "type", "task", "context", "x", "y", "label", "command", "tools", "sends"}
LINK_DIRS = {"node_modules", ".venv", "venv"}  # dependency folders: shared into branch copies by a link
NO_COPY = {".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"}
KNOWLEDGE_WARN = 20_000    # characters: every agent reads the knowledge base on every turn
KNOWLEDGE_LIMIT = 120_000
KNOWLEDGE_MAX_FILES = 100  # in one folder
GRAPH_SETTINGS = {"max_turns": 30, "max_parallel": 3, "turn_timeout_seconds": 1800, "check_timeout_seconds": 600,
                  "history_full_messages": 30, "share_dependency_folders": True, "poll_seconds": 0.5}


# ---------------------------------------------------------------- the graph file

def templates_dir():
    return PACKAGE_DIR / "templates"


def list_templates():
    """[(name, description)] of the built-in graphs."""
    out = []
    for p in sorted(templates_dir().glob("*.json")):
        out.append((p.stem, (read_json(p, {}) or {}).get("description", "")))
    return out


def load_template(name):
    path = templates_dir() / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"no template {name!r}; choose from: {', '.join(n for n, _ in list_templates())}")
    return read_json(path)


def load_graph(path):
    try:
        g = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"no graph file at {path}")
    except ValueError as e:
        raise ValueError(f"{path} is not valid JSON: {e}")
    if not isinstance(g, dict):
        raise ValueError(f"{path} does not hold a graph")
    return g


def out_edges(graph, node_id):
    return [e for e in graph.get("edges", []) if e.get("from") == node_id]


def knowledge_sources(graph, base=None):
    """The knowledge base as [(node id, title, text)] in graph order, and the problems reading it. Relative paths
    are read from base: the graph file's folder (default: the current folder)."""
    base = Path(base) if base else Path.cwd()
    parts, errors = [], []
    for n in graph.get("nodes") or []:
        if not isinstance(n, dict) or n.get("type") != "knowledge":
            continue
        nid, files, text = n.get("id"), n.get("files", []), n.get("text")
        if not isinstance(files, list) or not all(isinstance(f, str) and f.strip() for f in files):
            errors.append(f"node {nid!r}: files must be a list of file or folder paths")
            continue
        if text is not None and not isinstance(text, str):
            errors.append(f"node {nid!r}: text must be text")
            continue
        if not files and not (text or "").strip():
            errors.append(f"node {nid!r}: add files to the knowledge base, or write the rules in it")
            continue
        if (text or "").strip():
            parts.append((nid, f"written in the graph ({nid})", text.strip()))
        for f in files:
            path = Path(os.path.expanduser(f.strip()))
            where = path if path.is_absolute() else base / path
            if where.is_dir():
                found = sorted(x for x in where.rglob("*") if x.is_file() and not any(
                    part.startswith(".") or part in NO_COPY or part in LINK_DIRS for part in x.relative_to(where).parts))
                if not found:
                    errors.append(f"node {nid!r}: the folder {f} holds no files")
                    continue
                if len(found) > KNOWLEDGE_MAX_FILES:
                    errors.append(f"node {nid!r}: the folder {f} holds {len(found)} files; give the ones that matter "
                                  f"(at most {KNOWLEDGE_MAX_FILES})")
                    continue
                items = [(x, f"{f.strip().rstrip('/' + chr(92))}/{x.relative_to(where).as_posix()}") for x in found]
            elif where.is_file():
                items = [(where, f.strip())]
            else:
                errors.append(f"node {nid!r}: there is no file or folder {f}"
                              + ("" if path.is_absolute() else " (paths are read from the graph file's folder)"))
                continue
            for item, title in items:
                try:
                    data = item.read_bytes()
                except OSError as e:
                    errors.append(f"node {nid!r}: cannot read {title}: {e.strerror or e}")
                    continue
                try:
                    body = None if b"\0" in data[:8192] else data.decode("utf-8-sig").strip()
                except UnicodeDecodeError:
                    body = None
                if body is None:
                    errors.append(f"node {nid!r}: {title} is not a text file (save it as .md or .txt)")
                    continue
                parts.append((nid, title, body))
    return parts, errors


def knowledge_problems(graph, base=None):
    """(errors, warnings) about the knowledge base: files that cannot be read, its size, and keys in it."""
    parts, errors = knowledge_sources(graph, base)
    warnings = []
    size = sum(len(t) for _, _, t in parts)
    if size > KNOWLEDGE_LIMIT:
        errors.append(f"the knowledge base holds {size:,} characters; the limit is {KNOWLEDGE_LIMIT:,}, "
                      "because every agent reads all of it on every turn")
    elif size > KNOWLEDGE_WARN:
        warnings.append(f"every agent reads the knowledge base's {size:,} characters on every turn, "
                        "which uses your plan limits faster")
    secret = [title for _, title, t in parts if keystore.looks_secret(t)]
    if secret:
        errors.append(f"{', '.join(secret)} in the knowledge base looks like it holds a key or token; take it out, "
                      "because every agent would read it")
    return errors, warnings


def knowledge_text(parts):
    """The knowledge base as the prompt section every agent gets."""
    if not parts:
        return ""
    return ("KNOWLEDGE BASE\nThe human's rules, limits and facts for the whole team. Follow them in everything you do.\n\n"
            + "\n\n".join(f"--- {title} ---\n{text}" for _, title, text in parts))


def problems(graph, base=None):
    """(errors, warnings) for a graph. A graph with errors cannot run. base: the folder the knowledge base's
    relative paths are read from (the graph file's folder)."""
    errors, warnings = [], []
    nodes = graph.get("nodes")
    edges = graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["a graph needs a \"nodes\" list and an \"edges\" list"], []
    found = keystore.scan(graph)
    if found:
        errors.append(providers.secret_text(found))
    ids, missing = {}, []
    for n in nodes:
        nid = n.get("id") if isinstance(n, dict) else None
        ntype = n.get("type") if isinstance(n, dict) else None
        if ntype not in NODE_TYPES:
            errors.append(f"node {nid!r}: type must be one of {', '.join(NODE_TYPES)}")
            continue
        if ntype == "human":
            if nid != HUMAN:
                errors.append(f'the human node must have the id "human", not {nid!r}')
        else:
            err = core.seat_name_error(nid)
            if err:
                errors.append(f"node {nid!r}: {err.replace('seat name', 'name')}")
                continue
        if nid in ids:
            errors.append(f"two nodes are named {nid!r}")
            continue
        ids[nid] = n
        if ntype == "agent":
            try:
                providers.canonical(n.get("provider"))
            except ValueError as e:
                errors.append(f"node {nid!r}: {e}")
            if not str(n.get("task") or "").strip():
                errors.append(f"node {nid!r}: give it a task")
            if n.get("context", "inputs") not in CONTEXTS:
                errors.append(f"node {nid!r}: context must be \"inputs\" or \"full\"")
            if n.get("sends", "one") not in SENDS:
                errors.append(f"node {nid!r}: sends must be \"one\" (it picks) or \"all\" (in parallel)")
            errors.extend(f"node {nid!r}: {e}" for e in tools.node_problems(n.get("tools")))
            try:
                auth = providers.auth_error(n)
            except ValueError:
                auth = None  # an unknown provider is reported above
            if auth:
                errors.append(f"node {nid!r}: {auth}")
            else:
                missing += [(nid, s) for s in providers.missing_services(n)]
        if ntype == "check" and not str(n.get("command") or "").strip():
            errors.append(f"node {nid!r}: a check node needs a command")
    kinds = [n.get("type") for n in ids.values()]
    if kinds.count("human") != 1:
        errors.append("a graph needs exactly one human node")
    if "agent" not in kinds:
        errors.append("a graph needs at least one agent node")
    if "output" not in kinds:
        errors.append("a graph needs an output node, where the run ends")

    seen_pairs = set()
    for e in edges:
        if not isinstance(e, dict):
            errors.append("every edge must be an object with from and to")
            continue
        a, b, label = e.get("from"), e.get("to"), e.get("label")
        if a not in ids or b not in ids:
            errors.append(f"arrow {a} -> {b}: both ends must be nodes in the graph")
            continue
        if "knowledge" in (ids[a]["type"], ids[b]["type"]):
            errors.append(f"arrow {a} -> {b}: a knowledge base takes no arrows; every agent reads it")
            continue
        if a == b:
            errors.append(f"arrow {a} -> {b}: a node cannot send to itself")
        if ids[b]["type"] == "human":
            errors.append(f"arrow {a} -> human: nothing is sent to the human by arrow (an agent that is stuck asks you)")
        if ids[a]["type"] == "output":
            errors.append(f"arrow {a} -> {b}: the output node ends the run, so no arrow leaves it")
        if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > 40):
            errors.append(f"arrow {a} -> {b}: a label must be short text")
        if ids[a]["type"] == "check" and label not in ("pass", "fail"):
            errors.append(f"arrow {a} -> {b}: arrows from a check are labeled \"pass\" or \"fail\"")
        if ids[a]["type"] in ("human", *JOINS) and label:
            errors.append(f"arrow {a} -> {b}: arrows from the {ids[a]['type']} node have no label")
        if (a, b) in seen_pairs:
            errors.append(f"two arrows go from {a} to {b}")
        seen_pairs.add((a, b))
    if "knowledge" in kinds:
        more, notes = knowledge_problems(graph, base)
        errors.extend(more)
        warnings.extend(notes)
    warnings += [f"{nid} uses the {s} key, which is not saved on this computer: run  legion auth set {s}" for nid, s in missing]
    if errors:
        return errors, warnings

    for nid, n in ids.items():
        outs = out_edges(graph, nid)
        if n["type"] == "human" and not outs:
            errors.append("draw an arrow from the human node to the agent that starts")
        if n["type"] == "check" and not any(e.get("label") == "pass" for e in outs):
            errors.append(f"node {nid!r}: a check needs a \"pass\" arrow")
        if n["type"] in JOINS and not outs:
            errors.append(f"node {nid!r}: a {n['type']} node needs an arrow to what comes next")
        if n["type"] == "agent" and not outs and not any(
                ids[e["from"]]["type"] == "agent" for e in edges if e["to"] == nid):
            warnings.append(f"{nid} has no arrow out, so its work stops there")  # no agent gave it work to report back
    reach, todo = {HUMAN}, [HUMAN]
    while todo:
        for e in out_edges(graph, todo.pop()):
            if e["to"] not in reach:
                reach.add(e["to"])
                todo.append(e["to"])
    for nid in ids:
        if nid not in reach and ids[nid]["type"] != "knowledge":
            warnings.append(f"{nid} cannot be reached from the human node")
    if not any(ids[n]["type"] == "output" for n in reach):
        errors.append("no path leads from the human node to an output node")
    return errors, warnings


def check_graph(graph, base=None):
    errors, _ = problems(graph, base)
    if errors:
        raise ValueError("; ".join(errors))


def describe(graph):
    """The graph as lines of text, for the terminal."""
    lines = []
    for n in graph["nodes"]:
        what = {"human": "you (the goal starts here)", "check": f"check: {n.get('command')}",
                "choose": "you keep the best of the parallel results", "output": "end of the run",
                "combine": "puts the parallel results together",
                "knowledge": one_line("knowledge base, every agent reads it: " + (", ".join(
                    (["rules written here"] if str(n.get("text") or "").strip() else []) + list(n.get("files") or []))
                    or "empty"), 100)}.get(n["type"])
        if n["type"] == "agent":
            what = f"{n['provider']}{', ' + n['model'] if n.get('model') else ''}: {one_line(n.get('task'), 70)}"
            if n.get("tools"):
                what += f"  (+{len(n['tools'])} tool{'s' if len(n['tools']) > 1 else ''})"
        outs = out_edges(graph, n["id"])
        arrows = ", ".join(f"{e['to']}{' [' + e['label'] + ']' if e.get('label') else ''}" for e in outs)
        always, options = arrow_plan(graph, n["id"])
        how = "   (in parallel)" if len(always) > 1 else "   (it picks one)" if len(options) > 1 else ""
        lines.append(f"  {n['id']:<14} {what}")
        if arrows:
            lines.append(f"  {'':<14}   -> {arrows}{how}")
        elif n["type"] == "agent":
            lines.append(f"  {'':<14}   -> back to the agent that gave it the work")
    return "\n".join(lines)


def agent_seats(graph):
    """The agent nodes as team seats, for code and screens that list a run's team."""
    return [{"name": n["id"], "provider": n.get("provider"), "model": n.get("model"),
             "role": one_line(n.get("task"), 80)} for n in graph.get("nodes", []) if n.get("type") == "agent"]


# ---------------------------------------------------------------- branch folders

def path_key(path):
    """A branch path [[group, index], ...] as text: "" for the main line, "g1.0/g2.1" for nested branches."""
    return "/".join(f"g{g}.{i}" for g, i in path)


def visible(msg_branch, path, kept=()):
    """Can a node working in branch `path` see a message posted in branch `msg_branch`? It sees its own line and
    the lines above it. A kept branch has become part of its parent line, so its messages count as the parent's."""
    while msg_branch in kept:
        msg_branch = msg_branch.rpartition("/")[0]
    mine = path_key(path)
    return msg_branch in ("", mine) or mine.startswith(msg_branch + "/")


def link_dir(target, link):
    """Share a dependency folder into a branch copy: a junction on Windows, a symlink elsewhere."""
    target = os.path.realpath(target)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(target, str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def copy_folder(src, dst, share_deps=True):
    """Copy a working folder for a branch. Returns the files copied (relative paths), for writing back later.
    Dependency folders (node_modules, .venv) are linked when share_deps is on and the drive allows links
    (NTFS, or any Unix file system); otherwise they are copied. They are never written back."""
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    copied = []
    for dirpath, dirnames, filenames in os.walk(src):
        here = Path(dirpath)
        rel = here.relative_to(src)
        keep = []
        for d in dirnames:
            if d in NO_COPY:
                continue
            if d in LINK_DIRS:
                try:
                    if not share_deps:
                        raise OSError
                    link_dir(here / d, dst / rel / d)
                except OSError:  # FAT/exFAT drives have no links
                    shutil.copytree(here / d, dst / rel / d, symlinks=True, dirs_exist_ok=True)
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in filenames:
            try:
                shutil.copy2(here / f, dst / rel / f)
                copied.append((rel / f).as_posix())
            except OSError:
                pass
    return copied


def folder_files(root):
    out = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in NO_COPY and d not in LINK_DIRS]
        for f in filenames:
            out.add((Path(dirpath) / f).relative_to(root).as_posix())
    return out


def write_back(branch, parent, copied):
    """Make the parent folder hold the branch's result: new and changed files are copied over, and files the
    branch deleted (of those it was given) are deleted. Files added to the parent meanwhile are left alone."""
    branch, parent = Path(branch), Path(parent)
    now_there = folder_files(branch)
    changed, removed = [], []
    for rel in sorted(now_there):
        a, b = branch / rel, parent / rel
        if not b.exists() or not filecmp.cmp(a, b, shallow=False):
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(a, b)
            changed.append(rel)
    for rel in sorted(set(copied) - now_there):
        target = parent / rel
        if target.is_file():
            target.unlink()
            removed.append(rel)
    return changed, removed


def merge_text(base, ours, theirs):
    """Both versions' changes to a file, as bytes, or None when they touch the same lines (or git is missing)."""
    git = shutil.which("git")
    if not git:
        return None
    with tempfile.TemporaryDirectory(prefix="legion-merge-") as tmp:
        paths = [Path(tmp, n) for n in ("ours", "base", "theirs")]
        for path, data in zip(paths, (ours, base, theirs)):
            path.write_bytes(data)
        try:
            p = subprocess.run([git, "merge-file", "-p", *map(str, paths)], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
    return p.stdout if p.returncode == 0 else None  # otherwise the number of clashes, or an error such as a binary file


def combine_folders(parent, branches):
    """Put what every branch changed together in the parent folder. branches: [(agent, folder, files it was given)].
    A file several branches changed in different places is merged; where they clash, the first version stays and the
    others go next to it, for the next agent to settle. Returns ({agent: files changed}, merged files, clashes:
    [(file, whose version it has, [(agent, the file with its version)])])."""
    parent = Path(parent)
    changes, counts = {}, {}
    for name, folder, given in branches:
        folder, there = Path(folder), folder_files(folder)
        mine = [(rel, folder / rel) for rel in sorted(there)
                if not (parent / rel).is_file() or not filecmp.cmp(folder / rel, parent / rel, shallow=False)]
        mine += [(rel, None) for rel in sorted(set(given) - there) if (parent / rel).is_file()]
        counts[name] = counts.get(name, 0) + len(mine)
        for rel, path in mine:
            changes.setdefault(rel, []).append((name, path))
    merged, clashes = [], []
    for rel, edits in sorted(changes.items()):
        target = parent / rel
        kept = [(name, path.read_bytes()) for name, path in edits if path]  # a change wins over a deletion
        if not kept:
            target.unlink()
            continue
        base = target.read_bytes() if target.is_file() else None
        (owner, result), others = kept[0], []
        for name, data in kept[1:]:
            if data == result:
                continue
            both = merge_text(base, result, data) if base is not None else None
            if both is None:
                others.append((name, data))
            else:
                result = both
                merged.append(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result)
        if others:
            beside = []
            for name, data in others:
                other, n = f"{rel}.from-{name}", 2
                while (parent / other).exists():
                    other, n = f"{rel}.from-{name}-{n}", n + 1
                (parent / other).write_bytes(data)
                beside.append((name, other))
            clashes.append((rel, owner, beside))
    return counts, sorted(set(merged)), clashes


# ---------------------------------------------------------------- prompts and replies

PROMPT = """You are "{node}", one of several specialised AI agents working on one goal. An orchestrator program passes the work between you along connections a human drew. No human watches each step.

YOUR TASK
{task}

THE GOAL OF THE WHOLE RUN
{goal}{knowledge}

YOUR FOLDER
Your current working directory is your working folder. Keep all work inside it.{folder_note}{tools}

{history_title}
{history}

WHERE YOUR RESULT GOES
{routes}

YOUR TURN
Do your task, using your tools, then end your reply with exactly one JSON object and nothing after it:
{shape}

- "content": your result for whoever comes next: what you did, the commands you ran and what they printed, the problems you found (with file names and line numbers). Do not paste whole files; the next agent can read the folder.{outcome_rule}
- "status": "continue" normally. "stuck" only when the human has to step in; your message then goes to the human instead.
- Stick to your task; other agents do the rest. Approve only what you checked yourself.
"""


def target_text(graph, node_id):
    n = next(x for x in graph["nodes"] if x["id"] == node_id)
    if n["type"] == "agent":
        return f"{node_id} ({one_line(n.get('task'), 80)})"
    if n["type"] == "check":
        return f"{node_id}, an automatic check that runs `{n.get('command')}` in the folder"
    if n["type"] == "choose":
        return f"{node_id}, where the human compares the parallel results and keeps one"
    if n["type"] == "combine":
        after = " and ".join(e["to"] for e in out_edges(graph, node_id))
        return f"{node_id}, which puts the results of the agents working in parallel together, for {after}"
    return f"{node_id}, the end of the run (your result is final)"


def arrow_plan(graph, node_id):
    """(targets that always get a node's result, {choice name: targets}). An agent that picks ("sends": "one")
    has a choice for each label and for each unlabeled arrow (named after its target); one that sends to all
    fires its unlabeled arrows together, and its labels are a choice. A single choice is no choice: it fires."""
    outs = out_edges(graph, node_id)
    node = next((n for n in graph["nodes"] if n["id"] == node_id), {})
    picks = node.get("type") == "agent" and node.get("sends", "one") == "one"
    always = [] if picks else [e["to"] for e in outs if not e.get("label")]
    options = {}
    for e in outs:
        if e.get("label") or picks:
            options.setdefault(e.get("label") or e["to"], []).append(e["to"])
    if len(options) == 1:
        always, options = always + [t for t in next(iter(options.values())) if t not in always], {}
    return always, options


def meets_at(graph, node_id):
    """The type of the first node after this one where parallel work comes together."""
    kinds = {n["id"]: n["type"] for n in graph["nodes"]}
    seen, todo = {node_id}, [node_id]
    while todo:
        for e in out_edges(graph, todo.pop(0)):
            if kinds.get(e["to"]) in (*JOINS, "output"):
                return kinds[e["to"]]
            if e["to"] not in seen:
                seen.add(e["to"])
                todo.append(e["to"])
    return None


def reports_back(graph, node_id, sender):
    """The agent a node's result goes back to: an agent with no arrow out reports to the agent that gave it work."""
    node = next((n for n in graph["nodes"] if n["id"] == node_id), {})
    if node.get("type") != "agent" or out_edges(graph, node_id) or sender == node_id:
        return None
    giver = next((n for n in graph["nodes"] if n["id"] == sender), {})
    return sender if giver.get("type") == "agent" else None


def destinations(graph, node_id, sender, outcome):
    """Where a node's result goes, given the choice it made."""
    back = reports_back(graph, node_id, sender)
    if back:
        return [back]
    always, options = arrow_plan(graph, node_id)
    return always + [t for t in options.get(outcome, []) if t not in always]


def routes(graph, node_id, sender=None):
    """(text for the prompt, the choice names the model picks from)"""
    back = reports_back(graph, node_id, sender)
    if back:
        return f"Your message goes back to {target_text(graph, back)}, who gave you this work.", []
    always, options = arrow_plan(graph, node_id)
    def text(t):  # a teammate with no arrow out reports back to this node
        return target_text(graph, t) + (", and reports back to you" if reports_back(graph, t, node_id) else "")
    lines = []
    if always:
        lines.append("Your message goes to: " + "; ".join(text(t) for t in always) + ".")
        if len(always) > 1:
            lines.append("Each of them gets it and works in parallel, in its own copy of the folder.")
    if options:
        lines.append('Choose one "outcome"; it decides where your message goes:')
        for name, to in options.items():
            lines.append(f'  - "{name}": to ' + "; ".join(text(t) for t in to))
        if any(name in to for name, to in options.items()):
            lines.append('You hand out the work: write "content" as clear instructions for the one you choose, '
                         "one task at a time, and decide the next step from their report.")
    if not lines:
        lines.append("Nobody: your message ends this line of work.")
    return "\n".join(lines), list(options)


def node_schema(labels, with_files, with_ask=False):
    props = {"status": {"type": "string", "enum": ["continue", "stuck"]}, "content": {"type": "string"}}
    if with_ask:
        props["ask_to_run"] = core.ASK_SCHEMA
    required = ["status", "content"]
    if labels:
        props = {"outcome": {"type": "string", "enum": labels}, **props}
        required = ["outcome"] + required
    schema = {"type": "object", "properties": props, "required": required, "additionalProperties": False}
    if with_files:
        schema["properties"]["files"] = {
            "type": "array",
            "items": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["path", "content"], "additionalProperties": False}}
    return schema


def check_reply(reply, labels):
    """(reply with outcome, status and content, or None; the reason it was rejected)"""
    if not isinstance(reply, dict):
        return None, 'no JSON object with "status" and "content" was found at the end of your reply'
    errors = []
    status = str(reply.get("status", "continue")).strip().lower()
    if status not in ("continue", "stuck"):
        errors.append(f'"status" must be "continue" or "stuck", not {reply.get("status")!r}')
    content = reply.get("content")
    if not isinstance(content, str) or not content.strip():
        errors.append('"content" must be a non-empty string')
    outcome = None
    if labels and status != "stuck":
        given = str(reply.get("outcome", "")).strip().lower()
        outcome = next((lab for lab in labels if lab.lower() == given), None)
        if outcome is None:
            errors.append(f'"outcome" must be one of {labels}, not {reply.get("outcome")!r}')
    if errors:
        return None, "; ".join(errors)
    return {"outcome": outcome, "status": status, "content": content.strip()}, None


def render(msgs, keep_full):
    out = []
    cut_before = len(msgs) - keep_full
    for i, m in enumerate(msgs):
        to = m.get("to")
        to = ", ".join(to) if isinstance(to, list) else (to or "")
        sender = "orchestrator" if m["from"] == SYSTEM else m["from"]
        head = f"#{m['id']} {sender} -> {to}" + (f" [{m['outcome']}]" if m.get("outcome") else "")
        body = "(the goal above)" if m["id"] == 1 else (m.get("content") or "")
        if i < cut_before and len(body) > 300:
            body = body[:300] + " …(older message, cut)"
        out.append(f"{head}\n{body}")
    return "\n\n".join(out) or "(nothing yet)"


# ---------------------------------------------------------------- creating a run

def log_err(text):
    print(text, file=sys.stderr, flush=True)  # stdout may be --json


def create_graph_run(goal, graph, settings=None, name=None, workspace=None, base=None):
    """Make a graph run: check the graph, read its knowledge base, download its agents' tools, post the goal.
    base: the folder the knowledge base's relative paths are read from (the graph file's folder)."""
    check_graph(graph, base)
    parts, _ = knowledge_sources(graph, base)
    wanted = tools.collect(graph)
    run_dir, workspace = core.new_run_dir(goal, name, workspace)
    try:
        infos = tools.fetch(run_dir, wanted, log_err) if wanted else {}
    except tools.ToolError:
        tools.remove_tree(run_dir)
        raise
    merged = dict(GRAPH_SETTINGS)
    merged.update(graph.get("settings") or {})
    merged.update(settings or {})
    meta = {"goal": goal, "created": now(), "kind": "graph", "graph": graph, "team": agent_seats(graph),
            "settings": merged, "check_command": None, "workspace": str(workspace) if workspace else None,
            "tools": infos, "knowledge": [{"node": nid, "source": title, "chars": len(text)} for nid, title, text in parts]}
    if parts:  # read once: the run keeps this copy, so edits to the files (by you or an agent) do not change it
        write_atomic(run_dir / "knowledge.md", knowledge_text(parts) + "\n")
    write_atomic(run_dir / "run.json", json.dumps(meta, indent=2))
    starts = [e["to"] for e in out_edges(graph, HUMAN)]
    core.Chat(run_dir).append(HUMAN, starts, "continue", goal, branch="")
    return run_dir


# ---------------------------------------------------------------- the engine

class GraphRun:
    """The watcher for a graph run. Only this object writes the chat (the `say` and `choose` commands append
    human lines under the chat lock); every model call runs in a worker thread."""

    def __init__(self, run_dir):
        self.run_dir = Path(run_dir)
        self.meta = read_json(self.run_dir / "run.json")
        self.graph = self.meta["graph"]
        self.nodes = {n["id"]: n for n in self.graph["nodes"]}
        self.settings = dict(GRAPH_SETTINGS, **(self.meta.get("settings") or {}))
        self.base = core.workspace_of(self.run_dir, self.meta)
        self.chat = core.Chat(self.run_dir)
        state = {"seen": 0, "turns": 0, "budget": None, "next_act": 1, "next_group": 1, "queue": [], "running": [],
                 "groups": {}, "joins": {}, "waiting": [], "last_path": {}, "kept": [], "finished": False,
                 "paused": False}
        state.update(read_json(self.run_dir / "state.json", {}) or {})
        self.state = state
        self._saved = None
        self.tool_lock = threading.Lock()  # two agents may need the same deleted tool at once
        known = self.run_dir / "knowledge.md"
        self.knowledge = known.read_text(encoding="utf-8").strip() if known.is_file() else ""

    # ---- bookkeeping

    def save(self):
        text = json.dumps(self.state, indent=2)
        if text != self._saved:
            write_atomic(self.run_dir / "state.json", text)
            self._saved = text

    def workspace(self, path):
        return self.base if not path else self.run_dir / "branches" / path_key(path).replace("/", "__")

    def note(self, to, status, content, **extra):
        rec = self.chat.append(SYSTEM, to, status, content, **extra)
        say_line(f"#{rec['id']} orchestrator: {one_line(content)}")
        return rec

    def activation(self, node, inputs, path, sender):
        act = {"id": self.state["next_act"], "node": node, "inputs": inputs, "path": path, "sender": sender}
        self.state["next_act"] += 1
        return act

    # ---- messages from the human

    def read_human(self):
        for m in self.chat.read():
            if m["id"] <= self.state["seen"]:
                continue
            self.state["seen"] = m["id"]
            if m["from"] != HUMAN or m.get("invalid"):
                continue
            if m["id"] == 1:  # the goal
                self.route(m["id"], [e["to"] for e in out_edges(self.graph, HUMAN)], [], HUMAN)
                continue
            if m.get("choice") is not None:
                self.apply_choice(m)
                continue
            self.grant_turns()
            to = m["to"][0] if isinstance(m["to"], list) and m["to"] else m["to"]
            if to not in self.nodes or self.nodes[to]["type"] not in ("agent",):
                self.note(HUMAN, "stuck", f"Message #{m['id']} is for {to!r}, which is not an agent in this graph.")
                continue
            perm = m.get("permission") if isinstance(m.get("permission"), dict) else {}
            waits = [w for w in self.state["waiting"] if w["kind"] == "stuck" and w["node"] == to]
            # An answer to a question about commands goes to that question; anything else, to the oldest wait.
            stuck = next((w for w in waits if perm and w.get("msg") == perm.get("ask")), waits[0] if waits else None)
            if stuck:
                self.state["waiting"].remove(stuck)
                path = stuck["path"]
            else:
                path = self.state["last_path"].get(to, [])
            self.state["finished"] = False
            # Its answer still goes back to whoever gave it the work (an agent with no arrow out reports back).
            giver = (stuck or {}).get("sender") or self.state.setdefault("last_sender", {}).get(to) or HUMAN
            act = self.activation(to, [m["id"]], path, giver)
            if stuck and stuck.get("ask") and perm.get("run") and perm.get("ask") == stuck.get("msg"):
                act["run"] = stuck["ask"]  # only what the agent asked for, whatever the answer says
                if perm.get("always"):
                    approved = self.state.setdefault("approved", {}).setdefault(to, [])
                    approved += [line for line in stuck["ask"] if line not in approved]
            self.state["queue"].append(act)

    def grant_turns(self):
        if self.state["paused"]:
            self.state["budget"] = self.state["turns"] + self.settings["max_turns"]
            self.state["paused"] = False

    # ---- moving work along the arrows

    def route(self, msg_id, targets, path, sender, also=()):
        """also: other messages that belong to this result (what each branch sent to a combine node)."""
        if not targets:
            self.end_branch(path, f"{sender} had no arrow to send its result along")
            return
        if len(targets) == 1:
            self.deliver(targets[0], msg_id, path, sender, also)
            return
        g = self.state["next_group"]
        self.state["next_group"] += 1
        group = {"size": len(targets), "ended": [], "from": sender, "path": path, "copied": {}}
        self.state["groups"][str(g)] = group
        for i, target in enumerate(targets):
            sub = path + [[g, i]]
            group["copied"][str(i)] = copy_folder(self.workspace(path), self.workspace(sub),
                                                  self.settings.get("share_dependency_folders", True))
        say_line(f"{sender}'s result goes to {', '.join(targets)} in parallel, each in its own copy of the folder")
        for i, target in enumerate(targets):
            self.deliver(target, msg_id, path + [[g, i]], sender, also)

    def deliver(self, target, msg_id, path, sender, also=()):
        kind = self.nodes[target]["type"]
        if kind in ("agent", "check"):
            self.state["queue"].append(self.activation(target, [*also, msg_id], path, sender))
        else:
            self.arrive(target, msg_id, path, sender, also)

    def arrive(self, node, msg_id, path, sender, also=()):
        """Work reaching a choose, combine or output node."""
        if not path:
            if self.nodes[node]["type"] == "output":
                self.finish(msg_id)
            else:
                self.route(msg_id, [e["to"] for e in out_edges(self.graph, node)], path, node, also)
            return
        g = str(path[-1][0])
        join = self.state["joins"].setdefault(f"{node}|{g}", [])
        join.append({"msg": msg_id, "path": path, "from": sender, "also": list(also)})
        self.try_join(node, g)

    def try_join(self, node, g):
        key = f"{node}|{g}"
        group = self.state["groups"][g]
        arrived = self.state["joins"].get(key, [])
        if not arrived or len(arrived) + len(group["ended"]) < group["size"]:
            return
        del self.state["joins"][key]
        if self.nodes[node]["type"] == "combine":
            self.combine(node, g, arrived)
            return
        if len(arrived) == 1:
            self.keep(node, g, arrived[0], automatic=True)
            return
        lines = [f"The {len(arrived)} parallel results have reached {node}. Choose the one to keep; its files go "
                 f"into the folder and the run goes on. The others stay in their own folders."]
        for i, option in enumerate(arrived, 1):
            msg = self.message(option["msg"])
            lines.append(f"{i}. from {option['from']} (folder: {self.workspace(option['path'])}): "
                         f"{one_line(msg.get('content') if msg else '', 160)}")
        lines.append("Reply with:  legion choose <number>")
        self.state["waiting"].append({"kind": "choose", "node": node, "group": g, "options": arrived})
        self.note(HUMAN, "choose", "\n".join(lines), node=node,
                  options=[{"from": o["from"], "msg": o["msg"], "folder": str(self.workspace(o["path"]))} for o in arrived])

    def combine(self, node, g, arrived):
        """Put the branches' files together in their parent folder, and pass all their results on."""
        arrived = sorted(arrived, key=lambda o: o["path"][-1][1])
        group, parent = self.state["groups"][g], arrived[0]["path"][:-1]
        counts, merged, clashes = combine_folders(self.workspace(parent), [
            (o["from"], self.workspace(o["path"]), group["copied"].get(str(o["path"][-1][1]), [])) for o in arrived])
        self.state["kept"] += [path_key(o["path"]) for o in arrived]
        lines = [f"The parallel results are combined in {self.workspace(parent)}. Files changed: "
                 + ", ".join(f"{name} {n}" for name, n in counts.items()) + "."]
        if len(arrived) < group["size"]:
            lines.append(f"{group['size'] - len(arrived)} of the {group['size']} branches ended without a result.")
        if merged:
            lines.append(f"Changed by more than one of them, and merged: {', '.join(merged)}. Check that they still work.")
        for rel, owner, beside in clashes:
            lines.append(f"CLASH in {rel}: it has {owner}'s version, and " + ", ".join(
                f"{name}'s is in {other}" for name, other in beside)
                + ". Before anything else, put them together in that file and delete the extra one.")
        targets = [e["to"] for e in out_edges(self.graph, node)]
        rec = self.note(targets, "continue", "\n".join(lines), node=node, branch=path_key(parent))
        self.route(rec["id"], targets, parent, node, [i for o in arrived for i in (*o.get("also", ()), o["msg"])])

    def apply_choice(self, m):
        waits = [w for w in self.state["waiting"] if w["kind"] == "choose"]
        if not waits:
            self.note(HUMAN, "stuck", f"Message #{m['id']} chooses a result, but nothing is waiting for a choice.")
            return
        wait = next((w for w in waits if w["node"] == m.get("node")), waits[0])
        try:
            index = int(m["choice"]) - 1
            option = wait["options"][index]
            if index < 0:
                raise IndexError
        except (ValueError, IndexError):
            self.note(HUMAN, "stuck", f"Message #{m['id']}: choose a number from 1 to {len(wait['options'])}.")
            return
        self.state["waiting"].remove(wait)
        self.grant_turns()
        self.keep(wait["node"], wait["group"], option, automatic=False)

    def keep(self, node, g, option, automatic):
        group = self.state["groups"][g]
        index = str(option["path"][-1][1])
        parent = option["path"][:-1]
        changed, removed = write_back(self.workspace(option["path"]), self.workspace(parent), group["copied"].get(index, []))
        self.state["kept"].append(path_key(option["path"]))
        how = "Only one parallel result arrived, so it is kept" if automatic else "You kept the result"
        self.note(HUMAN, "continue",
                  f"{how} from {option['from']} (branch {path_key(option['path'])}). Written into "
                  f"{self.workspace(parent)}: {len(changed)} file(s) changed, {len(removed)} removed.",
                  branch=path_key(parent))
        if self.nodes[node]["type"] == "output":
            self.arrive(node, option["msg"], parent, option["from"])
        else:
            self.route(option["msg"], [e["to"] for e in out_edges(self.graph, node)], parent, node)

    def end_branch(self, path, reason):
        if not path:
            if not self.state["queue"] and not self.state["running"]:
                self.note(HUMAN, "stuck", f"The run stopped: {reason}. Send a message to an agent to go on.")
            return
        g, i = str(path[-1][0]), path[-1][1]
        group = self.state["groups"][g]
        if i not in group["ended"]:
            group["ended"].append(i)
        say_line(f"branch {path_key(path)} ended: {reason}")
        if len(group["ended"]) == group["size"]:
            self.end_branch(path[:-1], f"every parallel branch from {group['from']} ended without a result")
            return
        for key in list(self.state["joins"]):
            node, kg = key.split("|")
            if kg == g:
                self.try_join(node, g)

    def finish(self, msg_id):
        msg = self.message(msg_id)
        self.state["finished"] = True
        self.state["queue"] = []
        held = tools.size(self.run_dir)
        extra = (f"\n\nThe tools downloaded for this run take {tools.human_size(held)}. Delete them with: "
                 f"legion tools clean {self.run_dir.name}") if held else ""
        self.note(HUMAN, "done", f"Finished: {msg['from'] if msg else 'the work'} reached the output.\n"
                                 f"{tail(msg.get('content', '') if msg else '', 1500)}{extra}")

    def message(self, msg_id):
        return next((m for m in self.chat.read() if m["id"] == msg_id), None)

    # ---- running nodes

    def dispatch(self, pool, futures):
        if self.state["paused"] or self.state["finished"]:
            return
        busy = {str(self.workspace(a["path"])) for a in self.state["running"]}
        for act in list(self.state["queue"]):
            if len(futures) >= self.settings["max_parallel"]:
                return
            ws = str(self.workspace(act["path"]))
            if ws in busy:
                continue  # one node at a time per folder
            node = self.nodes[act["node"]]
            if act.get("run"):  # commands the human allowed, run before the agent's next turn
                say_line(f"running for {act['node']}: {'; '.join(act['run'])}")
                futures[pool.submit(core.run_all_asked, act["run"], self.workspace(act["path"]),
                                    self.settings["check_timeout_seconds"], node)] = act
            elif node["type"] == "agent":
                if self.state["budget"] is None:
                    self.state["budget"] = self.settings["max_turns"]
                if self.state["turns"] >= self.state["budget"]:
                    self.state["paused"] = True
                    self.note(HUMAN, "stuck", f"Turn limit reached ({self.state['budget']} agent turns). "
                                              f"Send a message to an agent to go on; it grants another "
                                              f"{self.settings['max_turns']} turns.")
                    return
                self.state["turns"] += 1
                act["turn"] = self.state["turns"]
                act["kept"] = list(self.state["kept"])  # the worker thread must not read state
                where = f" (branch {path_key(act['path'])})" if act["path"] else ""
                say_line(f"{act['node']} is working{where} …")
                futures[pool.submit(self.run_agent, act)] = act
            else:
                say_line(f"{act['node']}: running `{node['command']}`")
                futures[pool.submit(core.run_check, node["command"], self.workspace(act["path"]),
                                    self.settings["check_timeout_seconds"])] = act
            self.state["queue"].remove(act)
            self.state["running"].append(act)
            busy.add(ws)

    def run_agent(self, act):
        """In a worker thread: one model call (and one retry if the reply is malformed)."""
        node = self.nodes[act["node"]]
        seat = providers.ready({k: v for k, v in node.items() if k not in NODE_ONLY_KEYS})
        kind = seat["kind"]
        workspace = self.workspace(act["path"])
        route_text, labels = routes(self.graph, act["node"], act.get("sender"))
        writes = kind in providers.NO_TOOL_KINDS and bool(node.get("can_write", True))  # a chat model may send files
        inputs = set(act["inputs"])
        kept = act.get("kept", [])
        msgs = [m for m in self.chat.read() if not m.get("invalid")
                and (m["id"] in inputs or visible(m.get("branch", ""), act["path"], kept))]
        if node.get("context", "inputs") == "inputs":
            def addressed(m):
                to = m.get("to")
                return act["node"] in (to if isinstance(to, list) else [to])
            mine = [m for m in msgs if m["id"] in inputs or m["from"] == act["node"] or addressed(m)]
            title = "WHAT YOU RECEIVED, AND WHAT YOU SENT BEFORE (oldest first)"
        else:
            mine = msgs
            title = "THE RUN SO FAR, ON YOUR LINE OF WORK (oldest first)"
        mine = [m for m in mine if m["id"] != 1]
        note = ""
        if act["path"] and meets_at(self.graph, act["node"]) == "combine":
            note = ("\nIt is your own copy of the folder: other agents are doing other parts of the work in parallel copies, "
                    "and everyone's changes are put together afterwards. Change only what your part needs.")
        elif act["path"]:
            note = ("\nIt is your own copy of the folder: other agents are trying the same step in parallel copies, "
                    "and the human will keep one result.")
        if self.meta.get("workspace") and not act["path"]:
            note += "\nIt is an existing project: read the code that matters before you change it."
        shape = ('{' + (f'"outcome": "<one of: {" | ".join(labels)}>", ' if labels else "")
                 + '"status": "continue" | "stuck", "content": "<your result>"}')
        keys = [tools.parse(link)["key"] for link in node.get("tools") or []]
        infos = self.meta.setdefault("tools", {})
        if keys:
            with self.tool_lock:
                if tools.ensure(self.run_dir, infos, keys, say_line):
                    write_atomic(self.run_dir / "run.json", json.dumps(self.meta, indent=2))
        mine_tools = [infos[k] for k in keys if k in infos]
        can_run = kind not in providers.NO_TOOL_KINDS
        prompt = PROMPT.format(
            node=act["node"], task=node.get("task", "").strip(), goal=self.chat.read()[0]["content"],
            knowledge=f"\n\n{self.knowledge}" if self.knowledge else "",
            folder_note=note, tools=tools.prompt_section(self.run_dir, mine_tools, can_run), history_title=title, history=render(mine, self.settings["history_full_messages"]),
            routes=route_text, shape=shape,
            outcome_rule='\n- "outcome": which way your message goes (see WHERE YOUR RESULT GOES).' if labels else "")
        asks = core.can_ask(seat)
        if kind in providers.NO_TOOL_KINDS:
            prompt += core.NO_TOOLS.format(write_rule=core.WRITE_RULE if writes else core.READ_ONLY_RULE,
                                           snapshot=core.snapshot(workspace, seat.get("snapshot_chars", 60000)))
            prompt += providers.ASK_NOTE + providers.service_note(seat)
        else:
            prompt += providers.limits_note(seat)
        turn_dir = self.run_dir / "turns"
        error, refused, total = None, False, 0.0
        for attempt in (1, 2):
            tag = f"{act['turn']:03d}-{act['node']}" + (f"-{path_key(act['path']).replace('/', '_')}" if act["path"] else "") \
                  + ("-retry" if attempt == 2 else "")
            if attempt == 2:
                prompt += (core.REFUSED_RETRY if refused else core.MALFORMED_RETRY).format(error=error)
            ctx = {"workspace": workspace, "turn_dir": turn_dir, "tag": tag, "schema": node_schema(labels, writes, asks),
                   "timeout": self.settings["turn_timeout_seconds"],
                   "extra_dirs": [str(tools.tools_dir(self.run_dir))] if mine_tools and can_run else []}
            try:
                value, raw, secs = providers.ADAPTERS[kind](seat, prompt, ctx)
                refused = False
            except providers.Refused as e:
                value, raw, secs, refused, error = None, e.raw, e.secs, True, str(e)
            total += secs
            (turn_dir / f"{tag}.txt").write_text(f"=== PROMPT ===\n{prompt}\n\n=== OUTPUT ===\n{raw}\n", encoding="utf-8")
            if refused:
                continue
            parsed = core.extract_reply(value, keys=("status", "content"))
            reply, error = check_reply(parsed, labels)
            if reply:
                if writes and isinstance(parsed.get("files"), list) and parsed["files"]:
                    written, refused = core.apply_files(parsed["files"], workspace)
                    reply["content"] += f"\n\n[orchestrator: wrote {', '.join(written) or 'no files'}" + \
                                        (f"; refused unsafe paths {refused}]" if refused else "]")
                if asks:
                    lines, bad = core.asked_commands(parsed)
                    reply.update({"ask": lines} if lines else {})
                    reply["content"] += core.ask_note(bad)
                reply["model"] = ctx.get("model_used") or seat.get("model")
                return reply, total
        raise TurnError(f"{error} (twice)" if refused else f"its reply was malformed twice: {error}")

    def complete(self, act, future):
        self.state["running"] = [a for a in self.state["running"] if a["id"] != act["id"]]
        node = self.nodes[act["node"]]
        branch = path_key(act["path"])
        self.state["last_path"][act["node"]] = act["path"]
        if act.get("sender") in self.nodes and self.nodes[act["sender"]]["type"] == "agent":
            self.state.setdefault("last_sender", {})[act["node"]] = act["sender"]
        if act.get("run"):
            results = future.result()
            rec = self.chat.append(SYSTEM, act["node"], "continue", core.ran_text(results, self.workspace(act["path"])),
                                   ran=[c for _, c, _ in results], branch=branch)
            say_line(f"#{rec['id']} orchestrator -> {act['node']}: ran it (exit {', '.join(str(c) for _, c, _ in results)})")
            self.state["queue"].append(self.activation(act["node"], act["inputs"] + [rec["id"]], act["path"], act.get("sender")))
            return
        if node["type"] == "check":
            ok, output = future.result()
            outcome = "pass" if ok else "fail"
            targets = [e["to"] for e in out_edges(self.graph, act["node"]) if e.get("label") == outcome]
            if not ok and not targets and act["sender"] in self.nodes and self.nodes[act["sender"]]["type"] == "agent":
                targets = [act["sender"]]  # no fail arrow: back to whoever sent the work
            text = f"`{node['command']}` {'passed' if ok else 'failed'}.\n{tail(output, 2500)}"
            rec = self.chat.append(act["node"], targets, "continue", text, outcome=outcome, branch=branch)
            say_line(f"#{rec['id']} {act['node']} [{outcome}] -> {', '.join(targets) or 'nobody'}")
            self.route(rec["id"], targets, act["path"], act["node"])
            return
        try:
            reply, secs = future.result()
        except TurnError as e:
            self.state["waiting"].append({"kind": "stuck", "node": act["node"], "path": act["path"],
                                          "sender": act.get("sender")})
            self.note(HUMAN, "stuck", f"{act['node']} failed: {e}\nSend it a message to try again.", branch=branch,
                      node=act["node"])
            return
        model = {"model": reply["model"]} if reply.get("model") else {}
        if reply.get("model") and not node.get("model"):  # what its CLI chose: shown as that provider's default
            providers.remember_model(providers.canonical(node.get("provider")), reply["model"])
        if reply.get("ask"):  # it needs commands run first: run if you allowed them for this run, or ask you
            approved = self.state.setdefault("approved", {}).get(act["node"], [])
            if all(line in approved for line in reply["ask"]):
                rec = self.chat.append(act["node"], SYSTEM, "continue", reply["content"], ask=reply["ask"], branch=branch, **model)
                say_line(f"#{rec['id']} {act['node']} asks to run {'; '.join(reply['ask'])}; you allowed that for this run")
                run = self.activation(act["node"], [rec["id"]], act["path"], act.get("sender"))
                run["run"] = reply["ask"]
                self.state["queue"].append(run)
                return
            rec = self.chat.append(act["node"], HUMAN, "stuck", reply["content"], ask=reply["ask"], branch=branch, **model)
            self.state["waiting"].append({"kind": "stuck", "node": act["node"], "path": act["path"],
                                          "sender": act.get("sender"), "ask": reply["ask"], "msg": rec["id"]})
            say_line(f"#{rec['id']} {act['node']} asks you to run: {'; '.join(reply['ask'])}  "
                     "(answer in the chat, or: legion allow / legion deny)")
            return
        if reply["status"] == "stuck":
            self.state["waiting"].append({"kind": "stuck", "node": act["node"], "path": act["path"],
                                          "sender": act.get("sender")})
            rec = self.chat.append(act["node"], HUMAN, "stuck", reply["content"], branch=branch, **model)
            say_line(f"#{rec['id']} {act['node']} -> human [stuck]  {one_line(reply['content'])}")
            return
        targets = destinations(self.graph, act["node"], act.get("sender"), reply["outcome"])
        rec = self.chat.append(act["node"], targets, "continue", reply["content"], outcome=reply["outcome"], branch=branch,
                               **model)
        label = f" [{reply['outcome']}]" if reply["outcome"] else ""
        used = f" ({providers.model_label(reply['model'])})" if reply.get("model") else ""
        say_line(f"#{rec['id']} {act['node']}{label} -> {', '.join(targets) or 'nobody'} {secs:.0f}s{used}  {one_line(reply['content'])}")
        self.route(rec["id"], targets, act["path"], act["node"])

    # ---- the loop

    def idle(self, futures):
        return not futures and (not self.state["queue"] or self.state["paused"])

    def run(self, stop_when_waiting=False):
        """Watch the run until it finishes. stop_when_waiting: return "waiting" instead of waiting for the human."""
        lock = core.hold_watch_lock(self.run_dir)
        self.state["queue"] = self.state["running"] + self.state["queue"]  # cut off last time: run again
        self.state["running"] = []
        pool = ThreadPoolExecutor(max_workers=max(1, int(self.settings["max_parallel"])))
        futures = {}
        say_line(f"watching {self.run_dir}  (Ctrl+C stops; `legion watch` resumes)")
        try:
            while True:
                self.read_human()
                self.dispatch(pool, futures)
                for f in [f for f in futures if f.done()]:
                    self.complete(futures.pop(f), f)
                self.save()
                if self.state["finished"] and not futures:
                    say_line("run finished. `legion show` prints the whole chat.")
                    return "finished"
                if stop_when_waiting and self.idle(futures):
                    if not self.new_human_lines():
                        return "waiting"
                time.sleep(self.settings["poll_seconds"])
        except KeyboardInterrupt:
            self.save()
            say_line("stopped. `legion watch` resumes (work that was cut off runs again).")
            sys.stdout.flush()
            os._exit(130)  # do not wait for model calls still running in worker threads
        finally:
            pool.shutdown(wait=False)
            lock.close()

    def new_human_lines(self):
        return any(m["id"] > self.state["seen"] for m in self.chat.read())


def watch(run_dir, stop_when_waiting=False):
    run = GraphRun(run_dir)
    if not run.base.is_dir():
        raise SystemExit(f"the run's folder {run.base} no longer exists")
    return run.run(stop_when_waiting)


def waiting_choice(run_dir):
    """The choice the run is waiting for, or None."""
    state = read_json(Path(run_dir) / "state.json", {}) or {}
    return next((w for w in state.get("waiting", []) if w.get("kind") == "choose"), None)

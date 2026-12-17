"""The `legion` command."""
import argparse
import json
import sys

from pathlib import Path

from . import __version__, core, graph, keystore, presets, providers, share, tools
from .util import (HUMAN, SYSTEM, ask, bold, config_path, dim, green, home, read_json, red, write_atomic,
                   yellow)

STATE_LABEL = {"ready": ("ready", green), "missing": ("not installed", red), "signed-out": ("not signed in", yellow),
               "off": ("not running", yellow), "no-key": ("no key", yellow), "manual": ("manual", dim)}


def state_label(state, width=15):
    text, color = STATE_LABEL.get(state, (state, str))
    return color(f"{text:<{width}}")  # pad first, so colors do not upset the columns
# Which provider fits which job best, when it is ready (only a starting suggestion in setup).
PREFERRED = {"planner": ["gemini", "claude", "codex", "copilot"], "builder": ["claude", "codex", "gemini", "copilot"],
             "reviewer": ["codex", "gemini", "claude", "copilot"]}


# ---------------------------------------------------------------- building a team

def default_roles(n):
    return ["builder", "reviewer"] if n == 2 else ["planner", "builder"] + ["reviewer"] * (n - 2)


def unique_name(base, taken):
    base = base.replace("openai-compatible", "openai")
    name, i = base, 2
    while name in taken:
        name, i = f"{base}-{i}", i + 1
    return name


def finish_seat(seat):
    """Fill in what a seat needs because of its provider, model and role."""
    seat.update({k: v for k, v in providers.seat_extras(seat["provider"], seat.get("model")).items() if k not in seat})
    kind = providers.PROVIDERS[seat["provider"]]["kind"]
    if kind in providers.NO_TOOL_KINDS and seat.get("role") == "builder" and "can_write" not in seat:
        seat["can_write"] = True  # a builder with no tools must at least be able to send files back
    return seat


def check_models(seats, label="seat", quiet=False):
    """Stop before a run or a save if an OpenRouter model name is not exact. Returns notes, such as a paid model;
    they are printed too, unless quiet (--json returns them instead, and VS Code asks before starting)."""
    errors, notes = [], []
    for seat in seats:
        error, warning = providers.openrouter_check(seat)
        who = seat.get("name") or seat.get("id") or seat.get("provider")
        if error:
            errors.append(f"{label} {who}: {error}")
        elif warning:
            notes.append(f"{label} {who}: {warning}")
    if errors:
        raise SystemExit("\n".join(errors))
    if not quiet:
        for note in notes:
            print(yellow(f"note: {note}"), file=sys.stderr)
    return notes


def parse_seat(spec):
    """[NAME=]PROVIDER[+key][:MODEL][@ROLE], for example  claude:opus@builder,  claude+key:sonnet@builder  (signs in
    with your saved Anthropic API key) or  critic=openrouter:some/model:free@reviewer"""
    name = None
    head = spec.split(":", 1)[0].split("@", 1)[0]
    if "=" in head:
        name, spec = spec.split("=", 1)
    role = None
    if "@" in spec:
        spec, role = spec.rsplit("@", 1)
    provider, _, model = spec.partition(":")
    auth = None
    if provider.strip().lower().endswith("+key"):
        provider, auth = provider.strip()[:-4], "api-key"
        if providers.PROVIDERS[providers.canonical(provider)]["kind"] not in providers.AGENT_KEYS:
            raise ValueError("+key is only for claude, codex and gemini (they can use a plan or a key)")
    return {"name": (name or "").strip().lower() or None, "provider": providers.canonical(provider),
            "model": model.strip() or None, "role": (role or "").strip() or None, "auth": auth}


def team_from_specs(specs):
    team, taken = [], set()
    roles = default_roles(len(specs))
    for i, spec in enumerate(specs):
        try:
            seat = parse_seat(spec)
        except ValueError as e:
            raise SystemExit(f"--seat {spec!r}: {e}")
        seat["name"] = seat["name"] or unique_name(seat["provider"], taken)
        seat["role"] = seat["role"] or roles[i]
        taken.add(seat["name"])
        team.append(finish_seat({k: v for k, v in seat.items() if v is not None}))
    return team


def print_team(team, settings=None, title="Team"):
    print(bold(title))
    for i, s in enumerate(team, 1):
        first = dim("  (goes first)") if i == 1 else ""
        role = core.role_text(s.get("role")).splitlines()[0].split(":")[0]
        name = bold(f"{s['name']:<14}")  # pad first, so bold does not upset the columns
        how = " (API key)" if s.get("auth") == "api-key" else ""
        model = s.get("model")
        if not model:
            known = default_text(providers.canonical(s["provider"])).split(",")[0]
            model = f"default ({known})" if known else "default model"
        print(f"  {i}. {name} {providers.canonical(s['provider']) + how:<18} {model:<38} {role}{first}")
    if settings:
        print(dim(f"  max {settings['max_turns']} turns, {settings['turn_timeout_seconds']}s per turn, "
                  f"check: {settings.get('check_command') or 'none'}"))


# ---------------------------------------------------------------- setup wizard

def default_info(provider):
    """The model a seat of this provider uses when it sets none, and where Legion learned it."""
    model, where = providers.default_model(provider)
    return {"default_model": model, "default_from": where} if model else {}


def default_text(provider):
    info = default_info(provider)
    return f"{providers.model_label(info['default_model'])}, from {info['default_from']}" if info else ""


def print_providers(status, numbered=False):
    for i, (name, (state, detail)) in enumerate(status.items(), 1):
        num = f"{i}. " if numbered else ""
        model = default_text(name)
        print(f"  {num}{name:<18} {state_label(state)} {dim(detail)}{dim(f'  (default model: {model})') if model else ''}")


def ask_int(prompt, default, lo, hi):
    while True:
        raw = ask(prompt, str(default))
        if raw.isdigit() and lo <= int(raw) <= hi:
            return int(raw)
        print(red(f"  enter a number from {lo} to {hi}"))


def ask_provider(keys, default):
    while True:
        raw = ask("  Provider (number or name)", default).strip().lower()
        if raw.isdigit() and 1 <= int(raw) <= len(keys):
            return keys[int(raw) - 1]
        try:
            return providers.canonical(raw)
        except ValueError as e:
            print(red(f"  {e}"))


def ask_model(provider):
    needs_model = providers.PROVIDERS[provider]["kind"] in providers.NO_TOOL_KINDS
    print(dim("  fetching models …"))
    models = providers.list_models(provider)
    shown = models[:20]
    for i, (mid, desc) in enumerate(shown, 1):
        print(f"    {i:>2}. {mid:<46} {dim(desc)}")
    if len(models) > len(shown):
        print(dim(f"    … {len(models) - len(shown)} more: legion models {provider}"))
    default = "" if not needs_model else (shown[0][0] if shown else "")
    hint = "number, a model id" + (", or Enter for the CLI's default" if not needs_model else "")
    while True:
        raw = ask(f"  Model ({hint})", default).strip()
        if raw.isdigit() and 1 <= int(raw) <= len(shown):
            return shown[int(raw) - 1][0]
        error, warning = providers.openrouter_check({"provider": provider, "model": raw}) if raw else (None, None)
        if error:
            print(red(f"  {error}"))
            continue
        if warning:
            print(yellow(f"  note: {warning}"))
        if raw or not needs_model:
            return raw or None
        print(red("  this provider needs a model"))


def ask_sign_in(seat):
    """Subscription or API key, for the agent CLIs; and the key itself when none is saved yet."""
    kind = providers.PROVIDERS[seat["provider"]]["kind"]
    if kind in providers.AGENT_KEYS:
        raw = ask("  Sign in with (1) your subscription or (2) an API key, paid per use", "1").strip().lower()
        if raw in ("2", "key", "api-key", "api key"):
            seat["auth"] = "api-key"
            offer_key(providers.AGENT_KEYS[kind][0])
    elif seat["provider"] == "openrouter":
        offer_key("openrouter")


def offer_key(name):
    if keystore.get(name)[0]:
        return
    info = keystore.KNOWN.get(name, {})
    print(dim(f"  No {name} key is saved yet." + (f" Create one at {info['url']}" if info.get("url") else "")))
    value = read_secret("  Paste it now (input hidden; Enter to skip): ")
    if value:
        print(green(f"  saved in {keystore.save(name, value)}"))
        hint = keystore.prefix_warning(name, value)
        if hint:
            print(yellow("  " + hint))
    else:
        print(dim(f"  skipped; save it later with: legion auth set {name}"))


def read_secret(prompt):
    import getpass
    try:
        return getpass.getpass(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def suggest_provider(role, ready, used):
    for p in PREFERRED.get(role, []):
        if p in ready and p not in used:
            return p
    rest = [p for p in ready if p not in used] or ready or ["claude"]
    return rest[0]


def wizard(path):
    print(bold("Set up your team") + dim(f"   (saved to {path})"))
    print("Checking which providers are ready …")
    status = providers.detect_all()
    keys = list(providers.PROVIDERS)
    print_providers(status, numbered=True)
    ready = [k for k in keys if status[k][0] == "ready"]
    not_ready = [k for k in keys if status[k][0] not in ("ready", "manual")]
    if not_ready:
        print(dim("  To make one ready: legion providers"))
    if not ready:
        print(yellow("  No provider is ready yet. You can still set up the team and fix them later."))
    n = ask_int("\nHow many models should work together (2-8)", max(2, min(len(ready), 3)), 2, 8)
    roles = default_roles(n)
    team, used = [], []
    for i in range(n):
        print(bold(f"\nSeat {i + 1} of {n}") + dim(f"  (suggested role: {roles[i]})"))
        provider = ask_provider(keys, suggest_provider(roles[i], ready, used))
        if status[provider][0] not in ("ready", "manual"):
            print(yellow(f"  note: {provider} is {status[provider][0]}: {status[provider][1]}"))
        model = ask_model(provider)
        role = ask(f"  Role ({', '.join(core.builtin_roles())}, or describe it)", roles[i])
        taken = [s["name"] for s in team]
        while True:
            name = ask("  Name in the chat", unique_name(provider, taken)).lower()
            error = core.seat_name_error(name, taken)
            if not error:
                break
            print(red(f"  {error}"))
        used.append(provider)
        seat = {"name": name, "provider": provider, "role": role}
        if model:
            seat["model"] = model
        ask_sign_in(seat)
        team.append(finish_seat(seat))
    settings = dict(core.DEFAULT_SETTINGS)
    settings["max_turns"] = ask_int("\nMost agent turns per run", settings["max_turns"], 1, 500)
    print()
    print_team(team, settings)
    if ask("\nSave this team? (y/n)", "y").lower().startswith("y"):
        save_team(path, team, settings)
        print(green(f"Saved to {path}"))
        print('Next:  legion start "your goal" --check "python -m pytest -q"')
        return team, settings
    print("Not saved.")
    return None, None


# ---------------------------------------------------------------- commands

def load_team(args):
    """The team for a new run: --seat flags, else the config file, else the setup wizard."""
    path = config_path(getattr(args, "config", None))
    cfg = core.load_config(path)
    settings = core.settings_from(cfg)
    if getattr(args, "max_turns", None):
        settings["max_turns"] = args.max_turns
    if getattr(args, "seat", None):
        return team_from_specs(args.seat), settings
    if cfg and cfg.get("seats"):
        return cfg["seats"], settings
    if sys.stdin.isatty() and not getattr(args, "json", False):
        print(yellow("No team is set up yet, so let's set one up first.\n"))
        team, wsettings = wizard(path)
        if team:
            return team, dict(wsettings, max_turns=settings["max_turns"])
    raise SystemExit('No team is set up. Run `legion setup`, or pass seats: '
                     '--seat claude@builder --seat codex@reviewer')


def emit(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def seats_with_models(team, msgs):
    """Each seat with the model it used last in this run (`used`), or else its provider's default (`default`)."""
    used = {m["from"]: m["model"] for m in msgs if m.get("model")}
    out = []
    for seat in team:
        seat = dict(seat)
        if used.get(seat.get("name")):
            seat["used"] = used[seat["name"]]
        elif not seat.get("model") and seat.get("provider"):
            try:
                known = providers.default_model(providers.canonical(seat["provider"]))[0]
            except ValueError:
                known = None
            seat.update({"default": known} if known else {})
        out.append(seat)
    return out


def run_info(run_dir):
    """What `runs --json` and `new --json` report about a run."""
    meta = read_json(run_dir / "run.json", {}) or {}
    state = core.load_state(run_dir)
    team = seats_with_models(meta.get("team", []), core.Chat(run_dir).read() if meta.get("team") else [])
    return {"id": run_dir.name, "path": str(run_dir), "goal": meta.get("goal", ""), "created": meta.get("created", ""),
            "workspace": str(core.workspace_of(run_dir, meta)), "team": team,
            "check_command": meta.get("check_command"), "turns": state.get("turns", 0),
            "finished": bool(state.get("finished")), "kind": meta.get("kind", "team")}


def save_team(path, team, settings):
    cfg = read_json(path, {}) or {}
    cfg.update({"seats": team, **{k: v for k, v in settings.items() if k != "poll_seconds"}})
    write_atomic(path, json.dumps(cfg, indent=2))


def cmd_setup(args):
    path = config_path(args.config)
    if not args.seat:
        wizard(path)
        return
    team = team_from_specs(args.seat)  # no questions: the seats come from the flags
    try:
        core.check_team(team)
    except ValueError as e:
        raise SystemExit(str(e))
    check_models(team)
    settings = core.settings_from(core.load_config(path))
    if args.max_turns:
        settings["max_turns"] = args.max_turns
    if args.check is not None:
        settings["check_command"] = args.check or None
    save_team(path, team, settings)
    if args.json:
        emit({"config": str(path), "seats": team, "settings": settings})
    else:
        print_team(team, settings)
        print(green(f"Saved to {path}"))


def graph_base(ref, base=None):
    """The folder a graph's knowledge base is read from: --base, else the graph file's folder, else here."""
    if base:
        return Path(base).resolve()
    return Path(ref).resolve().parent if Path(ref).is_file() else Path.cwd()


def load_graph_arg(ref, notes=None):
    """--graph: a graph file, or the name of a built-in graph."""
    try:
        if Path(ref).is_file() or ref.endswith(".json"):
            return graph.load_graph(ref)
        return load_built_in(ref, notes)
    except ValueError as e:
        raise SystemExit(str(e))


def load_built_in(ref, notes=None):
    """A template, or a ready-made team with the models this computer can use (NAME, or NAME:saver for a lower cost).
    What had to be replaced is added to notes."""
    name, level = presets.split_ref(ref)
    if name:
        g, replaced = presets.load(name, level, presets.Computer())
        if notes is not None:
            notes += replaced
        return g
    try:
        return graph.load_template(ref)
    except ValueError as e:
        raise ValueError(f"{e}; or a team: {', '.join(presets.names())}")


def print_who(g):
    for a in presets.who(g):
        effort = f", {a['effort']} effort" if a["effort"] else ""
        print(f"  {bold(format(a['id'], '<20'))} {a['job']:<34} {dim(a['provider'] + ': ' + a['label'] + effort)}")


def cmd_new_graph(args, watch_after):
    if args.seat or args.to or args.check:
        raise SystemExit("--seat, --to and --check do not apply to a graph run: the graph sets who works, "
                         "who starts and what is checked")
    replaced = []
    g = load_graph_arg(args.graph, replaced)
    if not getattr(args, "json", False):
        for note in replaced:
            print(yellow(f"note: {note}"), file=sys.stderr)
    notes = replaced + check_models([n for n in g.get("nodes") or [] if isinstance(n, dict) and n.get("type") == "agent"], "agent",
                         quiet=getattr(args, "json", False))
    settings = {"max_turns": args.max_turns} if args.max_turns else {}
    workspace = "." if args.here else args.workspace
    try:
        run_dir = graph.create_graph_run(args.goal, g, settings, name=args.name, workspace=workspace,
                                         base=graph_base(args.graph))
    except ValueError as e:
        raise SystemExit(f"this graph cannot run: {e}")
    if getattr(args, "json", False):
        emit(dict(run_info(run_dir), notes=notes))
        return
    print(bold(f"Graph for this run: {g.get('name') or args.graph}"))
    print(graph.describe(g))
    print(f"created {run_dir}")
    if workspace:
        print(yellow(f"the agents work in {core.workspace_of(run_dir, read_json(run_dir / 'run.json'))} "
                     "and change files there without asking (parallel branches work in copies)"))
    print()
    if watch_after:
        watch_run(run_dir)
    else:
        print(f"start it with:  legion watch {run_dir.name}")


def watch_run(run_dir):
    if (read_json(run_dir / "run.json", {}) or {}).get("kind") == "graph":
        if graph.watch(run_dir) == "finished":
            offer_tool_cleanup(run_dir)
    else:
        core.watch(run_dir)


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def offer_tool_cleanup(run_dir):
    """The run is finished: ask before deleting the tools it downloaded."""
    held = tools.size(run_dir)
    if not held:
        return
    if not interactive():
        print(f"The tools downloaded for this run take {tools.human_size(held)}. "
              f"Delete them with: legion tools clean {run_dir.name}")
        return
    if confirm(f"Delete the tools downloaded for this run ({tools.human_size(held)})?"):
        print(green(f"deleted, {tools.human_size(tools.clean(run_dir))} freed"))
    else:
        print(f"kept. Delete them later with: legion tools clean {run_dir.name}")


def confirm(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def runs_with_tools():
    out = []
    for run_dir in core.list_runs():
        held = tools.size(run_dir)
        if held:
            meta = read_json(run_dir / "run.json", {}) or {}
            names = [i.get("name") for i in (meta.get("tools") or {}).values()
                     if (tools.tools_dir(run_dir) / i.get("folder", "")).is_dir()]
            out.append({"id": run_dir.name, "path": str(run_dir), "goal": meta.get("goal", ""), "bytes": held,
                        "size": tools.human_size(held), "finished": bool(core.load_state(run_dir).get("finished")),
                        "tools": names})
    return out


def cmd_tools(args):
    if args.tools_command != "clean":
        items = runs_with_tools()
        if args.json:
            emit(items)
            return
        if not items:
            print("No run holds downloaded tools.")
            return
        for it in items:
            state = green("finished") if it["finished"] else yellow("not finished")
            print(f"  {bold(it['id'])}  {it['size']}  {state}")
            print(f"    {', '.join(it['tools'])}")
        total = sum(it["bytes"] for it in items)
        print(dim(f"\n{tools.human_size(total)} in all. Delete a run's tools: legion tools clean RUN "
                  "(or --finished for every finished run)"))
        return
    if args.finished:
        targets = [Path(it["path"]) for it in runs_with_tools() if it["finished"]]
    elif args.run:
        targets = [core.find_run(args.run)]
    else:
        raise SystemExit("say which run (legion tools clean RUN), or use --finished for every finished run")
    targets = [t for t in targets if tools.size(t)]
    if not targets:
        if args.json:
            emit({"deleted": [], "freed": 0})
        else:
            print("Nothing to delete.")
        return
    held = sum(tools.size(t) for t in targets)
    what = targets[0].name if len(targets) == 1 else f"{len(targets)} runs"
    if not args.yes:
        if not interactive():
            raise SystemExit(f"this deletes the downloaded tools of {what} ({tools.human_size(held)}); add --yes to confirm")
        if not confirm(f"Delete the downloaded tools of {what} ({tools.human_size(held)})?"):
            print("kept")
            return
    freed = sum(tools.clean(t) for t in targets)
    if args.json:
        emit({"deleted": [t.name for t in targets], "freed": freed})
    else:
        print(green(f"deleted the tools of {what}, {tools.human_size(freed)} freed"))


def cmd_graph(args):
    if args.graph_command == "templates":
        teams, items = [presets.summary(n) for n in presets.names()], graph.list_templates()
        if args.json:
            emit([{**t, "team": True} for t in teams] + [{"name": n, "description": d, "team": False} for n, d in items])
            return
        print("Ready-made teams (add :saver to a name for models that cost less)")
        for t in teams:
            print(f"  {bold(format(t['name'], '<20'))} {t['description']}")
            print(dim(f"  {'':<20} {len(t['agents'])} agents: {', '.join(a['id'] for a in t['agents'])}"))
        print("\nPatterns to build on")
        for name, desc in items:
            print(f"  {bold(f'{name:<20}')} {desc}")
        print(dim("\nMake one into a file you can edit:  legion graph new software-team -o my.legion.json"))
    elif args.graph_command == "new":
        notes = []
        try:
            g = load_built_in(args.template, notes)
        except ValueError as e:
            raise SystemExit(str(e))
        out = Path(args.output or f"{args.template.partition(':')[0]}.legion.json")
        if out.exists() and not args.force:
            raise SystemExit(f"{out} already exists (add --force to replace it)")
        write_atomic(out, json.dumps(g, indent=2, ensure_ascii=False) + "\n")
        show_level(args, g, out, notes, f"wrote {out}. Edit it, or open it in VS Code, then:  legion start \"goal\" --graph {out}")
    elif args.graph_command == "level":
        path, notes = Path(args.file), []
        try:
            g = graph.load_graph(path)
            notes = presets.assign(g, args.level, presets.Computer())
        except ValueError as e:
            raise SystemExit(str(e))
        write_atomic(path, json.dumps(g, indent=2, ensure_ascii=False) + "\n")
        show_level(args, g, path, notes, f"changed {path}: {presets.models()['levels'][args.level].lower()}")
    elif args.graph_command == "share":
        cmd_share(args)
    elif args.graph_command == "open":
        cmd_open_shared(args)
    elif args.graph_command == "shared":
        try:
            items = share.list_shared(args.user)
        except share.ShareError as e:
            raise SystemExit(str(e))
        if args.json:
            emit(items)
            return
        if not items:
            print("No shared graphs" + (f" from {args.user}." if args.user else " yet. Share one: legion graph share FILE"))
            return
        for it in items:
            seen = "public" if it["public"] else "link only"
            print(f"  {bold(it['title'][:60]):<60}  {dim(seen + ', by ' + (it['owner'] or '?'))}\n    {it['url']}")
        print(dim("\nOpen one:  legion graph open LINK"))
    elif args.graph_command in ("check", "show"):
        g = load_graph_arg(args.file)
        errors, warnings = graph.problems(g, graph_base(args.file, args.base))
        if args.json:
            emit({"errors": errors, "warnings": warnings})
            return
        if args.graph_command == "show" and not errors:
            print(graph.describe(g))
        for e in errors:
            print(red(f"error: {e}"))
        for w in warnings:
            print(yellow(f"warning: {w}"))
        if not errors and not warnings:
            print(green("the graph is fine"))
        if errors:
            raise SystemExit(1)


def show_level(args, g, path, notes, text):
    """What graph new and graph level report: the file, and for a ready-made team who uses which model."""
    if args.json:
        emit({"path": str(path), "level": g.get("level"), "agents": presets.who(g), "notes": notes})
        return
    print(text)
    if g.get("level"):
        print_who(g)
    for note in notes:
        print(yellow(f"note: {note}"))


def cmd_share(args):
    path = Path(args.file)
    if not path.is_file():
        raise SystemExit(f"no graph file at {path}")
    seen = "public: anyone can find it on your GitHub profile" if args.public else \
        "secret: only people with the link can open it"
    if not args.yes:
        if not interactive():
            raise SystemExit("sharing publishes the graph to GitHub; add --yes to confirm")
        st = share.login_status()
        if not st.get("signed_in"):
            raise SystemExit("sign in to GitHub first: legion auth login github")
        if not confirm(f"Share {path.name} as a gist on GitHub account {st.get('login')} ({seen})?"):
            print("not shared")
            return
    try:
        info = share.share(path, public=args.public)
    except share.ShareError as e:
        raise SystemExit(str(e))
    if args.json:
        emit(info)
        return
    print(green(("Updated" if info["updated"] else "Shared") + f" {info['name']}: ") + info["url"])
    if info.get("note"):
        print(yellow(info["note"]))
    print(dim(f"Others open it with:  legion graph open {info['url']}"))


def cmd_open_shared(args):
    try:
        info = share.open_shared(args.link, args.output, keep_settings=args.keep_settings, force=args.force)
    except share.ShareError as e:
        raise SystemExit(str(e))
    if args.json:
        emit(info)
        return
    print(green(f"Saved {info.get('name') or 'the graph'} to {info['path']}") + dim(f"  (shared by {info.get('owner') or '?'})"))
    if info["removed"]:
        print(yellow("Removed settings that could run other programs or send your keys elsewhere:"))
        for r in info["removed"]:
            print(f"  {r['node']}: {r['setting']} = {json.dumps(r['value'])[:80]}")
        print(dim("  (open it again with --keep-settings to keep them)"))
    if not any(r["setting"] == "access" for r in info["risky"]):
        print("Its agents have basic access: files and a few commands, and none of your connectors or service keys. "
              "You can give one more in the graph editor, once you have read its task.")
    if info["commands"]:
        print(yellow("It runs these commands in your project folder:"))
        for c in info["commands"]:
            print(f"  {c['node']}: {c['command']}")
    if info["tools"]:
        print(yellow("Its agents download these tools from GitHub:"))
        for t in info["tools"]:
            print(f"  {t['node']}: {t['link']}")
    if info["api_key"]:
        print(yellow(f"These agents use an API key, paid per use: {', '.join(info['api_key'])}"))
    if info["knowledge"]:
        print(yellow("Its knowledge base reads these files; put your own copies next to the graph file:"))
        for k in info["knowledge"]:
            print(f"  {k['node']}: {k['file']}")
    for e in info["errors"]:
        print(red(f"error: {e}"))
    print(dim(f"Read the agents' tasks before you run it:  legion graph show {info['path']}"))


def cmd_choose(args):
    run_dir = core.find_run(args.run)
    wait = graph.waiting_choice(run_dir)
    if not wait:
        raise SystemExit(f"{run_dir.name} is not waiting for a choice")
    if not 1 <= args.number <= len(wait["options"]):
        raise SystemExit(f"choose a number from 1 to {len(wait['options'])}")
    option = wait["options"][args.number - 1]
    rec = core.Chat(run_dir).append(HUMAN, "orchestrator", "continue",
                                    f"Keep result {args.number}, from {option['from']}.", choice=args.number,
                                    node=wait["node"])
    print(f"#{rec['id']} kept result {args.number} (from {option['from']}). The watcher applies it"
          + ("" if args.quiet else "; start it with `legion watch` if it is not running."))


def cmd_answer_ask(args, allow):
    """Answer an agent that asked to have commands run: they are run in its folder by the watcher, or not at all."""
    run_dir = core.find_run(args.run)
    asks = core.pending_asks(run_dir)
    if args.id is not None:
        asks = [m for m in asks if m["id"] == args.id]
    if not asks:
        which = f"message #{args.id}" if args.id is not None else "anything"
        raise SystemExit(f"{run_dir.name} is not waiting for you to allow {which}")
    ask = asks[0]
    lines = ask["ask"]
    if allow:
        text = "Yes, run it." + (" You may run it again without asking for the rest of this run." if args.always else "")
    else:
        text = ("No, do not run it. Finish your task without it, and say in your reply what should be run and by "
                "whom.")
    rec = core.Chat(run_dir).append(HUMAN, ask["from"], "continue", text,
                                    permission={"ask": ask["id"], "run": allow, "always": bool(allow and args.always)})
    what = "; ".join(lines)
    if args.quiet:
        return
    print(f"#{rec['id']} " + (f"allowed: {what}. The watcher runs it in {ask['from']}'s folder and gives "
                              f"{ask['from']} the output" if allow else f"not allowed: {what}. {ask['from']} is told"))
    print("Start the watcher with `legion watch` if it is not running.")


def cmd_new(args, watch_after):
    if getattr(args, "graph", None):
        return cmd_new_graph(args, watch_after)
    team, settings = load_team(args)
    notes = check_models(team, quiet=getattr(args, "json", False))
    workspace = "." if args.here else args.workspace
    try:
        run_dir = core.create_run(args.goal, team, settings, start=args.to, check=args.check, name=args.name,
                                  workspace=workspace)
    except ValueError as e:
        raise SystemExit(str(e))
    if getattr(args, "json", False):
        emit(dict(run_info(run_dir), notes=notes))
        return
    print_team(team, dict(settings, check_command=args.check or settings.get("check_command")), "Team for this run")
    print(f"created {run_dir}")
    if workspace:
        print(yellow(f"the agents work in {core.workspace_of(run_dir, read_json(run_dir / 'run.json'))} "
                     "and change files there without asking"))
    print()
    if watch_after:
        core.watch(run_dir)
    else:
        print(f"start it with:  legion watch {run_dir.name}")


def cmd_providers(args):
    if args.json:
        status = providers.detect_all()
        emit({k: dict({"state": st, "detail": detail, "label": providers.PROVIDERS[k]["label"],
                       "setup": providers.PROVIDERS[k]["setup"]}, **default_info(k)) for k, (st, detail) in status.items()})
        return
    print("Checking providers …")
    status = providers.detect_all()
    print_providers(status)
    missing = [(k, providers.PROVIDERS[k]["setup"]) for k, (s, _) in status.items() if s not in ("ready", "manual")]
    if missing:
        print(bold("\nTo set up the others:"))
        for k, how in missing:
            print(f"  {k:<18} {how}")
    print(dim("\nModels for one provider:  legion models <provider>"))


def cmd_models(args):
    try:
        provider = providers.canonical(args.provider)
    except ValueError as e:
        raise SystemExit(str(e))
    models = providers.list_models(provider, show_all=args.all)
    if args.json:
        emit([{"id": mid, "description": desc} for mid, desc in models])
        return
    if not models:
        print(f"No model list for {provider}." + (" Is it installed and ready? See: legion providers"
                                                   if provider != "openai-compatible" else ""))
        return
    for mid, desc in models:
        print(f"  {mid:<50} {dim(desc)}")
    if provider in ("claude", "codex", "gemini", "copilot"):
        known = default_text(provider)
        print(dim(f"\nLeave the model out to use {provider}'s own default" + (f" (now {known})." if known else ".")))
    if provider == "copilot":
        print(dim("Your plan's models: run  copilot  and type /model."))
    print(dim(f"Use one:  --seat {provider}:<model>@builder"))


def cmd_team(args):
    path = config_path(args.config)
    cfg = core.load_config(path)
    if args.json:
        emit({"config": str(path), "seats": (cfg or {}).get("seats") or [], "settings": core.settings_from(cfg)})
        return
    if not cfg or not cfg.get("seats"):
        print(f"No team saved at {path}. Run: legion setup")
        return
    print_team(cfg["seats"], core.settings_from(cfg), f"Team ({path})")


def cmd_runs(args):
    runs = core.list_runs()
    runs = runs[len(runs) - max(args.last, 0):]  # the newest N ([-0:] would be all of them)
    if args.json:
        emit([run_info(d) for d in reversed(runs)])
        return
    if not runs:
        print(f"No runs yet in {home() / 'runs'}")
        return
    for d in runs:
        info = run_info(d)
        status = green(f"{'finished':<9}") if info["finished"] else yellow(f"{'open':<9}")
        names = ",".join(s["name"] for s in info["team"]) or "?"
        print(f"  {d.name:<52} {status} {info['turns']:>3} turns  {dim(names)}")


def cmd_say(args):
    run_dir = core.find_run(args.run)
    meta = read_json(run_dir / "run.json", {}) or {}
    team_names = [s["name"] for s in meta.get("team", [])]
    chat = core.Chat(run_dir)
    msgs = chat.read()
    to = (args.to or "").lower()
    stuck = [w["node"] for w in (core.load_state(run_dir).get("waiting") or []) if w.get("kind") == "stuck"]
    if not to and stuck:
        to = stuck[0]
    if not to:  # default: the last agent who spoke
        agents = [m["from"] for m in msgs if m["from"] in team_names]
        to = agents[-1] if agents else (team_names[0] if team_names else "")
    if team_names and to not in team_names:
        raise SystemExit(f"--to {to!r} is not on this run's team {team_names}")
    rec = chat.append(HUMAN, to, "continue", args.text)
    print(f"#{rec['id']} human -> {rec['to']} added to {run_dir.name}")


def cmd_show(args):
    run_dir = core.find_run(args.run)
    for m in core.Chat(run_dir).read():
        sender = "orchestrator" if m["from"] == SYSTEM else m["from"]
        sender += f" ({providers.model_label(m['model'])})" if m.get("model") else ""
        to = ", ".join(m["to"]) if isinstance(m["to"], list) else m["to"]
        extra = (f" [{m['outcome']}]" if m.get("outcome") else "") + (f" (branch {m['branch']})" if m.get("branch") else "")
        print(f"\n{bold('#' + str(m['id']))} {sender} -> {to} [{m['status']}]{extra} {dim(m.get('ts', ''))}")
        body = m["content"] or ""
        print(body if args.full or len(body) <= 1500 else body[:1500] + "\n…(cut; use --full)")
    state = core.load_state(run_dir)
    print(dim(f"\n-- {run_dir.name}: {state['turns']} agent turns, "
              f"{'finished' if state.get('finished') else 'not finished'}"))


# ---------------------------------------------------------------- signing in

def auth_status():
    status = providers.detect_all()
    keys = {k["name"]: k for k in keystore.status()}
    out = {"store": keystore.backend_text(), "providers": {}, "keys": list(keys.values()),
           "github": share.login_status()}
    for p in ("claude", "codex", "gemini"):
        key_name = providers.AGENT_KEYS[providers.PROVIDERS[p]["kind"]][0]
        out["providers"][p] = {"subscription": status[p][0], "detail": status[p][1], "key": key_name,
                               "key_set": keys[key_name]["set"], "key_where": keys[key_name]["where"]}
    out["providers"]["openrouter"] = {"key": "openrouter", "key_set": keys["openrouter"]["set"],
                                      "key_where": keys["openrouter"]["where"], "detail": status["openrouter"][1]}
    out["services"] = keystore.service_status()
    return out


def print_services(services):
    print(bold("Services agents can use") + dim("   (each agent gets only the keys you give it)"))
    for s in [s for s in services if s["set"]]:
        state = green("saved") if s["stored"] else green("set") + dim(f" ({s['where']})")
        print(f"  {s['name']:<12} {state:<30} {dim(', '.join(s['vars']))}")
    rest = [s["name"] for s in services if not s["set"]]
    if rest:
        print(dim(f"  not saved: {', '.join(rest)}"))
    print(dim("  Any other service: legion auth set NAME --env ITS_API_KEY"))


def save_service_key(args):
    """legion auth set runpod, or: legion auth set NAME --env VAR [VAR ...]. Asks for each variable, or reads them from
    stdin, one line each, in order."""
    names = args.env or keystore.services()[args.name]
    err = keystore.vars_error(names)
    if err:
        raise SystemExit(err)
    info = keystore.SERVICES.get(args.name, {})
    if args.stdin:
        values = sys.stdin.read().split()
    elif interactive():
        if info.get("url"):
            print(dim(f"Create one at {info['url']}"))
        values = [read_secret(f"{var} (input hidden): ") for var in names]
    else:
        raise SystemExit("no terminal to type the key into; pipe it in with --stdin")
    if len(values) != len(names) or not all(values):
        raise SystemExit(f"nothing saved: {args.name} needs {len(names)} value{'s' if len(names) > 1 else ''}, "
                         f"for {', '.join(names)}")
    try:
        where = keystore.save_service(args.name, dict(zip(names, values)))
    except keystore.KeyStoreError as e:
        raise SystemExit(str(e))
    also = [v for v in names if keystore.env_value(v)]
    warning = f"note: {', '.join(also)} is also set in your environment, and that is used before the saved key" if also else None
    if args.json:
        emit({"name": args.name, "saved": True, "where": where, "warning": warning, "vars": names})
        return
    print(green(f"Saved the {args.name} key in {where}."))
    print(dim(f"Give it to an agent: tick it under Service keys in the graph editor, or add \"service_keys\": [\"{args.name}\"]."))
    if warning:
        print(yellow(warning))


def cmd_auth(args):
    action = args.auth_command or "status"
    if action == "keys":
        keys = [dict(k, stored=bool(k["set"] and keystore.stored(k["name"]))) for k in keystore.status()]
        if args.json:
            emit({"store": keystore.backend_text(), "keys": keys, "services": keystore.service_status()})
            return
        for k in keys:
            state = (green("saved") if k["stored"] else green("set") + dim(f" ({k['where']})")) if k["set"] else dim("not saved")
            print(f"  {k['name']:<12} {state:<30} {dim(k['label'])}")
        print()
        print_services(keystore.service_status())
        print(dim(f"\nSaved keys are kept in {keystore.backend_text()}."))
        return
    if action == "status":
        if not args.json:
            print("Checking sign-ins …")
        st = auth_status()
        if args.json:
            emit(st)
            return
        print(bold("Model providers") + dim("   (subscription = your plan; API key = paid per use)"))
        for p, v in st["providers"].items():
            key = (f"API key ({v['key']}): " + (green("saved") + dim(f" in {v['key_where']}") if v["key_set"]
                                                else dim("not saved")))
            if "subscription" in v:
                print(f"  {p:<11} subscription: {state_label(v['subscription'])} {key}")
            else:
                print(f"  {p:<11} {key}")
        others = [k for k in st["keys"] if k["name"] not in keystore.KNOWN and k["set"]]
        if others:
            print(f"  {'other keys':<11} " + ", ".join(k["name"] for k in others))
        print()
        print_services(st["services"])
        gh = st["github"]
        print(bold("\nGitHub") + dim("   (for sharing graphs)"))
        if gh.get("signed_in"):
            extra = "" if gh.get("can_share") else yellow("  (this sign-in cannot create gists: legion auth login github)")
            print(f"  signed in as {bold(gh.get('login') or '?')} {dim('through ' + gh['where'])}{extra}")
        else:
            print("  not signed in" + (f" ({gh['error']})" if gh.get("error") else "") + dim("   sign in: legion auth login github"))
        print(dim(f"\nKeys are kept in {st['store']}, never in config or graph files."))
        print(dim("Save one:  legion auth set anthropic|openai|gemini|openrouter|runpod|modal|vultr|...|NAME"))
        return
    if action == "set":
        err = keystore.name_error(args.name)
        if err:
            raise SystemExit(err)
        if args.env or args.name in keystore.services():
            save_service_key(args)
            return
        if args.stdin:
            value = sys.stdin.read().strip()
        elif interactive():
            info = keystore.KNOWN.get(args.name, {})
            if info.get("url"):
                print(dim(f"Create one at {info['url']}"))
            value = read_secret(f"Paste the {args.name} key (input hidden): ")
        else:
            raise SystemExit("no terminal to type the key into; pipe it in with --stdin")
        if not value:
            raise SystemExit("no key was given; nothing saved")
        try:
            where = keystore.save(args.name, value)
        except keystore.KeyStoreError as e:
            raise SystemExit(str(e))
        warning = keystore.prefix_warning(args.name, value)
        env = [v for v in (keystore.KNOWN.get(args.name) or {}).get("env", []) if keystore.env_value(v)]
        if env:
            warning = ((warning + "; ") if warning else "") + (f"note: {env[0]} is also set, and it is used "
                                                                f"before the saved key")
        if args.json:
            emit({"name": args.name, "saved": True, "where": where, "warning": warning})
            return
        print(green(f"Saved the {args.name} key in {where}."))
        if warning:
            print(yellow(warning))
        return
    if action == "remove":
        err = keystore.name_error(args.name)
        if err:
            raise SystemExit(err)
        if not args.yes:
            if not interactive():
                raise SystemExit("removing a key needs your OK: add --yes")
            if not confirm(f"Remove the saved {args.name} key?"):
                print("kept")
                return
        removed = (keystore.remove_service if args.name in keystore.services() else keystore.remove)(args.name)
        if args.json:
            emit({"name": args.name, "removed": removed})
            return
        print(green(f"Removed the {args.name} key.") if removed else f"No {args.name} key was saved.")
        return
    if args.service != "github":
        raise SystemExit("only GitHub is signed in to this way; for model providers see: legion auth")
    if action == "login":
        github_login(args)
    elif action == "logout":
        if not keystore.stored("github"):
            print("Legion of Agents has no GitHub sign-in saved.")
        elif args.yes or (interactive() and confirm("Forget the saved GitHub sign-in?")):
            keystore.remove("github")
            print(green("Forgot the saved GitHub sign-in."))
        elif not interactive():
            raise SystemExit("forgetting the sign-in needs your OK: add --yes")
        else:
            print("kept")
            return
        _, where = share.token()
        if where:
            print(dim(f"Legion of Agents still signs in through {where}; sign out there if you want to stop that."))


def github_login(args):
    st = share.login_status()
    if st.get("signed_in") and st.get("can_share"):
        print(green(f"Signed in to GitHub as {st.get('login')}") + dim(f" (through {st['where']}). Nothing to do."))
        return
    if st.get("signed_in") and st.get("where", "").startswith("the GitHub CLI"):
        print(yellow("Your GitHub CLI sign-in cannot create gists. Allow it with:  gh auth refresh -s gist"))
        print(dim("Or paste a token below instead."))
    if not interactive():
        raise SystemExit("signing in needs a terminal; or pipe a token in with:  legion auth set github --stdin")
    print("Legion of Agents needs a GitHub token that can only create gists (that is how graphs are shared).")
    print(f"Create one here (choose an expiry; the only box to tick is \"gist\"):\n  {share.TOKEN_PAGE}")
    try:
        import webbrowser
        webbrowser.open(share.TOKEN_PAGE)
    except Exception:
        pass
    tok = read_secret("Paste the token (input hidden): ")
    if not tok:
        raise SystemExit("no token given; not signed in")
    try:
        me = share.whoami(tok)
    except share.ShareError as e:
        raise SystemExit(f"that token did not work: {e}")
    where = keystore.save("github", tok)
    print(green(f"Signed in to GitHub as {me['login']}.") + dim(f" The token is kept in {where}."))
    if not me["can_share"]:
        print(yellow("This token cannot create gists; make a new one with the \"gist\" box ticked."))


SEAT_HELP = "[NAME=]PROVIDER[+key][:MODEL][@ROLE]"


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="legion",
                                 description="Let Claude, Codex, Gemini and open models work together on one goal.")
    ap.add_argument("--version", action="version", version=f"legion {__version__}")
    sub = ap.add_subparsers(dest="command", metavar="command")
    sub.required = True

    def with_json(p):
        p.add_argument("--json", action="store_true", help="print JSON (for scripts and the VS Code extension)")
        return p

    p = with_json(sub.add_parser("setup", help="choose how many models work together and which LLM each one is"))
    p.add_argument("--config", help="where to save the team (default: ~/.legion/config.json)")
    p.add_argument("--seat", action="append", metavar=SEAT_HELP,
                   help="save these seats without asking any questions; repeat for each seat")
    p.add_argument("--max-turns", type=int)
    p.add_argument("--check", help="default check command for new runs")
    with_json(sub.add_parser("providers", help="which providers are installed and signed in, and how to set up the rest"))
    p = with_json(sub.add_parser("models", help="list the models one provider offers"))
    p.add_argument("provider", help=", ".join(providers.PROVIDERS))
    p.add_argument("--all", action="store_true", help="OpenRouter: include paid models")
    p = with_json(sub.add_parser("team", help="show the saved team"))
    p.add_argument("--config")
    for name in ("start", "new"):
        p = sub.add_parser(name, help="start a run and watch it" if name == "start" else "create a run without watching it")
        if name == "new":
            with_json(p)
        p.add_argument("goal")
        p.add_argument("--seat", action="append", metavar=SEAT_HELP,
                       help="a seat for this run only; repeat for each (e.g. --seat claude:opus@builder --seat codex@reviewer)")
        p.add_argument("--to", help="seat that takes the first turn (default: the first seat)")
        p.add_argument("--check", help="command that must pass in the shared folder before the run counts as done")
        p.add_argument("--max-turns", type=int, help="most agent turns before the run pauses for you")
        p.add_argument("--name", help="short name for the run folder")
        p.add_argument("--workspace", metavar="DIR",
                       help="work in this existing folder (the agents change its files) instead of a new empty one")
        p.add_argument("--here", action="store_true", help="work in the current folder (same as --workspace .)")
        p.add_argument("--graph", metavar="FILE",
                       help="run a graph instead of a team: a .legion.json file you drew, or a built-in name such as "
                            "software-team or software-team:saver (see: legion graph templates)")
        p.add_argument("--config")
    p = sub.add_parser("watch", help="run (or resume) the watcher for a run (default: newest)")
    p.add_argument("run", nargs="?")
    p = sub.add_parser("say", help="add your own message to a run")
    p.add_argument("text")
    p.add_argument("--to", help="seat to address (default: the last agent who spoke)")
    p.add_argument("--run", help="run id or folder (default: newest)")
    p = sub.add_parser("show", help="print a run's chat (default: newest)")
    p.add_argument("run", nargs="?")
    p.add_argument("--full", action="store_true")
    p = with_json(sub.add_parser("runs", help="list recent runs"))
    p.add_argument("--last", type=int, default=20)
    p = sub.add_parser("choose", help="keep one of the parallel results a graph run is waiting on")
    p.add_argument("number", type=int, help="the result's number, as the run lists them")
    p.add_argument("--run", help="run id or folder (default: newest)")
    p.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    for name, text in (("allow", "run the commands an agent asked for, in its folder, and give it the output"),
                       ("deny", "do not run the commands an agent asked for; it is told to go on without them")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--run", help="run id or folder (default: newest)")
        p.add_argument("--id", type=int, help="the asking message's number, if several agents are asking")
        if name == "allow":
            p.add_argument("--always", action="store_true",
                           help="run them again without asking whenever this agent asks for them in this run")
        p.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    p = with_json(sub.add_parser("tools", help="the GitHub tools runs downloaded, and deleting them"))
    tsub = p.add_subparsers(dest="tools_command", metavar="tools_command")
    q = with_json(tsub.add_parser("clean", help="delete a run's downloaded tools (asks first)"))
    q.add_argument("run", nargs="?", help="run id or folder")
    q.add_argument("--finished", action="store_true", help="every finished run")
    q.add_argument("--yes", action="store_true", help="do not ask")
    p = sub.add_parser("graph", help="graph templates, and checking a graph file")
    gsub = p.add_subparsers(dest="graph_command", metavar="graph_command")
    gsub.required = True
    with_json(gsub.add_parser("templates", help="list the built-in graphs"))
    q = with_json(gsub.add_parser("new", help="write a built-in graph to a file you can edit"))
    q.add_argument("template", metavar="NAME", help="a name from: legion graph templates. For a ready-made team, NAME:best (the "
                                                    "default) picks the best model for each job, NAME:saver cheaper ones")
    q.add_argument("-o", "--output", help="file to write (default: <template>.legion.json)")
    q.add_argument("--force", action="store_true", help="replace the file if it exists")
    q = with_json(gsub.add_parser("level", help="switch the models of a ready-made team: best results, or lower cost"))
    q.add_argument("file")
    q.add_argument("level", choices=presets.LEVELS)
    q = with_json(gsub.add_parser("share", help="share a graph file as a GitHub gist (asks first)"))
    q.add_argument("file")
    q.add_argument("--public", action="store_true", help="list it on your GitHub profile (default: only people with the link)")
    q.add_argument("--yes", action="store_true", help="do not ask first")
    q = with_json(gsub.add_parser("open", help="save a shared graph from its link, and show what it would run"))
    q.add_argument("link", help="a gist link")
    q.add_argument("-o", "--output", help="where to save it (default: NAME.legion.json here)")
    q.add_argument("--force", action="store_true", help="replace the file if it exists")
    q.add_argument("--keep-settings", action="store_true",
                   help="keep settings that change which programs run or where keys are sent")
    q = with_json(gsub.add_parser("shared", help="list shared graphs: yours, or a GitHub user's public ones"))
    q.add_argument("--user", help="a GitHub user name")
    for name, text in (("check", "check a graph file for problems"), ("show", "print a graph file as text")):
        q = with_json(gsub.add_parser(name, help=text))
        q.add_argument("file", help="a graph file, or a template name")
        q.add_argument("--base", metavar="DIR", help="read the knowledge base's files from DIR (default: the graph file's folder)")
    p = with_json(sub.add_parser("auth", help="sign-ins and API keys (kept in the system's password store)"))
    asub = p.add_subparsers(dest="auth_command", metavar="action")
    with_json(asub.add_parser("status", help="what is signed in and which keys are saved (the default)"))
    with_json(asub.add_parser("keys", help="only the API keys (quick: checks no sign-ins)"))
    q = with_json(asub.add_parser("set", help="save an API key (typed hidden, or piped in with --stdin)"))
    q.add_argument("name", help="a model provider (anthropic, openai, gemini, openrouter), github, a service agents use "
                                f"({', '.join(keystore.SERVICES)}), or a name of your own")
    q.add_argument("--env", nargs="+", metavar="VAR", help="for any other service: the environment variable(s) its tools "
                                                           "read the key from, such as ACME_API_KEY")
    q.add_argument("--stdin", action="store_true", help="read the key from stdin (a service with several: one per line)")
    q = with_json(asub.add_parser("remove", help="delete a saved key (asks first)"))
    q.add_argument("name")
    q.add_argument("--yes", action="store_true")
    q = asub.add_parser("login", help="sign in to GitHub, for sharing graphs")
    q.add_argument("service", choices=["github"])
    q = asub.add_parser("logout", help="forget the saved GitHub sign-in")
    q.add_argument("service", choices=["github"])
    q.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)

    if args.command == "setup":
        cmd_setup(args)
    elif args.command == "providers":
        cmd_providers(args)
    elif args.command == "models":
        cmd_models(args)
    elif args.command == "team":
        cmd_team(args)
    elif args.command in ("start", "new"):
        cmd_new(args, watch_after=args.command == "start")
    elif args.command == "watch":
        watch_run(core.find_run(args.run))
    elif args.command == "graph":
        cmd_graph(args)
    elif args.command == "choose":
        cmd_choose(args)
    elif args.command in ("allow", "deny"):
        cmd_answer_ask(args, args.command == "allow")
    elif args.command == "tools":
        cmd_tools(args)
    elif args.command == "auth":
        cmd_auth(args)
    elif args.command == "say":
        cmd_say(args)
    elif args.command == "show":
        cmd_show(args)
    elif args.command == "runs":
        cmd_runs(args)

"""Sharing graphs through GitHub gists. There is no Legion of Agents server: a shared graph is a gist in the user's own
GitHub account, and anyone with its link can open it.

Signing in to GitHub, in this order: LEGION_GITHUB_TOKEN, a token saved with `legion auth login github`,
then the GitHub CLI's own sign-in (gh), if it is installed. VS Code passes its built-in GitHub sign-in through
LEGION_GITHUB_TOKEN. The token needs only the "gist" permission.
"""
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import graph, keystore, providers
from .util import home, read_json, write_atomic

SUFFIX = ".legion.json"
MARK = "legion graph"
MAX_BYTES = 1 << 20
USER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
GIST_RE = re.compile(r"^(?:https?://)?(?:gist\.github\.com|gist\.githubusercontent\.com)/(?:[A-Za-z0-9-]+/)?"
                     r"(?P<id>[0-9a-f]{20,40})(?:[/#?].*)?$|^(?:https?://)?api\.github\.com/gists/(?P<api>[0-9a-f]{20,40})/?$|"
                     r"^(?P<bare>[0-9a-f]{20,40})$")
TOKEN_PAGE = keystore.KNOWN["github"]["url"]
# Seat settings that change which program runs, what it may do, or where requests and keys are sent. A graph
# opened from someone else loses them unless the user asks to keep them (after seeing them). Its agents get basic
# access either way, unless a kept setting says otherwise: full access would hand the author's instructions your MCP
# servers, connectors and web access.
RISKY_KEYS = ("exe", "extra_args", "access", "service_keys", *providers.LIMIT_KEYS, "host", "base_url", "headers",
              "api_key_env", "key", "extra_body")


OUTSIDE_RE = re.compile(r"^(?:[A-Za-z]:|[\\/]|~)|(?:^|[\\/])\.\.(?:[\\/]|$)")


def shareable(g):
    """The copy of a graph that is uploaded. The knowledge base's files are not uploaded, only their names, and a
    path that leads outside the graph's folder becomes its bare file name, so no folder of yours is in the gist.
    Returns (copy, the file names)."""
    out, names = json.loads(json.dumps(g)), []
    for n in out.get("nodes") or []:
        if isinstance(n, dict) and n.get("type") == "knowledge" and isinstance(n.get("files"), list):
            n["files"] = [re.split(r"[\\/]", f.rstrip("\\/"))[-1] if isinstance(f, str) and OUTSIDE_RE.search(f) else f
                          for f in n["files"]]
            names += [f for f in n["files"] if isinstance(f, str)]
    return out, names


class ShareError(ValueError):
    pass


class NotFound(ShareError):
    pass


# ---------------------------------------------------------------- GitHub

def api_base():
    return (os.environ.get("LEGION_GITHUB_API") or "https://api.github.com").rstrip("/")


def gh_token():
    """The GitHub CLI's token, when gh is installed and signed in. Only for the real GitHub."""
    if os.environ.get("LEGION_GITHUB_API"):
        return None
    exe = shutil.which("gh")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "auth", "token", "--hostname", "github.com"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    tok = (p.stdout or "").strip()
    return tok if p.returncode == 0 and tok and not any(c.isspace() for c in tok) else None


def token():
    """(token, where it came from) or (None, None)."""
    value, where = keystore.get("github")
    if value:
        return value, where
    tok = gh_token()
    if tok:
        return tok, "the GitHub CLI (gh)"
    return None, None


def request(method, path, body=None, tok=None, timeout=30):
    """(parsed reply, the token's scopes header or None). Every failure is a ShareError."""
    url = api_base() + path
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "legion"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    host = urllib.parse.urlparse(url).hostname or ""
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler({}))
              if host in ("127.0.0.1", "localhost", "::1") else urllib.request.build_opener())
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            scopes = r.headers.get("X-OAuth-Scopes")
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        if e.code == 401:
            raise ShareError("GitHub did not accept the sign-in (it may have expired). Sign in again: "
                             "legion auth login github")
        if e.code == 404:
            raise NotFound("GitHub has no such gist or user" + (f" ({message})" if message else ""))
        if e.code in (403, 429) and "rate limit" in message.lower():
            raise ShareError("GitHub's limit on requests was reached; sign in to GitHub, or wait an hour")
        if e.code == 403:
            raise ShareError("GitHub refused: the sign-in may not be allowed to create gists. Sign in again with "
                             "the gist permission: legion auth login github")
        raise ShareError(f"GitHub answered {e.code}" + (f": {message}" if message else ""))
    except urllib.error.URLError as e:
        raise ShareError(f"GitHub could not be reached ({e.reason})")
    except TimeoutError:
        raise ShareError("GitHub did not answer in time")
    try:
        return (json.loads(raw) if raw else None), scopes
    except ValueError:
        raise ShareError("GitHub answered with something that is not JSON")


def whoami(tok):
    data, scopes = request("GET", "/user", tok=tok)
    names = None if scopes is None else [s.strip() for s in scopes.split(",") if s.strip()]
    # Fine-grained tokens send no scopes header, so whether they can make gists shows only when one is made.
    return {"login": (data or {}).get("login"), "can_share": names is None or "gist" in names}


def login_status():
    tok, where = token()
    if not tok:
        return {"signed_in": False, "where": None}
    try:
        me = whoami(tok)
    except ShareError as e:
        return {"signed_in": False, "where": where, "error": str(e)}
    return {"signed_in": True, "where": where, **me}


# ---------------------------------------------------------------- graphs as gists

def gist_id(link):
    m = GIST_RE.match((link or "").strip())
    if not m:
        raise ShareError(f"{link!r} is not a gist link (like https://gist.github.com/someone/0123abcd...)")
    return m.group("id") or m.group("api") or m.group("bare")


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:60] or "graph"


def readme(g):
    lines = [f"# {g.get('name') or 'An legion graph'}", ""]
    if g.get("description"):
        lines += [g["description"], ""]
    lines += ["A graph for legion: which models work on a goal, and where each result goes.", "",
              "Open it with", "", "    legion graph open <the link of this page>", "",
              "or in VS Code with **Legion: Open a Shared Graph**.", "", "## The steps", "", "```",
              graph.describe(g), "```", ""]
    return "\n".join(lines)


def shared_index_path():
    return home() / "shared.json"


def share(path, public=False, tok=None):
    """Create a gist for a graph file, or update the one made for it before. Returns what happened."""
    path = Path(path).resolve()
    try:
        g = graph.load_graph(path)
    except ValueError as e:
        raise ShareError(str(e))
    errors, _ = graph.problems(g, path.parent)
    if errors:
        raise ShareError("fix the graph first: " + "; ".join(errors))
    g, kept_out = shareable(g)
    if not tok:
        tok, _ = token()
    if not tok:
        raise ShareError("sign in to GitHub first: legion auth login github")
    login = whoami(tok)["login"]
    name = g.get("name") or (path.name[:-len(SUFFIX)] if path.name.endswith(SUFFIX) else path.stem)
    fname = slug(name) + SUFFIX
    files = {fname: {"content": json.dumps(g, indent=2) + "\n"}, "README.md": {"content": readme(g)}}
    description = f"{MARK}: {name}" + (f" - {g['description']}" if g.get("description") else "")
    index = read_json(shared_index_path(), {}) or {}
    prev = index.get(str(path))
    data, updated = None, False
    if prev and prev.get("login") == login and bool(prev.get("public")) == bool(public):
        if prev.get("file") and prev["file"] != fname:
            files[prev["file"]] = None  # renamed: drop the old file from the gist
        try:
            data, _ = request("PATCH", f"/gists/{prev['id']}", {"description": description[:250], "files": files}, tok)
            updated = True
        except NotFound:
            data = None
            files.pop(prev.get("file"), None)
    if data is None:
        files = {k: v for k, v in files.items() if v is not None}
        try:
            data, _ = request("POST", "/gists", {"description": description[:250], "public": bool(public),
                                                 "files": files}, tok)
        except NotFound:  # what GitHub answers when the token may not create gists
            raise ShareError("GitHub would not create the gist: the sign-in lacks the gist permission. "
                             "Sign in again: legion auth login github")
    info = {"id": data["id"], "url": data.get("html_url"), "public": bool(public), "updated": updated,
            "file": fname, "owner": login, "name": name}
    index[str(path)] = dict({k: info[k] for k in ("id", "url", "public", "file")}, login=login)
    write_atomic(shared_index_path(), json.dumps(index, indent=2))
    notes = []
    if kept_out:
        notes.append(f"the knowledge base's files were not uploaded, only their names ({', '.join(kept_out)}): "
                     "whoever opens the graph puts their own copies next to it")
    if prev and not updated and bool(prev.get("public")) != bool(public):
        notes.append(f"GitHub cannot change whether a gist is public, so this is a new link; the old one "
                     f"({prev.get('url')}) still works until you delete it on GitHub")
    if notes:
        info["note"] = "; ".join(notes)
    return info


def fetch(link):
    """(graph, info) for a shared graph. Uses the GitHub sign-in when there is one (higher request limits)."""
    gid = gist_id(link)
    tok, _ = token()
    data, _ = request("GET", f"/gists/{gid}", tok=tok)
    files = (data or {}).get("files") or {}
    names = sorted(n for n in files if n.endswith(SUFFIX)) or sorted(n for n in files if n.endswith(".json"))
    if not names:
        raise ShareError("that gist holds no legion graph (no file ending in .legion.json)")
    f = files[names[0]]
    if f.get("truncated") or (f.get("size") or 0) > MAX_BYTES or f.get("content") is None:
        raise ShareError("that graph is too big to open (over 1 MB)")
    try:
        g = json.loads(f["content"])
    except ValueError as e:
        raise ShareError(f"that graph is not valid JSON: {e}")
    if not isinstance(g, dict) or not isinstance(g.get("nodes"), list) or not isinstance(g.get("edges"), list):
        raise ShareError("that file is not an legion graph (it has no nodes and edges)")
    info = {"id": gid, "url": data.get("html_url"), "owner": (data.get("owner") or {}).get("login"),
            "description": data.get("description") or "", "updated": data.get("updated_at"), "file": names[0],
            "public": bool(data.get("public"))}
    return g, info


def strip_risky(g):
    """Remove seat settings that change programs, permissions, or where data and keys go. Returns what went."""
    removed = []
    for n in g.get("nodes") or []:
        if not isinstance(n, dict) or n.get("type") != "agent":
            continue
        for k in RISKY_KEYS:
            if k in n:
                removed.append({"node": n.get("id"), "setting": k, "value": n.pop(k)})
    return removed


def limit_access(g):
    """Basic access for every agent of a graph from someone else that does not say how much it may use."""
    for n in g.get("nodes") or []:
        if isinstance(n, dict) and n.get("type") == "agent" and "access" not in n:
            try:
                if providers.PROVIDERS[providers.canonical(n.get("provider"))]["kind"] in providers.NO_TOOL_KINDS:
                    continue
            except ValueError:
                pass  # an unknown provider: reported when the graph is checked
            n["access"] = "basic"


def review(g):
    """What a graph from someone else would do on this computer, for the user to read before running it."""
    out = {"commands": [], "tools": [], "api_key": [], "risky": [], "knowledge": []}
    for n in g.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        if n.get("type") == "knowledge":
            out["knowledge"] += [{"node": n.get("id"), "file": f} for f in n.get("files") or [] if isinstance(f, str)]
        if n.get("type") == "check" and n.get("command"):
            out["commands"].append({"node": n.get("id"), "command": n["command"]})
        if n.get("type") == "agent":
            out["tools"] += [{"node": n.get("id"), "link": t} for t in n.get("tools") or []]
            if n.get("auth") == "api-key" or n.get("provider") in ("openrouter", "openai-compatible"):
                out["api_key"].append(n.get("id"))
            out["risky"] += [{"node": n.get("id"), "setting": k, "value": n[k]} for k in RISKY_KEYS
                             if k in n and (k, n[k]) != ("access", "basic")]
    return out


def open_shared(link, output=None, keep_settings=False, force=False, folder=None):
    g, info = fetch(link)
    removed = [] if keep_settings else strip_risky(g)
    limit_access(g)
    out = Path(output) if output else Path(folder or Path.cwd()) / (slug(g.get("name") or info["id"]) + SUFFIX)
    if out.exists() and not force:
        raise ShareError(f"{out} already exists; choose another file with -o, or add --force to replace it")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, json.dumps(g, indent=2) + "\n")
    errors, warnings = graph.problems(g, out.parent)
    return {"path": str(out), **info, "name": g.get("name"), "removed": removed, **review(g),
            "errors": errors, "warnings": warnings}


def list_shared(user=None):
    """Graphs shared as gists: a user's public ones, or (signed in, no user) your own, secret ones too."""
    if user:
        if not USER_RE.match(user):
            raise ShareError(f"{user!r} is not a GitHub user name")
        tok, _ = token()
        data, _ = request("GET", f"/users/{user}/gists?per_page=100", tok=tok)
    else:
        tok, _ = token()
        if not tok:
            raise ShareError("sign in to GitHub to list your shared graphs (legion auth login github), "
                             "or name a user with --user")
        data, _ = request("GET", "/gists?per_page=100", tok=tok)
    out = []
    for gist in data or []:
        names = sorted(n for n in (gist.get("files") or {}) if n.endswith(SUFFIX))
        if not names:
            continue
        desc = gist.get("description") or ""
        if desc.startswith(MARK + ": "):
            desc = desc[len(MARK) + 2:]
        out.append({"id": gist.get("id"), "url": gist.get("html_url"), "title": desc or names[0],
                    "public": bool(gist.get("public")), "owner": (gist.get("owner") or {}).get("login"),
                    "updated": gist.get("updated_at"), "file": names[0]})
    return out

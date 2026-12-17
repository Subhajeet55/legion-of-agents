"""Where Legion of Agents keeps API keys and the GitHub sign-in. Never in a config, graph or run file.

A key is looked up in this order:
1. its environment variable (for CI, and for people who already set one). On Windows that includes user
   variables saved with setx after this program started.
2. the system's password store: Windows Credential Manager (built in), or elsewhere the `keyring` package when
   it is installed (macOS Keychain, the Secret Service on Linux).
3. otherwise a file only you can read: <legion home>/keys.json.

Key values are never printed or logged. They reach only the one process that needs them, through its
environment, never its command line.

Two kinds of key are kept: the keys models are called with (KNOWN, and names of your own), and service keys, for the
cloud and web services agents use (SERVICES, and any other service, with the variables its tools read).
"""
import json
import os
import re

from .util import home, write_atomic

SERVICE = "legion"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
KNOWN = {
    "anthropic": {"env": ["ANTHROPIC_API_KEY"], "label": "Anthropic API key, for Claude seats that use a key",
                  "url": "https://console.anthropic.com/settings/keys", "prefix": "sk-ant-"},
    "openai": {"env": ["CODEX_API_KEY", "OPENAI_API_KEY"], "label": "OpenAI API key, for Codex seats that use a key",
               "url": "https://platform.openai.com/api-keys", "prefix": "sk-"},
    "gemini": {"env": ["GEMINI_API_KEY"], "label": "Gemini API key, for Gemini seats that use a key",
               "url": "https://aistudio.google.com/apikey", "prefix": "AIza"},
    "openrouter": {"env": ["OPENROUTER_API_KEY"], "label": "OpenRouter key, for OpenRouter seats",
                   "url": "https://openrouter.ai/keys", "prefix": "sk-or-"},
    "github": {"env": ["LEGION_GITHUB_TOKEN"], "label": "GitHub sign-in, for sharing graphs",
               "url": "https://github.com/settings/tokens/new?scopes=gist&description=legion", "prefix": None},
}
# Services agents may use, with the environment variables their own command-line tools and libraries read. Any other
# service works too: it is saved with a name and its variables (see save_service).
SERVICES = {
    "runpod": {"env": ["RUNPOD_API_KEY"], "label": "Runpod", "url": "https://console.runpod.io/user/settings"},
    "modal": {"env": ["MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"], "label": "Modal", "url": "https://modal.com/settings/tokens"},
    "vultr": {"env": ["VULTR_API_KEY"], "label": "Vultr", "url": "https://my.vultr.com/settings/#settingsapi"},
    "aws": {"env": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"], "label": "Amazon Web Services", "url": None},
    "digitalocean": {"env": ["DIGITALOCEAN_ACCESS_TOKEN"], "label": "DigitalOcean",
                     "url": "https://cloud.digitalocean.com/account/api/tokens"},
    "hetzner": {"env": ["HCLOUD_TOKEN"], "label": "Hetzner Cloud", "url": None},
    "cloudflare": {"env": ["CLOUDFLARE_API_TOKEN"], "label": "Cloudflare",
                   "url": "https://dash.cloudflare.com/profile/api-tokens"},
    "fly": {"env": ["FLY_API_TOKEN"], "label": "Fly.io", "url": None},
    "netlify": {"env": ["NETLIFY_AUTH_TOKEN"], "label": "Netlify", "url": None},
    "huggingface": {"env": ["HF_TOKEN"], "label": "Hugging Face", "url": "https://huggingface.co/settings/tokens"},
    "replicate": {"env": ["REPLICATE_API_TOKEN"], "label": "Replicate", "url": "https://replicate.com/account/api-tokens"},
    "wandb": {"env": ["WANDB_API_KEY"], "label": "Weights & Biases", "url": "https://wandb.ai/authorize"},
    "kaggle": {"env": ["KAGGLE_USERNAME", "KAGGLE_KEY"], "label": "Kaggle", "url": "https://www.kaggle.com/settings"},
}
VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{1,63}$")
# Variables that change how programs start or where they connect, not keys: a service may not set them.
NOT_KEY_VARS = {"PATH", "PATHEXT", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT",
                "COMSPEC", "SHELL", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "NODE_OPTIONS", "LD_PRELOAD",
                "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "BASH_ENV",
                "ENV", "GIT_SSH_COMMAND", "EDITOR"}
# Strings that look like a key or token, so they are refused in graph and config files.
SECRET_RE = re.compile(r"\b(sk-ant-[\w-]{10,}|sk-or-[\w-]{10,}|sk-proj-[\w-]{10,}|sk-[A-Za-z0-9]{20,}|AIza[\w-]{30,}|"
                       r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xai-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,})")


class KeyStoreError(ValueError):
    pass


def looks_secret(text):
    return isinstance(text, str) and bool(SECRET_RE.search(text))


def name_error(name):
    if not NAME_RE.match(name or ""):
        return f"{name!r} is not a key name: use up to 32 lowercase letters, digits, - and _"
    return None


def env_value(var):
    """An environment variable, including (on Windows) user variables saved after this program started."""
    value = os.environ.get(var)
    if not value and os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, var)
        except OSError:
            value = None
    return (value or "").strip() or None


# ---------------------------------------------------------------- the stores

def backend():
    """windows | keyring | file. LEGION_KEYSTORE=file forces the file (tests, or machines without a store)."""
    forced = os.environ.get("LEGION_KEYSTORE")
    if forced in ("file", "windows", "keyring"):
        return forced
    if os.name == "nt":
        return "windows"
    try:
        import keyring  # noqa: F401  (an optional package)
        return "keyring"
    except ImportError:
        return "file"


def backend_text(kind=None):
    kind = kind or backend()
    return {"windows": "Windows Credential Manager", "keyring": "the system password store (keyring)",
            "file": f"{file_path()} (readable only by you)"}[kind]


def file_path():
    return home() / "keys.json"


def _file_read():
    try:
        data = json.loads(file_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _file_write(data):
    path = file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():  # create it private before anything secret is in it
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
    write_atomic(path, json.dumps(data, indent=2))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    _CRED_TYPE_GENERIC, _CRED_PERSIST_LOCAL_MACHINE, _ERROR_NOT_FOUND = 1, 2, 1168

    def _advapi():
        lib = ctypes.WinDLL("advapi32", use_last_error=True)
        lib.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
        lib.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        lib.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        lib.CredFree.argtypes = [ctypes.c_void_p]
        return lib

    def win_get(target):
        lib = _advapi()
        ptr = ctypes.POINTER(_CREDENTIAL)()
        if not lib.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(ptr)):
            if ctypes.get_last_error() == _ERROR_NOT_FOUND:
                return None
            raise KeyStoreError(f"Windows Credential Manager could not be read (error {ctypes.get_last_error()})")
        try:
            cred = ptr.contents
            return ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize).decode("utf-8")
        finally:
            lib.CredFree(ptr)

    def win_set(target, user, value):
        blob = value.encode("utf-8")
        buf = ctypes.create_string_buffer(blob, len(blob))
        cred = _CREDENTIAL(Type=_CRED_TYPE_GENERIC, TargetName=target, UserName=user,
                           CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)),
                           Persist=_CRED_PERSIST_LOCAL_MACHINE, Comment="saved by Legion of Agents")
        if not _advapi().CredWriteW(ctypes.byref(cred), 0):
            raise KeyStoreError(f"Windows Credential Manager refused the key (error {ctypes.get_last_error()})")

    def win_delete(target):
        if _advapi().CredDeleteW(target, _CRED_TYPE_GENERIC, 0):
            return True
        if ctypes.get_last_error() == _ERROR_NOT_FOUND:
            return False
        raise KeyStoreError(f"Windows Credential Manager could not delete it (error {ctypes.get_last_error()})")


def _names_path():
    return home() / "key-names.json"


def _remember(name, saved):
    """Keep the list of saved key names (only names), so they can be listed on any store."""
    try:
        names = json.loads(_names_path().read_text(encoding="utf-8"))
        names = names if isinstance(names, list) else []
    except (OSError, ValueError):
        names = []
    names = [n for n in names if n != name] + ([name] if saved else [])
    _names_path().parent.mkdir(parents=True, exist_ok=True)
    write_atomic(_names_path(), json.dumps(sorted(names)))


def saved_names():
    try:
        names = json.loads(_names_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        names = []
    names = [n for n in names if isinstance(n, str)] if isinstance(names, list) else []
    if backend() == "file":
        names += list(_file_read())
    return sorted({n for n in names if not n.startswith("env:")})  # env:... holds a service key (see service_values)


def _target(name):
    return f"{SERVICE}:{name}"


def stored(name):
    """The key saved in the store (not the environment), or None."""
    kind = backend()
    if kind == "windows":
        return win_get(_target(name))
    if kind == "keyring":
        import keyring
        return keyring.get_password(SERVICE, name)
    return _file_read().get(name)


# ---------------------------------------------------------------- the interface

def get(name):
    """(value, where it came from) or (None, None)."""
    for var in (KNOWN.get(name) or {}).get("env", []):
        value = env_value(var)
        if value:
            return value, f"the environment variable {var}"
    value = stored(name)
    if value:
        return value, backend_text()
    return None, None


def save(name, value):
    err = name_error(name)
    if err:
        raise KeyStoreError(err)
    return _store(name, _checked(value))


def _checked(value):
    value = (value or "").strip()
    if not value:
        raise KeyStoreError("the key is empty")
    if any(c.isspace() for c in value):
        raise KeyStoreError("a key has no spaces or line breaks; paste only the key")
    return value


def _store(name, value):
    kind = backend()
    if kind == "windows":
        win_set(_target(name), name, value)
    elif kind == "keyring":
        import keyring
        keyring.set_password(SERVICE, name, value)
    else:
        data = _file_read()
        data[name] = value
        _file_write(data)
    _remember(name, True)
    return backend_text(kind)


def remove(name):
    """Delete a saved key. Returns True if one was saved."""
    kind = backend()
    _remember(name, False)
    if kind == "windows":
        return win_delete(_target(name))
    if kind == "keyring":
        import keyring
        try:
            keyring.delete_password(SERVICE, name)
            return True
        except Exception:  # keyring.errors.PasswordDeleteError
            return False
    data = _file_read()
    if name in data:
        del data[name]
        _file_write(data)
        return True
    return False


def status():
    """What is saved, without the values."""
    out = []
    names = list(KNOWN) + [n for n in saved_names() if n not in KNOWN]
    for name in names:
        value, where = get(name)
        info = KNOWN.get(name, {})
        out.append({"name": name, "label": info.get("label", "your own key"), "set": bool(value), "where": where,
                    "url": info.get("url"), "env": (info.get("env") or [None])[0]})
    return out


# ---------------------------------------------------------------- service keys

def _services_path():
    return home() / "services.json"


def _own_services():
    """Services the user added: {name: [variables]}. Only names; the values are in the store."""
    try:
        data = json.loads(_services_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {n: vs for n, vs in data.items() if NAME_RE.match(n) and isinstance(vs, list) and not vars_error(vs)}


def _write_own_services(own):
    _services_path().parent.mkdir(parents=True, exist_ok=True)
    write_atomic(_services_path(), json.dumps(own, indent=2, sort_keys=True))


def services():
    """{name: [the variables its key is passed in]}, for the services Legion knows and the user's own."""
    return {**_own_services(), **{n: list(s["env"]) for n, s in SERVICES.items()}}


def service_vars():
    """The variables (in capitals) that hold any service's key."""
    return {v.upper() for names in services().values() for v in names}


def vars_error(names):
    for v in names:
        if not isinstance(v, str) or not VAR_RE.match(v) or v.upper() in NOT_KEY_VARS:
            return f"{v!r} cannot hold a service key: use the variable name the service's tools read, such as VULTR_API_KEY"
        if v.upper() in {e for k in KNOWN.values() for e in k["env"]}:
            return f"{v} holds a model provider's key, which agents never get"
    return None if names else "a service needs at least one variable name, such as --env VULTR_API_KEY"


def service_values(name):
    """({variable: value}, [variables with no value], where the first value came from)"""
    found, missing, where = {}, [], None
    for var in services().get(name) or []:
        value, place = env_value(var), f"the environment variable {var}"
        if not value:
            value, place = stored(f"env:{var}"), backend_text()
        if value:
            found[var] = value
            where = where or place
        else:
            missing.append(var)
    return found, missing, where


def save_service(name, values):
    """Save a service's key: {variable: value}. A service Legion does not know is remembered with its variables."""
    err = name_error(name) or vars_error(list(values))
    if not err and name in KNOWN:
        err = f"{name} is a model provider's key; choose another name for the service"
    if not err and name in SERVICES and list(values) != SERVICES[name]["env"]:
        err = f"{name} uses {' and '.join(SERVICES[name]['env'])}"
    if err:
        raise KeyStoreError(err)
    checked = {var: _checked(value) for var, value in values.items()}  # all of them, before any is saved
    where = [_store(f"env:{var}", value) for var, value in checked.items()][0]
    if name not in SERVICES:
        _write_own_services({**_own_services(), name: list(checked)})
    return where


def remove_service(name):
    """Delete a service's saved key. A variable another service also uses keeps its value."""
    others = {v for n, vs in services().items() if n != name for v in vs}
    removed = [remove(f"env:{var}") for var in services().get(name) or [] if var not in others]
    own = _own_services()
    if own.pop(name, None) is not None:
        _write_own_services(own)
        return True
    return any(removed)


def service_status():
    """Every service, without the values; the ones with a key first."""
    out = []
    for name, names in services().items():
        _, missing, where = service_values(name)
        info = SERVICES.get(name, {})
        out.append({"name": name, "label": info.get("label", "your own service"), "service": True, "set": not missing,
                    "stored": any(stored(f"env:{v}") for v in names), "where": where, "url": info.get("url"),
                    "env": names[0], "vars": names, "missing": missing})
    return sorted(out, key=lambda s: (not s["set"], s["name"] in SERVICES, s["name"]))


def prefix_warning(name, value):
    """A hint when a key does not look like the provider's keys (it is saved anyway)."""
    prefix = (KNOWN.get(name) or {}).get("prefix")
    if prefix and not value.strip().startswith(prefix):
        return f"note: {name} keys usually start with {prefix!r}; check that you pasted the right one"
    return None


def scan(value, where="", found=None):
    """Paths of strings inside value that look like keys or tokens."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for k, v in value.items():
            scan(v, f"{where}.{k}" if where else str(k), found)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            scan(v, f"{where}[{i}]", found)
    elif looks_secret(value):
        found.append(where or "value")
    return found

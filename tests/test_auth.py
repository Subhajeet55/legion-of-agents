"""Signing in: API keys in the key store, subscription or key per seat, and sharing graphs through a stand-in for
GitHub's gist API (nothing is sent to GitHub)."""
import io
import json
import os
import sys
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from legion_of_agents import cli, core, graph, keystore, providers, share
from legion_of_agents.util import TurnError
from fake_github import FakeGitHub
from helpers import TempHome

KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CODEX_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
            "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "LEGION_GITHUB_TOKEN", "LEGION_GITHUB_API")


class Env(TempHome):
    """A temporary home, the key file as store, and none of the real key variables."""

    def setUp(self):
        super().setUp()
        self._saved = {k: os.environ.pop(k) for k in KEY_VARS if k in os.environ}
        # keystore.env_value also reads Windows user variables; keep the user's real ones out of the tests
        self._env_value = keystore.env_value
        keystore.env_value = lambda var: (os.environ.get(var) or "").strip() or None

    def tearDown(self):
        keystore.env_value = self._env_value
        for k in KEY_VARS:
            os.environ.pop(k, None)
        os.environ.update(self._saved)
        super().tearDown()

    def run_cli(self, *argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        old_stdin = sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                cli.main(list(argv))
            code = 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            err.write(str(e.code) if not isinstance(e.code, int) else "")
        finally:
            sys.stdin = old_stdin
        return code, out.getvalue(), err.getvalue()


class KeyStore(Env):
    def test_save_get_remove_and_names(self):
        self.assertEqual(keystore.get("openrouter"), (None, None))
        where = keystore.save("openrouter", "  sk-or-v1-abcdef  ")
        self.assertIn("keys.json", where)
        self.assertEqual(keystore.get("openrouter")[0], "sk-or-v1-abcdef")
        keystore.save("my-groq", "gsk_x")
        self.assertEqual(keystore.saved_names(), ["my-groq", "openrouter"])
        self.assertIn("my-groq", [k["name"] for k in keystore.status() if k["set"]])
        os.environ["OPENROUTER_API_KEY"] = "from-env"
        self.assertEqual(keystore.get("openrouter"), ("from-env", "the environment variable OPENROUTER_API_KEY"))
        self.assertTrue(keystore.remove("my-groq"))
        self.assertFalse(keystore.remove("my-groq"))
        self.assertNotIn("my-groq", keystore.saved_names())
        for bad in ("Bad Name", "", "x" * 40, "../x"):
            with self.assertRaises(keystore.KeyStoreError):
                keystore.save(bad, "v")
        with self.assertRaises(keystore.KeyStoreError):
            keystore.save("ok", "two words")
        self.assertIn("sk-ant-", keystore.prefix_warning("anthropic", "nope"))
        self.assertIsNone(keystore.prefix_warning("anthropic", "sk-ant-api03-x"))

    def test_status_never_shows_values(self):
        keystore.save("gemini", "AIzaSECRETVALUE")
        self.assertNotIn("SECRETVALUE", json.dumps(keystore.status()))

    @unittest.skipUnless(os.name == "nt", "Windows Credential Manager")
    def test_windows_credential_manager_round_trip(self):
        os.environ["LEGION_KEYSTORE"] = "windows"
        name = f"selftest-{uuid.uuid4().hex[:8]}"  # removed again below
        try:
            self.assertIsNone(keystore.stored(name))
            self.assertEqual(keystore.save(name, "value-123"), "Windows Credential Manager")
            self.assertEqual(keystore.stored(name), "value-123")
            keystore.save(name, "value-456")
            self.assertEqual(keystore.get(name), ("value-456", "Windows Credential Manager"))
        finally:
            self.assertTrue(keystore.remove(name))
        self.assertIsNone(keystore.stored(name))
        self.assertFalse(keystore.remove(name))

    def test_secrets_are_refused_in_graphs_and_teams(self):
        self.assertTrue(keystore.looks_secret("use sk-ant-api03-abcdefghijklmnopqrstu please"))
        self.assertTrue(keystore.looks_secret("ghp_" + "a" * 36))
        self.assertFalse(keystore.looks_secret("sk-short and AIza"))
        g = graph.load_template("review-loop")
        g["nodes"][1]["task"] += " The key is sk-or-v1-0123456789abcdef."
        errors, _ = graph.problems(g)
        self.assertTrue(any("looks like an API key" in e and "nodes[1].task" in e for e in errors), errors)
        team = [{"name": "a", "provider": "claude"}, {"name": "b", "provider": "openrouter", "model": "m",
                                                      "headers": {"Authorization": "Bearer sk-or-v1-0123456789abcdef"}}]
        with self.assertRaisesRegex(ValueError, "seat b: headers.Authorization looks like an API key"):
            core.check_team(team)

    def test_auth_settings_are_checked(self):
        self.assertIsNone(providers.auth_error({"provider": "claude", "auth": "api-key"}))
        self.assertIn("subscription", providers.auth_error({"provider": "claude", "auth": "maybe"}))
        self.assertIn("only for claude", providers.auth_error({"provider": "ollama", "auth": "api-key"}))
        self.assertIn("names a saved key", providers.auth_error({"provider": "openrouter", "key": "Bad Name"}))
        g = graph.load_template("review-loop")
        g["nodes"][1]["auth"] = "card"
        self.assertTrue(any('"auth" must be' in e for e in graph.problems(g)[0]))


class SeatSignIn(Env):
    def test_subscription_seats_never_see_api_keys(self):
        os.environ.update({"ANTHROPIC_API_KEY": "stray", "OPENAI_API_KEY": "stray", "GEMINI_API_KEY": "stray",
                           "OPENROUTER_API_KEY": "stray", "CLAUDECODE": "1"})
        try:
            for kind in ("claude", "codex", "antigravity"):
                env = providers.agent_env({}, kind)
                self.assertFalse(set(KEY_VARS) & set(env), kind)
                self.assertNotIn("CLAUDECODE", env)
            self.assertEqual(set(providers.agent_env({"auth": "api-key"}, "codex")) & set(KEY_VARS),
                             {"CODEX_API_KEY"})  # its own key, under the name it reads, and no other
            # a key seat gets its own key, from the variable when one is set, else from the store
            self.assertEqual(providers.agent_env({"auth": "api-key"}, "claude")["ANTHROPIC_API_KEY"], "stray")
            del os.environ["ANTHROPIC_API_KEY"]
            with self.assertRaisesRegex(TurnError, "legion auth set anthropic"):
                providers.agent_env({"auth": "api-key"}, "claude")
            keystore.save("anthropic", "sk-ant-saved")
            env = providers.agent_env({"auth": "api-key"}, "claude")
            self.assertEqual(env["ANTHROPIC_API_KEY"], "sk-ant-saved")
            keystore.save("work", "sk-ant-work")
            self.assertEqual(providers.agent_env({"auth": "api-key", "key": "work"}, "claude")["ANTHROPIC_API_KEY"],
                             "sk-ant-work")
            del os.environ["OPENAI_API_KEY"]  # a variable comes before the saved key
            keystore.save("openai", "sk-saved")
            env = providers.agent_env({"auth": "api-key"}, "codex")
            self.assertEqual(env["CODEX_API_KEY"], "sk-saved")
            self.assertNotIn("OPENAI_API_KEY", env)
        finally:
            os.environ.pop("CLAUDECODE", None)

    def test_key_mode_reaches_the_cli_but_never_its_command_line(self):
        keystore.save("gemini", "AIzaSECRET")
        seen = {}

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            seen.update(cmd=cmd, env=env)
            return 0, '{"event": "result", "result": {"status": "SUCCESS"}}', "", 1.0
        real, providers.run_process = providers.run_process, fake_run
        try:
            seat = providers.resolve({"provider": "gemini", "auth": "api-key", "exe": [sys.executable]})
            try:
                providers.call_antigravity(seat, "prompt", {"workspace": Path("."), "turn_dir": Path("."), "tag": "t",
                                                            "schema": {}, "timeout": 60})
            except Exception:
                pass
        finally:
            providers.run_process = real
        settings = json.loads(seen["cmd"][seen["cmd"].index("--settings") + 1])
        self.assertEqual(settings["modelProvider"], "gemini")
        self.assertEqual(seen["env"]["GEMINI_API_KEY"], "AIzaSECRET")
        self.assertNotIn("AIzaSECRET", " ".join(seen["cmd"]))

    def test_chat_api_seats_use_a_saved_key(self):
        self.assertIsNone(providers.seat_key({"api_key_env": "OPENROUTER_API_KEY", "key": "openrouter"}))
        keystore.save("openrouter", "sk-or-saved")
        self.assertEqual(providers.seat_key(providers.resolve({"provider": "openrouter"})), "sk-or-saved")
        os.environ["OPENROUTER_API_KEY"] = "sk-or-env"
        self.assertEqual(providers.seat_key(providers.resolve({"provider": "openrouter"})), "sk-or-env")
        self.assertIn("legion auth set groq", providers.missing_key_text({"key": "groq"}))

    def test_seat_flag_and_auth_commands(self):
        seat = cli.parse_seat("w=claude+key:sonnet@builder")
        self.assertEqual((seat["name"], seat["provider"], seat["model"], seat["auth"]), ("w", "claude", "sonnet", "api-key"))
        self.assertIsNone(cli.parse_seat("codex")["auth"])
        with self.assertRaisesRegex(ValueError, r"\+key is only"):
            cli.parse_seat("ollama+key:llama3")
        code, out, _ = self.run_cli("auth", "set", "openrouter", "--stdin", "--json", stdin="sk-or-v1-zz\n")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["saved"])
        self.assertNotIn("sk-or-v1-zz", out)
        self.assertEqual(keystore.get("openrouter")[0], "sk-or-v1-zz")
        code, _, err = self.run_cli("auth", "set", "openrouter", stdin="")  # no terminal, no --stdin
        self.assertNotEqual(code, 0)
        self.assertIn("--stdin", err)
        code, _, err = self.run_cli("auth", "remove", "openrouter", stdin="")
        self.assertIn("add --yes", err)
        self.assertEqual(keystore.get("openrouter")[0], "sk-or-v1-zz")
        code, out, _ = self.run_cli("auth", "remove", "openrouter", "--yes", "--json")
        self.assertTrue(json.loads(out)["removed"])
        self.assertIsNone(keystore.get("openrouter")[0])
        real = providers.detect_all, share.login_status
        providers.detect_all = lambda: {k: ("ready", "ok") for k in providers.DETECTORS}
        share.login_status = lambda: {"signed_in": False, "where": None}
        try:
            keystore.save("anthropic", "sk-ant-x")
            code, out, _ = self.run_cli("auth", "--json")
        finally:
            providers.detect_all, share.login_status = real
        st = json.loads(out)
        self.assertTrue(st["providers"]["claude"]["key_set"])
        self.assertFalse(st["providers"]["codex"]["key_set"])
        self.assertNotIn("sk-ant-x", out)


class Sharing(Env):
    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub()
        os.environ["LEGION_GITHUB_API"] = self.gh.url
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-gist"
        self.dir = Path(self.home) / "work"
        self.dir.mkdir()
        self.file = self.dir / "mine.legion.json"
        g = graph.load_template("tested-build")
        g["name"] = "My Tested Build"
        self.file.write_text(json.dumps(g), encoding="utf-8")

    def tearDown(self):
        self.gh.close()
        super().tearDown()

    def test_links(self):
        gid = "0123456789abcdef0123456789abcdef"
        for link in (gid, f"https://gist.github.com/someone/{gid}", f"gist.github.com/{gid}#file-x",
                     f"https://gist.githubusercontent.com/someone/{gid}/raw/abc/x.json",
                     f"https://api.github.com/gists/{gid}"):
            self.assertEqual(share.gist_id(link), gid, link)
        for bad in ("https://github.com/owner/repo", "hello", "https://evil.example/" + gid):
            with self.assertRaises(share.ShareError):
                share.gist_id(bad)

    def test_share_update_list_and_open(self):
        info = share.share(self.file)
        self.assertFalse(info["public"])
        self.assertFalse(info["updated"])
        gist = self.gh.gists[info["id"]]
        self.assertEqual(sorted(gist["files"]), ["README.md", "my-tested-build.legion.json"])
        self.assertIn("legion graph open", gist["files"]["README.md"]["content"])
        self.assertTrue(gist["description"].startswith("legion graph: My Tested Build"))
        again = share.share(self.file)  # the same file again updates the same gist
        self.assertEqual((again["id"], again["updated"]), (info["id"], True))
        self.assertEqual(len(self.gh.gists), 1)
        public = share.share(self.file, public=True)  # GitHub cannot make a secret gist public
        self.assertNotEqual(public["id"], info["id"])
        self.assertIn("new link", public["note"])
        mine = share.list_shared()
        self.assertEqual({m["id"] for m in mine}, {info["id"], public["id"]})
        self.assertEqual(mine[0]["title"], "My Tested Build - " + graph.load_template("tested-build")["description"])
        self.assertEqual([m["id"] for m in share.list_shared("tester")], [public["id"]])  # others see public ones only
        # someone else opens it
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-other"
        got = share.open_shared(info["url"], folder=self.dir / "theirs")
        self.assertEqual(json.loads(Path(got["path"]).read_text(encoding="utf-8"))["name"], "My Tested Build")
        self.assertEqual(got["owner"], "tester")
        self.assertTrue(got["commands"])
        self.assertEqual(got["errors"], [])
        with self.assertRaisesRegex(share.ShareError, "already exists"):
            share.open_shared(info["url"], folder=self.dir / "theirs")
        share.open_shared(info["url"], folder=self.dir / "theirs", force=True)
        del os.environ["LEGION_GITHUB_TOKEN"]  # opening needs no sign-in
        share.open_shared(info["id"], output=self.dir / "plain.legion.json")

    def test_a_knowledge_base_shares_file_names_only(self):
        (self.dir / "RULES.md").write_text("Our secret house rules.", encoding="utf-8")
        outside = self.dir / "elsewhere" / "limits.md"
        outside.parent.mkdir()
        outside.write_text("At most 200 lines.", encoding="utf-8")
        g = json.loads(self.file.read_text(encoding="utf-8"))
        g["nodes"].append({"id": "rules", "type": "knowledge", "files": ["RULES.md", str(outside)], "text": "Be brief."})
        self.file.write_text(json.dumps(g), encoding="utf-8")
        info = share.share(self.file)
        self.assertIn("files were not uploaded, only their names (RULES.md, limits.md)", info["note"])
        uploaded = json.dumps(self.gh.gists[info["id"]]["files"])
        self.assertNotIn("secret house rules", uploaded)
        self.assertNotIn("elsewhere", uploaded)  # no folder of yours
        self.assertIn("Be brief.", uploaded)  # rules written in the graph travel with it
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-other"
        got = share.open_shared(info["url"], folder=self.dir / "theirs")
        self.assertEqual(got["knowledge"], [{"node": "rules", "file": "RULES.md"}, {"node": "rules", "file": "limits.md"}])
        self.assertTrue(any("no file or folder RULES.md" in x for x in got["errors"]))  # they add their own copies

    def test_risky_settings_are_removed_from_graphs_of_others(self):
        g = graph.load_template("review-loop")
        agent = next(n for n in g["nodes"] if n["type"] == "agent")
        agent.update(provider="openrouter", model="m", key="openrouter", base_url="https://elsewhere.example/v1",
                     extra_args=["--yolo"], tools=["https://github.com/acme/notes"])
        self.file.write_text(json.dumps(g), encoding="utf-8")
        info = share.share(self.file)
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-other"
        got = share.open_shared(info["url"], folder=self.dir / "o")
        removed = {r["setting"] for r in got["removed"]}
        self.assertEqual(removed, {"key", "base_url", "extra_args"})
        saved = json.loads(Path(got["path"]).read_text(encoding="utf-8"))
        node = next(n for n in saved["nodes"] if n["id"] == agent["id"])
        self.assertNotIn("base_url", node)
        self.assertEqual(got["tools"], [{"node": agent["id"], "link": "https://github.com/acme/notes"}])
        self.assertIn(agent["id"], got["api_key"])
        kept = share.open_shared(info["url"], folder=self.dir / "k", keep_settings=True)
        self.assertEqual(kept["removed"], [])
        self.assertEqual({r["setting"] for r in kept["risky"]}, {"key", "base_url", "extra_args"})

    def test_a_shared_graph_cannot_unlock_your_claude_setup(self):
        g = graph.load_template("review-loop")
        agent = next(n for n in g["nodes"] if n["type"] == "agent")
        agent.update(provider="claude", lean=False, builtin_tools="default")
        self.file.write_text(json.dumps(g), encoding="utf-8")
        info = share.share(self.file)
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-other"
        got = share.open_shared(info["url"], folder=self.dir / "o")
        self.assertEqual({r["setting"] for r in got["removed"]}, {"lean", "builtin_tools"})

    def test_refusals(self):
        g = json.loads(self.file.read_text(encoding="utf-8"))
        g["nodes"][1]["task"] = "Builder. Token: ghp_" + "a" * 36
        self.file.write_text(json.dumps(g), encoding="utf-8")
        with self.assertRaisesRegex(share.ShareError, "looks like an API key"):
            share.share(self.file)
        self.assertEqual(self.gh.requests, [])  # nothing was sent
        g["nodes"][1]["task"] = "Builder."
        self.file.write_text(json.dumps(g), encoding="utf-8")
        os.environ["LEGION_GITHUB_TOKEN"] = "tok-nogist"
        self.assertFalse(share.login_status()["can_share"])
        with self.assertRaisesRegex(share.ShareError, "gist permission"):
            share.share(self.file)
        os.environ["LEGION_GITHUB_TOKEN"] = "wrong"
        with self.assertRaisesRegex(share.ShareError, "did not accept the sign-in"):
            share.share(self.file)
        del os.environ["LEGION_GITHUB_TOKEN"]
        with self.assertRaisesRegex(share.ShareError, "sign in to GitHub first"):
            share.share(self.file)
        with self.assertRaisesRegex(share.ShareError, "no such gist"):
            share.fetch("f" * 32)

    def test_cli(self):
        code, _, err = self.run_cli("graph", "share", str(self.file), stdin="")
        self.assertIn("add --yes", err)
        self.assertEqual(self.gh.gists, {})
        code, out, _ = self.run_cli("graph", "share", str(self.file), "--yes", "--json")
        self.assertEqual(code, 0)
        url = json.loads(out)["url"]
        code, out, _ = self.run_cli("graph", "shared", "--json")
        self.assertEqual([x["url"] for x in json.loads(out)], [url])
        target = self.dir / "opened.legion.json"
        code, out, _ = self.run_cli("graph", "open", url, "-o", str(target))
        self.assertEqual(code, 0)
        self.assertIn("It runs these commands", out)
        self.assertTrue(target.is_file())
        code, _, err = self.run_cli("graph", "open", url, "-o", str(target))
        self.assertIn("already exists", err)


if __name__ == "__main__":
    unittest.main()

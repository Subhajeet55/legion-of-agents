"""Full access (an agent's own app's whole toolset, with the app's own review) and basic access, and the service keys
an agent is given."""
import json
import os
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from legion_of_agents import core, graph, keystore, providers, share
from legion_of_agents.util import TurnError
from helpers import TempHome
from test_auth import Env

REVIEW_HELP = {"claude": '--permission-mode <mode> (choices: "acceptEdits", "auto", "plan")', "codex": "--approve-for-me",
               "antigravity": "--mode  Set the mode (accept-edits, auto, plan)", "copilot": "--assisted-approval"}
OLD_HELP = {"claude": '--permission-mode <mode> (choices: "acceptEdits", "plan")\n --auto-something "auto"', "codex": "--sandbox",
            "antigravity": "--mode  Set the mode (accept-edits, plan)\n --model  auto", "copilot": "--allow-tool"}
AGENTS = {"claude": "claude", "codex": "codex", "gemini": "antigravity", "copilot": "copilot"}


class FakeCli(Env):
    """Agent CLIs whose --help and answers are given by the test."""

    def setUp(self):
        super().setUp()
        self.seen = []
        self.real = providers.cli_help, providers.run_process, dict(providers._cli_flags)
        self.help = REVIEW_HELP
        providers.cli_help = lambda exe, *command: "\n".join(self.help.values()) + "\n" + providers.STEADY_FLAG
        providers._cli_flags.clear()

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            self.seen.append({"cmd": cmd, "env": env})
            return 0, json.dumps({"structured_output": {"status": "continue", "content": "ok"}}) + "\n" + json.dumps(
                {"event": "result", "result": {"status": "SUCCESS", "structured_output": {"status": "continue", "content": "ok"}}}) \
                if cmd[1] == "-p" and "--input-format" in cmd else json.dumps(
                {"type": "assistant.message", "data": {"content": "ok"},
                 "structured_output": {"status": "continue", "content": "ok"}}), "", 1.0
        providers.run_process = fake_run

    def tearDown(self):
        providers.cli_help, providers.run_process, flags = self.real
        providers._cli_flags.clear()
        providers._cli_flags.update(flags)
        super().tearDown()

    def turn(self, provider, **seat):
        seat = providers.ready({"provider": provider, "exe": [sys.executable], **seat})
        ctx = {"workspace": Path(self.home), "turn_dir": Path(self.home), "tag": "t", "schema": {}, "timeout": 60}
        providers.ADAPTERS[seat["kind"]](seat, "Build it.", ctx)
        return self.seen[-1]


class Access(FakeCli):
    def test_agents_may_install_what_they_need(self):
        for provider in AGENTS:
            note = providers.limits_note(providers.resolve({"provider": provider}))
            self.assertIn("you may install any program or library your task needs, without asking", note)
            self.assertIn("MCP servers", note)
        # A lean Claude seat with full access has the shell and the web, and none of your own setup.
        cmd = self.turn("claude", access="full", lean=True)["cmd"]
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "auto")
        self.assertNotIn("MCP servers", providers.limits_note(providers.resolve({"provider": "claude", "access": "full", "lean": True})))
        self.assertEqual(providers.claude_lean_args(providers.resolve({"provider": "claude", "access": "full", "lean": True}),
                                                    {"--tools"})[-1], "Read,Edit,Write,Glob,Grep,Bash,WebSearch,WebFetch")

    def test_full_access_is_the_default_and_uses_each_clis_own_review(self):
        cmd = self.turn("claude")["cmd"]
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "auto")
        for limit in ("--tools", "--allowedTools", "--disallowedTools", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertNotIn(limit, cmd)
        cmd = self.turn("codex")["cmd"]
        self.assertIn("--approve-for-me", cmd)
        self.assertNotIn("-s", cmd)
        cmd = self.turn("gemini")["cmd"]
        self.assertEqual(cmd[cmd.index("--mode") + 1], "auto")
        cmd = self.turn("copilot")["cmd"]
        self.assertIn("--assisted-approval", cmd)
        self.assertNotIn("--disable-builtin-mcps", cmd)
        for call in self.seen:  # full access is never "skip every check"
            self.assertFalse([a for a in call["cmd"] if "dangerously" in a or a in ("--yolo", "--allow-all", "--allow-all-tools")])

    def test_basic_access_is_the_short_list(self):
        cmd = self.turn("claude", access="basic")["cmd"]
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Bash(python:*)", cmd)
        cmd = self.turn("codex", access="basic")["cmd"]
        self.assertEqual(cmd[cmd.index("-s") + 1], "workspace-write")
        self.assertNotIn("--approve-for-me", cmd)
        cmd = self.turn("gemini", access="basic")["cmd"]
        self.assertEqual(cmd[cmd.index("--mode") + 1], "accept-edits")
        cmd = self.turn("copilot", access="basic")["cmd"]
        self.assertIn("--disable-builtin-mcps", cmd)
        self.assertNotIn("--assisted-approval", cmd)

    def test_a_seat_with_its_own_limits_keeps_them(self):
        for provider, limit in (("claude", {"allowed_tools": ["Read"]}), ("claude", {"permission_mode": "plan"}),
                                ("codex", {"sandbox": "read-only"}), ("gemini", {"mode": "plan"}),
                                ("gemini", {"settings": {"permissions": {"allow": []}}}), ("copilot", {"deny_tools": ["shell"]})):
            seat = providers.ready({"provider": provider, "exe": [sys.executable], **limit})
            self.assertEqual(seat["access"], "basic", (provider, limit))
            self.assertFalse(providers.reviews_itself(seat), (provider, limit))
        cmd = self.turn("codex", sandbox="read-only", access="full")["cmd"]  # the review would widen a tighter sandbox
        self.assertEqual(cmd[cmd.index("-s") + 1], "read-only")
        self.assertNotIn("--approve-for-me", cmd)

    def test_a_cli_without_a_review_gets_basic_access(self):
        self.help = OLD_HELP
        for provider, kind in AGENTS.items():
            out = StringIO()
            with redirect_stdout(out):
                seat = providers.ready({"provider": provider, "exe": [sys.executable], "model": "m", "service_keys": ["runpod"]})
            self.assertEqual((seat["access"], seat["model"], seat["service_keys"]), ("basic", "m", ["runpod"]), provider)
            self.assertFalse(providers.reviews_itself(seat))
            self.assertIn("basic access", out.getvalue())

    def test_the_prompt_says_what_it_has_and_what_to_ask_first(self):
        for provider in AGENTS:
            seat = providers.resolve({"provider": provider})
            note = providers.limits_note(seat)
            self.assertIn("everything your own app gives you", note)
            self.assertIn("anything that costs money", note)
            self.assertIn('"ask_to_run"', note)
            self.assertTrue(core.can_ask(seat))
            self.assertNotIn("SERVICE KEYS", note)

    def test_codex_gets_a_schema_openais_strict_mode_accepts(self):
        for schema in (graph.node_schema(["approved", "changes"], False, True), core.reply_schema(["a", "human"], with_ask=True)):
            strict = providers.strict_schema(schema)
            self.assertIn("ask_to_run", strict["properties"])
            self.assertEqual(set(strict["required"]), set(strict["properties"]))
            self.assertNotIn("ask_to_run", schema["required"])  # the other CLIs may still leave it out
        self.assertEqual(core.asked_commands({"ask_to_run": []}), ([], []))
        self.assertEqual(providers.strict_schema({"properties": {"a": {"type": "string"}}})["properties"]["a"]["type"], ["string", "null"])

    def test_bad_settings_are_reported(self):
        self.assertIn('"access" must be', providers.auth_error({"provider": "claude", "access": "everything"}))
        self.assertIn('"service_keys" must be', providers.auth_error({"provider": "claude", "service_keys": "runpod"}))
        self.assertIn('"service_keys" must be', providers.auth_error({"provider": "claude", "service_keys": ["Run Pod"]}))
        self.assertIsNone(providers.auth_error({"provider": "claude", "access": "full", "service_keys": ["runpod"]}))


class ServiceKeys(FakeCli):
    KEY = "rpa_TESTKEY0123456789"

    def setUp(self):
        self._real_vars = {k: os.environ.pop(k) for k in [v for s in keystore.SERVICES.values() for v in s["env"]] if k in os.environ}
        super().setUp()

    def tearDown(self):
        super().tearDown()
        for s in keystore.SERVICES.values():
            for v in s["env"]:
                os.environ.pop(v, None)
        os.environ.update(self._real_vars)

    def test_only_an_agent_given_the_service_gets_its_key(self):
        keystore.save_service("runpod", {"RUNPOD_API_KEY": self.KEY})
        for provider in AGENTS:
            self.assertNotIn("RUNPOD_API_KEY", self.turn(provider)["env"], provider)
            given = self.turn(provider, service_keys=["runpod"])
            self.assertEqual(given["env"]["RUNPOD_API_KEY"], self.KEY, provider)
            self.assertNotIn(self.KEY, " ".join(given["cmd"]))  # never on a command line
        note = providers.limits_note(providers.resolve({"provider": "claude", "service_keys": ["runpod"]}))
        self.assertIn("runpod (RUNPOD_API_KEY)", note)
        self.assertNotIn(self.KEY, note)

    def test_a_key_in_your_environment_is_also_only_for_agents_given_it(self):
        os.environ["RUNPOD_API_KEY"] = self.KEY
        self.assertNotIn("RUNPOD_API_KEY", self.turn("codex")["env"])
        self.assertEqual(self.turn("codex", service_keys=["runpod"])["env"]["RUNPOD_API_KEY"], self.KEY)

    def test_a_missing_key_stops_the_turn_with_what_to_run(self):
        with self.assertRaisesRegex(TurnError, "legion auth set modal"):
            self.turn("claude", service_keys=["modal"])
        self.assertEqual(self.seen, [])
        keystore.save_service("modal", {"MODAL_TOKEN_ID": "ak-1", "MODAL_TOKEN_SECRET": "as-2"})
        env = self.turn("claude", service_keys=["modal"])["env"]
        self.assertEqual((env["MODAL_TOKEN_ID"], env["MODAL_TOKEN_SECRET"]), ("ak-1", "as-2"))

    def test_any_other_service_works_with_its_own_variable(self):
        keystore.save_service("acme", {"ACME_TOKEN": "acme-12345678"})
        self.assertEqual(keystore.services()["acme"], ["ACME_TOKEN"])
        self.assertEqual(self.turn("gemini", service_keys=["acme"])["env"]["ACME_TOKEN"], "acme-12345678")
        self.assertNotIn("acme-12345678", (Path(self.home) / "services.json").read_text(encoding="utf-8"))
        self.assertNotIn("env:ACME_TOKEN", keystore.saved_names())
        self.assertTrue(keystore.remove_service("acme"))
        self.assertNotIn("acme", keystore.services())
        self.assertIsNone(keystore.stored("env:ACME_TOKEN"))

    def test_a_service_cannot_take_over_other_variables(self):
        for name, values in (("acme", {"PATH": "x"}), ("acme", {"node_options": "x"}), ("acme", {"ANTHROPIC_API_KEY": "x"}),
                             ("acme", {}), ("openai", {"ACME_TOKEN": "x"}), ("runpod", {"OTHER": "x"}), ("acme", {"A B": "x"})):
            with self.assertRaises(keystore.KeyStoreError, msg=(name, values)):
                keystore.save_service(name, values)
        (Path(self.home) / "services.json").write_text('{"bad": ["PATH"], "fine": ["FINE_KEY"]}', encoding="utf-8")
        self.assertNotIn("bad", keystore.services())  # nor through an edited file
        self.assertIn("fine", keystore.services())

    def test_a_printed_key_is_hidden_from_the_run(self):
        providers.run_process = self.real[1]
        env = dict(providers.clean_env(), RUNPOD_API_KEY=self.KEY)
        code = "import os, sys; print('key', os.environ['RUNPOD_API_KEY']); print(os.environ['RUNPOD_API_KEY'], file=sys.stderr)"
        _, out, err, _ = providers.run_process([sys.executable, "-c", code], "", self.home, 60, env)
        self.assertNotIn(self.KEY, out + err)
        self.assertIn("[RUNPOD_API_KEY hidden]", out)

    def test_commands_you_allow_run_with_the_agents_service_keys(self):
        keystore.save_service("runpod", {"RUNPOD_API_KEY": self.KEY})
        script = Path(self.home) / "show.py"
        script.write_text("import os; k = os.environ.get('RUNPOD_API_KEY'); print(len(k) if k else 'none', k)", encoding="utf-8")
        line = "python show.py" if shutil.which("python") else f"{sys.executable} show.py"
        [(_, code, out)] = core.run_all_asked([line], self.home, 60, {"provider": "openrouter", "service_keys": ["runpod"]})
        self.assertEqual((code, out.split()[0]), (0, str(len(self.KEY))))
        self.assertNotIn(self.KEY, out)
        [(_, code, out)] = core.run_all_asked([line], self.home, 60, {"provider": "claude"})
        self.assertEqual(out.split()[0], "none")
        [(_, code, out)] = core.run_all_asked([line], self.home, 60, {"provider": "claude", "service_keys": ["vultr"]})
        self.assertIsNone(code)
        self.assertIn("legion auth set vultr", out)

    def test_the_cli_saves_lists_and_removes_service_keys(self):
        code, out, err = self.run_cli("auth", "set", "modal", "--stdin", stdin="ak-HUSH1\nas-HUSH2\n")
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cli("auth", "set", "acme", "--env", "ACME_TOKEN", "--stdin", "--json", stdin="acme-HUSH3")
        self.assertEqual(json.loads(out)["vars"], ["ACME_TOKEN"])
        code, out, err = self.run_cli("auth", "set", "modal", "--stdin", stdin="only-one")
        self.assertEqual(code, 1)
        self.assertIn("needs 2 values", err)
        code, listed, _ = self.run_cli("auth", "keys")
        code, as_json, _ = self.run_cli("auth", "keys", "--json")
        saved = {s["name"]: s for s in json.loads(as_json)["services"] if s["stored"]}
        self.assertEqual(set(saved), {"modal", "acme"})
        self.assertIn("acme", listed)
        self.assertNotIn("HUSH", listed + as_json)
        code, out, _ = self.run_cli("auth", "remove", "modal", "--yes")
        self.assertIn("Removed", out)
        self.assertEqual(keystore.service_values("modal")[0], {})

    def test_the_graph_check_warns_about_a_key_that_is_not_saved(self):
        g = graph.load_template("review-loop")
        agent = next(n for n in g["nodes"] if n["type"] == "agent")
        agent["service_keys"] = ["runpod"]
        errors, warnings = graph.problems(g)
        self.assertEqual(errors, [])
        self.assertTrue([w for w in warnings if "legion auth set runpod" in w], warnings)
        keystore.save_service("runpod", {"RUNPOD_API_KEY": self.KEY})
        self.assertFalse([w for w in graph.problems(g)[1] if "runpod" in w])


class SharedGraphs(TempHome):
    def graph(self, **settings):
        return {"nodes": [{"id": "a", "type": "agent", "provider": "claude", **settings},
                          {"id": "b", "type": "agent", "provider": "openrouter", "model": "m"}], "edges": []}

    def test_agents_from_someone_else_get_basic_access_and_no_keys(self):
        g = self.graph(access="full", service_keys=["runpod"], allow_tools=["shell"], auto_review=True)
        removed = share.strip_risky(g)
        share.limit_access(g)
        self.assertEqual({r["setting"] for r in removed}, {"access", "service_keys", "allow_tools", "auto_review"})
        self.assertEqual(g["nodes"][0], {"id": "a", "type": "agent", "provider": "claude", "access": "basic"})
        self.assertNotIn("access", g["nodes"][1])
        self.assertEqual(share.review(g)["risky"], [])

    def test_a_graph_that_says_nothing_still_gets_basic_access(self):
        g = self.graph()
        share.limit_access(g)  # also when its settings are kept
        self.assertEqual(providers.resolve(g["nodes"][0])["access"], "basic")
        g = self.graph(access="full")
        share.limit_access(g)
        self.assertEqual(share.review(g)["risky"], [{"node": "a", "setting": "access", "value": "full"}])


if __name__ == "__main__":
    unittest.main()

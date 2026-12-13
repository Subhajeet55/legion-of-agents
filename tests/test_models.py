"""Which model each agent used: every adapter reads it from its CLI's output, runs record it on each message, and a
seat with no model set shows its provider's default."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from legion_of_agents import cli, core, graph, providers
from helpers import FakeServer, TempHome

REPLY = {"to": "human", "status": "done", "content": "Built it."}


def quiet(fn, *a, **kw):
    with redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


class Labels(unittest.TestCase):
    def test_claude_ids_read_as_people_say_them(self):
        for model, label in [("claude-opus-5-5", "Opus 5.5"), ("claude-sonnet-5-5-20261001", "Sonnet 5.5"),
                             ("claude-haiku-5-5[1m]", "Haiku 5.5"), ("opus", "Opus"), ("gpt-6.2-sol", "gpt-6.2-sol"),
                             ("Gemini 4 Hydrogen (High)", "Gemini 4 Hydrogen (High)"), (None, "")]:
            self.assertEqual(providers.model_label(model), label)


class Defaults(TempHome):
    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": self.home})
        self.env.start()
        os.environ.pop("ANTHROPIC_MODEL", None)

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def test_codex_default_comes_from_its_settings_not_a_profile(self):
        config = Path(self.home, "config.toml")
        config.write_text('model = "gpt-6.2-sol"\nmodel_reasoning_effort = "high"\n\n[profiles.fast]\nmodel = "gpt-6-luna"\n')
        self.assertEqual(providers.default_model("codex"), ("gpt-6.2-sol", "its settings"))
        config.write_text('[profiles.fast]\nmodel = "gpt-6-luna"\n')
        self.assertEqual(providers.default_model("codex"), (None, None))

    def test_a_default_is_what_the_cli_chose_last_until_its_settings_name_one(self):
        providers.remember_model("gemini", "Gemini 4 Hydrogen (High)")
        self.assertEqual(providers.default_model("gemini"), ("Gemini 4 Hydrogen (High)", "its last turn"))
        providers.remember_model("codex", "gpt-6.2-astra")
        self.assertEqual(providers.default_model("codex"), ("gpt-6.2-astra", "its last turn"))
        Path(self.home, "config.toml").write_text('model = "gpt-6.3-astra"\n')
        self.assertEqual(providers.default_model("codex"), ("gpt-6.3-astra", "its settings"))
        with mock.patch.dict(os.environ, {"ANTHROPIC_MODEL": "claude-sonnet-5-5"}):
            self.assertEqual(providers.default_model("claude"), ("claude-sonnet-5-5", "its settings"))

    def test_the_providers_list_names_each_default(self):
        providers.remember_model("gemini", "Gemini 4 Hydrogen (High)")
        status = {k: ("ready", "") for k in providers.PROVIDERS}
        out = io.StringIO()
        with mock.patch.object(providers, "detect_all", return_value=status), redirect_stdout(out):
            cli.main(["providers", "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual((data["gemini"]["default_model"], data["gemini"]["default_from"]),
                         ("Gemini 4 Hydrogen (High)", "its last turn"))
        self.assertNotIn("default_model", data["ollama"])


class AdaptersReportTheModel(TempHome):
    """Each CLI says which model answered in its own way; the adapter puts it in ctx["model_used"]."""

    def setUp(self):
        super().setUp()
        self.answer = None
        self.real, providers.run_process = providers.run_process, lambda cmd, stdin, cwd, timeout, env=None: self.answer(cmd)

    def tearDown(self):
        providers.run_process = self.real
        super().tearDown()

    def call(self, provider, **seat):
        seat = providers.resolve({"provider": provider, "exe": [sys.executable], **seat})
        ctx = {"workspace": Path(self.home), "turn_dir": Path(self.home), "tag": "t", "schema": {}, "timeout": 60}
        quiet(providers.ADAPTERS[seat["kind"]], seat, "Build it.", ctx)
        return ctx.get("model_used")

    def test_claude_names_the_model_that_wrote_most(self):
        usage = {"claude-haiku-5-5": {"outputTokens": 40}, "claude-opus-5-5": {"outputTokens": 900}}
        self.answer = lambda cmd: (0, json.dumps({"structured_output": REPLY, "modelUsage": usage}), "", 1.0)
        self.assertEqual(self.call("claude"), "claude-opus-5-5")

    def test_codex_names_it_in_the_header_it_prints(self):
        def answer(cmd):
            Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(REPLY), encoding="utf-8")
            return 0, "", "OpenAI Codex\n--------\nworkdir: x\nmodel: gpt-6.2-sol\nprovider: openai\n", 1.0
        self.answer = answer
        self.assertEqual(self.call("codex"), "gpt-6.2-sol")

    def test_agy_names_it_only_in_its_log_which_is_deleted(self):
        logs = []

        def answer(cmd):
            log = Path(cmd[cmd.index("--log-file") + 1])
            logs.append(log)
            log.write_text('I1213 model_config_manager.go:379] Propagating selected model override to backend: '
                           'label="Gemini 4 Hydrogen (Low)"\nuser: someone@example.com\n', encoding="utf-8")
            event = {"event": "result", "result": {"status": "SUCCESS", "structured_output": REPLY}}
            return 0, json.dumps(event) + "\n", "", 1.0
        self.answer = answer
        self.assertEqual(self.call("gemini"), "Gemini 4 Hydrogen (Low)")
        self.assertNotEqual(logs[0].parent, Path(self.home))  # never in the run's folder
        self.assertFalse(logs[0].exists())

    def test_copilot_names_the_model_its_auto_mode_chose(self):
        events = [{"type": "session.auto_mode_resolved", "data": {"chosenModel": "mai-code-2-flash"}},
                  {"type": "assistant.message", "data": {"model": "mai-code-2-flash", "phase": "final_answer",
                                                         "content": json.dumps(REPLY)}},
                  {"type": "result", "exitCode": 0, "usage": {"premiumRequests": 1}}]
        self.answer = lambda cmd: (0, "\n".join(json.dumps(e) for e in events), "", 1.0)
        self.assertEqual(self.call("copilot"), "mai-code-2-flash")


class RunsRecordTheModel(TempHome):
    def setUp(self):
        super().setUp()
        self.srv = None

    def tearDown(self):
        if self.srv:
            self.srv.close()
        super().tearDown()

    def test_each_message_names_the_model_that_wrote_it(self):
        # OpenRouter's auto router answers with the model it picked, which is not the one asked for.
        self.srv = FakeServer(lambda body: (200, {"model": "vendor/picked-model", "choices": [
            {"message": {"content": json.dumps({"status": "continue", "content": "Tested it."})}}]}))
        g = {"nodes": [{"id": "human", "type": "human"},
                       {"id": "tester", "type": "agent", "provider": "openai-compatible", "model": "auto",
                        "base_url": self.srv.url + "/v1", "task": "Test it."},
                       {"id": "end", "type": "output"}],
             "edges": [{"from": "human", "to": "tester"}, {"from": "tester", "to": "end"}]}
        run_dir = graph.create_graph_run("test it", g)
        quiet(graph.watch, run_dir, stop_when_waiting=True)
        said = [m for m in core.Chat(run_dir).read() if m["from"] == "tester"]
        self.assertEqual([m.get("model") for m in said], ["vendor/picked-model"])
        seat = cli.run_info(run_dir)["team"][0]
        self.assertEqual((seat["model"], seat["used"]), ("auto", "vendor/picked-model"))
        self.assertEqual(providers.default_model("openai-compatible"), (None, None))  # it had a model set

    def test_a_seat_with_no_model_teaches_legion_its_providers_default(self):
        def fake_claude(seat, prompt, ctx):
            providers.used_model(ctx, "claude-opus-5-5")
            return {"status": "continue", "content": "Planned it."}, "raw", 1.0
        g = {"nodes": [{"id": "human", "type": "human"},
                       {"id": "planner", "type": "agent", "provider": "claude", "task": "Plan it."},
                       {"id": "end", "type": "output"}],
             "edges": [{"from": "human", "to": "planner"}, {"from": "planner", "to": "end"}]}
        run_dir = graph.create_graph_run("plan it", g)
        before = cli.run_info(run_dir)["team"][0]
        self.assertNotIn("used", before)
        with mock.patch.dict(providers.ADAPTERS, {"claude": fake_claude}), \
                mock.patch.object(providers, "configured_model", return_value=None):
            quiet(graph.watch, run_dir, stop_when_waiting=True)
            self.assertEqual(providers.default_model("claude"), ("claude-opus-5-5", "its last turn"))
            seat = cli.run_info(run_dir)["team"][0]
        self.assertEqual((seat.get("model"), seat["used"]), (None, "claude-opus-5-5"))
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["show", str(run_dir)])
        self.assertIn("planner (Opus 5.5)", out.getvalue())

    def test_a_team_run_records_it_too(self):
        self.srv = FakeServer(lambda body: (200, {"model": body["model"] + "-2026", "choices": [
            {"message": {"content": json.dumps({"to": "human", "status": "done", "content": "Done."})}}]}))
        common = {"provider": "openai-compatible", "base_url": self.srv.url + "/v1"}
        team = [dict(common, name="builder", model="m", role="builder"), dict(common, name="reviewer", model="r", role="reviewer")]
        run_dir = core.create_run("build it", team, dict(core.DEFAULT_SETTINGS, poll_seconds=0.05))
        meta, state, chat = core.read_json(run_dir / "run.json"), core.load_state(run_dir), core.Chat(run_dir)
        msgs = chat.read()
        quiet(core.handle, msgs[-1], msgs, chat, run_dir, meta, state)
        said = [m for m in chat.read() if m["from"] == "builder"]
        self.assertEqual([m.get("model") for m in said], ["m-2026"])


if __name__ == "__main__":
    unittest.main()

"""OpenRouter model names: an inexact one stops the run, a paid one is pointed out, and a paid turn says its cost.
OpenRouter's model list is faked; nothing is sent to OpenRouter."""
import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from legion_of_agents import cli, core, providers
from legion_of_agents.util import TurnError
from helpers import FakeServer, TempHome, openai_answer

CATALOG = [{"id": "google/gemma-4-26b-a4b-it", "pricing": {"prompt": "0.0000001", "completion": "0.0000003"}},
           {"id": "google/gemma-4-26b-a4b-it:free", "pricing": {"prompt": "0", "completion": "0"}},
           {"id": "vendor/only-paid", "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
           {"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"}}]


def seat(model, **extra):
    return dict({"name": "critic", "provider": "openrouter", "model": model, "role": "reviewer"}, **extra)


class ModelCheck(TempHome):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(providers, "openrouter_catalog", return_value=CATALOG)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                cli.main(list(argv))
            code = 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            err.write("" if isinstance(e.code, int) else str(e.code))
        return code, out.getvalue(), err.getvalue()

    def test_exact_free_names_pass(self):
        for model in ("google/gemma-4-26b-a4b-it:free", "openrouter/free"):
            self.assertEqual(providers.openrouter_check(seat(model)), (None, None), model)

    def test_a_short_name_is_refused_with_the_exact_ones_free_first(self):
        error, _ = providers.openrouter_check(seat("gemma-4-26b-a4b-it"))
        self.assertIn("no model called gemma-4-26b-a4b-it", error)
        self.assertIn("google/gemma-4-26b-a4b-it:free (free) or google/gemma-4-26b-a4b-it (paid)", error)
        error, _ = providers.openrouter_check(seat("nothing/like-it"))
        self.assertIn("no model called nothing/like-it.", error)
        self.assertNotIn("Did you mean", error)

    def test_a_paid_model_runs_but_is_pointed_out(self):
        error, warning = providers.openrouter_check(seat("google/gemma-4-26b-a4b-it"))
        self.assertIsNone(error)
        self.assertIn("paid per use", warning)
        self.assertIn("the free version is google/gemma-4-26b-a4b-it:free", warning)
        self.assertNotIn("free version", providers.openrouter_check(seat("vendor/only-paid"))[1])

    def test_other_servers_and_no_network_are_not_checked(self):
        self.assertEqual(providers.openrouter_check(seat("anything", base_url="http://127.0.0.1:9/v1")), (None, None))
        self.assertEqual(providers.openrouter_check({"provider": "ollama", "model": "x"}), (None, None))
        with mock.patch.object(providers, "openrouter_catalog", side_effect=TurnError("offline")):
            self.assertEqual(providers.openrouter_check(seat("gemma-4-26b-a4b-it")), (None, None))

    def test_start_stops_before_creating_a_run(self):
        code, _, err = self.run_cli("new", "goal", "--seat", "claude@builder",
                                    "--seat", "critic=openrouter:gemma-4-26b-a4b-it@reviewer")
        self.assertEqual(code, 1)
        self.assertIn("seat critic: OpenRouter has no model called gemma-4-26b-a4b-it", err)
        self.assertFalse((Path(self.home) / "runs").exists() and any((Path(self.home) / "runs").iterdir()))

    def test_start_with_a_paid_model_warns_and_goes_on(self):
        code, out, err = self.run_cli("new", "goal", "--seat", "claude@builder",
                                      "--seat", "critic=openrouter:google/gemma-4-26b-a4b-it@reviewer")
        self.assertEqual(code, 0)
        self.assertIn("seat critic: google/gemma-4-26b-a4b-it is paid per use", err)
        self.assertIn("created", out)

    def test_json_returns_the_notes_instead_of_printing_them(self):
        code, out, err = self.run_cli("new", "goal", "--json", "--seat", "claude@builder",
                                      "--seat", "critic=openrouter:google/gemma-4-26b-a4b-it@reviewer")
        self.assertEqual(code, 0)
        notes = json.loads(out)["notes"]
        self.assertEqual(len(notes), 1)
        self.assertIn("seat critic: google/gemma-4-26b-a4b-it is paid per use", notes[0])
        self.assertNotIn("paid", err)
        code, out, _ = self.run_cli("new", "goal", "--json", "--seat", "claude@builder",
                                    "--seat", "critic=openrouter:google/gemma-4-26b-a4b-it:free@reviewer")
        self.assertEqual(json.loads(out)["notes"], [])

    def test_a_graph_agent_is_checked_too(self):
        g = json.loads((Path(core.__file__).parent / "templates" / "review-loop.json").read_text(encoding="utf-8"))
        agent = next(n for n in g["nodes"] if n.get("type") == "agent")
        agent.update(provider="openrouter", model="gemma-4-26b-a4b-it")
        path = Path(self.home) / "g.legion.json"
        path.write_text(json.dumps(g), encoding="utf-8")
        code, _, err = self.run_cli("new", "goal", "--graph", str(path))
        self.assertEqual(code, 1)
        self.assertIn(f"agent {agent['id']}: OpenRouter has no model called gemma-4-26b-a4b-it", err)

    def test_setup_will_not_save_an_inexact_name(self):
        code, _, err = self.run_cli("setup", "--seat", "claude@builder", "--seat", "openrouter:gemma-4-26b-a4b-it@reviewer")
        self.assertEqual(code, 1)
        self.assertIn("no model called", err)
        self.assertFalse((Path(self.home) / "config.json").exists())


class TurnCost(TempHome):
    def setUp(self):
        super().setUp()
        self.srv = FakeServer()
        self.addCleanup(self.srv.close)
        os.environ["LEGION_TEST_OR_KEY"] = "fake-key"
        self.addCleanup(os.environ.pop, "LEGION_TEST_OR_KEY", None)
        self.team = [{"name": "claude", "provider": "claude", "role": "builder"},
                     seat("google/gemma-4-26b-a4b-it", base_url=self.srv.url + "/api/v1", api_key_env="LEGION_TEST_OR_KEY")]
        self.run = Path(self.home) / "run"
        (self.run / "workspace").mkdir(parents=True)
        chat = core.Chat(self.run)
        chat.append("human", "claude", "continue", "goal")
        chat.append("claude", "critic", "continue", "please review")
        self.msgs = chat.read()

    def turn(self, usage, n):
        status, body = openai_answer('{"to": "claude", "status": "continue", "content": "ok"}')
        body.update(model="google/gemma-4-26b-a4b-it", usage=usage)
        self.srv.queue.append((status, body))
        out = io.StringIO()
        with redirect_stdout(out):
            core.do_turn("critic", self.team, dict(core.DEFAULT_SETTINGS, turn_timeout_seconds=30), self.msgs, self.run, {}, n)
        return out.getvalue()

    def test_a_paid_turn_says_what_it_cost_and_a_free_one_says_nothing(self):
        said = self.turn({"prompt_tokens": 900, "completion_tokens": 100, "cost": 9.3555e-05}, 1)
        self.assertIn("charged $0.000094 for this turn (google/gemma-4-26b-a4b-it)", said)
        self.assertNotIn("charged", self.turn({"prompt_tokens": 900, "completion_tokens": 100, "cost": 0}, 2))
        self.assertNotIn("charged", self.turn({"prompt_tokens": 900, "completion_tokens": 100}, 3))


class CatalogAddress(TempHome):
    def test_the_list_can_come_from_another_address(self):
        srv = FakeServer()
        self.addCleanup(srv.close)
        srv.queue.append((200, {"data": CATALOG}))
        with mock.patch.dict(os.environ, {"LEGION_OPENROUTER_API": srv.url + "/api/v1/"}), \
                mock.patch.dict(providers._OPENROUTER_CACHE, clear=True):
            self.assertEqual(providers.openrouter_catalog(), CATALOG)
        self.assertEqual(srv.requests[0]["path"], "/api/v1/models")

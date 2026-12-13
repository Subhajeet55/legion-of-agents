"""Choosing seats: the --seat flag, the setup wizard, and the run commands."""
import io
import os
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from legion_of_agents import cli, core, keystore, providers
from helpers import FakeServer, TempHome, openai_answer

READY = {"claude": ("ready", "signed in"), "codex": ("ready", "logged in"), "gemini": ("ready", "ok"),
         "copilot": ("ready", "v1.0.125"),
         "ollama": ("off", "not running"), "openrouter": ("no-key", "no key"), "openai-compatible": ("manual", "")}


def run_cli(*argv, stdin_lines=None):
    out = io.StringIO()
    feed = iter(stdin_lines or [])
    with redirect_stdout(out), mock.patch("builtins.input", lambda prompt="": next(feed)):
        cli.main(list(argv))
    return out.getvalue()


class SeatFlag(unittest.TestCase):
    def test_parse_seat(self):
        self.assertEqual(cli.parse_seat("claude"),
                         {"name": None, "provider": "claude", "model": None, "role": None, "auth": None})
        self.assertEqual(cli.parse_seat("claude:opus@builder"),
                         {"name": None, "provider": "claude", "model": "opus", "role": "builder", "auth": None})
        self.assertEqual(cli.parse_seat("critic=openrouter:nvidia/nemotron-3.5-super-vl:free@reviewer"),
                         {"name": "critic", "provider": "openrouter", "model": "nvidia/nemotron-3.5-super-vl:free",
                          "role": "reviewer", "auth": None})
        self.assertEqual(cli.parse_seat("agy:gemini-4-hydrogen-low")["provider"], "gemini")  # alias
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            cli.parse_seat("gpt5")

    def test_team_from_specs_names_and_default_roles(self):
        team = cli.team_from_specs(["claude", "codex"])
        self.assertEqual([(s["name"], s["role"]) for s in team], [("claude", "builder"), ("codex", "reviewer")])
        team = cli.team_from_specs(["gemini", "claude:opus", "codex", "codex:gpt-6-luna"])
        self.assertEqual([s["name"] for s in team], ["gemini", "claude", "codex", "codex-2"])
        self.assertEqual([s["role"] for s in team], ["planner", "builder", "reviewer", "reviewer"])
        self.assertEqual(team[1]["model"], "opus")

    def test_a_builder_without_tools_may_write(self):
        with mock.patch.object(providers, "seat_extras", return_value={}):
            team = cli.team_from_specs(["openrouter:x/y:free@builder", "codex@reviewer"])
        self.assertTrue(team[0]["can_write"])
        self.assertNotIn("can_write", team[1])


class Wizard(TempHome):
    def test_three_seats_chosen_by_number_and_name(self):
        models = {"gemini": [("gemini-4-hydrogen-low", "Low")], "claude": [("opus", ""), ("sonnet", "")],
                  "codex": [("gpt-6-luna", "")]}
        answers = ["3",                                   # how many
                   "gemini", "1", "", "", "",             # seat 1: provider by name, model #1, defaults, subscription
                   "1", "sonnet", "", "writer", "2",      # seat 2: claude, model typed, own name, API key
                   "", "", "reviewer", "", "1",           # seat 3: suggested provider (codex), CLI default model
                   "15", "y"]                             # max turns, save
        with mock.patch.object(providers, "detect_all", return_value=READY), \
                mock.patch.object(providers, "list_models", side_effect=lambda p, show_all=False: models.get(p, [])), \
                mock.patch.object(cli, "read_secret", return_value="sk-ant-typed") as secret, \
                mock.patch.dict(os.environ, {"LEGION_KEYSTORE": "file"}), \
                mock.patch.object(keystore, "env_value", return_value=None):
            out = run_cli("setup", stdin_lines=answers)
        self.assertEqual(secret.call_count, 1)  # asked for the missing Anthropic key, hidden
        self.assertEqual(keystore.get("anthropic")[0], "sk-ant-typed")
        cfg = json.loads((Path(self.home) / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["seats"], [
            {"name": "gemini", "provider": "gemini", "role": "planner", "model": "gemini-4-hydrogen-low"},
            {"name": "writer", "provider": "claude", "role": "builder", "model": "sonnet", "auth": "api-key"},
            {"name": "codex", "provider": "codex", "role": "reviewer"}])
        self.assertNotIn("sk-ant-typed", (Path(self.home) / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["max_turns"], 15)
        self.assertIn("Saved to", out)

    def test_bad_answers_are_asked_again(self):
        answers = ["1", "9", "2",                         # 1 and 9 are out of range, then 2 seats
                   "nonsense", "claude", "", "", "", "",  # unknown provider, then claude
                   "codex", "", "", "claude", "Bad!", "reviewer-1", "",  # name taken, name invalid, then ok
                   "", "n"]                               # default max turns, do not save
        with mock.patch.object(providers, "detect_all", return_value=READY), \
                mock.patch.object(providers, "list_models", return_value=[]):
            out = run_cli("setup", stdin_lines=answers)
        self.assertIn("enter a number from 2 to 8", out)
        self.assertIn("unknown provider", out)
        self.assertIn("two seats are named 'claude'", out)
        self.assertIn("lowercase", out)
        self.assertIn("Not saved.", out)
        self.assertFalse((Path(self.home) / "config.json").exists())


class RunCommands(TempHome):
    def test_new_with_seats_snapshots_the_team(self):
        out = run_cli("new", "Build a thing", "--seat", "claude:opus@builder", "--seat", "codex@reviewer",
                      "--check", "python -m pytest -q", "--max-turns", "5")
        run = core.find_run()
        meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
        self.assertEqual([s["name"] for s in meta["team"]], ["claude", "codex"])
        self.assertEqual((meta["settings"]["max_turns"], meta["check_command"]), (5, "python -m pytest -q"))
        self.assertEqual(core.Chat(run).read()[0]["to"], "claude")
        self.assertIn("Team for this run", out)

    def test_saved_team_say_show_and_runs(self):
        (Path(self.home) / "config.json").write_text(json.dumps({"seats": [
            {"name": "a", "provider": "claude", "role": "builder"},
            {"name": "b", "provider": "codex", "role": "reviewer"}]}), encoding="utf-8")
        self.assertIn("1. a", run_cli("team"))
        run_cli("new", "Goal here", "--to", "b")
        run_cli("say", "Please hurry", "--to", "a")
        shown = run_cli("show")
        self.assertIn("#1", shown)
        self.assertIn("human -> b", shown)
        self.assertIn("Please hurry", shown)
        self.assertIn("open", run_cli("runs"))
        with self.assertRaises(SystemExit):
            run_cli("say", "hi", "--to", "nobody")

    def test_no_team_and_no_terminal_explains_what_to_do(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(SystemExit, "legion setup"):
                run_cli("new", "goal")


class ForScriptsAndEditors(TempHome):
    """What the VS Code extension relies on: JSON output, setup without questions, existing folders."""

    def test_setup_with_seats_asks_nothing_and_saves(self):
        out = run_cli("setup", "--seat", "gemini@planner", "--seat", "w=claude:sonnet@builder", "--max-turns", "9",
                      "--check", "pytest -q", "--json")
        data = json.loads(out)
        self.assertEqual([s["name"] for s in data["seats"]], ["gemini", "w"])
        saved = json.loads((Path(self.home) / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["max_turns"], saved["check_command"]), (9, "pytest -q"))
        team = json.loads(run_cli("team", "--json"))
        self.assertEqual(team["seats"][1], {"name": "w", "provider": "claude", "model": "sonnet", "role": "builder"})
        with self.assertRaisesRegex(SystemExit, "at least 2"):
            run_cli("setup", "--seat", "claude")

    def test_new_json_runs_json_and_an_existing_folder(self):
        project = Path(self.home) / "my-project"
        project.mkdir()
        info = json.loads(run_cli("new", "Fix the bug", "--seat", "claude", "--seat", "codex",
                                  "--workspace", str(project), "--json"))
        self.assertEqual(Path(info["workspace"]), project.resolve())
        self.assertFalse((Path(info["path"]) / "workspace").exists())  # no empty folder made
        runs = json.loads(run_cli("runs", "--json"))
        self.assertEqual([r["id"] for r in runs], [info["id"]])
        self.assertEqual((runs[0]["turns"], runs[0]["finished"], runs[0]["goal"]), (0, False, "Fix the bug"))
        self.assertEqual(json.loads(run_cli("runs", "--json", "--last", "0")), [])
        with self.assertRaisesRegex(SystemExit, "does not exist"):
            run_cli("new", "x", "--seat", "claude", "--seat", "codex", "--workspace", str(project / "nope"))

    def test_here_means_the_current_folder(self):
        project = Path(self.home) / "here"
        project.mkdir()
        old = Path.cwd()
        try:
            import os
            os.chdir(project)
            info = json.loads(run_cli("new", "x", "--seat", "claude", "--seat", "codex", "--here", "--json"))
        finally:
            os.chdir(old)
        self.assertEqual(Path(info["workspace"]), project.resolve())

    def test_providers_and_models_json(self):
        with mock.patch.object(providers, "detect_all", return_value=READY):
            data = json.loads(run_cli("providers", "--json"))
        self.assertEqual(data["claude"]["state"], "ready")
        self.assertIn("setup", data["openrouter"])
        with mock.patch.object(providers, "list_models", return_value=[("m1", "first")]):
            self.assertEqual(json.loads(run_cli("models", "codex", "--json")), [{"id": "m1", "description": "first"}])

    def test_two_runs_in_the_same_second_get_different_folders(self):
        team = cli.team_from_specs(["claude", "codex"])
        a = core.create_run("same goal", team, core.DEFAULT_SETTINGS)
        b = core.create_run("same goal", team, core.DEFAULT_SETTINGS)
        self.assertNotEqual(a, b)


class EndToEnd(TempHome):
    """The whole loop: a builder writes code, a reviewer approves, the check runs, the run finishes."""

    def test_two_fake_models_finish_a_run(self):
        def responder(body):
            if body["model"] == "fake-builder":
                return openai_answer(json.dumps({"to": "reviewer", "status": "continue", "content": "Wrote add.py.",
                                                 "files": [{"path": "add.py", "content": "def add(a, b):\n    return a + b\n"}]}))
            return openai_answer(json.dumps({"to": "builder", "status": "done", "content": "add.py is correct."}))
        srv = FakeServer(responder)
        try:
            common = {"provider": "openai-compatible", "base_url": srv.url + "/v1", "response_format": "json_schema"}
            team = [dict(common, name="builder", model="fake-builder", role="builder", can_write=True),
                    dict(common, name="reviewer", model="fake-reviewer", role="reviewer")]
            check = f'"{sys.executable}" -c "from add import add; assert add(2, 3) == 5"'
            run = core.create_run("Write add(a, b) in add.py", team, dict(core.DEFAULT_SETTINGS, poll_seconds=0.05),
                                  check=check)
            with redirect_stdout(io.StringIO()):
                core.watch(run)
        finally:
            srv.close()
        msgs = core.Chat(run).read()
        self.assertEqual([(m["from"], m["to"], m["status"]) for m in msgs], [
            ("human", "builder", "continue"), ("builder", "reviewer", "continue"),
            ("reviewer", "builder", "done"), ("system", "human", "done")])
        self.assertIn("passed", msgs[-1]["content"])
        self.assertTrue(core.load_state(run)["finished"])
        self.assertTrue((run / "workspace" / "add.py").exists())

        # A message from you reopens a finished run; the watcher handles it like any other.
        core.Chat(run).append("human", "builder", "continue", "one more thing")
        srv = FakeServer(responder)
        try:
            meta = core.read_json(run / "run.json")
            meta["team"] = [dict(s, base_url=srv.url + "/v1") for s in meta["team"]]
            (run / "run.json").write_text(json.dumps(meta), encoding="utf-8")
            state = core.load_state(run)
            self.assertTrue(state["finished"])
            msgs = core.Chat(run).read()
            core.handle(msgs[-1], msgs, core.Chat(run), run, meta, state)
            self.assertFalse(state["finished"])
        finally:
            srv.close()

    def test_a_run_in_an_existing_project_folder(self):
        project = Path(self.home) / "project"
        project.mkdir()
        (project / "README.md").write_text("my project\n")
        prompts = []

        def responder(body):
            prompts.append(body["messages"][0]["content"])
            if body["model"] == "b":
                return openai_answer(json.dumps({"to": "reviewer", "status": "continue", "content": "added",
                                                 "files": [{"path": "src/new.py", "content": "X = 1\n"}]}))
            return openai_answer(json.dumps({"to": "builder", "status": "done", "content": "ok"}))
        srv = FakeServer(responder)
        try:
            common = {"provider": "openai-compatible", "base_url": srv.url + "/v1"}
            team = [dict(common, name="builder", model="b", role="builder", can_write=True),
                    dict(common, name="reviewer", model="r", role="reviewer")]
            run = core.create_run("add src/new.py", team, dict(core.DEFAULT_SETTINGS, poll_seconds=0.05),
                                  workspace=project)
            with redirect_stdout(io.StringIO()):
                core.watch(run)
        finally:
            srv.close()
        self.assertEqual((project / "src" / "new.py").read_text(), "X = 1\n")
        self.assertIn("existing project", prompts[0])
        self.assertIn("--- README.md ---\nmy project", prompts[0])
        self.assertFalse((run / "workspace").exists())

    def test_a_failing_check_sends_the_work_back(self):
        replies = iter([  # in call order: builder, reviewer, (check fails) reviewer, builder, reviewer
            json.dumps({"to": "reviewer", "status": "continue", "content": "v1", "files": [{"path": "ok.txt", "content": "no"}]}),
            json.dumps({"to": "builder", "status": "done", "content": "approved"}),
            json.dumps({"to": "builder", "status": "continue", "content": "the check failed; ok.txt must say yes"}),
            json.dumps({"to": "reviewer", "status": "continue", "content": "v2", "files": [{"path": "ok.txt", "content": "yes"}]}),
            json.dumps({"to": "builder", "status": "done", "content": "approved again"})])
        srv = FakeServer(lambda body: openai_answer(next(replies)))
        try:
            common = {"provider": "openai-compatible", "base_url": srv.url + "/v1"}
            team = [dict(common, name="builder", model="m", role="builder", can_write=True),
                    dict(common, name="reviewer", model="m", role="reviewer")]
            check = f'"{sys.executable}" -c "import sys; sys.exit(open(\'ok.txt\').read() != \'yes\')"'
            run = core.create_run("make ok.txt say yes", team, dict(core.DEFAULT_SETTINGS, poll_seconds=0.05), check=check)
            with redirect_stdout(io.StringIO()):
                core.watch(run)
        finally:
            srv.close()
        msgs = core.Chat(run).read()
        failed = [m for m in msgs if m["from"] == "system" and m["to"] == "reviewer"]
        self.assertEqual(len(failed), 1)
        self.assertIn("failed", failed[0]["content"])
        self.assertEqual(msgs[-1]["status"], "done")
        self.assertIn("passed", msgs[-1]["content"])
        self.assertEqual(core.load_state(run)["turns"], 5)


if __name__ == "__main__":
    unittest.main()

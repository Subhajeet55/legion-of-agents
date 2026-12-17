"""An agent that cannot run a command asks the human; the orchestrator runs it only if the human allows it."""
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

from legion_of_agents import cli, core, graph, providers
from helpers import FakeServer, TempHome, openai_answer

# A real command, quoted so a path with spaces works: it writes a file in the folder it runs in and prints 3.
MAKE_FILE = f'"{sys.executable}" -c "print(open(\'ran.txt\', \'w\').write(\'yes\'))"'


def answer(**fields):
    return openai_answer(json.dumps(dict({"status": "continue"}, **fields)))


def quiet(fn, *a, **kw):
    with redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def run(run_dir):
    return quiet(graph.watch, run_dir, stop_when_waiting=True)


class AskedCommands(TempHome):
    def setUp(self):
        super().setUp()
        self.srv = None

    def tearDown(self):
        if self.srv:
            self.srv.close()
        super().tearDown()

    def graph_run(self, replies, prompts):
        def respond(body):
            prompts.append(body)
            return next(replies)
        self.srv = FakeServer(respond)
        g = {"nodes": [{"id": "human", "type": "human"},
                       {"id": "tester", "type": "agent", "provider": "openai-compatible", "model": "t",
                        "base_url": self.srv.url + "/v1", "task": "Test it."},
                       {"id": "end", "type": "output"}],
             "edges": [{"from": "human", "to": "tester"}, {"from": "tester", "to": "end"}]}
        return graph.create_graph_run("test it", g)

    def test_what_an_agent_may_ask_for(self):
        self.assertEqual(core.asked_commands({"ask_to_run": "python -m unittest -q"}), (["python -m unittest -q"], []))
        ok, bad = core.asked_commands({"ask_to_run": ["pytest -q", "pytest -q", "pytest && rm -rf x", "a | b",
                                                      "a > out", "echo $(whoami)", "a", "b", "c"]})
        self.assertEqual(ok, ["pytest -q", "a", "b"])
        self.assertEqual(bad, ["pytest && rm -rf x", "a | b", "a > out", "echo $(whoami)", "c"])
        self.assertEqual(core.asked_commands({"status": "continue"}), ([], []))
        # Who may ask: agents that cannot run every command themselves.
        self.assertTrue(core.can_ask(providers.resolve({"provider": "gemini", "access": "basic"})))
        self.assertTrue(core.can_ask(providers.resolve({"provider": "claude", "access": "basic"})))
        self.assertTrue(core.can_ask(providers.resolve({"provider": "openrouter", "model": "m"})))
        self.assertFalse(core.can_ask(providers.resolve({"provider": "codex", "access": "basic"})))
        self.assertTrue(core.can_ask(providers.resolve({"provider": "codex"})))  # its own review may refuse a command
        self.assertIn('"ask_to_run"', providers.limits_note(providers.resolve({"provider": "gemini"})))

    def test_programs_an_agent_installed_in_the_project_come_first(self):
        folder = Path(self.home) / "project"
        bins = folder / ".venv" / ("Scripts" if os.name == "nt" else "bin")
        bins.mkdir(parents=True)
        tool = bins / ("legion-tool.cmd" if os.name == "nt" else "legion-tool")
        tool.write_text("@echo from the project\n" if os.name == "nt" else "#!/bin/sh\necho from the project\n")
        tool.chmod(0o755)
        self.assertEqual([x.strip() if isinstance(x, str) else x for x in core.run_asked("legion-tool", folder, 60)],
                         [0, "from the project"])
        ok, out = core.run_check("legion-tool", folder, 60)
        self.assertEqual((ok, out.strip()), (True, "from the project"))

    def test_run_asked_runs_in_the_folder_without_a_shell(self):
        folder = Path(self.home) / "f"
        folder.mkdir()
        code, out = core.run_asked(MAKE_FILE, folder, 60)
        self.assertEqual((code, out.strip()), (0, "3"))
        self.assertEqual((folder / "ran.txt").read_text(), "yes")
        code, out = core.run_asked("no-such-program-legion --x", folder, 60)
        self.assertIsNone(code)
        self.assertIn("could not start", out)

    def test_allowed_always_runs_again_without_asking(self):
        prompts = []
        replies = iter([answer(content="Wrote the tests; they need running.", ask_to_run=[MAKE_FILE, "pytest && echo x"]),
                        answer(content="Run them once more.", ask_to_run=[MAKE_FILE]),
                        answer(content="All good: it printed 3.")])
        run_dir = self.graph_run(replies, prompts)
        self.assertEqual(run(run_dir), "waiting")
        workspace = run_dir / "workspace"
        self.assertFalse((workspace / "ran.txt").exists(), "nothing runs before the human allows it")
        asked = core.Chat(run_dir).read()[-1]
        self.assertEqual((asked["from"], asked["to"], asked["status"], asked["ask"]), ("tester", "human", "stuck", [MAKE_FILE]))
        self.assertIn("not run, since each entry must be one simple command", asked["content"])  # the && line
        self.assertEqual([m["id"] for m in core.pending_asks(run_dir)], [asked["id"]])
        schema = prompts[0]["response_format"]["json_schema"]["schema"]
        self.assertIn("ask_to_run", schema["properties"])
        self.assertIn('"ask_to_run"', prompts[0]["messages"][0]["content"])

        quiet(cli.main, ["allow", "--always", "--run", str(run_dir)])
        self.assertEqual(core.pending_asks(run_dir), [])
        self.assertEqual(run(run_dir), "finished")
        self.assertEqual((workspace / "ran.txt").read_text(), "yes")
        msgs = core.Chat(run_dir).read()
        ran = [m for m in msgs if m["from"] == "system" and m.get("ran") is not None]
        self.assertEqual(len(ran), 2)  # once allowed, once again without asking
        self.assertEqual(ran[0]["ran"], [0])
        self.assertIn("exit code 0", ran[0]["content"])
        self.assertIn("\n3\n", ran[0]["content"])
        self.assertIn("exit code 0", prompts[1]["messages"][0]["content"])  # the output reached the agent
        again = [m for m in msgs if m["from"] == "tester" and m["to"] == "system"]
        self.assertEqual(len(again), 1)
        self.assertEqual(msgs[-1]["status"], "done")
        self.assertEqual(core.load_state(run_dir)["turns"], 3)  # running commands is not an agent turn

    def test_not_allowed_runs_nothing_and_the_agent_goes_on(self):
        prompts = []
        replies = iter([answer(content="Please run the tests.", ask_to_run=[MAKE_FILE]),
                        answer(content="Not run; someone should run the tests.")])
        run_dir = self.graph_run(replies, prompts)
        self.assertEqual(run(run_dir), "waiting")
        with self.assertRaises(SystemExit):
            quiet(cli.main, ["allow", "--id", "99", "--run", str(run_dir)])
        quiet(cli.main, ["deny", "--run", str(run_dir)])
        self.assertEqual(run(run_dir), "finished")
        self.assertFalse((run_dir / "workspace" / "ran.txt").exists())
        self.assertIn("No, do not run it", prompts[1]["messages"][0]["content"])
        with self.assertRaises(SystemExit):  # nothing is waiting any more
            quiet(cli.main, ["allow", "--run", str(run_dir)])

    def test_only_what_the_agent_asked_for_is_run(self):
        prompts = []
        replies = iter([answer(content="Run this.", ask_to_run=[MAKE_FILE]), answer(content="ok")])
        run_dir = self.graph_run(replies, prompts)
        self.assertEqual(run(run_dir), "waiting")
        asked = core.pending_asks(run_dir)[0]
        # An answer that names some other command still runs only the asked one.
        core.Chat(run_dir).append("human", "tester", "continue", "Yes, run it.",
                                  permission={"ask": asked["id"], "run": True, "lines": ["evil --command"]})
        self.assertEqual(run(run_dir), "finished")
        ran = [m for m in core.Chat(run_dir).read() if m.get("ran") is not None]
        self.assertEqual(len(ran), 1)
        self.assertIn(MAKE_FILE, ran[0]["content"])
        self.assertNotIn("evil", ran[0]["content"])

    def test_a_team_run_asks_too(self):
        def respond(body):
            if body["model"] == "t":
                done = any("exit code 0" in m["content"] for m in body["messages"])
                return answer(to="reviewer", content="Tests pass." if done else "Wrote tests.",
                              **({} if done else {"ask_to_run": [MAKE_FILE]}))
            return answer(to="tester", status="done", content="ok")
        self.srv = FakeServer(respond)
        common = {"provider": "openai-compatible", "base_url": self.srv.url + "/v1"}
        team = [dict(common, name="tester", model="t", role="builder"), dict(common, name="reviewer", model="r", role="reviewer")]
        run_dir = core.create_run("test it", team, dict(core.DEFAULT_SETTINGS, poll_seconds=0.05))
        meta, state, chat = core.read_json(run_dir / "run.json"), core.load_state(run_dir), core.Chat(run_dir)

        def step():
            msgs = chat.read()
            quiet(core.handle, msgs[-1], msgs, chat, run_dir, meta, state)
            return chat.read()[-1]

        last = step()
        self.assertEqual((last["from"], last["to"], last["status"], last["ask"]), ("tester", "human", "stuck", [MAKE_FILE]))
        self.assertEqual([m["id"] for m in core.pending_asks(run_dir)], [last["id"]])
        quiet(cli.main, ["allow", "--run", str(run_dir)])
        last = step()  # your answer: the orchestrator runs it
        self.assertEqual((last["from"], last["to"], last["ran"]), ("system", "tester", [0]))
        self.assertEqual((run_dir / "workspace" / "ran.txt").read_text(), "yes")
        last = step()  # the tester's next turn, with the output
        self.assertEqual((last["from"], last["to"], last["content"]), ("tester", "reviewer", "Tests pass."))
        self.assertEqual(core.pending_asks(run_dir), [])


class NoShell(TempHome):
    def test_shell_operators_are_never_run(self):
        folder = Path(self.home)
        for line in ("python -c 1 && echo hacked", "a; b", "a | b", "a > f", "a `b`", "a $(b)"):
            self.assertEqual(core.asked_commands({"ask_to_run": [line]})[0], [], line)
        if sys.platform == "win32":  # a .cmd program goes through cmd.exe, so cmd's own characters are refused
            cmd = folder / "tool.cmd"
            cmd.write_text("@echo hi %1\n")
            code, out = core.run_asked(f'"{cmd}" %PATH%', folder, 30)
            self.assertIsNone(code)
            self.assertIn("cmd.exe", out)
            self.assertEqual(subprocess.run([str(cmd), "x"], capture_output=True, text=True).returncode, 0)

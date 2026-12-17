"""What agent CLIs may not do unattended: the note in their prompt, and a clear retry when Antigravity ends a turn
because a command was refused (found in a live run: agy then answers with nothing at all)."""
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

from legion_of_agents import core, graph, providers
from helpers import TempHome

# What agy printed in the live run, cut down: a refused command, then an empty result.
AGY_REFUSED = "\n".join(json.dumps(e) for e in [
    {"event": "step_update", "step_update": {"state": "ERROR", "step_type": "tool", "tool_name": "run_command",
                                             "tool_info": {"name": "run_command", "parameters": {"CommandLine": "Get-ChildItem -Force"},
                                                           "error": {"type": "TOOL_ERROR", "message": "permission check failed for unsandboxed \"Get-ChildItem -Force\": user denied permission to run command"}}}},
    {"event": "result", "result": {"status": "SUCCESS", "response": "", "denied_actions": [{"action": "command", "display_name": "Bash"}]}},
])
AGY_OK = json.dumps({"event": "result", "result": {"status": "SUCCESS", "structured_output": {"status": "continue", "content": "Plan: 1. write it."}}})


class Notes(TempHome):
    def test_each_cli_is_told_what_it_may_run(self):
        claude = providers.limits_note(providers.resolve({"provider": "claude", "access": "basic"}))
        self.assertIn("only commands that start with python, py, pytest, node", claude)
        self.assertNotIn("ends your turn", claude)
        gemini = providers.limits_note(providers.resolve({"provider": "gemini", "access": "basic"}))
        self.assertIn("cannot run shell commands here, not even to list", gemini)
        self.assertIn("ends your turn with no reply", gemini)
        allowed = providers.limits_note(providers.resolve(
            {"provider": "gemini", "settings": {"permissions": {"allow": ["command(python)", "read_file(/x)"]}}}))
        self.assertIn("only commands that start with python.", allowed)
        self.assertEqual(providers.limits_note(providers.resolve({"provider": "codex", "access": "basic"})), "")
        self.assertEqual(providers.limits_note(providers.resolve({"provider": "claude", "allowed_tools": ["Bash"]})), "")


class AgyRefusal(TempHome):
    def setUp(self):
        super().setUp()
        self.outputs, self.prompts = [], []

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            self.prompts.append(json.loads(stdin)["message"]["content"])
            return 0, self.outputs.pop(0), "jetski: no output produced", 1.0
        self.real, providers.run_process = providers.run_process, fake_run

    def tearDown(self):
        providers.run_process = self.real
        super().tearDown()

    def call(self):
        seat = providers.resolve({"provider": "gemini", "exe": [sys.executable]})
        return providers.call_antigravity(seat, "prompt", {"workspace": Path(self.home), "turn_dir": Path(self.home),
                                                           "tag": "t", "schema": {}, "timeout": 60})

    def test_an_empty_turn_after_a_refused_command_says_which(self):
        self.outputs = [AGY_REFUSED]
        with self.assertRaises(providers.Refused) as caught:
            self.call()
        self.assertIn("Get-ChildItem -Force", str(caught.exception))
        self.assertIn("jetski", caught.exception.raw)  # the output still reaches the turn log
        self.outputs = [AGY_OK]
        self.assertEqual(self.call()[0]["content"], "Plan: 1. write it.")

    def test_a_graph_agent_is_retried_with_the_reason_and_succeeds(self):
        self.outputs = [AGY_REFUSED, AGY_OK]
        g = {"nodes": [{"id": "human", "type": "human"},
                       {"id": "planner", "type": "agent", "provider": "gemini", "exe": [sys.executable], "task": "Plan."},
                       {"id": "end", "type": "output"}],
             "edges": [{"from": "human", "to": "planner"}, {"from": "planner", "to": "end"}]}
        run_dir = graph.create_graph_run("plan it", g)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(graph.watch(run_dir, stop_when_waiting=True), "finished")
        self.assertIn("cannot run shell commands here", self.prompts[0])
        self.assertIn("YOUR PREVIOUS TURN ENDED EARLY", self.prompts[1])
        self.assertIn("Get-ChildItem -Force", self.prompts[1])
        self.assertNotIn("Do not redo the work", self.prompts[1])
        logs = sorted(p.name for p in (run_dir / "turns").glob("*.txt"))
        self.assertEqual(logs, ["001-planner-retry.txt", "001-planner.txt"])

    def test_refused_twice_is_reported_plainly(self):
        self.outputs = [AGY_REFUSED, AGY_REFUSED]
        g = {"nodes": [{"id": "human", "type": "human"},
                       {"id": "planner", "type": "agent", "provider": "gemini", "exe": [sys.executable], "task": "Plan."},
                       {"id": "end", "type": "output"}],
             "edges": [{"from": "human", "to": "planner"}, {"from": "planner", "to": "end"}]}
        run_dir = graph.create_graph_run("plan it", g)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(graph.watch(run_dir, stop_when_waiting=True), "waiting")
        last = core.Chat(run_dir).read()[-1]
        self.assertEqual(last["status"], "stuck")
        self.assertIn("may not run unattended (Get-ChildItem -Force)", last["content"])
        self.assertNotIn("malformed", last["content"])

    def test_a_team_seat_gets_the_same_retry(self):
        self.outputs = [AGY_REFUSED, json.dumps({"event": "result", "result": {"status": "SUCCESS", "structured_output":
                                                                                {"to": "human", "status": "done", "content": "ok"}}})]
        team = [{"name": "g", "provider": "gemini", "exe": [sys.executable], "role": "builder"},
                {"name": "c", "provider": "codex", "role": "reviewer"}]
        run_dir = core.create_run("say ok", team, dict(core.DEFAULT_SETTINGS))
        meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        reply, _ = core.do_turn("g", meta["team"], meta["settings"], core.Chat(run_dir).read(), run_dir, meta, 1)
        self.assertEqual(reply["content"], "ok")
        self.assertIn("cannot run shell commands here", self.prompts[0])
        self.assertIn("YOUR PREVIOUS TURN ENDED EARLY", self.prompts[1])

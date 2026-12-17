"""GitHub Copilot seats, through the Copilot CLI. The event shapes below are cut down from live runs of
Copilot CLI 1.0.125: it reads no prompt from stdin, keeps going after a refused command, and ends with a
final answer."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from legion_of_agents import core, providers
from helpers import TempHome

REPLY = {"to": "human", "status": "done", "content": "Wrote note.txt; mkdir was refused."}


def events(*items):
    return "\n".join(json.dumps(e) for e in items)


def denied(call_id, command):
    return [{"type": "tool.execution_start", "data": {"toolCallId": call_id, "toolName": "powershell",
                                                      "arguments": {"command": command}}},
            {"type": "tool.execution_complete", "data": {"toolCallId": call_id, "success": False, "error": {
                "message": "Permission denied because no interactive user response was available.", "code": "denied"}}}]


START = {"type": "session.start", "data": {"copilotVersion": "1.0.125"}}
WROTE = [{"type": "tool.execution_start", "data": {"toolCallId": "c2", "toolName": "apply_patch",
                                                   "arguments": "*** Begin Patch\n*** Add File: note.txt\n+ok\n*** End Patch\n"}},
         {"type": "tool.execution_complete", "data": {"toolCallId": "c2", "success": True,
                                                      "result": {"content": "Added 1 file(s): note.txt"}}}]
COMMENTARY = {"type": "assistant.message", "data": {"phase": "commentary", "content": "I am looking at the folder first."}}
DELTA = {"type": "assistant.message_delta", "data": {"deltaContent": "streamed piece"}}
FINAL = {"type": "assistant.message", "data": {"phase": "final_answer", "content": "Done.\n" + json.dumps(REPLY)}}


def result(requests=1):
    return {"type": "result", "exitCode": 0, "usage": {"premiumRequests": requests}}


class CopilotTurn(TempHome):
    def setUp(self):
        super().setUp()
        self.outputs, self.calls = [], []

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            prompt_file = None
            text = cmd[cmd.index("-p") + 1]
            if "are in the file " in text:
                prompt_file = text.split("are in the file ")[1].split(". Read")[0]
            self.calls.append({"cmd": cmd, "stdin": stdin, "cwd": cwd, "env": env, "file": prompt_file,
                               "file_text": Path(prompt_file).read_text(encoding="utf-8") if prompt_file else None})
            out, err = self.outputs.pop(0)
            return 0, out, err, 2.0
        self.real, providers.run_process = providers.run_process, fake_run

    def tearDown(self):
        providers.run_process = self.real
        super().tearDown()

    def call(self, prompt="Build it.", **seat):
        seat = providers.resolve({"provider": "copilot", "exe": [sys.executable], **seat})
        ctx = {"workspace": Path(self.home), "turn_dir": Path(self.home), "tag": "t", "schema": {}, "timeout": 60,
               "extra_dirs": ["D:/other"]}
        out = io.StringIO()
        with redirect_stdout(out):
            value, raw, secs = providers.call_copilot(seat, prompt, ctx)
        return value, raw, out.getvalue()

    def test_a_turn_runs_copilot_unattended_and_reads_its_final_answer(self):
        self.outputs = [(events(START, DELTA, COMMENTARY, *WROTE, FINAL, result()), "")]
        value, raw, printed = self.call(model="gpt-6-astra", effort="low", deny_tools=["shell(git push)"])
        cmd = self.calls[0]["cmd"]
        self.assertEqual(cmd[cmd.index("-p") + 1], "Build it.")
        for flag in ("--output-format", "--no-ask-user", "--disable-builtin-mcps", "--model=gpt-6-astra",
                     "--reasoning-effort=low", "--allow-tool=write", "--allow-tool=shell(python:*)",
                     "--deny-tool=shell(git push)", "--add-dir=D:/other"):
            self.assertIn(flag, cmd)
        self.assertEqual(self.calls[0]["stdin"], "")  # a closed, empty stdin: never waits for input
        self.assertEqual(core.extract_reply(value), REPLY)
        self.assertIn("<the prompt above>", raw)
        self.assertNotIn("streamed piece", raw)  # the pieces are dropped, the whole messages kept
        self.assertIn("Added 1 file(s)", raw)
        self.assertEqual(printed, "")

    def test_a_long_prompt_goes_in_a_temp_file_that_is_removed_after(self):
        self.outputs = [(events(START, FINAL, result()), "")]
        long_prompt = "Build it. " + "x" * 200_000
        value, raw, _ = self.call(long_prompt)
        call = self.calls[0]
        self.assertIsNotNone(call["file"])
        self.assertEqual(call["file_text"], long_prompt)
        self.assertFalse(os.path.exists(call["file"]))
        self.assertNotIn(long_prompt, call["cmd"])
        self.assertEqual(core.extract_reply(value), REPLY)

    @unittest.skipUnless(os.name == "nt", "cmd.exe wrappers are a Windows matter")
    def test_a_cmd_wrapper_always_gets_the_file(self):
        self.assertFalse(providers.fits_command_line(["C:/npm/copilot.cmd", "-p", "short"]))
        self.assertTrue(providers.fits_command_line(["C:/x/copilot.exe", "-p", "short"]))

    def test_a_refused_command_is_noted_and_the_answer_still_counts(self):
        self.outputs = [(events(START, *denied("c1", "mkdir out"), *WROTE, FINAL, result()), "")]
        value, _, printed = self.call()
        self.assertEqual(core.extract_reply(value), REPLY)
        self.assertIn("copilot was refused 1 tool call(s): mkdir out", printed)

    def test_no_answer_after_a_refusal_asks_for_a_retry(self):
        self.outputs = [(events(START, *denied("c1", "Remove-Item build"), result()), "")]
        with self.assertRaises(providers.Refused) as caught:
            self.call()
        self.assertIn("Remove-Item build", str(caught.exception))

    def test_no_answer_says_why_and_how_to_sign_in(self):
        self.outputs = [(events(START, {"type": "session.error", "data": {"message": "Not authenticated: 401"}}), "")]
        with self.assertRaises(providers.TurnError) as caught:
            self.call()
        self.assertIn("Not authenticated: 401", str(caught.exception))
        self.assertIn("run: copilot login", str(caught.exception))
        self.outputs = [("", "model is busy, try again")]
        with self.assertRaises(providers.TurnError) as caught:
            self.call()
        self.assertIn("model is busy", str(caught.exception))
        self.assertNotIn("copilot login", str(caught.exception))

    def test_a_turn_that_costs_more_than_one_request_says_so(self):
        self.outputs = [(events(START, FINAL, result(3)), "")]
        _, _, printed = self.call()
        self.assertIn("used 3 requests from your Copilot allowance", printed)

    def test_copilot_sees_no_api_keys(self):
        self.outputs = [(events(START, FINAL, result()), "")]
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test", "ANTHROPIC_API_KEY": "sk-ant-test"}):
            self.call()
        env = self.calls[0]["env"]
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)


class CopilotSeat(TempHome):
    def test_what_it_may_run(self):
        seat = providers.resolve({"provider": "copilot", "access": "basic"})
        self.assertEqual(providers.allowed_commands(seat), ["python", "py", "pytest", "node"])
        note = providers.limits_note(seat)
        self.assertIn("only commands that start with python, py, pytest, node. Any other command is refused.", note)
        self.assertNotIn("even one that only lists", note)  # Copilot runs commands that only read
        self.assertIsNone(providers.allowed_commands(providers.resolve({"provider": "copilot", "allow_tools": ["write", "shell"]})))
        self.assertIsNone(providers.allowed_commands(providers.resolve({"provider": "copilot", "extra_args": ["--allow-all"]})))
        self.assertIn("cannot run shell commands here: they are refused",
                      providers.limits_note(providers.resolve({"provider": "copilot", "allow_tools": ["write"]})))

    def test_names_and_models(self):
        self.assertEqual(providers.canonical("GitHub-Copilot"), "copilot")
        self.assertEqual(providers.PROVIDERS["copilot"]["kind"], "copilot")
        self.assertEqual([m for m, _ in providers.list_models("copilot")], ["auto"])
        self.assertIsNone(providers.auth_error({"provider": "copilot"}))
        self.assertIn("only for claude, codex and gemini", providers.auth_error({"provider": "copilot", "auth": "api-key"}))

    def test_ready_means_it_starts(self):
        with mock.patch.object(providers, "resolve_exe", return_value=None):
            self.assertEqual(providers.detect_copilot()[0], "missing")
        with mock.patch.object(providers, "resolve_exe", return_value="copilot"), \
                mock.patch.object(providers, "_quick", return_value=(0, "GitHub Copilot CLI 1.0.125.\n")):
            state, detail = providers.detect_copilot()
        self.assertEqual(state, "ready")
        self.assertIn("v1.0.125", detail)


if __name__ == "__main__":
    unittest.main()

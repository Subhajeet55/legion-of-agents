"""Ollama and OpenAI-compatible (OpenRouter) seats, against a fake server. No real model or key is used."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from legion_of_agents import core
from legion_of_agents.util import TurnError
from helpers import FakeServer, openai_answer


def make_run(team):
    run = Path(tempfile.mkdtemp())
    (run / "workspace").mkdir()
    (run / "workspace" / "app.py").write_text("print('hi')\n")
    (run / "workspace" / "blob.bin").write_bytes(b"\0\1\2")
    chat = core.Chat(run)
    chat.append("human", team[0]["name"], "continue", "Make app.py greet")
    chat.append(team[0]["name"], team[1]["name"], "continue", "Please improve app.py")
    return run, chat.read()


class OllamaSeat(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer()
        self.team = [{"name": "claude", "provider": "claude", "role": "builder"},
                     {"name": "oss", "provider": "ollama", "model": "some-model:cloud", "role": "reviewer",
                      "host": self.srv.url, "can_write": True, "options": {"num_ctx": 8192}}]
        self.run, self.msgs = make_run(self.team)
        self.settings = dict(core.DEFAULT_SETTINGS, turn_timeout_seconds=30)

    def tearDown(self):
        self.srv.close()

    def turn(self, n=1):
        return core.do_turn("oss", self.team, self.settings, self.msgs, self.run, {}, n)

    def test_request_snapshot_and_file_writes(self):
        reply = {"to": "claude", "status": "continue", "content": "Rewrote app.py; please run it.",
                 "files": [{"path": "app.py", "content": "print('hello')\n"}, {"path": "../evil.py", "content": "x"}]}
        self.srv.queue.append((200, {"message": {"role": "assistant", "content": json.dumps(reply)}}))
        out, _ = self.turn()
        req = self.srv.requests[-1]
        body = req["body"]
        self.assertEqual(req["path"], "/api/chat")
        self.assertEqual((body["model"], body["stream"], body["options"]), ("some-model:cloud", False, {"num_ctx": 8192}))
        self.assertEqual(body["format"]["properties"]["to"]["enum"], ["claude", "human"])
        self.assertIn("files", body["format"]["properties"])
        prompt = body["messages"][0]["content"]
        self.assertIn("THIS SEAT HAS NO TOOLS", prompt)
        self.assertIn("--- app.py ---\nprint('hi')", prompt)
        self.assertIn("blob.bin (3 bytes, binary", prompt)
        self.assertEqual((self.run / "workspace" / "app.py").read_text(), "print('hello')\n")
        self.assertIn("wrote app.py", out["content"])
        self.assertIn("../evil.py", out["content"])

    def test_read_only_seat(self):
        self.team[1]["can_write"] = False
        self.srv.queue.append((200, {"message": {"content": '{"to": "human", "status": "stuck", "content": "Need a decision."}'}}))
        out, _ = self.turn()
        body = self.srv.requests[-1]["body"]
        self.assertNotIn("files", body["format"]["properties"])
        self.assertIn("You can only read", body["messages"][0]["content"])
        self.assertEqual(out, {"to": "human", "status": "stuck", "content": "Need a decision.", "model": "some-model:cloud"})

    def test_errors_and_retry(self):
        self.srv.queue.append((403, {"error": "Add usage credits or subscribe"}))
        with self.assertRaisesRegex(TurnError, "403.*usage credits"):
            self.turn()
        self.srv.queue.append((200, {"message": {"content": '{"to": "nobody", "status": "continue", "content": "x"}'}}))
        self.srv.queue.append((200, {"message": {"content": '{"to": "claude", "status": "continue", "content": "fixed"}'}}))
        out, _ = self.turn(2)
        self.assertEqual(out["content"], "fixed")
        self.assertIn("PREVIOUS REPLY WAS REJECTED", self.srv.requests[-1]["body"]["messages"][0]["content"])
        self.team[1]["host"] = "http://127.0.0.1:9"  # nothing listens there
        with self.assertRaisesRegex(TurnError, "not reachable"):
            self.turn(3)


class OpenAICompatibleSeat(unittest.TestCase):
    KEY = "fake-key-for-tests"

    def setUp(self):
        os.environ["ORCH_TEST_KEY"] = self.KEY
        self.srv = FakeServer()
        self.team = [{"name": "claude", "provider": "claude", "role": "builder"},
                     {"name": "openrouter", "provider": "openrouter", "model": "vendor/model:free", "role": "reviewer",
                      "base_url": self.srv.url + "/api/v1", "api_key_env": "ORCH_TEST_KEY", "can_write": True,
                      "headers": {"X-Title": "legion"}}]
        self.run, self.msgs = make_run(self.team)
        self.settings = dict(core.DEFAULT_SETTINGS, turn_timeout_seconds=30)

    def tearDown(self):
        self.srv.close()
        os.environ.pop("ORCH_TEST_KEY", None)

    def turn(self, n=1):
        return core.do_turn("openrouter", self.team, self.settings, self.msgs, self.run, {}, n)

    def test_request_key_strict_schema_and_files(self):
        self.srv.queue.append(openai_answer(json.dumps({"to": "claude", "status": "continue", "content": "Done.",
                                                         "files": [{"path": "app.py", "content": "print('hello')\n"}]})))
        out, _ = self.turn()
        req = self.srv.requests[-1]
        body = req["body"]
        self.assertEqual(req["path"], "/api/v1/chat/completions")
        self.assertEqual(req["headers"]["Authorization"], f"Bearer {self.KEY}")
        self.assertEqual(req["headers"]["X-Title"], "legion")
        self.assertEqual((body["model"], body["temperature"]), ("vendor/model:free", 0.2))
        self.assertEqual(body["provider"], {"require_parameters": True})  # the openrouter provider default
        schema = body["response_format"]["json_schema"]
        self.assertTrue(schema["strict"])
        self.assertEqual(schema["schema"]["required"], ["to", "status", "content", "files"])
        self.assertEqual((self.run / "workspace" / "app.py").read_text(), "print('hello')\n")
        self.assertIn("wrote app.py", out["content"])
        self.assertNotIn(self.KEY, (self.run / "turns" / "001-openrouter.txt").read_text(encoding="utf-8"))

    def test_other_reply_formats(self):
        self.srv.queue.append(openai_answer('{"to": "claude", "status": "continue", "content": "Looks fine.", "files": []}'))
        self.assertEqual(self.turn()[0]["content"], "Looks fine.")  # an empty files list adds no note
        self.team[1]["response_format"] = "json_object"
        self.srv.queue.append(openai_answer('Sure!\n```json\n{"to": "human", "status": "stuck", "content": "Unclear."}\n```'))
        out, _ = self.turn(2)
        self.assertEqual(self.srv.requests[-1]["body"]["response_format"], {"type": "json_object"})
        self.assertEqual(self.srv.requests[-1]["body"]["provider"], {})  # require_parameters dropped without a schema
        self.assertEqual(out["to"], "human")
        self.team[1]["response_format"] = "none"
        self.srv.queue.append(openai_answer('{"to": "claude", "status": "continue", "content": "ok"}'))
        self.turn(3)
        self.assertNotIn("response_format", self.srv.requests[-1]["body"])

    def test_errors(self):
        self.srv.queue.append((429, {"error": {"code": 429, "message": "Rate limit exceeded"}}))
        with self.assertRaises(TurnError) as e:
            self.turn()
        self.assertIn("429 (rate limit): Rate limit exceeded", str(e.exception))
        self.assertNotIn(self.KEY, str(e.exception))
        self.srv.queue.append((200, {"error": {"code": 502, "message": "Provider returned error"}}))
        with self.assertRaisesRegex(TurnError, "Provider returned error"):
            self.turn(2)
        self.srv.queue.append((200, {"choices": []}))
        with self.assertRaisesRegex(TurnError, "returned no answer"):
            self.turn(3)
        self.team[1]["api_key_env"] = "ORCH_TEST_KEY_THAT_IS_NOT_SET_ANYWHERE"
        with self.assertRaisesRegex(TurnError, "is not set"):
            self.turn(4)


if __name__ == "__main__":
    unittest.main()

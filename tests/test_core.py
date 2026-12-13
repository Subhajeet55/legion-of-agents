import json
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (a throwaway home and key store for these tests too)
from legion_of_agents import core

TEAM = [{"name": "claude", "provider": "claude", "role": "builder"},
        {"name": "codex", "provider": "codex", "role": "reviewer"},
        {"name": "gemini", "provider": "gemini", "role": "planner"}]


class ReplyParsing(unittest.TestCase):
    def test_extract_reply(self):
        self.assertEqual(core.extract_reply('{"to":"codex","status":"continue","content":"x"}')["to"], "codex")
        text = 'Did stuff {not json}.\n```json\n{"to": "human", "status": "stuck", "content": "need {key: 1}"}\n```'
        self.assertEqual(core.extract_reply(text), {"to": "human", "status": "stuck", "content": "need {key: 1}"})
        self.assertEqual(core.extract_reply({"to": "a"}), {"to": "a"})
        self.assertIsNone(core.extract_reply("no json here"))

    def test_validate(self):
        ok, err = core.validate({"to": "Codex", "status": "CONTINUE", "content": " hi "}, ["codex", "human"])
        self.assertEqual(ok, {"to": "codex", "status": "continue", "content": "hi"})
        ok, _ = core.validate({"to": "claude", "status": "stuck", "content": "x"}, ["claude", "human"])
        self.assertEqual(ok["to"], "human")  # stuck always goes to the human
        ok, err = core.validate({"to": "me", "status": "maybe", "content": ""}, ["codex", "human"])
        self.assertIsNone(ok)
        for field in ('"to"', '"status"', '"content"'):
            self.assertIn(field, err)
        self.assertIsNone(core.validate(None, ["codex"])[0])


class ChatFile(unittest.TestCase):
    def test_ids_partial_lines_hand_edits_and_invalid_lines(self):
        d = Path(tempfile.mkdtemp())
        c = core.Chat(d)
        self.assertEqual(c.append("human", "claude", "continue", "goal")["id"], 1)
        self.assertEqual(c.append("claude", "codex", "continue", "built")["id"], 2)
        with open(c.path, "a", encoding="utf-8") as f:
            f.write('{"from": "human", "to": "cod')  # still being written
        self.assertEqual([m["id"] for m in c.read()], [1, 2])
        text = c.path.read_text(encoding="utf-8").rsplit("\n", 1)[0] + '\n{"content": "hand added"}'
        c.path.write_text(text, encoding="utf-8")
        m = c.read(default_to="claude")
        self.assertEqual((len(m), m[2]["from"], m[2]["to"], m[2]["content"]), (3, "human", "claude", "hand added"))
        self.assertEqual(c.append("claude", "human", "stuck", "q")["id"], 4)  # adds the missing newline first
        with open(c.path, "a", encoding="utf-8") as f:
            f.write("this is not json\n")
        m = c.read()
        self.assertTrue(m[4]["invalid"])
        self.assertEqual(m[4]["id"], 5)


class Prompts(unittest.TestCase):
    def test_prompt_names_team_role_goal_and_choices(self):
        msgs = [{"id": 1, "from": "human", "to": "claude", "status": "continue", "content": "the goal"},
                {"id": 2, "from": "claude", "to": "codex", "status": "continue", "content": "built"}]
        p = core.build_prompt("codex", TEAM, msgs, {"check_command": "python -m unittest"}, core.DEFAULT_SETTINGS)
        self.assertIn('You are "codex"', p)
        self.assertIn("codex (you) [codex, default model]: Reviewer", p)
        self.assertIn("#2 claude -> codex", p)
        self.assertIn("python -m unittest", p)
        self.assertIn('"to": "<one of: claude, gemini, human>"', p)

    def test_roles_builtin_file_or_text(self):
        self.assertTrue(core.role_text("builder").startswith("Builder"))
        self.assertEqual(core.role_text("Security auditor: finds vulnerabilities."), "Security auditor: finds vulnerabilities.")
        f = Path(tempfile.mkdtemp()) / "critic.md"
        f.write_text("Critic: argues the other side.", encoding="utf-8")
        self.assertEqual(core.role_text(str(f)), "Critic: argues the other side.")
        self.assertEqual(set(core.builtin_roles()), {"builder", "planner", "reviewer"})


class Team(unittest.TestCase):
    def test_check_team(self):
        core.check_team(TEAM)
        with self.assertRaisesRegex(ValueError, "at least 2"):
            core.check_team(TEAM[:1])
        with self.assertRaisesRegex(ValueError, "two seats"):
            core.check_team([TEAM[0], dict(TEAM[1], name="claude")])
        with self.assertRaisesRegex(ValueError, "reserved"):
            core.check_team([TEAM[0], dict(TEAM[1], name="human")])
        with self.assertRaisesRegex(ValueError, "lowercase"):
            core.check_team([TEAM[0], dict(TEAM[1], name="Bad Name")])
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            core.check_team([TEAM[0], dict(TEAM[1], provider="nope")])

    def test_early_config_format_still_loads(self):
        f = Path(tempfile.mkdtemp()) / "config.json"
        f.write_text(json.dumps({"max_turns": 7, "seats": {
            "claude": {"enabled": True, "kind": "claude", "role": "roles/builder.md"},
            "gemini": {"enabled": False, "kind": "antigravity"}}}), encoding="utf-8")
        cfg = core.load_config(f)
        self.assertEqual([s["name"] for s in cfg["seats"]], ["claude"])
        self.assertEqual(core.settings_from(cfg)["max_turns"], 7)


class Files(unittest.TestCase):
    def test_fingerprint_changes_on_edit(self):
        ws = Path(tempfile.mkdtemp())
        a = core.fingerprint(ws)
        (ws / "f.txt").write_text("x")
        self.assertNotEqual(a, core.fingerprint(ws))

    def test_apply_files_refuses_unsafe_paths(self):
        ws = Path(tempfile.mkdtemp()) / "ws"
        ws.mkdir()
        written, refused = core.apply_files([
            {"path": "a.py", "content": "1"}, {"path": "pkg/b.py", "content": "2"},
            {"path": "../evil.py", "content": "x"}, {"path": "C:/evil.py", "content": "x"},
            {"path": ".git/config", "content": "x"}, {"path": "", "content": "x"},
            {"path": "big.txt", "content": "x" * 600_000}], ws)
        self.assertEqual(written, ["a.py", "pkg/b.py"])
        self.assertEqual(len(refused), 5)
        self.assertFalse((ws.parent / "evil.py").exists())

    def test_snapshot_shows_text_and_lists_binaries(self):
        ws = Path(tempfile.mkdtemp())
        (ws / "a.py").write_text("print(1)\n")
        (ws / "b.bin").write_bytes(b"\0\1")
        s = core.snapshot(ws, 1000)
        self.assertIn("--- a.py ---\nprint(1)", s)
        self.assertIn("b.bin (2 bytes, binary", s)
        self.assertEqual(core.snapshot(Path(tempfile.mkdtemp()), 10), "(the folder is empty)")


if __name__ == "__main__":
    unittest.main()

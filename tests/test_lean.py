"""Claude seats with basic access are lean: only the built-in tools the work needs, none of the user's MCP servers or
skills. Every Claude seat has a system prompt that stays the same from turn to turn so the API can read it from the prompt cache."""
import shutil
import sys
import unittest
from pathlib import Path

from legion_of_agents import providers

ALL_FLAGS = set(providers.LEAN_CLAUDE_FLAGS) | {"--tools", "--effort", "--add-dir", "--model"}


class LeanClaude(unittest.TestCase):
    def setUp(self):
        self.exe = sys.executable
        self.saved = dict(providers._cli_flags)
        providers._cli_flags[self.exe] = ALL_FLAGS

    def tearDown(self):
        providers._cli_flags.clear()
        providers._cli_flags.update(self.saved)

    def command(self, **seat):
        seen = {}

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            seen["cmd"] = cmd
            return 0, '{"structured_output": {"status": "continue", "content": "ok"}}', "", 1.0
        real = providers.run_process
        providers.run_process = fake_run
        tmp = Path(self.id().replace(".", "_"))
        tmp.mkdir()
        try:
            resolved = providers.resolve(dict({"provider": "claude"}, **seat))
            providers.call_claude(dict(resolved, exe=[self.exe]), "prompt",
                                  {"workspace": tmp, "turn_dir": tmp, "tag": "t", "schema": {}, "timeout": 60,
                                   "extra_dirs": ["T1"]})
        finally:
            providers.run_process = real
            shutil.rmtree(tmp, ignore_errors=True)
        return seen["cmd"]

    def tools_given(self, cmd):
        return cmd[cmd.index("--tools") + 1].split(",")

    def test_a_basic_seat_is_lean(self):
        cmd = self.command(access="basic")
        for flag in providers.LEAN_CLAUDE_FLAGS:
            self.assertIn(flag, cmd)
        self.assertEqual(self.tools_given(cmd), providers.LEAN_CLAUDE_TOOLS)
        self.assertNotIn("--effort", cmd)
        i = cmd.index("--add-dir")
        self.assertTrue(cmd[i + 2].startswith("--"), "variadic options must still end at the next option")

    def test_tools_named_in_permission_rules_are_kept(self):
        cmd = self.command(allowed_tools=["Bash(python:*)", "WebFetch", "WebSearch(*)"])
        given = self.tools_given(cmd)
        self.assertEqual(given.count("Bash"), 1)
        self.assertIn("WebFetch", given)
        self.assertIn("WebSearch", given)

    def test_a_seat_that_allows_an_mcp_tool_keeps_mcp_servers(self):
        cmd = self.command(allowed_tools=["mcp__docs__search"])
        self.assertNotIn("--strict-mcp-config", cmd)
        self.assertIn("--disable-slash-commands", cmd)
        self.assertNotIn("mcp__docs__search", self.tools_given(cmd))

    def test_the_whole_setup_is_kept_by_default_and_with_lean_false(self):
        for seat in ({}, {"access": "full"}, {"lean": False}):
            cmd = self.command(**seat)
            for flag in ("--strict-mcp-config", "--disable-slash-commands", "--tools"):
                self.assertNotIn(flag, cmd)
            self.assertIn(providers.STEADY_FLAG, cmd)  # costs no tool, and the prompt cache needs it

    def test_builtin_tools_and_effort(self):
        cmd = self.command(builtin_tools="default", effort="medium")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "default")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "medium")
        cmd = self.command(builtin_tools=["Read", "Grep"])
        self.assertEqual(self.tools_given(cmd), ["Read", "Grep"])

    def test_an_older_cli_gets_none_of_it(self):
        providers._cli_flags[self.exe] = {"--add-dir", "--model"}
        cmd = self.command(effort="low")
        for flag in providers.LEAN_CLAUDE_FLAGS + ["--tools", "--effort"]:
            self.assertNotIn(flag, cmd)


class HelpFlags(unittest.TestCase):
    def test_flags_come_from_help(self):
        providers._cli_flags.pop(sys.executable, None)
        self.assertIn("--version", providers.cli_flags(sys.executable))

    def test_a_missing_program_has_none(self):
        self.assertEqual(providers.cli_flags(str(Path("no-such-dir") / "no-such-program.exe")), set())


if __name__ == "__main__":
    unittest.main()

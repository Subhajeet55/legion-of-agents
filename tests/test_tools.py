"""Tools from GitHub on graph agents. The "GitHub" here is a folder of local git repositories (LEGION_GIT_BASE),
so nothing is downloaded."""
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from legion_of_agents import cli, core, graph, providers, tools
from helpers import FakeServer, TempHome, openai_answer


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main",
                           "-c", "safe.directory=*", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(base, owner, repo, files):
    path = Path(base) / owner / repo
    path.mkdir(parents=True)
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text, encoding="utf-8")
    git(path, "init", "-q")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "first")
    return git(path, "rev-parse", "HEAD")


class Links(unittest.TestCase):
    def test_links(self):
        t = tools.parse("https://github.com/Acme/word-tool")
        self.assertEqual((t["owner"], t["repo"], t["ref"], t["sub"], t["name"]), ("Acme", "word-tool", None, "", "Acme/word-tool"))
        self.assertEqual(tools.parse("github.com/acme/word-tool.git/")["key"], t["key"].lower())
        t = tools.parse("https://github.com/anthropics/skills/tree/main/skills/pdf")
        self.assertEqual((t["ref"], t["sub"], t["name"]), ("main", "skills/pdf", "anthropics/skills/skills/pdf"))
        self.assertEqual(t["url"], "https://github.com/anthropics/skills/tree/main/skills/pdf")
        self.assertEqual(tools.parse("acme/tool")["url"], "https://github.com/acme/tool")
        self.assertEqual(tools.folder_name(t), "anthropics__skills@main__skills__pdf")
        for bad in ["https://gitlab.com/a/b", "https://github.com/a", "https://github.com/a/b/blob/main/x.py",
                    "https://github.com/a/b/tree/main/../c", "https://github.com/a/../b", "", "rm -rf /"]:
            with self.assertRaises(tools.ToolError, msg=bad):
                tools.parse(bad)
        with self.assertRaisesRegex(tools.ToolError, "one file"):
            tools.parse("https://github.com/a/b/blob/main/x.py")

    def test_node_problems(self):
        self.assertEqual(tools.node_problems(None), [])
        self.assertEqual(tools.node_problems("acme/x"), ['"tools" must be a list of GitHub links'])
        self.assertIn("listed twice", " ".join(tools.node_problems(["acme/x", "https://github.com/ACME/x"])))
        self.assertIn("at most 8", " ".join(tools.node_problems([f"a/r{i}" for i in range(9)])))
        g = graph.load_template("review-loop")
        g["nodes"][1]["tools"] = ["https://example.com/x"]
        errors, _ = graph.problems(g)
        self.assertEqual(len(errors), 1)
        self.assertIn("node 'builder': tool", errors[0])

    def test_about_drops_badges(self):
        d = Path(self.id().replace(".", "_"))
        try:
            d.mkdir()
            (d / "README.md").write_text("[![build](x)](y)\n<p align=center><img src=x></p>\n\n# Word tool\n\n\nCounts words.\n")
            self.assertEqual(tools.about(d), ("README.md", "# Word tool\n\nCounts words."))
            (d / "SKILL.md").write_text("---\nname: pdf\n---\nUse pdf.py.")
            self.assertEqual(tools.about(d)[0], "SKILL.md")  # a skill's own instructions come first
        finally:
            shutil.rmtree(d, ignore_errors=True)


class CliFlags(unittest.TestCase):
    """Each agent CLI is given the tools folder."""

    def capture(self, adapter, seat, out):
        seen = {}

        def fake_run(cmd, stdin, cwd, timeout, env=None):
            seen["cmd"] = cmd
            return 0, out, "", 1.0
        real = providers.run_process
        providers.run_process = fake_run
        tmp = Path(self.id().replace(".", "_"))
        tmp.mkdir()
        try:
            adapter(dict(seat, exe=[sys.executable]), "prompt", {"workspace": tmp, "turn_dir": tmp, "tag": "t",
                                                               "schema": {}, "timeout": 60, "extra_dirs": ["T1"]})
        except Exception:
            pass
        finally:
            providers.run_process = real
            shutil.rmtree(tmp, ignore_errors=True)
        return seen["cmd"]

    def test_add_dir(self):
        cmd = self.capture(providers.call_claude, {"allowed_tools": ["Bash(python:*)"]}, '{"structured_output": {}}')
        i = cmd.index("--add-dir")
        self.assertEqual(cmd[i + 1], "T1")
        self.assertTrue(cmd[i + 2].startswith("--"), "claude's --add-dir is variadic: an option must follow it")
        cmd = self.capture(providers.call_codex, {}, "x")
        self.assertEqual(cmd[cmd.index("--add-dir") + 1], "T1")
        cmd = self.capture(providers.call_antigravity, {}, '{"event": "result", "result": {"status": "SUCCESS"}}')
        self.assertEqual(cmd[cmd.index("--add-dir") + 1], "T1")


class ToolRuns(TempHome):
    def setUp(self):
        super().setUp()
        self.mirror = Path(self.home) / "mirror"
        self.word = make_repo(self.mirror, "acme", "wordtool", {"README.md": "# wordtool\nRun: python count.py FILE\n",
                                                                "count.py": "print(1)\n"})
        self.skills = make_repo(self.mirror, "acme", "skills", {"pdf/SKILL.md": "---\nname: pdf\n---\nRead PDFs with pdf.py.\n",
                                                                "pdf/pdf.py": "print(2)\n", "other/SKILL.md": "other\n"})
        os.environ["LEGION_GIT_BASE"] = str(self.mirror)
        # The stand-in for GitHub is a local folder; on a drive without owners (exFAT) git must be told to trust it.
        os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="*")
        self.prompts = []

        def respond(body):
            self.prompts.append(body["messages"][0]["content"])
            return openai_answer(json.dumps({"status": "continue", "content": "used the tools"}))
        self.srv = FakeServer(respond)

    def tearDown(self):
        for key in ("LEGION_GIT_BASE", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):
            os.environ.pop(key, None)
        self.srv.close()
        super().tearDown()

    def graph(self, links):
        return {"nodes": [{"id": "human", "type": "human"},
                          {"id": "builder", "type": "agent", "provider": "openai-compatible", "model": "m",
                           "base_url": self.srv.url + "/v1", "task": "Build it.", "tools": links},
                          {"id": "end", "type": "output"}],
                "edges": [{"from": "human", "to": "builder"}, {"from": "builder", "to": "end"}]}

    def start(self, links):
        err = io.StringIO()
        with redirect_stderr(err):
            run_dir = graph.create_graph_run("count words", self.graph(links))
        return run_dir, err.getvalue()

    def watch(self, run_dir):
        with redirect_stdout(io.StringIO()):
            return graph.watch(run_dir, stop_when_waiting=True)

    def test_tools_are_downloaded_given_and_deleted_after_asking(self):
        run_dir, log = self.start(["https://github.com/acme/wordtool", "github.com/acme/skills/tree/main/pdf"])
        self.assertIn("downloading tool acme/wordtool", log)
        folder = run_dir / "tools"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["acme__skills@main__pdf", "acme__wordtool"])
        self.assertTrue((folder / "acme__wordtool" / "count.py").exists())
        self.assertFalse((folder / "acme__wordtool" / ".git").exists(), "the git history should not be kept")
        self.assertEqual(sorted(p.name for p in (folder / "acme__skills@main__pdf").iterdir()), ["SKILL.md", "pdf.py"])
        meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        infos = list(meta["tools"].values())
        self.assertEqual([(i["name"], i["commit"], i["file"]) for i in infos],
                         [("acme/wordtool", self.word, "README.md"), ("acme/skills/pdf", self.skills, "SKILL.md")])

        self.assertEqual(self.watch(run_dir), "finished")
        prompt = self.prompts[0]
        self.assertIn("TOOLS FOR REFERENCE", prompt)  # a chat-API agent cannot run them
        self.assertIn("Run: python count.py FILE", prompt)
        self.assertIn("Read PDFs with pdf.py.", prompt)
        self.assertIn(f"commit {self.word[:7]}", prompt)
        finished = core.Chat(run_dir).read()[-1]
        self.assertIn(f"legion tools clean {run_dir.name}", finished["content"])

        # An agent that can run programs is told where each tool is and how to read it.
        section = tools.prompt_section(run_dir, infos, can_run=True)
        self.assertIn("YOUR TOOLS", section)
        self.assertIn(str(folder / "acme__skills@main__pdf" / "SKILL.md"), section)

        # Finished: the watcher does not delete anything by itself; outside a terminal it says how.
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["watch", str(run_dir)])
        self.assertIn(f"Delete them with: legion tools clean {run_dir.name}", out.getvalue())
        self.assertTrue(folder.exists())
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["tools", "--json"])
        listed = json.loads(out.getvalue())
        self.assertEqual([(x["id"], x["finished"]) for x in listed], [(run_dir.name, True)])
        with self.assertRaisesRegex(SystemExit, "add --yes"):  # never without being asked
            with redirect_stdout(io.StringIO()):
                cli.main(["tools", "clean", run_dir.name])
        self.assertTrue(folder.exists())

        # In a terminal, finishing asks; "no" (or just Enter) keeps them.
        import builtins
        real_input, real_interactive = builtins.input, cli.interactive
        asked = []
        try:
            cli.interactive = lambda: True
            builtins.input = lambda q: asked.append(q) or ""
            with redirect_stdout(io.StringIO()):
                cli.offer_tool_cleanup(run_dir)
            self.assertTrue(asked and asked[0].startswith("Delete the tools downloaded for this run ("), asked)
            self.assertTrue(folder.exists())
        finally:
            builtins.input, cli.interactive = real_input, real_interactive
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["tools", "clean", run_dir.name, "--yes", "--json"])
        self.assertEqual(json.loads(out.getvalue())["deleted"], [run_dir.name])
        self.assertFalse(folder.exists())

        # Reopening the run downloads them again for the agent that needs them.
        core.Chat(run_dir).append("human", "builder", "continue", "one more thing")
        self.assertEqual(self.watch(run_dir), "finished")
        self.assertTrue((folder / "acme__wordtool" / "count.py").exists())
        self.assertIn("Read PDFs with pdf.py.", self.prompts[-1])

    def test_a_link_to_a_commit_gets_exactly_that_version(self):
        repo = self.mirror / "acme" / "skills"
        (repo / "pdf" / "SKILL.md").write_text("changed later", encoding="utf-8")
        git(repo, "commit", "-q", "-a", "-m", "second")
        tool = tools.parse(f"https://github.com/acme/skills/tree/{self.skills}/pdf")
        self.assertEqual(tools.folder_name(tool), f"acme__skills@{self.skills[:7]}__pdf")
        dest = Path(self.home) / "got"
        self.assertEqual(tools.download(tool, dest), self.skills)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["SKILL.md", "pdf.py"])
        self.assertIn("Read PDFs", (dest / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual([p.name for p in Path(self.home).glob(".get-*")], [])

    def test_a_missing_repository_stops_the_run_before_it_starts(self):
        with self.assertRaisesRegex(tools.ToolError, "could not download acme/nope: .*not found"):
            self.start(["https://github.com/acme/nope"])
        self.assertEqual(core.list_runs(), [], "a run folder was left behind")
        with self.assertRaisesRegex(tools.ToolError, "no folder 'missing'"):
            self.start(["https://github.com/acme/skills/tree/main/missing"])
        with self.assertRaisesRegex(tools.ToolError, "branch, tag or commit does not exist"):
            self.start(["https://github.com/acme/skills/tree/nobranch"])


if __name__ == "__main__":
    unittest.main()

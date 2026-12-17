"""Ready-made teams: every one is valid at both levels, its models fit this computer, and its tools are pinned."""
import importlib.util
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from legion_of_agents import cli, graph, presets, providers, tools
from helpers import TempHome

EVERYTHING = {"claude": ["opus", "sonnet", "haiku"],
              "codex": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-sol", "gpt-6-luna"],
              "gemini": ["gemini-4-hydrogen-xhigh", "gemini-4-hydrogen-high"], "copilot": ["auto"]}


def computer(**clis):
    """A computer with these CLIs signed in and these models."""
    c = presets.Computer()
    c._ready, c._models = set(clis), {p: set(m) for p, m in clis.items()}
    return c


def by_id(g):
    return {n["id"]: n for n in g["nodes"]}


class Teams(TempHome):
    def test_every_team_can_run_at_both_levels(self):
        self.assertEqual(len(presets.names()), 9)
        for name in presets.names():
            for level in presets.LEVELS:
                g, notes = presets.load(name, level, computer(**EVERYTHING))
                self.assertEqual((graph.problems(g), notes, g["level"]), (([], []), [], level), name)
                self.assertTrue(graph.describe(g))
                for n in presets.agents(g):
                    seat = providers.resolve(n)
                    self.assertEqual(seat["access"], "full", (name, n["id"]))
                    self.assertIn(n.get("effort"), (None, "medium", "high", "xhigh"))
            self.assertTrue(3 <= len(presets.agents(g)) <= 6, name)
            parallel = [len(graph.out_edges(g, n["id"])) for n in presets.agents(g) if n.get("sends") == "all"]
            self.assertTrue(all(k <= 3 for k in parallel), name)  # never more than three agents at once

    def test_tools_are_links_to_exact_commits(self):
        for name in presets.names():
            for n in presets.agents(presets.team(name)):
                for link in n.get("tools") or []:
                    self.assertRegex(link, r"^https://github\.com/[^/]+/[^/]+/tree/[0-9a-f]{40}/.+")
                    self.assertTrue(tools.parse(link))

    def test_every_model_choice_has_a_reason(self):
        table = presets.models()
        used = {n["job"] for name in presets.names() for n in presets.agents(presets.team(name))}
        self.assertEqual(used, set(table["jobs"]))
        for job, row in table["jobs"].items():
            for level in presets.LEVELS:
                self.assertGreaterEqual(len({s["provider"] for s in row[level]}), 3, job)
                self.assertTrue(row["why"][level], job)
        for name, url in table["sources"].items():
            self.assertTrue(url.startswith("https://"), name)

    def test_the_teams_page_is_up_to_date(self):
        root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("teams_doc", root / "scripts" / "teams_doc.py")
        doc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(doc)
        self.assertEqual(set(doc.SHAPES), set(presets.names()))
        self.assertEqual((root / "docs" / "teams.md").read_text(encoding="utf-8"), doc.page(), "run: python scripts/teams_doc.py")

    def test_an_agent_that_checks_is_not_the_model_that_did_the_work(self):
        pairs = [("bugfix-team", "fixer", "verifier"), ("mobile-team", "developer", "tester"), ("ml-team", "modeler", "evaluator"),
                 ("data-team", "analyst", "checker"), ("platform-team", "infra", "reviewer"), ("research-team", "writer", "checker"),
                 ("ai-app-team", "builder", "evaluator"), ("software-team", "backend", "qa"), ("security-team", "fixer", "validator")]
        for level in presets.LEVELS:
            for name, worker, checker in pairs:
                nodes = by_id(presets.load(name, level)[0])
                self.assertNotEqual(nodes[worker]["model"], nodes[checker]["model"], (name, level))

    def test_a_team_uses_what_this_computer_has(self):
        # Only Claude: every agent still gets a model, and the notes say what was replaced.
        g, notes = presets.load("software-team", "best", computer(claude=EVERYTHING["claude"]))
        self.assertEqual({n["provider"] for n in presets.agents(g)}, {"claude"})
        self.assertIn("backend: gpt-6.3-astra is not available on this computer, so it uses Opus", notes)
        self.assertEqual(len(notes), 3)
        # A CLI that does not list a model gets the next choice.
        g, notes = presets.load("security-team", "saver", computer(**{**EVERYTHING, "codex": ["gpt-6.2-sol"]}))
        self.assertEqual(by_id(g)["code-auditor"]["model"], "haiku")
        self.assertEqual(len(notes), 1)
        # Nothing installed: the first choice stays, with a note for each agent.
        g, notes = presets.load("bugfix-team", "saver", computer())
        self.assertEqual(by_id(g)["fixer"]["model"], "gpt-6.2-sol")
        self.assertTrue(all("not ready" in n or "not available" in n for n in notes) and len(notes) == 3, notes)

    def test_switching_the_level_changes_only_the_models(self):
        g, _ = presets.load("software-team", "best")
        g["nodes"].append({"id": "mine", "type": "agent", "provider": "ollama", "model": "qwen", "task": "My own agent."})
        by_id(g)["qa"]["service_keys"] = ["modal"]
        before = json.loads(json.dumps(g))
        presets.assign(g, "saver")
        self.assertEqual(by_id(g)["reviewer"]["lean"], True)
        self.assertEqual(by_id(g)["mine"], by_id(before)["mine"])
        self.assertEqual(by_id(g)["qa"]["service_keys"], ["modal"])
        presets.assign(g, "best")
        self.assertEqual(g, before)
        with self.assertRaisesRegex(ValueError, "no agent in this graph has a job"):
            presets.assign({"nodes": [{"id": "a", "type": "agent", "provider": "claude"}]}, "best")

    def legion(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(presets, "Computer", return_value=computer(**EVERYTHING)):
            cli.main(list(argv))
        return out.getvalue()

    def test_the_command_line(self):
        listed = json.loads(self.legion("graph", "templates", "--json"))
        self.assertEqual([t["name"] for t in listed if t["team"]], presets.names())
        software = next(t for t in listed if t["name"] == "software-team")
        self.assertEqual([a["id"] for a in software["agents"]], ["lead", "frontend", "backend", "qa", "reviewer"])
        self.assertIn("review-loop", [t["name"] for t in listed if not t["team"]])
        self.assertIn("software-team", self.legion("graph", "templates"))

        path = Path(self.home) / "team.legion.json"
        made = json.loads(self.legion("graph", "new", "software-team:saver", "-o", str(path), "--json"))
        self.assertEqual((made["level"], made["notes"], made["agents"][1]["label"]), ("saver", [], "gpt-6.2-sol"))
        self.assertEqual(by_id(json.loads(path.read_text(encoding="utf-8")))["frontend"]["model"], "gpt-6.2-sol")
        text = self.legion("graph", "level", str(path), "best")
        self.assertIn("best results", text)
        self.assertTrue(re.search(r"frontend .*gpt-6.3-astra, high effort", text), text)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["level"], "best")
        with self.assertRaisesRegex(SystemExit, "choose from"):
            self.legion("graph", "new", "nothing-like-this", "-o", str(Path(self.home) / "x.json"))
        with self.assertRaisesRegex(SystemExit, "the level must be one of"):
            self.legion("graph", "new", "software-team:cheap", "-o", str(Path(self.home) / "x.json"))


if __name__ == "__main__":
    unittest.main()

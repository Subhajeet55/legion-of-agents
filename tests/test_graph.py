"""Graph runs, end to end, against a fake model server: loops, parallel branches, choices, checks, stuck agents."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from legion_of_agents import core, graph
from helpers import FakeServer, TempHome, openai_answer


def agent(id, model, task="Do your part.", **kw):
    return {"id": id, "type": "agent", "provider": "openai-compatible", "model": model, "task": task, **kw}


def make_graph(url, nodes, edges):
    for n in nodes:
        if n["type"] == "agent":
            n["base_url"] = url
    return {"nodes": [{"id": "human", "type": "human"}] + nodes, "edges": edges}


def e(a, b, label=None):
    return {"from": a, "to": b, **({"label": label} if label else {})}


def reply(to_outcome=None, content="done", status="continue", files=None):
    r = {"status": status, "content": content}
    if to_outcome:
        r["outcome"] = to_outcome
    if files:
        r["files"] = [{"path": p, "content": c} for p, c in files.items()]
    return openai_answer(json.dumps(r))


def run(run_dir):
    with redirect_stdout(io.StringIO()):
        return graph.watch(run_dir, stop_when_waiting=True)


def chat(run_dir):
    return core.Chat(run_dir).read()


def state(run_dir):
    return json.loads((Path(run_dir) / "state.json").read_text(encoding="utf-8"))


class Validation(unittest.TestCase):
    def test_templates_are_valid(self):
        names = [n for n, _ in graph.list_templates()]
        self.assertIn("best-of-two", names)
        for n in names:
            self.assertEqual(graph.problems(graph.load_template(n)), ([], []), n)

    def test_the_editor_knows_every_kind_of_node(self):
        path = Path(__file__).resolve().parent.parent / "vscode" / "schemas" / "graph.schema.json"
        node = json.loads(path.read_text(encoding="utf-8"))["properties"]["nodes"]["items"]["properties"]
        self.assertEqual(tuple(node["type"]["enum"]), graph.NODE_TYPES)

    def test_problems_are_explained(self):
        def errs(nodes, edges):
            return " | ".join(graph.problems({"nodes": nodes, "edges": edges})[0])
        h, out = {"id": "human", "type": "human"}, {"id": "end", "type": "output"}
        a = {"id": "a", "type": "agent", "provider": "claude", "task": "x"}
        self.assertEqual(errs([h, a, out], [e("human", "a"), e("a", "end")]), "")
        self.assertIn("exactly one human", errs([a, out], [e("a", "end")]))
        self.assertIn("output node", errs([h, a], [e("human", "a")]))
        self.assertIn("give it a task", errs([h, dict(a, task=""), out], [e("human", "a"), e("a", "end")]))
        self.assertIn("unknown provider", errs([h, dict(a, provider="nope"), out], [e("human", "a"), e("a", "end")]))
        self.assertIn("both ends", errs([h, a, out], [e("human", "zz")]))
        self.assertIn("send to itself", errs([h, a, out], [e("human", "a"), e("a", "a"), e("a", "end")]))
        self.assertIn("nothing is sent to the human", errs([h, a, out], [e("human", "a"), e("a", "human")]))
        self.assertIn('"pass" or "fail"', errs([h, a, {"id": "t", "type": "check", "command": "x"}, out],
                                               [e("human", "a"), e("a", "t"), e("t", "end", "ok")]))
        self.assertIn("no path leads", errs([h, a, out], [e("human", "a")]))
        join = {"id": "j", "type": "combine"}
        self.assertIn("a combine node needs an arrow", errs([h, a, join, out], [e("human", "a"), e("a", "j"), e("a", "end")]))
        self.assertIn("have no label", errs([h, a, join, out], [e("human", "a"), e("a", "j"), e("j", "end", "ok")]))
        self.assertIn("lowercase", errs([h, dict(a, id="Bad Id"), out], [e("human", "Bad Id")]))
        warnings = graph.problems({"nodes": [h, a, dict(a, id="b"), out], "edges": [e("human", "a"), e("a", "end")]})[1]
        self.assertEqual(warnings, ["b has no arrow out, so its work stops there", "b cannot be reached from the human node"])
        self.assertIn('sends must be "one"', errs([h, dict(a, sends="some"), out], [e("human", "a"), e("a", "end")]))
        # A worker with no arrow out reports back to the agent that gave it work, so that is no warning.
        team = {"nodes": [h, a, dict(a, id="w"), out], "edges": [e("human", "a"), e("a", "w"), e("a", "end")]}
        self.assertEqual(graph.problems(team), ([], []))

    def test_knowledge_base_checks(self):
        h, out = {"id": "human", "type": "human"}, {"id": "end", "type": "output"}
        a = {"id": "a", "type": "agent", "provider": "claude", "task": "x"}
        edges = [e("human", "a"), e("a", "end")]
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "RULES.md").write_text("Use Python 3.12.\n", encoding="utf-8")
            (base / "docs" / ".git").mkdir(parents=True)
            (base / "docs" / "limits.md").write_text("At most 200 lines a file.", encoding="utf-8")
            (base / "docs" / "style.txt").write_text("\ufeffSnake case.", encoding="utf-8")
            (base / "docs" / ".git" / "HEAD").write_text("ref: main", encoding="utf-8")  # hidden folders are skipped
            (base / "logo.png").write_bytes(b"\x89PNG\r\n\x00\x00")
            (base / "keys.md").write_text("token sk-ant-" + "a" * 40, encoding="utf-8")

            def check(kb, more_edges=()):
                return graph.problems({"nodes": [h, a, out, dict(kb, id="kb", type="knowledge")],
                                       "edges": edges + list(more_edges)}, base)
            self.assertEqual(check({"files": ["RULES.md", "docs"], "text": "Be brief."}), ([], []))
            parts, _ = graph.knowledge_sources({"nodes": [{"id": "kb", "type": "knowledge", "files": ["RULES.md", "docs/"],
                                                           "text": " Be brief. "}]}, base)
            self.assertEqual([(t, x) for _, t, x in parts], [
                ("written in the graph (kb)", "Be brief."), ("RULES.md", "Use Python 3.12."),
                ("docs/limits.md", "At most 200 lines a file."), ("docs/style.txt", "Snake case.")])
            text = graph.knowledge_text(parts)
            self.assertTrue(text.startswith("KNOWLEDGE BASE\n"))
            self.assertIn("--- docs/limits.md ---\nAt most 200 lines a file.", text)
            self.assertEqual(graph.knowledge_text([]), "")
            self.assertEqual(check({"files": [str(base / "RULES.md")]}), ([], []))  # an absolute path
            self.assertIn("add files to the knowledge base", check({})[0][0])
            self.assertIn("no file or folder nope.md (paths are read from the graph file's folder)",
                          check({"files": ["nope.md"]})[0][0])
            self.assertIn("logo.png is not a text file", check({"files": ["logo.png"]})[0][0])
            self.assertIn("files must be a list", check({"files": "RULES.md"})[0][0])
            self.assertIn("keys.md in the knowledge base looks like it holds a key", check({"files": ["keys.md"]})[0][0])
            self.assertIn("takes no arrows", check({"text": "x"}, [e("kb", "a")])[0][0])
            self.assertIn("takes no arrows", check({"text": "x"}, [e("a", "kb")])[0][0])
            (base / "big.md").write_text("x" * (graph.KNOWLEDGE_WARN + 1), encoding="utf-8")
            self.assertIn("uses your plan limits faster", check({"files": ["big.md"]})[1][0])
            (base / "big.md").write_text("x" * (graph.KNOWLEDGE_LIMIT + 1), encoding="utf-8")
            self.assertIn("the limit is", check({"files": ["big.md"]})[0][0])
            listed = graph.describe({"nodes": [dict(id="kb", type="knowledge", files=["RULES.md"], text="x")], "edges": []})
            self.assertIn("knowledge base, every agent reads it: rules written here, RULES.md", listed)

    def test_where_results_go(self):
        h, out = {"id": "human", "type": "human"}, {"id": "end", "type": "output"}
        lead, w1, w2 = agent("lead", "m"), agent("w1", "m"), agent("w2", "m")
        g = {"nodes": [h, lead, w1, w2, out], "edges": [e("human", "lead"), e("lead", "w1"), e("lead", "w2"), e("lead", "end")]}
        # An agent with several arrows picks one: each arrow is a choice, named after its target.
        self.assertEqual(graph.arrow_plan(g, "lead"), ([], {"w1": ["w1"], "w2": ["w2"], "end": ["end"]}))
        self.assertEqual(graph.destinations(g, "lead", "human", "w2"), ["w2"])
        text, names = graph.routes(g, "lead", "human")
        self.assertEqual(names, ["w1", "w2", "end"])
        self.assertIn('"w1": to w1 (Do your part.), and reports back to you', text)
        self.assertIn("write \"content\" as clear instructions", text)
        # A worker with no arrow out reports back to the agent that gave it work; given work by you, it stops.
        self.assertEqual(graph.destinations(g, "w1", "lead", None), ["lead"])
        self.assertIn("goes back to lead", graph.routes(g, "w1", "lead")[0])
        self.assertEqual(graph.destinations(g, "w1", "human", None), [])
        # "all": the unlabeled arrows fire together, in parallel; labels stay a choice.
        lead["sends"] = "all"
        self.assertEqual(graph.arrow_plan(g, "lead"), (["w1", "w2", "end"], {}))
        g["edges"][-1]["label"] = "finish"  # a single label is no choice either: it fires with the rest
        self.assertEqual(graph.arrow_plan(g, "lead"), (["w1", "w2", "end"], {}))
        g["edges"].append(e("lead", "w3", "redo"))
        self.assertEqual(graph.arrow_plan(g, "lead"), (["w1", "w2"], {"finish": ["end"], "redo": ["w3"]}))
        # One arrow, or one label, is no choice.
        solo = {"nodes": [h, agent("a", "m"), out], "edges": [e("human", "a"), e("a", "end", "done")]}
        self.assertEqual(graph.arrow_plan(solo, "a"), (["end"], {}))
        self.assertIn("(it picks one)", graph.describe(graph.load_template("lead-and-team")))
        self.assertIn("(in parallel)", graph.describe(graph.load_template("best-of-two")))

    def test_branch_visibility(self):
        self.assertTrue(graph.visible("", [[1, 0]]))
        self.assertTrue(graph.visible("g1.0", [[1, 0], [2, 1]]))
        self.assertFalse(graph.visible("g1.1", [[1, 0]]))
        self.assertFalse(graph.visible("g1.1", []))
        self.assertTrue(graph.visible("g1.1", [], kept=["g1.1"]))  # a kept branch joins its parent line


class Folders(unittest.TestCase):
    def test_copy_and_write_back(self):
        root = Path(tempfile.mkdtemp())
        parent, branch = root / "parent", root / "branch"
        (parent / "pkg").mkdir(parents=True)
        (parent / "keep.txt").write_text("same")
        (parent / "gone.txt").write_text("delete me")
        (parent / "pkg" / "mod.py").write_text("v1")
        (parent / ".git").mkdir()
        (parent / ".git" / "HEAD").write_text("ref")
        (parent / "node_modules" / "lib").mkdir(parents=True)
        (parent / "node_modules" / "lib" / "index.js").write_text("dep")
        copied = graph.copy_folder(parent, branch)
        self.assertEqual(sorted(copied), ["gone.txt", "keep.txt", "pkg/mod.py"])
        self.assertFalse((branch / ".git").exists())
        self.assertEqual((branch / "node_modules" / "lib" / "index.js").read_text(), "dep")  # linked, not copied
        (branch / "gone.txt").unlink()
        (branch / "pkg" / "mod.py").write_text("v2")
        (branch / "new.txt").write_text("new")
        (parent / "user-added.txt").write_text("mine")  # added to the parent while the branch worked
        changed, removed = graph.write_back(branch, parent, copied)
        self.assertEqual((changed, removed), (["new.txt", "pkg/mod.py"], ["gone.txt"]))
        self.assertEqual((parent / "pkg" / "mod.py").read_text(), "v2")
        self.assertTrue((parent / "user-added.txt").exists())
        self.assertEqual((parent / "node_modules" / "lib" / "index.js").read_text(), "dep")


class GraphRuns(TempHome):
    def setUp(self):
        super().setUp()
        self.srv = None

    def tearDown(self):
        if self.srv:
            self.srv.close()
        super().tearDown()

    def serve(self, responder):
        self.srv = FakeServer(responder)
        return self.srv.url + "/v1"

    def test_review_loop_until_approved(self):
        reviews = iter(["changes needed", "approved"])
        prompts = {"b": [], "r": []}

        def respond(body):
            prompts[body["model"]].append(body)
            if body["model"] == "b":
                return reply(content=f"built v{len(prompts['b'])}", files={"app.py": f"V = {len(prompts['b'])}\n"})
            return reply(next(reviews), content=f"review {len(prompts['r'])}")
        url = self.serve(respond)
        g = make_graph(url, [agent("builder", "b"), agent("reviewer", "r", task="Reviewer: check it."),
                             {"id": "end", "type": "output"}],
                       [e("human", "builder"), e("builder", "reviewer"),
                        e("reviewer", "builder", "changes needed"), e("reviewer", "end", "approved")])
        run_dir = graph.create_graph_run("make app.py", g)
        self.assertEqual(run(run_dir), "finished")
        msgs = chat(run_dir)
        self.assertEqual([(m["from"], m.get("outcome")) for m in msgs], [
            ("human", None), ("builder", None), ("reviewer", "changes needed"), ("builder", None),
            ("reviewer", "approved"), ("system", None)])
        self.assertEqual(msgs[-1]["status"], "done")
        self.assertEqual((run_dir / "workspace" / "app.py").read_text(), "V = 2\n")
        schema = prompts["r"][0]["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["outcome"]["enum"], ["changes needed", "approved"])
        self.assertNotIn("outcome", prompts["b"][0]["response_format"]["json_schema"]["schema"]["properties"])
        review_prompt = prompts["r"][0]["messages"][0]["content"]
        self.assertIn('"approved": to end, the end of the run', review_prompt)
        self.assertIn("Reviewer: check it.", review_prompt)
        second_build = prompts["b"][1]["messages"][0]["content"]
        self.assertIn("review 1", second_build)  # the reviewer's message reached the builder
        self.assertEqual(state(run_dir)["turns"], 4)

    def test_parallel_branches_and_choosing(self):
        windows = {}
        lock = threading.Lock()

        def respond(body):
            model = body["model"]
            start = time.time()
            if model == "p":
                return reply(content="plan: write your file")
            time.sleep(0.6)
            with lock:
                windows[model] = (start, time.time())
            if model == "a":
                return reply(content="a wrote a.txt", files={"a.txt": "from a", "shared.txt": "a's version"})
            if model == "b":
                return reply(content="b wrote b.txt", files={"b.txt": "from b", "shared.txt": "b's version"})
            return reply("approved", content="looks good")
        url = self.serve(respond)
        project = Path(self.home) / "project"
        (project / "node_modules" / "dep").mkdir(parents=True)
        (project / "node_modules" / "dep" / "x.js").write_text("dep")
        (project / "shared.txt").write_text("original")
        g = make_graph(url, [agent("planner", "p", sends="all"), agent("a", "a"), agent("b", "b"), {"id": "pick", "type": "choose"},
                             agent("reviewer", "r"), {"id": "end", "type": "output"}],
                       [e("human", "planner"), e("planner", "a"), e("planner", "b"), e("a", "pick"), e("b", "pick"),
                        e("pick", "reviewer"), e("reviewer", "end", "approved"), e("reviewer", "a", "changes needed")])
        run_dir = graph.create_graph_run("two tries", g, workspace=project)
        self.assertEqual(run(run_dir), "waiting")

        # Both branches ran at the same time, each in its own copy; the real folder is untouched so far.
        (a0, a1), (b0, b1) = windows["a"], windows["b"]
        self.assertTrue(a0 < b1 and b0 < a1, "the two branches did not overlap")
        self.assertEqual((project / "shared.txt").read_text(), "original")
        self.assertFalse((project / "a.txt").exists() or (project / "b.txt").exists())
        branches = sorted(p.name for p in (run_dir / "branches").iterdir())
        self.assertEqual(branches, ["g1.0", "g1.1"])
        self.assertEqual((run_dir / "branches" / "g1.1" / "node_modules" / "dep" / "x.js").read_text(), "dep")
        wait = graph.waiting_choice(run_dir)
        self.assertEqual(wait["node"], "pick")
        froms = [o["from"] for o in wait["options"]]
        self.assertEqual(sorted(froms), ["a", "b"])
        note = chat(run_dir)[-1]
        self.assertEqual((note["from"], note["status"]), ("system", "choose"))
        self.assertIn("legion choose", note["content"])

        # You keep b's result: its files go into the real folder, a's do not.
        from legion_of_agents import cli
        with redirect_stdout(io.StringIO()):
            cli.main(["choose", str(froms.index("b") + 1), "--run", str(run_dir)])
        self.assertEqual(run(run_dir), "finished")
        self.assertEqual((project / "shared.txt").read_text(), "b's version")
        self.assertTrue((project / "b.txt").exists())
        self.assertFalse((project / "a.txt").exists())
        msgs = chat(run_dir)
        kept = [m for m in msgs if m["from"] == "system" and "You kept the result from b" in m["content"]]
        self.assertEqual(len(kept), 1)
        self.assertEqual(msgs[-1]["status"], "done")

    def test_combine_puts_the_work_of_parallel_agents_together(self):
        prompts = {"p": [], "f": [], "b": [], "t": []}
        verdicts = iter([reply("front", content="the button is dead"), reply("end", content="all good")])
        page = "title\n\n\n\nfooter\n"

        def respond(body):
            prompts[body["model"]].append(body["messages"][0]["content"])
            if body["model"] == "p":
                return reply(content="front: the page; back: the api")
            if body["model"] == "f":
                files = {"page.html": "fixed\n"} if len(prompts["f"]) > 1 else \
                    {"page.html": "a page", "shared.txt": page.replace("title", "new title"), "config.txt": "front's"}
                return reply(content="built the page", files=files)
            if body["model"] == "b":
                return reply(content="built the api", files={"api.py": "api", "shared.txt": page.replace("footer", "new footer"),
                                                             "config.txt": "back's"})
            return next(verdicts)
        url = self.serve(respond)
        project = Path(self.home) / "project"
        project.mkdir()
        (project / "shared.txt").write_bytes(page.encode())
        (project / "config.txt").write_text("original")
        g = make_graph(url, [agent("lead", "p", sends="all"), agent("front", "f"), agent("back", "b"),
                             {"id": "join", "type": "combine"}, agent("tester", "t"), {"id": "end", "type": "output"}],
                       [e("human", "lead"), e("lead", "front"), e("lead", "back"), e("front", "join"), e("back", "join"),
                        e("join", "tester"), e("tester", "front"), e("tester", "end")])
        self.assertEqual(graph.problems(g), ([], []))
        run_dir = graph.create_graph_run("a site", g, workspace=project)
        self.assertEqual(run(run_dir), "finished")

        # Everyone's files are in the folder. Changes in different places are merged; a clash keeps both versions.
        self.assertEqual((project / "api.py").read_text(), "api")
        self.assertEqual((project / "shared.txt").read_bytes().split(), page.replace("title", "new title").replace(
            "footer", "new footer").encode().split())
        self.assertEqual((project / "config.txt").read_text(), "front's")
        self.assertEqual((project / "config.txt.from-back").read_text(), "back's")
        self.assertIn("other agents are doing other parts", prompts["f"][0])
        tester = prompts["t"][0]
        for text in ("built the page", "built the api", "merged: shared.txt", "CLASH in config.txt: it has front's version",
                     "back's is in config.txt.from-back"):
            self.assertIn(text, tester)

        # Sent back for a fix, an agent works in the one folder, and its result passes straight through.
        self.assertIn("the button is dead", prompts["f"][1])
        self.assertEqual((project / "page.html").read_text(), "fixed\n")
        self.assertEqual((len(prompts["f"]), len(prompts["b"]), len(prompts["t"])), (2, 1, 2))

    def test_combine_keeps_a_change_over_a_deletion(self):
        base = Path(self.home)
        parent, one, two = base / "parent", base / "one", base / "two"
        for d in (parent, one, two):
            d.mkdir()
        for name in ("both.txt", "gone.txt", "edited.txt", "same.txt"):
            (parent / name).write_text("old")
        (two / "gone.txt").write_text("old")      # one deletes it, two leaves it alone
        (one / "edited.txt").write_text("new")    # one edits it, two deletes it
        for d in (one, two):
            (d / "same.txt").write_text("old")
        given = ["both.txt", "gone.txt", "edited.txt", "same.txt"]
        counts, merged, clashes = graph.combine_folders(parent, [("one", one, given), ("two", two, given)])
        self.assertEqual((counts, merged, clashes), ({"one": 3, "two": 2}, [], []))
        self.assertEqual(sorted(p.name for p in parent.iterdir()), ["edited.txt", "same.txt"])
        self.assertEqual((parent / "edited.txt").read_text(), "new")

    def test_a_lead_hands_out_work_and_gets_the_reports_back(self):
        lead_says = iter([reply("builder", content="Build add(a, b) in calc.py"),
                          reply("tester", content="Test add in calc.py"),
                          reply("end", content="calc.py is built and tested")])
        prompts = {"l": [], "b": [], "t": []}

        def respond(body):
            prompts[body["model"]].append(body["messages"][0]["content"])
            if body["model"] == "l":
                return next(lead_says)
            if body["model"] == "b":
                return reply(content="wrote calc.py", files={"calc.py": "def add(a, b):\n    return a + b\n"})
            return reply(content="add(2, 3) == 5: passed")
        url = self.serve(respond)
        g = make_graph(url, [agent("lead", "l", task="Lead: hand out the work."), agent("builder", "b"),
                             agent("tester", "t"), {"id": "end", "type": "output"}],
                       [e("human", "lead"), e("lead", "builder"), e("lead", "tester"), e("lead", "end")])
        run_dir = graph.create_graph_run("a calculator", g)
        self.assertEqual(run(run_dir), "finished")
        flow = [(m["from"], m["to"]) for m in chat(run_dir) if m["from"] not in ("system",)]
        self.assertEqual(flow, [("human", ["lead"]), ("lead", ["builder"]), ("builder", ["lead"]), ("lead", ["tester"]),
                                ("tester", ["lead"]), ("lead", ["end"])])
        self.assertEqual(state(run_dir)["turns"], 5)
        self.assertFalse((run_dir / "branches").exists())  # one at a time, in the one folder
        self.assertTrue((run_dir / "workspace" / "calc.py").exists())
        self.assertIn("reports back to you", prompts["l"][0])
        self.assertIn("goes back to lead", prompts["b"][0])
        self.assertIn("Build add(a, b) in calc.py", prompts["b"][0])
        self.assertIn("wrote calc.py", prompts["l"][1])  # the builder's report reached the lead
        self.assertIn("add(2, 3) == 5: passed", prompts["l"][2])

    def test_every_agent_reads_the_knowledge_base(self):
        rules = Path(self.home) / "project" / "RULES.md"
        rules.parent.mkdir()
        rules.write_text("Never use global variables.", encoding="utf-8")
        lead_says = iter([reply("builder", content="Build it"), reply("end", content="done")])
        prompts = {"l": [], "b": []}

        def respond(body):
            prompts[body["model"]].append(body["messages"][0]["content"])
            if body["model"] == "b":
                rules.write_text("Edited during the run.", encoding="utf-8")  # the run keeps the copy it read
                return reply(content="built")
            return next(lead_says)
        url = self.serve(respond)
        g = make_graph(url, [agent("lead", "l"), agent("builder", "b"), {"id": "end", "type": "output"},
                             {"id": "rules", "type": "knowledge", "files": ["RULES.md"], "text": "Answer in English."}],
                       [e("human", "lead"), e("lead", "builder"), e("lead", "end")])
        with self.assertRaisesRegex(ValueError, "no file or folder RULES.md"):
            graph.create_graph_run("x", g)  # read from the current folder: not there
        run_dir = graph.create_graph_run("a tool", g, base=rules.parent)
        self.assertEqual(run(run_dir), "finished")
        for p in prompts["l"] + prompts["b"]:
            self.assertIn("KNOWLEDGE BASE", p)
            self.assertIn("--- RULES.md ---\nNever use global variables.", p)
            self.assertIn("--- written in the graph (rules) ---\nAnswer in English.", p)
            self.assertNotIn("Edited during the run", p)
        self.assertEqual(len(prompts["l"]), 2)
        self.assertLess(prompts["b"][0].index("KNOWLEDGE BASE"), prompts["b"][0].index("YOUR FOLDER"))
        self.assertIn("Never use global variables.", (run_dir / "knowledge.md").read_text(encoding="utf-8"))
        meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual([k["source"] for k in meta["knowledge"]], ["written in the graph (rules)", "RULES.md"])
        self.assertEqual([s["name"] for s in meta["team"]], ["lead", "builder"])  # a knowledge base is not a seat

    def test_a_stuck_worker_still_reports_back_after_you_answer(self):
        answers = {"l": iter([reply("builder", content="Build it"), reply("end", content="done")]),
                   "b": iter([reply(status="stuck", content="Which database?"), reply(content="used sqlite")])}
        url = self.serve(lambda body: next(answers[body["model"]]))
        g = make_graph(url, [agent("lead", "l"), agent("builder", "b"), {"id": "end", "type": "output"}],
                       [e("human", "lead"), e("lead", "builder"), e("lead", "end")])
        run_dir = graph.create_graph_run("store things", g)
        self.assertEqual(run(run_dir), "waiting")
        from legion_of_agents import cli
        with redirect_stdout(io.StringIO()):
            cli.main(["say", "Use sqlite", "--run", str(run_dir)])
        self.assertEqual(run(run_dir), "finished")
        report = next(m for m in chat(run_dir) if m["content"] == "used sqlite")
        self.assertEqual(report["to"], ["lead"])

    def test_check_node_and_return_to_sender(self):
        tries = iter(["no", "yes"])
        url = self.serve(lambda body: reply(content="wrote ok.txt", files={"ok.txt": next(tries)}))
        check = f'"{sys.executable}" -c "import sys; sys.exit(open(\'ok.txt\').read() != \'yes\')"'
        g = make_graph(url, [agent("builder", "b"), {"id": "tests", "type": "check", "command": check},
                             {"id": "end", "type": "output"}],
                       [e("human", "builder"), e("builder", "tests"), e("tests", "end", "pass")])  # no fail arrow
        run_dir = graph.create_graph_run("make ok.txt say yes", g)
        self.assertEqual(run(run_dir), "finished")
        checks = [(m["outcome"], m["to"]) for m in chat(run_dir) if m["from"] == "tests"]
        self.assertEqual(checks, [("fail", ["builder"]), ("pass", ["end"])])
        self.assertEqual(state(run_dir)["turns"], 2)  # checks are not agent turns

    def test_stuck_agent_waits_for_you(self):
        answers = iter([reply(status="stuck", content="Which database?"), reply(content="used sqlite")])
        url = self.serve(lambda body: next(answers))
        g = make_graph(url, [agent("builder", "b"), {"id": "end", "type": "output"}],
                       [e("human", "builder"), e("builder", "end")])
        run_dir = graph.create_graph_run("store things", g)
        self.assertEqual(run(run_dir), "waiting")
        last = chat(run_dir)[-1]
        self.assertEqual((last["from"], last["to"], last["status"]), ("builder", "human", "stuck"))
        from legion_of_agents import cli
        with redirect_stdout(io.StringIO()):
            cli.main(["say", "Use sqlite", "--run", str(run_dir)])  # goes to the stuck node by default
        self.assertEqual(run(run_dir), "finished")
        self.assertIn("Use sqlite", self.srv.requests[-1]["body"]["messages"][0]["content"])

    def test_a_dead_end_branch_lets_the_other_through(self):
        def respond(body):
            return reply(content=f"{body['model']} done", files={f"{body['model']}.txt": "x"})
        url = self.serve(respond)
        g = make_graph(url, [agent("a", "a"), agent("b", "b"), {"id": "end", "type": "output"}],
                       [e("human", "a"), e("human", "b"), e("a", "end")])  # b's work goes nowhere
        run_dir = graph.create_graph_run("race", g)
        self.assertEqual(run(run_dir), "finished")
        self.assertTrue((run_dir / "workspace" / "a.txt").exists())
        self.assertFalse((run_dir / "workspace" / "b.txt").exists())
        self.assertTrue(any("Only one parallel result arrived" in m["content"] for m in chat(run_dir)))

    def test_turn_limit_pauses_and_a_message_continues(self):
        url = self.serve(lambda body: reply("again", content="one more round"))
        g = make_graph(url, [agent("a", "a"), agent("b", "b"), {"id": "end", "type": "output"}],
                       [e("human", "a"), e("a", "b"), e("b", "a", "again"), e("b", "end", "finish")])
        run_dir = graph.create_graph_run("loop", g, settings={"max_turns": 3})
        self.assertEqual(run(run_dir), "waiting")
        self.assertEqual(state(run_dir)["turns"], 3)
        self.assertIn("Turn limit reached", chat(run_dir)[-1]["content"])
        core.Chat(run_dir).append("human", "a", "continue", "keep going")
        self.srv.responder = lambda body: reply("finish", content="finished") if body["model"] == "b" else reply(content="ok")
        self.assertEqual(run(run_dir), "finished")


if __name__ == "__main__":
    unittest.main()

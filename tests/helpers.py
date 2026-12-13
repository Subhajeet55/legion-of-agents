"""Test helpers: a temporary LEGION_HOME and a fake chat-API server (Ollama and OpenAI-compatible)."""
import atexit
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Every test, including the ones without TempHome, gets a throwaway home and a key file in it: never your real runs,
# config, or password store (where a real key would be found and used).
_SESSION_HOME = tempfile.mkdtemp(prefix="legion-tests-")
os.environ["LEGION_HOME"] = _SESSION_HOME
os.environ["LEGION_KEYSTORE"] = "file"
os.environ.pop("LEGION_CONFIG", None)
atexit.register(shutil.rmtree, _SESSION_HOME, True)


class TempHome(unittest.TestCase):
    """Every test gets its own LEGION_HOME, so runs and config never touch the real ones."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self._old = {k: os.environ.get(k) for k in ("LEGION_HOME", "LEGION_CONFIG", "LEGION_KEYSTORE")}
        os.environ["LEGION_HOME"] = self.home
        os.environ["LEGION_KEYSTORE"] = "file"  # never the real password store
        os.environ.pop("LEGION_CONFIG", None)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()


class FakeServer:
    """Answers requests from a queue, or from a function of the request body (None for a GET). Records each one."""

    def __init__(self, responder=None):
        self.requests = []
        self.queue = []
        self.responder = responder
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.do_POST()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, reply = outer.queue.pop(0) if outer.queue else outer.responder(body)
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)  # parallel branches call at once
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def openai_answer(content):
    return 200, {"id": "x", "choices": [{"message": {"role": "assistant", "content": content}}]}

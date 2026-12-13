"""A tiny stand-in for GitHub's gist API, so sharing is tested without touching GitHub.

Tokens: "tok-gist" (user "tester", may create gists), "tok-other" (user "friend", may create gists),
"tok-nogist" (user "tester", may not). Run it alone (python tests/fake_github.py) to serve on a free port; it
prints the address and serves until stdin closes. The VS Code tests use it that way.
"""
import itertools
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKENS = {"tok-gist": ("tester", "gist, repo"), "tok-other": ("friend", "gist"), "tok-nogist": ("tester", "repo")}


class FakeGitHub:
    def __init__(self):
        self.gists = {}
        self.requests = []
        self.ids = itertools.count(1)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def user(self):
                auth = self.headers.get("Authorization") or ""
                return TOKENS.get(auth[len("Bearer "):]) if auth.startswith("Bearer ") else None

            def send(self, code, body=None, scopes=None):
                data = json.dumps(body if body is not None else {"message": "Not Found"}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                if scopes is not None:
                    self.send_header("X-OAuth-Scopes", scopes)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")

            def handle_any(self, method):
                path = self.path.split("?")[0]
                user = self.user()
                if self.headers.get("Authorization") and not user:
                    return self.send(401, {"message": "Bad credentials"})
                body = self.body() if method in ("POST", "PATCH") else None
                fake.requests.append((method, path, user[0] if user else None, body))
                login, scopes = user or (None, None)
                if method == "GET" and path == "/user":
                    return self.send(200, {"login": login}, scopes) if user else self.send(401, {"message": "Requires authentication"})
                if method == "POST" and path == "/gists":
                    if not user or "gist" not in scopes:
                        return self.send(404)
                    gid = f"{next(fake.ids):032x}"
                    gist = {"id": gid, "description": body.get("description"), "public": bool(body.get("public")),
                            "owner": {"login": login}, "html_url": f"https://gist.github.com/{login}/{gid}",
                            "updated_at": "2026-12-13T00:00:00Z", "files": {}}
                    for name, f in body["files"].items():
                        gist["files"][name] = {"filename": name, "content": f["content"], "size": len(f["content"])}
                    fake.gists[gid] = gist
                    return self.send(201, gist)
                m = re.match(r"^/gists/([0-9a-f]+)$", path)
                if m:
                    gist = fake.gists.get(m.group(1))
                    if not gist:
                        return self.send(404)
                    if method == "GET":
                        return self.send(200, gist)
                    if method == "PATCH":
                        if not user or gist["owner"]["login"] != login or "gist" not in scopes:
                            return self.send(404)
                        gist["description"] = body.get("description", gist["description"])
                        for name, f in (body.get("files") or {}).items():
                            if f is None:
                                gist["files"].pop(name, None)
                            else:
                                gist["files"][name] = {"filename": name, "content": f["content"], "size": len(f["content"])}
                        return self.send(200, gist)
                if method == "GET" and path == "/gists":
                    if not user:
                        return self.send(401, {"message": "Requires authentication"})
                    return self.send(200, [g for g in fake.gists.values() if g["owner"]["login"] == login])
                m = re.match(r"^/users/([A-Za-z0-9-]+)/gists$", path)
                if method == "GET" and m:
                    return self.send(200, [g for g in fake.gists.values()
                                           if g["owner"]["login"] == m.group(1) and g["public"]])
                return self.send(404)

            def do_GET(self):
                self.handle_any("GET")

            def do_POST(self):
                self.handle_any("POST")

            def do_PATCH(self):
                self.handle_any("PATCH")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    fake = FakeGitHub()
    print(fake.url, flush=True)
    sys.stdin.read()  # serve until the parent closes stdin or exits
    fake.close()

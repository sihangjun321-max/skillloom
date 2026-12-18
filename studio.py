"""Loopback-only editor for trusted local workflows."""
import argparse
import hashlib
import hmac
import io
import json
import logging
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import bridge
import operations
import proposal
import runner
from workspace import Workspace


ROOT = Path(__file__).resolve().parent
SECRET = secrets.token_bytes(32)
BUSY = threading.Lock()
LIMIT = 4 * 1024 * 1024
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/workspace.js": ("workspace.js", "text/javascript"),
         "/proposal.js": ("proposal.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/demo.json": ("demo.json", "application/json")}


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode()


def signature(flow):
    return hmac.new(SECRET, encode(flow), hashlib.sha256).hexdigest()


def verify(flow, value, store=None, user="local"):
    result = store.preview(user,flow,value) if store else runner.execute(flow, value)
    return dict(result, proof=signature(flow))


def package(flow, proof):
    if not hmac.compare_digest(signature(flow), proof):
        raise ValueError("流程未验证或已更改，请重新运行")
    name = flow["name"]
    profiles = set()
    connections = set()
    def scan(graph):
        for node in graph["nodes"]:
            if node["type"] in runner.NETWORK and node.get("connection"):
                connections.add(node["connection"])
            if node.get("profile"):
                profiles.add(node["profile"])
            if node.get("workflow"):
                scan(node["workflow"])
            for tool in node.get("tools", []):
                scan(tool)
    scan(flow)
    description = json.dumps(flow["description"], ensure_ascii=False)
    instructions = f"""---
name: {json.dumps(name)}
description: {description}
---

# {name}

Inspect workflow.json before running. Run only trusted code. Confirm permission
before sharing any input with a model provider or performing external actions.
Use Python 3.10 or newer. From this skill directory, pipe a single UTF-8 JSON
value on standard input to the following command.

    python3 scripts/run.py

Use the JSON on standard output as the result. If the process exits with an
error, report the failing node and stderr. Do not silently retry side effects.
For LLM nodes, use SKILLLOOM_BASE_URL (OpenAI-compatible, including /v1)
and SKILLLOOM_API_KEY from the environment. Never place keys in the workflow.
"""
    for profile in sorted(profiles):
        prefix = "SKILLLOOM_" + profile.upper()
        instructions += f"\nFor profile {profile}, set {prefix}_BASE_URL and if needed {prefix}_API_KEY.\n"
    if connections:
        instructions += "\nConfigure SKILLLOOM_CONNECTIONS as a JSON object keyed by connection name. "
        instructions += "Each entry needs type, url, allowed methods (HTTP) or tools (MCP), and optional Bearer token. "
        instructions += "Required names: "+", ".join(sorted(connections))+".\n"
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr(f"{name}/SKILL.md", instructions)
        z.writestr(f"{name}/workflow.json", encode(flow))
        z.write(ROOT / "runner.py", f"{name}/scripts/run.py")
        z.write(ROOT / "LICENSE", f"{name}/scripts/LICENSE")
    return buf.getvalue()


def unpack(blob):
    # Never extract or import Python files from an uploaded archive.
    with ZipFile(io.BytesIO(blob)) as archive:
        members = [f for f in archive.infolist() if f.filename.endswith("/workflow.json")]
        if len(members) != 1 or members[0].file_size > LIMIT:
            raise ValueError("请选择 Skillloom 导出的 Skill ZIP")
        return json.loads(archive.read(members[0]))


class Handler(BaseHTTPRequestHandler):
    def send(self, status, data, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if self.allowed() and self.path == "/session":
            return self.send(200, encode(dict(team=self.server.store.team)))
        if not self.allowed() or self.path not in FILES:
            return self.send(404, b"{}")
        filename, mime = FILES[self.path]
        self.send(200, (ROOT / "web" / filename).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        store = getattr(self.server, "store", None)
        bearer = self.headers.get("Authorization","")
        if self.path=="/v1/chat/completions":
            if (not self.allowed() or not store or not store.codex_base or self.headers.get("Origin")
                    or not hmac.compare_digest(bearer.encode(),("Bearer "+store.codex_key).encode())):
                return self.send(403,b"{}")
            try:
                size = int(self.headers.get("Content-Length",-1))
                if not 0<size<=LIMIT:
                    raise ValueError()
                body = json.loads(self.rfile.read(size))
                result = bridge.complete(self.server.codex,body,self.headers.get("X-Skillloom-Purpose"))
                return self.send(200,encode(result))
            except bridge.BridgeError as exc:
                return self.send(exc.status,encode(dict(error=str(exc))))
            except (ValueError,AttributeError):
                return self.send(400,b"{}")
        cli = store and store.team and bearer.startswith("Bearer ") and not self.headers.get("Origin")
        if (not self.allowed() or (not cli and self.headers.get("Origin") != "http://" + self.headers["Host"])
                or self.headers.get("X-Skillloom") != "1"):
            return self.send(403, b"{}")
        try:
            user = store.authenticate(bearer.removeprefix("Bearer ")) if store else "local"
            size = int(self.headers.get("Content-Length", -1))
            if not 0 < size <= LIMIT:
                raise ValueError("请求大小不能超过 4 MiB")
            raw = self.rfile.read(size)
            if self.path == "/unpack":
                return self.send(200, encode(unpack(raw)))
            if self.path == "/skill-unpack" and store:
                flow = unpack(raw)
                return self.send(200, encode(dict(flow=flow,archive=store.archive_proof(user,flow))))
            body = json.loads(raw)
            if self.path.startswith("/api/") and store:
                return self.send(200, encode(store.api(user,self.path[5:],body)))
            if self.path == "/run":
                if not BUSY.acquire(blocking=False):
                    return self.send(409, encode({"error": "已有工作流正在运行"}))
                try:
                    data = encode(verify(body["flow"],body["input"],store,user))
                finally:
                    BUSY.release()
                return self.send(200, data)
            if self.path == "/export":
                return self.send(200, package(body["flow"], body["proof"]), "application/zip")
            self.send(404, b"{}")
        except (BrokenPipeError, ConnectionResetError):
            return
        except PermissionError as exc:
            self.send(403, encode({"error": str(exc)}))
        except proposal.ProposalError as exc:
            self.send(exc.status, encode({"error": str(exc)}))
        except Exception as exc:
            self.send(400, encode({"error": str(exc) or type(exc).__name__}))


def worker(store, stop):
    while not stop.is_set():
        try:
            if store.work():
                continue
        except Exception:
            logging.exception("Workspace worker error")
        stop.wait(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--operations", type=Path, help="Trusted server-side manifest of reviewed read-only Python operations")
    parser.add_argument("--team", action="store_true", help="Require per-user bearer tokens and sandbox scripts")
    parser.add_argument("--issue-user", help="Create or rotate a team user's token, then exit")
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".skillloom")
    args = parser.parse_args()
    store = Workspace(args.data_dir/("team.sqlite" if args.team else "local.sqlite"), args.team)
    if args.issue_user:
        if not args.team:
            parser.error("--issue-user requires --team")
        print(store.issue(args.issue_user))
        raise SystemExit
    if args.operations:
        operations.install(store,args.operations)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.store = store
        server.codex = None if args.team else bridge.executable()
        if server.codex:
            store.codex_base = f"http://127.0.0.1:{server.server_port}/v1"
        stop = threading.Event()
        threading.Thread(target=worker,args=(store,stop),daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Skillloom  {url}  ·  Ctrl+C to stop", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()

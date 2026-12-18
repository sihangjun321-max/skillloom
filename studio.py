"""Loopback-only editor for trusted local workflows."""
import argparse
import hashlib
import hmac
import io
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import runner


ROOT = Path(__file__).resolve().parent
SECRET = secrets.token_bytes(32)
BUSY = threading.Lock()
LIMIT = 4 * 1024 * 1024
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/demo.json": ("demo.json", "application/json")}


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode()


def signature(flow):
    return hmac.new(SECRET, encode(flow), hashlib.sha256).hexdigest()


def verify(flow, value):
    result = runner.execute(flow, value)
    return dict(result, proof=signature(flow))


def package(flow, proof):
    if not hmac.compare_digest(signature(flow), proof):
        raise ValueError("流程未验证或已更改，请重新运行")
    name = flow["name"]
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
        if not self.allowed() or self.path not in FILES:
            return self.send(404, b"{}")
        filename, mime = FILES[self.path]
        self.send(200, (ROOT / "web" / filename).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        if (not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get("X-Skillloom") != "1"):
            return self.send(403, b"{}")
        try:
            size = int(self.headers.get("Content-Length", -1))
            if not 0 < size <= LIMIT:
                raise ValueError("请求大小不能超过 4 MiB")
            raw = self.rfile.read(size)
            if self.path == "/unpack":
                return self.send(200, encode(unpack(raw)))
            body = json.loads(raw)
            if self.path == "/run":
                if not BUSY.acquire(blocking=False):
                    return self.send(409, encode({"error": "已有工作流正在运行"}))
                try:
                    data = encode(verify(body["flow"], body["input"]))
                finally:
                    BUSY.release()
                return self.send(200, data)
            if self.path == "/export":
                return self.send(200, package(body["flow"], body["proof"]), "application/zip")
            self.send(404, b"{}")
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self.send(400, encode({"error": str(exc) or type(exc).__name__}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Skillloom  {url}  ·  Ctrl+C to stop", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

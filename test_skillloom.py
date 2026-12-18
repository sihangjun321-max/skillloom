import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from zipfile import ZipFile

import runner
import studio


def graph(nodes, paths):
    return dict(name="check-text", description="Check a text document for review.",
                nodes=[dict(id=i, type=t, **cfg) for i, t, cfg in nodes],
                edges=[dict(source=a, target=b, port=p[0] if p else "out")
                       for a, b, *p in paths])


start = ("start", "start", {})
end = ("end", "end", {})


def linear(kind, **config):
    return graph([start, ("step", kind, config), end], [("start", "step"), ("step", "end")])


class WorkflowTests(unittest.TestCase):
    def test_yaml_sensitive_names_export_as_strings(self):
        flow = graph([start, end], [("start", "end")])
        for name in ("123", "on", "2026-12-18"):
            with self.subTest(name=name):
                flow["name"] = name
                run = studio.verify(flow, 1)
                with ZipFile(io.BytesIO(studio.package(flow, run["proof"]))) as archive:
                    metadata = archive.read(f"{name}/SKILL.md").decode().split("---", 2)[1]
                    field = next(s for s in metadata.splitlines() if s.startswith("name:"))
                    self.assertEqual(json.loads(field.partition(":")[2]), name)

    def test_routes_and_inactive_join(self):
        flow = graph([start, ("test", "condition", {"expression": "data['n'] > 0"}),
                      ("split", "branch", {"expression": "data['lang']", "cases": ["en", "zh"]}),
                      *[(i, "python", {"code": f"result = '{i}'"}) for i in ("no", "en", "zh", "other")],
                      end],
                     [("start", "test"), ("test", "split", "true"), ("test", "no", "false"),
                      *[("split", i, i if i != "other" else "default") for i in ("en", "zh", "other")],
                      *[(i, "end") for i in ("no", "en", "zh", "other")]])
        for n, lang, want in [(0, "en", "no"), (2, "en", "en"), (1, "zh", "zh"), (1, "fr", "other")]:
            run = runner.execute(flow, {"n": n, "lang": lang})
            self.assertEqual(run["output"], want)
            self.assertIn("skipped", [x["status"] for x in run["trace"]])

    def test_concurrent_fork_and_join(self):
        flow = graph([start, ("fork", "parallel", {}),
                      *[(k, "python", {"code": "import time\ntime.sleep(.2)\nresult = data*2"})
                        for k in ("left", "right")], end],
                     [("start", "fork"), ("fork", "left"), ("fork", "right"),
                      ("left", "end"), ("right", "end")])
        run = runner.execute(flow, 3)
        self.assertEqual(run["output"], {"left": 6, "right": 6})
        times = [t for t in run["trace"] if t["id"] in ("left", "right")]
        self.assertLess(max(t["start"] for t in times), min(t["end"] for t in times))

    def test_invalid_graphs_and_errors(self):
        flow = linear("python", code="result = 1 / 0")
        with self.assertRaisesRegex(ValueError, "step"):
            runner.execute(flow, {})
        with self.assertRaises(ValueError):
            runner.validate(linear("parallel"))
        with self.assertRaises(ValueError):
            runner.validate(linear("condition", expression="True"))
        flow["edges"].append({"source": "step", "target": "step", "port": "out"})
        with self.assertRaises(ValueError):
            runner.validate(flow)
        with patch.object(runner, "TIMEOUT", 0.12), self.assertRaisesRegex(ValueError, "timeout"):
            runner.execute(linear("python", code="while True: pass"), {})

    def test_live_http_protocol(self):
        captured = {}

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                captured.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                captured["auth"] = self.headers["Authorization"]
                captured["url"] = self.path
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"ok"}}]}')

        with HTTPServer(("127.0.0.1", 0), Provider) as server:
            threading.Thread(target=server.handle_request, daemon=True).start()
            with patch.dict(os.environ, SKILLLOOM_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                            SKILLLOOM_API_KEY="test-only"):
                result = runner.execute(linear("llm", model="tiny", prompt="Read {{data}}"), "test")
        self.assertEqual(result["output"], "ok")
        self.assertEqual(captured["auth"], "Bearer test-only")
        self.assertEqual(captured["url"], "/v1/chat/completions")
        self.assertEqual(captured["messages"][0]["content"], "Read test")

    def test_verified_portable_nested_skill(self):
        sub = linear("python", code="result = data.upper()")
        flow = linear("skill", workflow=sub)
        with self.assertRaises(ValueError):
            studio.package(flow, "")
        run = studio.verify(flow, "private-test-value")
        with tempfile.TemporaryDirectory() as tmp:
            with ZipFile(io.BytesIO(studio.package(flow, run["proof"]))) as archive:
                for name in archive.namelist():
                    self.assertNotIn(b"private-test-value", archive.read(name))
                archive.extractall(tmp)
            root = Path(tmp) / flow["name"]
            self.assertTrue((root / "SKILL.md").is_file())
            out = subprocess.check_output([sys.executable, "-I", root / "scripts/run.py"],
                                          input=b'"portable"', cwd=tmp)
            self.assertEqual(json.loads(out), "PORTABLE")
        sub["nodes"][1]["code"] = "result = 42"
        with self.assertRaises(ValueError):
            studio.package(flow, run["proof"])

    def test_instruction_skill_is_bundled_and_receives_input(self):
        instructions = "---\nname: translate\ndescription: Translate English to Dutch.\n---\nTranslate."
        flow = linear("skill", instructions=instructions, model="local-model")
        with patch.object(runner, "chat", return_value="hallo") as chat:
            run = studio.verify(flow, "hello")
        self.assertEqual(run["output"], "hallo")
        self.assertEqual(chat.call_args.args[1], "hello")
        self.assertEqual(studio.unpack(studio.package(flow, run["proof"])), flow)

    def test_all_node_types_in_an_exported_graph(self):
        flow = graph([start,
                      ("ok", "condition", {"expression": "bool(data)"}),
                      ("kind", "branch", {"expression": "data[0]", "cases": ["!"]}),
                      ("fork", "parallel", {}),
                      ("model", "llm", {"model": "local", "prompt": "Label {{data}}"}),
                      ("size", "skill", {"workflow": linear("python", code="result = len(data)")}),
                      ("fallback", "python", {"code": "result = data.strip()"}), end],
                     [("start", "ok"), ("ok", "kind", "true"), ("ok", "fallback", "false"),
                      ("kind", "fork", "!"), ("kind", "fallback", "default"),
                      ("fork", "model"), ("fork", "size"), ("model", "end"),
                      ("size", "end"), ("fallback", "end")])

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                label = req["messages"][0]["content"].split(" ", 1)[1].upper()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": label}}]}).encode())

        with HTTPServer(("127.0.0.1", 0), Provider) as server, tempfile.TemporaryDirectory() as tmp:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with patch.dict(os.environ, SKILLLOOM_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                                SKILLLOOM_API_KEY=""):
                    run = studio.verify(flow, "!demo")
                    self.assertEqual(run["output"], {"model": "!DEMO", "size": 5})
                    with ZipFile(io.BytesIO(studio.package(flow, run["proof"]))) as archive:
                        archive.extractall(tmp)
                    for text, expected in [("!new", {"model": "!NEW", "size": 4}), (" plain ", "plain"), ("", "")]:
                        out = subprocess.check_output([sys.executable, "-I", "check-text/scripts/run.py"],
                                                      input=json.dumps(text).encode(), cwd=tmp, timeout=10)
                        self.assertEqual(json.loads(out), expected)
            finally:
                server.shutdown()

    def test_reject_disconnected_and_wrong_ports(self):
        flow = linear("python", code="result = data")
        flow["edges"][0]["port"] = "false"
        with self.assertRaises(ValueError):
            runner.validate(flow)
        flow["edges"].clear()
        with self.assertRaises(ValueError):
            runner.validate(flow)

    def test_studio_rejects_cross_origin_and_stale_export(self):
        import urllib.error
        import urllib.request
        with HTTPServer(("127.0.0.1", 0), studio.Handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)

            def request(path, body, origin=base):
                req = urllib.request.Request(base + path, json.dumps(body).encode(),
                                             {"X-Skillloom": "1", "Origin": origin})
                with urllib.request.urlopen(req, timeout=5) as res:
                    return res.read()

            flow = linear("python", code="result = data * 2")
            body = dict(flow=flow, input=4)
            with self.assertRaises(urllib.error.HTTPError) as forbidden:
                request("/run", body, "https://unrelated.example")
            self.assertEqual(forbidden.exception.code, 403)
            run = json.loads(request("/run", body))
            self.assertEqual(run["output"], 8)
            body["proof"] = run["proof"]
            self.assertEqual(studio.unpack(request("/export", body)), flow)
            flow["name"] = "changed"
            with self.assertRaises(urllib.error.HTTPError) as invalid:
                request("/export", body)
            self.assertEqual(invalid.exception.code, 400)
            server.shutdown()


if __name__ == "__main__":
    unittest.main()

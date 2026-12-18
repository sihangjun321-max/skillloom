import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import runner
import studio
from test_skillloom import linear, graph, start, end
from workspace import Workspace


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data=None, **headers):
        self.send_response(status)
        for k,v in headers.items():
            self.send_header(k,v)
        self.end_headers()
        if data is not None:
            self.wfile.write(data if isinstance(data,bytes) else json.dumps(data).encode())

    def do_GET(self):
        if self.path == "/redirect":
            return self.reply(302, Location="/target")
        self.reply(200, b"hello", **{"Content-Type":"text/plain"})

    def do_DELETE(self):
        self.server.events.append(("close",self.headers.get("Mcp-Session-Id")))
        self.reply(204)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/fail":
            return self.reply(503)
        if self.path != "/mcp":
            return self.reply(201, dict(path=self.path, data=body, trace=self.headers.get("X-Request-Id")))
        method = body["method"]
        self.server.events.append((method, self.headers.get("Authorization")))
        rpc = dict(jsonrpc="2.0", id=body.get("id"))
        if method == "initialize":
            rpc["result"] = dict(protocolVersion="2025-06-18", capabilities=dict(tools={}))
            return self.reply(200, rpc, **{"Mcp-Session-Id":"session"})
        if (self.headers.get("Mcp-Session-Id") != "session" or
                self.headers.get("MCP-Protocol-Version") != "2025-06-18"):
            return self.reply(400)
        if method == "notifications/initialized":
            return self.reply(202)
        if method == "tools/list":
            page = body.get("params",{}).get("cursor")
            rpc["result"] = dict(tools=[dict(name="echo" if page else "hidden",inputSchema={"type":"object"})])
            if not page:
                rpc["result"]["nextCursor"] = "page2"
            return self.reply(200,rpc)
        args = body["params"]["arguments"]
        rpc["result"] = dict(structuredContent=args, content=[], isError=bool(args.get("fail")))
        stream = ': hello\n\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\ndata: '+json.dumps(rpc)+'\n\n'
        self.reply(200,stream.encode(),**{"Content-Type":"text/event-stream"})


class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1",0), Handler)
        cls.server.events = []
        cls.url = "http://127.0.0.1:"+str(cls.server.server_port)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Workspace(self.root/"test.sqlite")
        self.http = dict(url=self.url+"/echo", method="POST", query='{"q":"{{data.name}}"}',
                         headers='{"X-Request-Id":"abc"}',body='{"n":"{{data.count}}"}')
        self.mcp = dict(url=self.url+"/mcp",tool="echo",arguments='{"value":"{{data.body.data.n}}"}')
        self.server.events.clear()

    def test_http_mcp_chain_and_export(self):
        flow = graph([start,("fetch","http",self.http),("tool","mcp",self.mcp),end],
                     [("start","fetch"),("fetch","tool"),("tool","end")])
        value = dict(name="a & b",count=3)
        r = studio.verify(flow,value,self.db)
        self.assertEqual(r["trace"][1]["output"],dict(status=201,body=dict(path="/echo?q=a+%26+b",
                                                                          data=dict(n=3),trace="abc")))
        self.assertEqual(r["usage"]["tools"],2)
        self.assertEqual(r["output"],{"value":3})
        self.assertEqual(self.server.events[-1],("close","session"))
        with ZipFile(io.BytesIO(studio.package(flow,r["proof"]))) as z:
            z.extractall(self.root)
        out = subprocess.check_output([sys.executable,"-I",self.root/"check-text/scripts/run.py"],
                                      input=json.dumps(value).encode())
        self.assertEqual(json.loads(out),r["output"])

    def test_team_permissions_and_discovery(self):
        self.db.team = True
        n = dict(self.mcp,type="mcp",connection="demo")
        config = dict(demo=dict(type="mcp",url=n["url"],users=["alice"],tools=["echo"],token="mock-credential"))
        with patch.dict(os.environ,SKILLLOOM_CONNECTIONS=json.dumps(config)):
            for who,node in [("bob",n),("alice",dict(n,tool="hidden")),("alice",dict(n,url=self.url+"/other")),
                             ("alice",dict(type="http",**self.http))]:
                with self.assertRaises(PermissionError):
                    self.db.debug(who,node,{})
            with self.assertRaises(PermissionError):
                self.db.api("bob","mcp-tools",dict(node=n))
            self.assertFalse(self.server.events)
            items = self.db.api("alice","mcp-tools",dict(node=dict(n,tool="")))["tools"]
            self.assertEqual([t["name"] for t in items],["echo"])
            self.assertNotIn("mock-credential",json.dumps(items))
            self.assertEqual(self.server.events[2],("tools/list","Bearer mock-credential"))
            self.assertEqual(self.db.debug("alice",n,{"body":{"data":{"n":5}}})["output"],{"value":5})

    def test_errors_and_validation(self):
        for opts in [dict(url="file:///tmp/a"),dict(url="https://user:pass@example.org"),
                     dict(headers='{"Authorization":"unsafe"}'),dict(headers='{"Host":"different"}'),
                     dict(method="CONNECT"),dict(timeout=0),dict(query="[]"),dict(body="invalid")]:
            with self.assertRaises(ValueError):
                runner.validate(linear("http",**{**self.http,**opts}))
        self.assertEqual(runner.execute(linear("http",url=self.url),{})["output"]["body"],"hello")
        with self.assertRaisesRegex(ValueError,"302"):
            runner.execute(linear("http",url=self.url+"/redirect"),{})
        with self.assertRaisesRegex(ValueError,"缺少字段"):
            runner.execute(linear("http",**self.http),{})
        with self.assertRaisesRegex(ValueError,"工具"):
            runner.execute(linear("mcp",tool="echo",url=self.url+"/mcp"),dict(fail=True))

    def test_proposal_requires_explicit_network_targets_without_contacting_them(self):
        for kind,opts,op in [("http",self.http,"POST"),("mcp",self.mcp,"echo")]:
            plan = dict(flow=linear(kind,**opts),sourceMap=dict(start=[1],step=[1],end=[1]))
            for url,action,expected in [(opts["url"],op,True),(opts["url"]+".evil",op,False),
                                        (opts["url"],"other",False)]:
                checked = self.db.api("alice","skill-proposal-check",dict(plan,source=action+" "+url))
                self.assertEqual(not checked["issues"],expected,checked["issues"])
        self.assertFalse(self.server.events)

    def test_uncertain_write_not_repeated(self):
        flow = linear("http",url=self.url+"/fail",method="POST")
        def call(action,**kw):
            return self.db.api("alice",action,dict(name=flow["name"],**kw))
        call("save",rev=0,flow=flow)
        call("publish",rev=1)
        rid = call("trigger",key="once",input={})["id"]
        self.db.work()
        self.assertEqual(call("detail",id=rid)["status"],"unknown")
        call("resolve",id=rid,node="step/call",decision="done",output={"confirmed":True})
        self.db.work()
        self.assertEqual(call("detail",id=rid)["output"],{"confirmed":True})

    def test_mcp_handshake_failure_never_calls_tool(self):
        flow = linear("mcp",url=self.url+"/fail",tool="echo")
        def call(action,**kw):
            return self.db.api("alice",action,dict(name=flow["name"],**kw))
        call("save",rev=0,flow=flow)
        call("publish",rev=1)
        rid = call("trigger",key="once",input={})["id"]
        self.db.work()
        self.assertEqual(call("detail",id=rid)["status"],"failed")
        self.assertFalse(self.server.events)

    def test_named_http_secret_not_exported_and_budget_stops_tool(self):
        first = dict(self.http,connection="example")
        config = dict(example=dict(type="http",url=first["url"],methods=["POST"],token="mock-credential"))
        value = dict(name="test",count=1)
        with patch.dict(os.environ,SKILLLOOM_CONNECTIONS=json.dumps(config)):
            flow = linear("http",**first)
            verified = studio.verify(flow,value,self.db)
            with ZipFile(io.BytesIO(studio.package(flow,verified["proof"]))) as z:
                self.assertIn(b"SKILLLOOM_CONNECTIONS",z.read("check-text/SKILL.md"))
                for name in z.namelist():
                    self.assertNotIn(b"mock-credential",z.read(name))
            flow = graph([start,("fetch","http",first),("tool","mcp",self.mcp),end],
                         [("start","fetch"),("fetch","tool"),("tool","end")])
            flow["budget"]={"tools":1}
            with self.assertRaisesRegex(ValueError,"预算"):
                self.db.preview("alice",flow,value)
            self.assertFalse(self.server.events)

    def test_invalid_named_headers_blocked_before_publish(self):
        cfg = dict(example=dict(type="http",url=self.url,methods=["POST"],users=["alice"]))
        flow = linear("http",url=self.url,method="POST",connection="example",headers={"X-Other":"bad"})
        with patch.dict(os.environ,SKILLLOOM_CONNECTIONS=json.dumps(cfg)):
            with self.assertRaisesRegex(ValueError,"请求头"):
                self.db.api("alice","inspect",dict(flow=flow))

    def test_ai_cannot_choose_connection(self):
        from proposal import generate
        plan = dict(flow=linear("mcp",connection="privileged",**self.mcp))
        with patch.object(self.db,"profile",return_value=dict(maxTokens=2000,model="test")), \
                patch.object(runner,"chat",return_value=json.dumps(plan)):
            generated=generate(self.db,"alice",dict(id="example"),"echo "+self.mcp["url"])
        self.assertNotIn("connection",generated["flow"]["nodes"][1])

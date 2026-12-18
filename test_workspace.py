import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import runner
import studio
from test_skillloom import graph, linear, start, end
from workspace import Workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite"
        self.db = Workspace(self.path)
        self.flow = linear("python", code="result = data+1")

    def call(self, action, who="alice", **params):
        return self.db.api(who, action, dict(name="check-text", **params))

    def publish(self, flow=None, rev=0):
        self.call("save", flow=flow or self.flow, rev=rev)
        return self.call("publish", rev=rev+1)

    def trigger(self, key="order-1", **options):
        return self.call("trigger", key=key, input=options.pop("input", 1), **options)["id"]

    def test_access_revisions_and_history(self):
        self.publish()
        with self.assertRaises(PermissionError):
            self.call("read", "bob")
        self.call("grant", user="bob", rights=["view"])
        self.assertEqual(self.call("read", "bob")["rev"], 1)
        for action in ("history", "publish", "trigger", "grant", "save"):
            with self.assertRaises(PermissionError):
                self.call(action, "bob", rev=1, flow=self.flow)
        with self.assertRaisesRegex(ValueError, "草稿"):
            self.call("save", flow=self.flow, rev=0)
        self.flow["nodes"][1]["code"] = "result = 2"
        self.publish(rev=1)
        self.assertIn("result = 2", self.call("diff", version=1)["diff"])
        self.call("restore", version=1, rev=2)
        self.assertEqual(self.call("read")["flow"]["nodes"][1]["code"], "result = data+1")

    def test_revision_history_compare_restore_and_rollback(self):
        self.call("save", flow=self.flow, rev=0)
        self.call("publish", rev=1, note="初版")
        self.call("grant", user="bob", rights=["view","edit"])
        self.flow["nodes"][1]["code"] = "result = 19"
        self.call("save", "bob", flow=self.flow, rev=1)
        self.call("publish", rev=2)
        self.call("save", flow=dict(self.flow, description="unpublished"), rev=2)
        self.assertIn("result = 19", self.call("diff", version="r1", to=2)["diff"])
        self.assertEqual(self.call("diff", version=2, to="r2")["diff"], "")
        with self.assertRaises(PermissionError):
            self.call("rollback", "bob", version=1, latest=2)
        self.call("restore",version=1,rev=3)
        self.assertEqual(self.call("trigger",key="before",input=1)["version"],2)
        self.db.work()
        self.call("restore",version="r3",rev=4)
        self.assertEqual(self.call("rollback", version=1, latest=2)["version"], 3)
        with self.assertRaisesRegex(ValueError, "发布"):
            self.call("rollback", version=1, latest=2)
        info = self.call("read")
        self.assertEqual(info["flow"]["description"], "unpublished")
        self.assertEqual(info["versions"][0]["source"], "v1")
        self.assertEqual(info["versions"][2]["note"], "初版")
        self.assertEqual(info["revisions"][-2]["author"], "bob")
        self.call("restore", version="r2", rev=5)
        self.assertEqual(self.call("read")["rev"], 6)
        self.assertIn("unpublished", self.call("diff", version="r3")["diff"])
        rid = self.trigger()
        self.db.work()
        detail = self.call("detail", id=rid)
        self.assertEqual((detail["version"],detail["output"]), (3,2))

    def test_existing_workspace_without_history(self):
        with self.db.tx() as db:
            db.execute("INSERT INTO drafts VALUES('check-text','alice',8,?)",(json.dumps(self.flow),))
            db.execute("INSERT INTO versions VALUES('check-text',1,'alice',1,?)",(json.dumps(self.flow),))
        self.db = Workspace(self.path)
        self.assertEqual(self.call("read")["versions"][0]["note"], "")
        self.call("save", rev=8, flow=dict(self.flow, description="new"))
        self.assertEqual(self.call("diff",version="r8")["flow"], self.flow)

    def test_restore_then_publish_does_not_mix_draft_into_release_diff(self):
        self.publish()
        self.publish(dict(self.flow,description="second"),rev=1)
        self.call("save",flow=dict(self.flow,description="never released"),rev=2)
        diff = self.call("diff",version=1,to=2)["diff"]
        self.assertIn("second",diff)
        self.assertNotIn("never released",diff)
        self.call("restore",version=1,rev=3)
        self.assertEqual(self.call("trigger",key="v2",version=0,input=2)["version"],2)
        self.assertEqual(self.call("publish",rev=4,latest=2)["version"],3)
        self.assertEqual(self.call("diff",version=1,to=3)["diff"],"")
        self.assertEqual(self.call("trigger",key="v3",version=0,input=2)["version"],3)

    def test_dedupe_version_and_lease(self):
        self.publish()
        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(lambda _: self.trigger(), range(8)))
        self.assertEqual(len(set(ids)), 1)
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.trigger(input=2)
        self.flow["nodes"][1]["code"] = "result = 99"
        self.publish(rev=1)
        self.assertEqual(self.trigger(), ids[0])
        with ThreadPoolExecutor(2) as pool:
            taken = list(pool.map(lambda _: Workspace(self.path).work(), range(2)))
        self.assertEqual(sum(taken), 1)
        detail = self.call("detail", id=ids[0])
        self.assertEqual((detail["version"], detail["output"]), (1, 2))

    def test_restart_with_an_uncertain_write(self):
        writes = []
        def send(config, data, key):
            writes.append(key)
            if len(writes) == 2:
                raise TimeoutError()
            return data+1
        self.db.register("send", lambda c: None, lambda u: u == "alice", send, writes=True)
        self.publish(graph([start, ("a","business",dict(service="send")),
                            ("b","business",dict(service="send")), end],
                           [("start","a"),("a","b"),("b","end")]))
        rid = self.trigger()
        self.db.work()
        self.assertEqual(self.call("detail", id=rid)["status"], "unknown")
        with self.assertRaises(ValueError):
            self.call("retry", id=rid)
        self.db = Workspace(self.path)
        self.db.register("send", lambda c: None, lambda u: u == "alice", send, writes=True)
        self.call("resolve", id=rid, node="b/call", decision="done", output=3)
        self.db.work()
        self.assertEqual(self.call("detail", id=rid)["output"], 3)
        self.assertEqual(len(writes), 2)

    def test_approval_only_once_and_budget_reuse(self):
        self.publish(linear("approval", message="Review"))
        rid = self.trigger(input={"password": "hide-me", "ok": 1})
        self.db.work()
        self.assertEqual(self.call("detail", id=rid)["status"], "waiting")
        for _ in range(2):
            self.call("approve", id=rid, node="step", accept=True)
        self.db.work()
        d = self.call("detail", id=rid)
        self.assertEqual(d["status"], "ok")
        self.assertNotIn("hide-me", json.dumps(d))
        self.assertEqual(d["usage"]["steps"], 3)

    def test_model_no_secret_in_error_and_usage_visible(self):
        with self.assertRaises(ValueError):
            self.call("modelSave",label="invalid",base="https://example.invalid",
                      model="m",secret="abc\nxyz")
        p=self.call("modelSave",label="m",base="https://example.invalid",model="m")
        self.publish(linear("llm",profile=p["id"],model="m",prompt="hello",maxTokens=64))
        rid=self.trigger()
        with patch.object(runner,"chat",return_value="ok"):
            self.db.work()
        self.assertEqual(self.call("detail",id=rid)["usage"]["tokens"],64)

    def test_never_replay_unknown_local_script_after_lease_expiry(self):
        self.publish()
        rid=self.trigger()
        run,lease,flow=self.db.claim()
        with self.db.tx() as db:
            db.execute("INSERT INTO steps VALUES(?, 'step','python','running',1,0,NULL,NULL,NULL,NULL)",(rid,))
        with patch("workspace.time.time",return_value=time.time()+120):
            self.assertFalse(self.db.work())
        self.assertEqual(self.call("detail",id=rid)["status"],"unknown")
        self.call("resolve",id=rid,node="step",decision="done",output=10)
        self.db.work()
        self.assertEqual(self.call("detail",id=rid)["output"],10)

    def test_crash_lease_recovery_and_pinned_snapshot(self):
        self.db.register("charge", lambda c: None, lambda u: True, lambda *args: self.fail("replayed"), writes=True)
        self.db.register("crash",lambda c:None,lambda u:True,lambda c,x,k:x)
        self.publish(graph([start, ("charge","business",dict(service="charge")),
                            ("crash","business",dict(service="crash")), end],
                           [("start","charge"),("charge","crash"),("crash","end")]))
        rid = self.trigger()
        child = """import os,sys
from workspace import Workspace
db=Workspace(sys.argv[1])
db.register('charge',lambda c:None,lambda u:True,lambda c,x,k:x+8,writes=True)
db.register('crash',lambda c:None,lambda u:True,lambda *args:os._exit(42))
db.work()
"""
        p = subprocess.run([sys.executable,"-c",child,str(self.path)],timeout=10)
        self.assertEqual(p.returncode, 42)
        self.assertFalse(self.db.work())
        self.publish(self.flow,1)
        with patch("workspace.time.time", return_value=time.time()+120):
            self.assertTrue(self.db.work())
        d = self.call("detail", id=rid)
        self.assertEqual((d["version"],d["output"]), (1,9))
        self.assertEqual(next(s for s in d["steps"] if s["path"]=="charge/call")["attempts"],1)

    def test_tasks_exclude_completed_runs_and_keep_permissions(self):
        self.publish()
        finished=self.trigger("finished")
        self.db.work()
        active=self.trigger("queued")
        job=self.call("schedule",period=60,input=1)
        tasks=self.call("tasks")
        self.assertEqual([r["id"] for r in tasks["runs"]],[active])
        self.assertEqual([j["id"] for j in tasks["jobs"]],[job["id"]])
        self.assertEqual(self.call("detail",id=finished)["status"],"ok")
        self.call("grant",user="bob",rights=["view"])
        with self.assertRaises(PermissionError):
            self.call("tasks","bob")

    def test_wait_releases_worker_timer_dedupe_and_cancel(self):
        self.publish(linear("wait",seconds=60))
        rid = self.trigger()
        self.db.work()
        self.assertFalse(self.db.work())
        job = self.call("schedule",period=30,version=1,input={})
        with patch("workspace.time.time",return_value=time.time()+65):
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(lambda _: Workspace(self.path).work(),range(2))),2)
            self.assertFalse(self.db.work())
        self.assertEqual(len(self.call("history")["runs"]),2)
        self.assertEqual(self.call("detail",id=rid)["status"],"ok")
        self.call("unschedule",id=job["id"])
        self.assertFalse(self.call("history")["jobs"])

    def test_retry_charges_failed_read_and_skips_success(self):
        attempts=[]
        def read(c,x,k):
            attempts.append(k)
            if len(attempts)==1:
                raise ConnectionError()
            return 7
        self.db.register("lookup",lambda c:None,lambda u:True,read)
        self.publish(linear("business",service="lookup"))
        rid=self.trigger()
        self.db.work()
        self.call("retry",id=rid)
        self.db.work()
        d=self.call("detail",id=rid)
        self.assertEqual(d["output"],7)
        self.assertEqual(d["usage"],dict(steps=4,tools=2))
        self.assertEqual(attempts[0],attempts[1])

    def test_team_identity_and_profile_grant(self):
        self.db.team=True
        token=self.db.issue("admin")
        self.assertEqual(self.db.authenticate(token),"admin")
        self.db.issue("admin")
        with self.assertRaises(PermissionError):
            self.db.authenticate(token)
        self.db.issue("bob")
        with self.assertRaises(PermissionError):
            self.call("modelSave","bob",label="other",base="https://invalid.example",model="m")
        ident=self.call("modelSave","admin",label="demo",base="http://127.0.0.1:9999/v1",model="m",secret="key")["id"]
        self.call("modelGrant","admin",id=ident,user="bob",enabled=True)
        self.assertEqual(self.db.profile("bob",ident)["model"],"m")
        self.assertNotIn("secret",self.call("models","bob")["models"][0])
        with self.assertRaises(PermissionError):
            self.call("modelDelete","bob",id=ident)
        self.call("modelGrant","admin",id=ident,user="bob",enabled=False)
        with self.assertRaises(PermissionError):
            self.db.profile("bob",ident)

    def test_tool_allowlist_budget_and_record(self):
        tool=linear("python",code="result = data*2")
        with self.assertRaisesRegex(ValueError,"仅 LLM"):
            runner.validate(linear("skill",instructions="summary",model="fake",tools=[tool]))
        flow=linear("llm",model="fake",prompt="{{data}}",tools=[tool],maxTokens=50)
        req={"tool_calls":[dict(id="a",function=dict(name=tool["name"],arguments='{"data":3}'))]}
        with patch.object(runner,"chat",side_effect=[req,{"content":"six"}]) as chat:
            result=runner.execute(flow,1)
            self.assertEqual(result["output"],"six")
            self.assertEqual(chat.call_args.args[3][-1]["content"],"6")
            self.assertEqual(result["usage"]["tokens"],100)
            self.assertTrue(any("tool0-0-check-text" in e["id"] for e in result["events"]))
        flow["budget"]={"tokens":99}
        with patch.object(runner,"chat",return_value=req) as chat, self.assertRaisesRegex(ValueError,"预算"):
            runner.execute(flow,1)
        self.assertEqual(chat.call_count,1)
        req["tool_calls"][0]["function"]["name"]="missing"
        with patch.object(runner,"chat",return_value=req), self.assertRaisesRegex(ValueError,"未授权"):
            runner.execute(flow,1)

    def test_revoke_timer_does_not_silently_delete_job(self):
        self.publish()
        self.call("grant",user="bob",rights=["run"])
        job=self.call("schedule","bob",version=1,period=15,input=1)
        self.call("grant",user="bob",rights=[])
        with patch("workspace.time.time",return_value=time.time()+20):
            self.assertFalse(self.db.work())
        h=self.call("history")
        self.assertFalse(h["runs"])
        self.assertEqual(h["jobs"][0]["id"],job["id"])
        self.assertIsNone(h["jobs"][0]["due"])

    def test_profile_secrets_debug_and_export(self):
        profile = self.call("modelSave", label="Local", base="http://127.0.0.1:8766/v1",
                            model="m", secret="private-value", default=True, temperature=0.2)
        self.assertNotIn("private-value", json.dumps(self.call("models")))
        flow = linear("llm", profile=profile["id"], model="m", prompt="{{data}}")
        with patch.object(runner, "chat", return_value="OK"):
            result = studio.verify(flow, 3, self.db, "alice")
            self.assertEqual(result["output"], "OK")
            with self.assertRaises(PermissionError):
                self.db.preview("bob", flow, 3)
        with ZipFile(io.BytesIO(studio.package(flow, result["proof"]))) as z:
            for f in z.namelist():
                self.assertNotIn(b"private-value", z.read(f))
        debug = self.db.debug("alice", self.flow["nodes"][1], 2)
        self.assertEqual(debug["output"], 3)
        self.assertNotIn("proof", debug)

    def test_mappings_loop_nested_budget(self):
        sub = linear("iterate", code="result = data+1", until="data >= 4", rounds=5)
        flow = linear("skill", workflow=sub)
        flow["edges"][0]["mapping"] = {"value": "rows.0.x"}
        sub["nodes"][1]["code"] = "result = data['value']+1 if inputs['round']==1 else data+1"
        value = {"rows": [{"x": 1}]}
        self.assertEqual(runner.execute(flow, value)["output"], 4)
        with self.assertRaisesRegex(ValueError, "rows"):
            runner.execute(flow, {})
        flow["budget"] = {"steps": 6}
        with self.assertRaisesRegex(ValueError, "预算"):
            runner.execute(flow, value)

    def test_preflight_references_and_draft_debug(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            runner.validate(linear("python",code='result = inputs["missing"]'))
        self.publish()
        self.assertEqual(self.call("debugVersion",version=1,node="step",input=6)["output"],7)
        self.call("grant",user="bob",rights=["view"])
        with self.assertRaises(PermissionError):
            self.call("debugVersion","bob",version=1,node="step",input=6)
        self.flow["nodes"][1]["code"]="result = inputs['start']"
        self.assertEqual(self.db.debug("alice",self.flow["nodes"][1],4,{"start":9})["output"],9)

    def test_team_expression_sandbox_and_suggestion_preview(self):
        self.db.team=True
        ident=self.call("modelSave","admin",label="demo",base="https://example.invalid/v1",model="m")["id"]
        suggestion={"nodes":[{"type":"python","code":"result = 2","label":"example","extra":"ignore"}]}
        with patch.object(runner,"chat",return_value=json.dumps(suggestion)):
            self.assertNotIn("extra",self.call("suggest","admin",id=ident,task="test")["nodes"][0])
        self.assertFalse(self.call("list","admin")["flows"])
        expr=dict(type="condition",expression="open('/etc/hosts').read()")
        with self.assertRaises(ValueError):
            self.db.debug("admin",expr,True)

    def test_authorized_history_and_grant_revocation(self):
        self.publish()
        self.call("grant",user="bob",rights=["run"])
        rid=self.trigger(who="bob")
        with self.assertRaises(PermissionError):
            self.call("detail","bob",id=rid)
        self.call("grant",user="bob",rights=["history"])
        self.db.work()
        self.assertEqual(self.call("detail","bob",id=rid)["status"],"failed")

    @unittest.skipUnless(sys.platform == "darwin", "macOS sandbox")
    def test_team_scripts_and_expressions_denied_host_access(self):
        self.db.team = True
        for code in ["open('/etc/hosts').read()", "__import__('socket').socket().connect(('127.0.0.1',8765))"]:
            with self.assertRaisesRegex(ValueError, "Operation not permitted"):
                self.db.preview("alice", linear("python", code="result = "+code), {})
        self.assertEqual(self.db.preview("alice", self.flow, 5)["output"], 6)

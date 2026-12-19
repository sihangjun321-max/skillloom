import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


if __name__=="__main__" and sys.argv[1:2] in (["--trace"],["--prism"]):
    # Stand-in for a reviewed script. This process only sees the temporary input file.
    path=Path(sys.argv[2])
    assert path.parent.samefile(Path.cwd())
    trace=json.loads(path.read_text(encoding="utf-8"))
    if "--inspect" in sys.argv:
        result={"evidence":trace}
    elif "--review-json" in sys.argv:
        result={"score":sum(json.load(sys.stdin))}
    else:
        status="SKIPPED" if sys.argv[1]=="--prism" else "skipped"
        result={"status":status,"reason":"empty"} if not trace else {"score":len(trace)}
    print(json.dumps(result))
    sys.exit(0)

from workspace import Workspace
from test_skillloom import linear


class OperationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Workspace(Path(tmp.name)/"test.sqlite")
        self.base=Path(__file__).resolve().parent
        self.spec=dict(command="test_operations.py --trace <trace>",users=["alice"])

    def test_fixed_arguments_input_files_and_review_stdin(self):
        from operations import register
        for name,opts,expected in [
            ("inspect",dict(command=self.spec["command"]+" --inspect"),{"evidence":[]}),
            ("judge",dict(command=self.spec["command"]+" --review-json -",stdin="reviews"),{"score":0}),
            ("direct",{},{"status":"skipped","reason":"empty"})]:
            register(self.db,self.base,name,{**self.spec,**opts})
            flow=linear("business",service=name)
            flow["name"]=name
            def request(action,**data):
                return self.db.api("alice",action,dict(name=name,**data))
            with self.assertRaises(PermissionError):
                self.db.check(flow,"bob")
            request("save",flow=flow,rev=0)
            request("publish",rev=1)
            rid=request("trigger",key=name,input={"trace":[],"reviews":[0]})["id"]
            self.db.work()
            result=request("detail",id=rid)
            self.assertEqual(result["status"],"ok",result.get("error"))
            self.assertEqual(result["output"],expected)

    def test_only_configured_script_and_json_data(self):
        from operations import register
        for command in ["../wrong.py","missing.py","https://example.com/file.py","test_operations.py --trace <trace>"]:
            with self.assertRaises(ValueError):
                register(self.db,self.base,"bad",dict(command=command,users=[] if command.startswith("test_") else ["alice"]))
        register(self.db,self.base,"test",dict(self.spec,stdin="reviews"))
        validate,_,call,_=self.db.services["test"]
        with self.assertRaises(ValueError):
            validate({"command":"other.py"})
        for value in [{"trace":"/tmp/path","reviews":[]},{"trace":[],"reviews":"path"},{"trace":[]}]:
            with self.assertRaises(ValueError):
                call({},value,"id")

    def test_proposal_checks_file_and_stdin_types_before_auto_binding(self):
        from operations import register
        cmd=self.spec["command"]+" --review-json -"
        register(self.db,self.base,"judge",dict(self.spec,command=cmd,stdin="reviews"))
        flow=linear("business",reference=cmd)
        plan=dict(flow=flow,source=cmd,sourceMap=dict(start=[1],step=[1],end=[1]))
        untyped=self.db.api("alice","skill-proposal-check",plan)
        self.assertEqual(untyped["inputChecks"],[dict(operation=cmd,nodes=["step"],fields=["reviews","trace"])])
        self.assertEqual(flow["nodes"][1].pop("service"),"judge")
        fields=flow["nodes"][0]["fields"]={"trace":{"type":"string"},"reviews":{"type":"array"}}
        for trace,reviews in [("string","array"),("object","object")]:
            fields["trace"]["type"]=trace
            fields["reviews"]["type"]=reviews
            p=self.db.api("alice","skill-proposal-check",plan)
            self.assertEqual(p["bindings"]["step"],[])
            self.assertTrue(p["pending"])
        fields["reviews"]["type"]="array"
        p=self.db.api("alice","skill-proposal-check",plan)
        self.assertFalse(p["inputChecks"])
        self.assertEqual(p["flow"]["nodes"][1]["service"],"judge")
        self.db.api("alice","skill-proposal-save",plan)
        flow["edges"][0]["mapping"]={"trace":"trace"}
        self.db.api("alice","save",dict(flow=flow,name=flow["name"],rev=1))
        with self.assertRaisesRegex(ValueError,"输入"):
            self.db.api("alice","publish",dict(name=flow["name"],rev=2))

    def test_prism_legacy_file_and_review_input(self):
        from operations import register
        cmd="test_operations.py --prism <轨迹文件路径>"
        def invoke(name,data):
            return self.db.services[name][2]({},data,"test")
        for name,suffix in [("inspect"," --inspect"),("review"," --review-json -"),("direct","")]:
            spec=dict(command=cmd+suffix,users=["alice"])
            if name=="review":
                spec["stdin"]="review"
            register(self.db,self.base,name,spec)
            self.assertEqual(self.db.commands[name],"test_operations.py --prism <trace>"+suffix)
        for trace in ([{"event":1}],{"event":1}):
            self.assertEqual(invoke("inspect",dict(trace=trace)),{"evidence":trace})
            self.assertEqual(invoke("review",dict(trace=trace,review=[0])),{"score":0})
            self.assertEqual(invoke("review",dict(trace=trace,review=[1,2])),{"score":3})
            self.assertEqual(invoke("direct",dict(trace=trace)),{"score":1})
        self.assertEqual(invoke("direct",dict(trace=[])),{"status":"SKIPPED","reason":"empty"})
        for data in (dict(trace="file",review=[]),dict(trace=[]),dict(trace=[],review="invalid")):
            with self.assertRaises(ValueError):
                invoke("review",data)
        with self.assertRaisesRegex(ValueError,"标准输入"):
            register(self.db,self.base,"invalid",dict(command=cmd+" --review-json -",users=["alice"]))
        for suffix in (""," --inspect"):
            with self.assertRaisesRegex(ValueError,"标准输入"):
                register(self.db,self.base,"invalid",dict(command=cmd+suffix,stdin="review",users=["alice"]))

    def test_opt_in_download_limits_origin_size_and_json(self):
        from operations import register
        import runner
        spec=dict(type="trace_download",users=["alice"],hosts=["traces.example.org"])
        for invalid in ([],["*"],["*.example.org"],["https://traces.example.org"],["127.0.0.1"]):
            with self.assertRaises(ValueError):
                register(self.db,self.base,"invalid",dict(spec,hosts=invalid))
        register(self.db,self.base,"download",spec)
        _,permitted,call,writes=self.db.services["download"]
        self.assertFalse(writes)
        self.assertFalse(permitted("bob"))
        self.assertEqual(self.db.commands["download"],"TraceFileDownloadUrl")
        def fetch(url):
            return call({},dict(TraceFileDownloadUrl=url),"test")
        with patch.object(runner,"send_request") as send:
            for url in ("http://traces.example.org/a","https://traces.example.org.evil/a",
                        "https://traces.example.org@other.test/a","https://traces.example.org:8000/a",
                        "file:///tmp/a","https://traces.example.org/\nfoo"):
                with self.assertRaises(ValueError):
                    fetch(url)
            send.assert_not_called()
            url="https://traces.example.org/record.json"
            for content in (b"not-json",b"42",b"null",b"[NaN]",b"["+b" "*runner.MAX_RESPONSE+b"]"):
                send.return_value=io.BytesIO(content)
                with self.assertRaises(ValueError):
                    fetch(url)
            send.return_value=io.BytesIO(b'[{"step":1}]')
            self.assertEqual(fetch(url),{"trace":[{"step":1}]})
            self.assertEqual(send.call_args.args[:2],(url,"GET"))

    def test_synthetic_routes_through_manifest_and_workspace(self):
        from operations import install
        from test_skillloom import graph,start,end
        cmd="test_operations.py --prism <trace>"
        manifest={
            "trace_download":dict(type="trace_download",hosts=["traces.example.org"]),
            "trace_inspect":dict(command=cmd+" --inspect"),
            "score_review":dict(command=cmd+" --review-json -",stdin="review"),
            "score_direct":dict(command=cmd)}
        for spec in manifest.values():
            spec["users"]=["alice"]
        with patch.object(Path,"read_text",return_value=json.dumps(manifest)):
            install(self.db,self.base/"operations.json")
        routes=["local","download","inline"]
        rules=[dict(mode="all",tests=[dict(field="sourceType",op="eq",value=v)]) for v in routes]
        business=[(name,"business",dict(reference=spec.get("command","TraceFileDownloadUrl")))
                  for name,spec in manifest.items()]
        flow=graph([start,("source","branch",dict(cases=routes,rules=rules)),*business,end],
                   [("start","source"),("source","score_review","local"),("source","trace_download","download"),
                    ("source","score_direct","inline"),("source","end","default"),
                    ("trace_download","trace_inspect"),("trace_inspect","end"),("score_review","end"),("score_direct","end")])
        source="\n".join(["本地、下载、内联"]+[n[2]["reference"] for n in business])
        refs={n[0]:[i] for i,n in enumerate(business,2)}
        saved=self.db.api("alice","skill-proposal-save",dict(flow=flow,source=source,
                          sourceMap=dict(start=[1],source=[1],end=[1],**refs)))
        self.assertFalse(saved["pending"])
        self.assertEqual([n.get("service") for n in flow["nodes"][2:-1]],list(manifest))
        name=flow["name"]
        self.db.api("alice","publish",dict(name=name,rev=1))
        samples=[
            (dict(sourceType="local",trace={"step":1},review=[2,3]),{"score":5}),
            (dict(sourceType="local",trace=[1],review=[0]),{"score":0}),
            (dict(sourceType="download",TraceFileDownloadUrl="https://traces.example.org/a"),{"evidence":[1,2]}),
            (dict(sourceType="inline",trace=[1,2]),{"score":2}),
            (dict(sourceType="inline",trace=[]),{"status":"SKIPPED","reason":"empty"})]
        with patch("runner.send_request",return_value=io.BytesIO(b"[1,2]")) as send:
            for i,(data,expected) in enumerate(samples):
                rid=self.db.api("alice","trigger",dict(name=name,key=str(i),input=data))["id"]
                self.db.work()
                detail=self.db.api("alice","detail",dict(name=name,id=rid))
                self.assertEqual(detail["status"],"ok",detail["error"])
                self.assertEqual(detail["output"],expected)
            send.assert_called_once()

import json
import sys
import tempfile
import unittest
from pathlib import Path


if __name__=="__main__" and "--trace" in sys.argv:
    # Stand-in for a reviewed script. This process only sees the temporary input file.
    path=Path(sys.argv[2])
    assert path.parent.samefile(Path.cwd())
    trace=json.loads(path.read_text(encoding="utf-8"))
    if "--inspect" in sys.argv:
        result={"evidence":trace}
    elif "--review-json" in sys.argv:
        result={"score":sum(json.load(sys.stdin))}
    else:
        result={"status":"skipped","reason":"empty"} if not trace else {"score":len(trace)}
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

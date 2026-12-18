import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import bridge
import proposal
import runner
import studio
from workspace import Workspace
from test_proposal import TICKET


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Workspace(Path(tmp.name)/"db")
        self.plan = json.dumps(proposal.ticket(TICKET))

    def profile(self, model="codex-local", base="http://127.0.0.1:8765/v1"):
        return self.store.api("local","modelSave",dict(label="local",base=base,model=model))["id"]

    def test_only_local_codex_whole_proposal_gets_extra_time(self):
        for ident, expected in [(self.profile(),315), (self.profile("other"),60),
                                (self.profile(base="https://127.0.0.1.example.org/v1"),60)]:
            with patch.object(runner,"build_opener") as opener:
                send = opener.return_value.open
                send.return_value.__enter__.return_value.read.return_value = json.dumps(
                    {"choices":[{"message":{"content":self.plan}}]}).encode()
                proposal.generate(self.store,"local",dict(id=ident),TICKET)
                self.assertEqual(send.call_args.kwargs["timeout"],expected)
                header = send.call_args.args[0].get_header("X-skillloom-purpose")
                self.assertEqual(header,"skill-proposal" if expected==315 else None)
                self.store.api("local","modelTest",dict(id=ident))
                self.assertEqual(send.call_args.kwargs["timeout"],60)
                self.assertNotIn("X-skillloom-purpose",send.call_args.args[0].headers)

    def test_transport_errors_identify_layer_without_leaking_body(self):
        ident=self.profile()
        for status, text in [(401,"鉴权"),(403,"鉴权"),(429,"繁忙"),(503,"繁忙"),(504,"子进程"),(502,"响应")]:
            with patch.object(runner,"chat",side_effect=HTTPError("http://local",status,"private",{},io.BytesIO(b"private"))):
                with self.assertRaisesRegex(ValueError,text) as exc:
                    proposal.generate(self.store,"local",dict(id=ident),TICKET)
                self.assertNotIn("private",str(exc.exception))
                self.assertIn(str(status),str(exc.exception))
        with patch.object(runner,"chat",side_effect=TimeoutError):
            with self.assertRaisesRegex(ValueError,"315"):
                proposal.generate(self.store,"local",dict(id=ident),TICKET)

    def test_codex_deadline_and_cleanup(self):
        for purpose,limit in [("",55),("skill-proposal",300)]:
            with patch.object(bridge.subprocess,"Popen") as launch, patch.object(bridge,"terminate") as stop:
                child=launch.return_value
                child.communicate.side_effect=subprocess.TimeoutExpired("codex",limit)
                with self.assertRaises(bridge.BridgeError) as exc:
                    bridge.complete("codex",{"model":"codex-local","messages":[{"role":"user","content":"test"}]},purpose)
                self.assertEqual(exc.exception.status,504)
                self.assertEqual(child.communicate.call_args.kwargs["timeout"],limit)
                stop.assert_called_once_with(child)

    def test_timeout_through_studio_reaps_process_and_keeps_draft_empty(self):
        with studio.ThreadingHTTPServer(("127.0.0.1",0),studio.Handler) as server:
            base=f"http://127.0.0.1:{server.server_port}"
            self.store.codex_base=base+"/v1"
            server.store=self.store
            server.codex="fixture"
            ident=self.profile(base=self.store.codex_base)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                with self.assertRaises(HTTPError) as denied:
                    urlopen(Request(base+"/v1/chat/completions",b"{}"),timeout=2)
                self.assertEqual(denied.exception.code,403)
                new_process=subprocess.Popen
                children=[]
                def launch(args,**kwargs):
                    child=new_process([sys.executable,"-c","import time; time.sleep(15)"],**kwargs)
                    communicate=child.communicate
                    def shortened(data=None,timeout=None):
                        if timeout is not None:
                            self.assertEqual(timeout,300)
                        return communicate(data,timeout=.15 if timeout else None)
                    child.communicate=shortened
                    children.append(child)
                    return child
                with patch.object(bridge.subprocess,"Popen",side_effect=launch):
                    req=Request(base+"/api/skill-proposal",json.dumps(dict(id=ident,source=TICKET)).encode(),
                                {"Origin":base,"X-Skillloom":"1"})
                    with self.assertRaises(HTTPError) as failed:
                        urlopen(req,timeout=4)
                    self.assertEqual(failed.exception.code,504)
                    self.assertIn("子进程",json.load(failed.exception)["error"])
                self.assertEqual(len(children),1)
                self.assertIsNotNone(children[0].returncode)
                self.assertFalse(bridge.BUSY.locked())
                self.assertFalse(self.store.api("local","list",{})["flows"])
            finally:
                server.shutdown()

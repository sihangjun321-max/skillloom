import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import runner
import proposal
import studio
from workspace import Workspace


TICKET = """# 工单分级
读取工单正文 text。
若包含「闪退」，标为紧急。
其余标为普通，返回优先级。"""


class ProposalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Workspace(Path(tmp.name)/"test.sqlite")
        self.profile = self.api("modelSave",label="Local",base="http://127.0.0.1:9999/v1",model="test")["id"]

    def api(self, action, **b):
        return self.db.api("alice",action,b)

    def proposal(self):
        return self.api("skill-proposal",source=TICKET,mode="offline")

    def test_both_routes_and_missing_field(self):
        with patch.object(runner,"chat",side_effect=AssertionError), patch.object(runner,"script",side_effect=AssertionError):
            p = self.proposal()
        self.assertEqual(p["issues"],[])
        flow = p["flow"]
        self.assertEqual((len(flow["nodes"]),len(flow["edges"])),(5,5))
        self.assertEqual(set(p["sourceMap"]),{n["id"] for n in flow["nodes"]})
        for text, priority in (("登录闪退","high"),("修改头像","normal")):
            r = runner.execute(flow,{"text":text})
            self.assertEqual(r["output"],{"priority":priority})
            self.assertEqual(sum(t["status"]=="skipped" for t in r["trace"]),1)
        for value in ({},{"text":None},{"text":1},"text"):
            with self.assertRaisesRegex(ValueError,"text"):
                runner.execute(flow,value)

    def test_negative_ticket_preserves_polarity_in_export(self):
        negative = TICKET.replace("若包含","若不包含")
        p = self.api("skill-proposal",source=negative,mode="offline")
        self.assertFalse(p["issues"])
        for text, priority in [("登录闪退","normal"),("修改头像","high")]:
            value = {"text":text}
            result = studio.verify(p["flow"],value)
            self.assertEqual(result["output"],{"priority":priority})
            archived = studio.unpack(studio.package(p["flow"],result["proof"]))
            self.assertEqual(runner.execute(archived,value)["output"],result["output"])
        for ambiguous in ["若并非不包含","若可能包含","若包含其他词或包含"]:
            with self.assertRaises(ValueError):
                self.api("skill-proposal",source=TICKET.replace("若包含",ambiguous),mode="offline")

    def test_heading_only_condition_warning_and_invalid_line(self):
        p = self.proposal()
        p["sourceMap"]["check"] = [1]
        r = self.api("skill-proposal-check",**p)
        self.assertFalse(r["issues"])
        self.assertEqual((r["warnings"][0]["node"],r["warnings"][0]["line"]),("check",1))
        p["sourceMap"]["check"] = [1,3]
        self.assertFalse(self.api("skill-proposal-check",**p)["warnings"])
        p["sourceMap"]["check"] = [5]
        self.assertTrue(self.api("skill-proposal-check",**p)["issues"])

    def test_condition_citation_checks_keyword_and_polarity(self):
        for negative in (True,False):
            source=TICKET.replace("若包含","若不包含") if negative else TICKET
            p=self.api("skill-proposal",source=source,mode="offline")
            self.assertFalse(p["warnings"])
            for refs,txt,word in [([2],source,"闪退"),([1,2],source,"闪退"),
                                  ([3],source.replace("闪退","登录"),"闪退"),
                                  ([3],TICKET if negative else TICKET.replace("若包含","若不包含"),"否定")]:
                p.update(source=txt)
                p["sourceMap"]["check"]=refs
                result=self.api("skill-proposal-check",**p)
                self.assertFalse(result["issues"])
                warning=result["warnings"][0]
                self.assertEqual(warning["node"],"check")
                self.assertIn(word,warning["message"])
            p.update(source=source)
            p["sourceMap"]["check"]=[2,3]
            self.assertFalse(self.api("skill-proposal-check",**p)["warnings"])

    def test_branch_layout_uses_top_left_and_all_ports(self):
        for count in (1,5,9):
            nodes=[dict(id="decide",type="branch",cases=list(range(count))),
                   dict(id="route0",type="python"),dict(id="other",type="condition")]
            proposal.layout(nodes,[])
            self.assertGreaterEqual(nodes[1]["y"]-nodes[0]["y"],72+27*(count+1))
            self.assertGreaterEqual(nodes[2]["y"]-nodes[1]["y"],106)

    def test_scrub_before_chat_and_recheck_permission(self):
        p = self.proposal()
        source = TICKET+'\nAuthorization: Bearer private-abc\napi_key="private-xyz"\nCookie: session=private-cookie'
        safe = self.api("skill-preview",source=source)["source"]
        self.assertNotIn("private-",safe)
        with patch.object(runner,"chat",return_value=json.dumps(p)) as chat:
            out = self.api("skill-proposal",source=source,id=self.profile)
            self.assertNotIn("private-",str(chat.call_args))
            self.assertFalse(out["issues"])
        with self.assertRaises(PermissionError):
            self.db.api("bob","skill-proposal",dict(source=source,id=self.profile))

    def test_prefixed_env_vars_and_private_blocks(self):
        text = "OPENAI_API_KEY=test-value\nexport PROJECT_ACCESS_TOKEN=test-value\n-----BEGIN PRIVATE KEY-----\ntest-value\n-----END PRIVATE KEY-----\nvisible"
        safe = self.api("skill-preview",source=text)["source"]
        self.assertNotIn("test-value",safe)
        self.assertEqual(safe.splitlines()[5],"visible")

    def test_cycle_and_unapproved_script_are_blocked(self):
        p=self.proposal()
        p["flow"]["nodes"][2]["code"]="result = open('invented').read()"
        with self.assertRaisesRegex(ValueError,"脚本"):
            self.api("skill-proposal-save",**p)
        p=self.proposal()
        p["flow"]["edges"][3]["target"]="check"
        self.assertIn("环路",str(self.api("skill-proposal-check",**p)["issues"]))

    def test_empty_or_undeclared_upstream_stops_before_execution(self):
        p=self.proposal()
        cond=p["flow"]["nodes"][1]
        cond["rules"][0]["tests"][0]["field"]="missing"
        self.assertIn("missing",str(self.api("skill-proposal-check",**p)["issues"]))

    def test_zip_only_restores_original_graph_and_checks_again(self):
        flow=self.proposal()["flow"]
        flow["name"]="copy"
        token=self.db.archive_proof("alice",flow)
        with patch.object(runner,"chat",side_effect=AssertionError):
            plan=self.api("skill-proposal",archive=token,flow=flow)
            self.assertEqual(plan["flow"],flow)
            plan["flow"]["nodes"][2]["code"]="result = 9"
            with self.assertRaisesRegex(ValueError,"ZIP"):
                self.api("skill-proposal-save",**plan)

    def test_mapping_default_before_missing_field_failure(self):
        flow=self.proposal()["flow"]
        flow["edges"][0].update(mapping={"text":"extra"},fields={"text":dict(type="string",default="闪退")})
        self.assertEqual(runner.execute(flow,{"text":"abc"})["output"],{"priority":"high"})

    def test_model_skill_and_parallel_preview_do_not_execute(self):
        f={"name":"parallel-skills","description":"two tasks",
           "nodes":[dict(type=t,id=t) for t in ("start","parallel","llm","skill","join","end")],
           "edges":[dict(source=a,target=b,port="out") for a,b in
                    [("start","parallel"),("parallel","llm"),("parallel","skill"),("skill","join"),("llm","join"),("join","end")]]}
        f["nodes"][2]["prompt"]="Read {{data}}"
        f["nodes"][3]["instructions"]="Summarize"
        reply=dict(flow=f,sourceMap={n["id"]:[1] for n in f["nodes"]})
        with patch.object(runner,"chat",return_value=json.dumps(reply)) as chat:
            p=self.api("skill-proposal",id=self.profile,source="Read and summarize in parallel")
            self.assertFalse(p["issues"])
            self.api("skill-proposal-save",**p)
            self.assertEqual(chat.call_count,1)

    def test_create_only_save_and_revalidate(self):
        p = self.proposal()
        p["examples"]=[dict(input={"text":"test-value"},expected={"priority":"normal"})]
        def save(_):
            try:
                return self.api("skill-proposal-save",**p)["rev"]
            except ValueError as exc:
                self.assertIn("已存在",str(exc))
                return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(save,range(2))),1)
        d = self.api("read",name=p["flow"]["name"])
        self.assertEqual(d["flow"],p["flow"])
        self.assertFalse(d["versions"])
        self.assertEqual(d["origin"]["source"],TICKET)
        self.assertEqual(d["origin"]["examples"],p["examples"])
        self.assertNotIn("test-value",json.dumps(d["flow"]))
        p["flow"]["name"]="other"
        p["flow"]["edges"][0]["target"]="dangling"
        p["issues"]=[]
        with self.assertRaises(ValueError):
            self.api("skill-proposal-save",**p)
        self.assertEqual(len(self.api("list")["flows"]),1)

    def test_dependency_binding_and_revoke(self):
        p = self.proposal()
        p["source"] += "\n执行 scripts/rank.py"
        check = self.api("skill-proposal-check",**p)
        self.assertIn("scripts/rank.py",str(check["issues"]))
        allowed = ["alice"]
        self.db.register("rank",lambda c:None,lambda u:u in allowed,lambda *a:self.fail("called service"))
        n = p["flow"]["nodes"][2]
        n.clear()
        n.update(id="high",type="business",reference="scripts/rank.py",service="rank")
        p["sourceMap"]["high"]=[5]
        self.assertFalse(self.api("skill-proposal-check",**p)["issues"])
        allowed.clear()
        with self.assertRaisesRegex(ValueError,"权限"):
            self.api("skill-proposal-save",**p)

    def test_placeholder_paths_are_not_dependencies(self):
        p=self.proposal()
        p["source"]+="\n# Node.js\nnpm test path/to/test.test.ts\nexample exact/path/to/file.py"
        self.assertFalse(self.api("skill-proposal-check",**p)["issues"])

    def test_dependency_without_extension(self):
        p=self.proposal()
        p["source"]+="\nbash scripts/task-start PLAN_FILE N\npython3 scripts/check.py"
        deps=self.api("skill-proposal-check",**p)["dependencies"]
        self.assertEqual({d["reference"] for d in deps},{"scripts/task-start","scripts/check.py"})

    def test_same_script_distinct_commands_and_authorized_bindings(self):
        from test_skillloom import graph, start, end
        commands=["scripts/check.py --trace <trace>"+suffix for suffix in (" --inspect"," --review-json -","")]
        source="\n".join("操作 \x60python3 "+c+"\x60。" for c in commands)
        names=["inspect","judge","score"]
        flow=graph([start,*[(k,"business",dict(reference="scripts/check.py")) for k in names],end],
                   [("start","inspect"),("inspect","judge"),("judge","score"),("score","end")])
        positions=dict(start=[1],inspect=[1],judge=[2],score=[3],end=[3])
        candidate=dict(flow=flow,sourceMap=positions,
                       dependencies=[dict(reference="python3 "+c,line=i+1) for i,c in enumerate(commands)])
        p=self.api("skill-proposal",source=source,mode="review",candidate=candidate)
        self.assertEqual([(d["reference"],d["line"]) for d in p["dependencies"]],list(zip(commands,[1,2,3])))
        self.assertFalse(p["issues"])
        self.assertEqual(len(p["pending"]),3)
        calls=[]
        def handler(name):
            def run(config,data,key):
                calls.append(name)
                return {"score":0} if name=="score" else data
            return run
        for name,command in zip(names,commands):
            self.db.register(name,lambda c:None,lambda u:u=="alice",handler(name),command=command)
        self.db.register("private",lambda c:None,lambda u:False,handler("private"),command=commands[0])
        p=self.api("skill-proposal-check",**p)
        self.assertEqual(p["bindings"],{name:[name] for name in names})
        self.assertFalse(p["pending"])
        self.assertEqual([node["service"] for node in flow["nodes"][1:-1]],names)
        flow["nodes"][1]["reference"]="python3 "+commands[0]
        flow["nodes"][2]["service"]="score"
        with self.assertRaisesRegex(ValueError,"操作"):
            self.api("skill-proposal-save",**p)
        flow["nodes"][2]["service"]="judge"
        self.api("skill-proposal-save",**p)
        self.assertEqual(calls,[])
        name=flow["name"]
        self.api("publish",name=name,rev=1)
        rid=self.api("trigger",name=name,input={},key="abc")["id"]
        self.db.work()
        self.assertEqual(self.api("detail",name=name,id=rid)["output"],{"score":0})
        self.assertEqual(calls,names)

    def test_skill_directory_proposal_requires_seven_bindings_for_four_operations(self):
        from test_skillloom import graph, start, end
        commands={1:"TraceFileDownloadUrl",18:"scripts/score.py --prism <trace> --inspect",
                  23:"scripts/score.py --prism <trace> --review-json -",30:"scripts/score.py --prism <trace>"}
        lines=[""]*30
        lines[0]=commands[1]
        for line in (18,23,30):
            lines[line-1]="`python3 <skill_dir>/"+commands[line]+"`"
        nodes={"downloadTrace":1,"inspectTrace":18,"retryInspection":18,"scoreReview":23,
               "rescoreReview":23,"scoreValidReview":23,"scoreWithoutReview":30}
        # Reproduce the reported graph size without the original Skill or any actual trace data.
        extras=[("fork"+str(i),"parallel",{}) for i in range(12)]
        extras.extend(("task"+str(i),"python",dict(code="result = data")) for i in range(16))
        chain=["start",*[n[0] for n in extras],*nodes,"end"]
        flow=graph([start,*extras,*[(node,"business",dict(reference=lines[line-1].strip("`"))) for node,line in nodes.items()],end],
                   list(zip(chain,chain[1:]))+[(f"fork{i}",f"task{i+1}") for i in range(12)])
        self.assertEqual((len(flow["nodes"]),len(flow["edges"])),(37,48))
        business={n["id"]:n for n in flow["nodes"] if n["type"]=="business"}
        source="\n".join(lines)
        refs=[dict(reference=lines[line-1].strip("`"),line=line) for line in commands]
        positions={node:[nodes.get(node,1)] for node in chain}
        p=self.api("skill-proposal-check",source=source,flow=flow,sourceMap=positions,dependencies=refs)
        self.assertEqual(p["issues"],[])
        self.assertEqual([len(g["nodes"]) for g in p["pending"]],[1,2,3,1])
        self.assertEqual({i for g in p["pending"] for i in g["nodes"]},set(nodes))
        self.assertEqual({d["line"]:d["reference"] for d in p["dependencies"]},commands)
        self.assertTrue(all(not p["bindings"][node] for node in nodes))
        self.assertEqual(p["source"],source)
        self.assertEqual(business["inspectTrace"]["reference"],lines[17].strip("`"))
        old=[dict(reference="/"+commands[line],line=line) for line in (18,23,30)]
        refreshed=self.api("skill-proposal-check",**{**p,"dependencies":p["dependencies"]+old})
        self.assertEqual(refreshed["dependencies"],p["dependencies"])
        self.assertEqual(refreshed["issues"],p["issues"])
        name=flow["name"]
        saved=self.api("skill-proposal-save",**{**p,"pending":[]})
        self.assertEqual(saved["pending"],p["pending"])
        draft=self.api("read",name=name)
        self.assertEqual(draft["flow"],flow)
        self.assertEqual(draft["origin"]["sourceMap"],positions)
        self.assertEqual(draft["origin"]["source"],source)
        self.assertEqual(draft["origin"]["dependencies"],p["dependencies"])
        self.assertEqual(draft["origin"]["pending"],p["pending"])
        with self.assertRaisesRegex(ValueError,"绑定"):
            self.api("publish",name=name,rev=1)
        for line,cmd in commands.items():
            self.db.register("op"+str(line),lambda cfg:None,lambda u:u=="alice",
                             lambda *a:self.fail("service ran during review"),command=cmd)
        reopened=self.api("read",name=name)
        self.assertEqual(reopened["origin"]["suggestions"],{node:"op"+str(line) for node,line in nodes.items()})
        self.assertEqual(reopened["flow"],draft["flow"])
        flow["name"]="another-trace"
        business["inspectTrace"]["reference"]='python3 "./scripts/score.py" --prism <trace> --inspect'
        business["retryInspection"]["reference"]="<skill_dir>/scripts/score.py"
        p=self.api("skill-proposal-check",**p)
        self.assertEqual(p["bindings"],{node:["op"+str(line)] for node,line in nodes.items()})
        self.assertFalse(p["pending"])
        business["downloadTrace"]["service"]="sha256"
        with self.assertRaisesRegex(ValueError,"操作参数"):
            self.api("skill-proposal-save",**p)
        business["downloadTrace"]["service"]="op1"
        self.assertEqual(self.api("skill-proposal-check",**p)["issues"],[])
        self.assertEqual(self.api("skill-proposal-save",**p)["rev"],1)

    def test_ambiguous_or_write_service_requires_selection_and_rechecks_at_execution(self):
        from test_skillloom import linear
        cmd="scripts/check.py --inspect"
        flow=linear("business",reference=cmd)
        name=flow["name"]
        plan=dict(source=cmd,sourceMap=dict(start=[1],step=[1],end=[1]),flow=flow)
        allowed=["alice"]
        for key,writes in [("write",True),("read",False)]:
            self.db.register(key,lambda c:None,lambda u:u in allowed,lambda *a:self.fail("unexpected call"),
                             writes=writes,command=cmd)
            p=self.api("skill-proposal-check",**plan)
            self.assertFalse(p["issues"])
            self.assertTrue(p["pending"])
            self.assertNotIn("service",flow["nodes"][1])
        flow["nodes"][1]["service"]="read"
        self.assertFalse(self.api("skill-proposal-save",**plan)["pending"])
        self.api("publish",name=name,rev=1)
        self.db.commands["read"]="scripts/check.py --other"
        with self.assertRaisesRegex(ValueError,"操作"):
            self.api("trigger",name=name,input={},key="wrong-command")
        self.db.commands["read"]=cmd
        allowed.clear()
        with self.assertRaises(PermissionError):
            self.api("trigger",name=name,input={},key="revoked")
        with self.assertRaises(PermissionError):
            self.api("publish",name=name,rev=1)
        allowed.append("alice")
        flow["nodes"][1].update(service="sha256",reference="sha256")
        self.api("save",name=name,rev=1,flow=flow)
        with self.assertRaisesRegex(ValueError,"操作"):
            self.api("publish",name=name,rev=2)

    def test_pending_draft_and_origin_roll_back_together(self):
        from test_skillloom import linear
        cmd="scripts/check.py --inspect"
        flow=linear("business",reference=cmd)
        with self.assertRaisesRegex(ValueError,"测试示例"):
            self.api("skill-proposal-save",flow=flow,source=cmd,examples=[{}],
                     sourceMap=dict(start=[1],step=[1],end=[1]))
        with self.db.tx() as db:
            for table in ("drafts","revisions","origins","proposal_dependencies"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)

    def test_source_type_alias_needs_branch_and_cited_evidence(self):
        for value,word in [("local","本地"),("download","下载"),("inline","内联")]:
            node=dict(type="branch",cases=[value],rules=[dict(mode="all",tests=[
                dict(field="sourceType",op="eq",value=value)])])
            self.assertIsNone(proposal.citation_warning(node,["从"+word+"读取轨迹"],[1]))
            self.assertIsNone(proposal.citation_warning(node,["优先使用"+word+"轨迹文件，不要重抄内容。"],[1]))
            for text in ("读取轨迹","不允许"+word,"禁止使用"+word):
                self.assertTrue(proposal.citation_warning(node,[text],[1]))
            node["cases"]=["unknown"]
            self.assertTrue(proposal.citation_warning(node,[word],[1]))

    def test_inline_exception_requires_direct_scoring_on_false_path(self):
        from test_skillloom import graph,start,end
        direct="scripts/score.py --prism <轨迹文件路径>"
        review=direct+" --review-json -"
        lines=[""]*30
        lines[22]="需要评审时执行 `"+review+"`。"
        lines[29]="只有内联数组时，直接评分 `"+direct+"`。"
        test=dict(field="sourceType",op="ne",value="inline")
        flow=graph([start,("needsReview","condition",dict(rules=[dict(mode="all",tests=[test])])),
                    ("withReview","business",dict(reference=review)),("direct","business",dict(reference=direct)),end],
                   [("start","needsReview"),("needsReview","withReview","true"),("needsReview","direct","false"),
                    ("withReview","end"),("direct","end")])
        refs=dict(start=[23],needsReview=[23,30],withReview=[23],direct=[30],end=[30])
        def check():
            p=self.api("skill-proposal-check",source="\n".join(lines),flow=flow,sourceMap=refs)
            self.assertFalse(p["issues"])
            return p["warnings"]
        self.assertEqual(check(),[])
        self.assertEqual(test,dict(field="sourceType",op="ne",value="inline"))
        refs["needsReview"]=[23]
        self.assertTrue(check())
        refs["needsReview"]=[23,30]
        for line in ("禁止内联数组直接评分","只有内联数组时不直接评分","内联数组也要评审",
                     "只有内联数组时无需直接评分","只有内联数组时直接评分，但禁止内联数组直接评分"):
            lines[29]=line+" `"+direct+"`。"
            self.assertTrue(check())
        lines[29]="只有内联数组时直接评分 `"+direct+"`。"
        flow["edges"][1]["port"],flow["edges"][2]["port"]="false","true"
        self.assertTrue(check())

    def test_legacy_trace_operations_reopen_without_rewriting_source_or_snapshot(self):
        from test_skillloom import graph,start,end
        ops=["TraceFileDownloadUrl"]+["scripts/score.py --prism <轨迹文件路径>"+suffix
                                      for suffix in (" --inspect"," --review-json -","")]
        ids=["downloadTrace","inspectTrace","retryInspect","scoreReview","rescoreReview","scoreValidReview","scoreWithoutReview"]
        indices=[0,1,1,2,2,2,3]
        chain=["start",*ids,"end"]
        flow=graph([start,*[(n,"business",dict(reference=ops[k])) for n,k in zip(ids,indices)],end],
                   list(zip(chain,chain[1:])))
        refs={n:[k+1] for n,k in zip(ids,indices)}
        plan=dict(flow=flow,source="\n".join(ops),sourceMap=dict(start=[1],end=[4],**refs))
        name=flow["name"]
        self.api("skill-proposal-save",**plan)
        # Emulate the literal operation keys stored by 7a127f5.
        with self.db.tx() as db:
            db.execute("UPDATE proposal_dependencies SET operations=? WHERE name=?",
                       (json.dumps({n:ops[k] for n,k in zip(ids,indices)}),name))
        def read():
            d=self.api("read",name=name)
            self.assertEqual(d["origin"]["source"],plan["source"])
            self.assertEqual(d["flow"],flow)
            return d["origin"]["suggestions"]
        allowed={"alice"}
        def register(name,op,writes=False):
            self.db.register(name,lambda c:None,lambda u:u in allowed,lambda *a:self.fail("executed"),
                             writes=writes,command=op)
        self.assertEqual(read(),{})
        names=["trace_download","trace_inspect","score_review","score_direct"]
        register(names[0],ops[0])
        for k in range(1,4):
            register("wrong"+str(k),ops[k].replace("<轨迹文件路径>","<file>"))
        self.assertEqual(read(),{"downloadTrace":"trace_download"})
        for k in range(1,4):
            register(names[k],ops[k].replace("<轨迹文件路径>","<trace>"))
        matches=read()
        self.assertEqual(matches,{n:names[k] for n,k in zip(ids,indices)})
        register("second_review",ops[2])
        self.assertEqual(read(),{n:names[k] for n,k in zip(ids,indices) if k!=2})
        allowed.clear()
        self.assertEqual(read(),{})
        allowed.add("alice")
        for n in flow["nodes"][1:-1]:
            n["service"]=matches[n["id"]]
        self.api("save",name=name,rev=1,flow=flow)
        self.api("publish",name=name,rev=2)
        self.assertTrue(all("service" not in n for n in self.api("diff",name=name,version="r1")["flow"]["nodes"]))
        allowed.clear()
        with self.assertRaises(PermissionError):
            self.api("trigger",name=name,input={},key="revoked")

    def test_skill_dir_only_normalizes_the_script_root(self):
        cmd="scripts/score.py --prism <trace> --review-json -"
        quoted='python3 "<skill_dir>/scripts/score.py" --prism <trace> --review-json -'
        self.assertEqual(proposal.operations(quoted),{cmd})
        self.assertEqual(proposal.command_key(quoted),cmd)
        for ref in ("/"+cmd,"../"+cmd,"<other>/"+cmd,cmd.replace("<trace>","<other>"),cmd+" --inspect"):
            self.assertIsNone(proposal.match_operation(ref,{cmd}))

    def test_omitted_command_cannot_be_satisfied_by_same_path(self):
        p=self.proposal()
        p["source"]+="\npython3 scripts/calc.py --mode a\npython3 scripts/calc.py --mode b"
        n=p["flow"]["nodes"][2]
        n.clear()
        n.update(id="high",type="business",reference="scripts/calc.py",service="sha256")
        p["sourceMap"]["high"]=[5]
        result=self.api("skill-proposal-check",**p)
        self.assertTrue(any(i["line"]==6 and "--mode b" in i["message"] for i in result["issues"]))
        with self.assertRaises(ValueError):
            self.api("skill-proposal-save",**p)

    def test_http_step_does_not_change_script_binding(self):
        from test_skillloom import graph,start,end
        url="https://example.org/data"
        flow=graph([start,("fetch","http",dict(url=url,method="GET")),
                    ("check","business",dict(reference="scripts/check.py",service="inspect")),end],
                   [("start","fetch"),("fetch","check"),("check","end")])
        self.db.register("inspect",lambda c:None,lambda u:True,lambda *args:None,
                         command="scripts/check.py --inspect")
        p=self.api("skill-proposal-check",source="GET "+url+"\npython3 scripts/check.py --inspect",
                   flow=flow,sourceMap=dict(start=[1],fetch=[1],check=[2],end=[2]))
        self.assertFalse(p["issues"])
        self.assertEqual(proposal.operations("Review scripts/report.py."),{"scripts/report.py"})

    def test_bad_source_map_never_enters_draft(self):
        p=self.proposal()
        p["sourceMap"]["check"]=0
        p["source"]+="\nscripts/task.py"
        self.assertTrue(self.api("skill-proposal-check",**p)["issues"])

    def test_wrong_mapping_rejected_before_apply(self):
        p=self.proposal()
        p["flow"]["edges"][0]["mapping"]={"text":"notDeclared"}
        self.assertIn("notDeclared",str(self.api("skill-proposal-check",**p)["issues"]))

    def test_model_output_invalid_or_timed_out(self):
        for reply in ("not JSON", "{}", '{"flow":{"nodes":"bad"}}'):
            with patch.object(runner,"chat",return_value=reply), self.assertRaises(ValueError):
                self.api("skill-proposal",source=TICKET,id=self.profile)
        with patch.object(runner,"chat",side_effect=TimeoutError), self.assertRaisesRegex(ValueError,"超时"):
            self.api("skill-proposal",source=TICKET,id=self.profile)
        self.assertFalse(self.api("list")["flows"])

    def test_constrained_sections_preserve_full_text_and_block_missing(self):
        source="# Analyze\n## Get data\nRead input.\n## Verify\nCheck validity.\n## Send\nUse scripts/report"
        with patch.object(runner,"chat",return_value='{"part2":false,"part3":true}') as chat:
            p=self.api("skill-proposal",source=source,id=self.profile,mode="sections")
        self.assertEqual(chat.call_args.args[0]["responseFormat"]["type"],"json_schema")
        self.assertEqual([n["type"] for n in p["flow"]["nodes"]],["start","skill","skill","end"])
        self.assertEqual("\n".join(n["instructions"] for n in p["flow"]["nodes"][1:-1]),source)
        self.assertIn("scripts/report",str(p["issues"]))

    def test_visual_branch_order_default_and_types(self):
        from test_skillloom import graph, start, end
        field = dict(field="x",op="gt",value=1)
        other = dict(field="x",op="lt",value=4)
        b = dict(cases=["first","second"],rules=[dict(mode="all",tests=[field,other]),
                                                  dict(mode="any",tests=[field])])
        names = ["first","second","default"]
        f = graph([start,("b","branch",b),*[(n,"python",dict(code=f"result = '{n}'")) for n in names],end],
                  [("start","b"),*[("b",n,n) for n in names],*[(n,"end") for n in names]])
        f["nodes"][0]["fields"]={"x":dict(type="integer",default=2)}
        for v,want in (({},"first"),({"x":5},"second"),({"x":0},"default")):
            self.assertEqual(runner.execute(f,v)["output"],want)
        with self.assertRaisesRegex(ValueError,"x"):
            runner.execute(f,{"x":True})

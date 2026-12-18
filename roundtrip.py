"""Test bundled decision examples or verify matching local Skill excerpts."""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile, ZIP_DEFLATED

from studio import Handler, Workspace, encode, unpack as studio_unpack
from roundtrip_samples import HASHES, LINE_HASHES, SAMPLES


def rule(field,op,value):
    return dict(field=field,op=op,value=value)


def case(result,line,*tests,mode="all"):
    return result,line,dict(mode=mode,tests=list(tests))


def suite():
    # Each tuple specifies source, reviewed line range, task, fields, first-match
    # decisions with fallback, expected examples and any parallel prechecks.
    eq=lambda k,v:rule(k,"eq",v)
    yield ("verification-before-completion",27,33,"验证命令是否支持完成声明",
           {"failures":"integer","fresh":"boolean"},
           [case("confirmed",32,eq("fresh",True),eq("failures",0)),case("unverified",31)],
           [([0,True],"confirmed"),([2,True],"unverified"),([0,False],"unverified")],False)
    yield ("writing-plans",19,21,"判断是否按子系统拆分计划",
           {"scope":{"type":"object","required":True}},
           [case("split",21,rule("scope.systems","gt",1)),case("single",21)],
           [([{"systems":1}],"single"),([{"systems":3}],"split")],False)
    yield ("requesting-code-review",43,47,"按问题级别确定处理时机",
           {"severity":"string"},
           [case("fix-now",44,eq("severity","critical")),case("before-next",45,eq("severity","important")),
            case("log",46,eq("severity","minor")),case("clarify",47)],
           [(["critical"],"fix-now"),(["important"],"before-next"),(["minor"],"log"),(["other"],"clarify")],False)
    yield ("receiving-code-review",19,46,"先澄清反馈，再校验技术意见",
           {"unclear":"boolean","verified":"boolean","sound":"boolean"},
           [case("ask",43,eq("unclear",True)),case("verify",21,eq("verified",False)),
            case("implement",24,eq("sound",True)),case("push-back",37)],
           [([True,False,True],"ask"),([False,False,True],"verify"),([False,True,True],"implement"),
            ([False,True,False],"push-back")],False)
    yield ("test-driven-development",113,130,"判断红灯是否来自正确的失败",
           {"error":"boolean","failed":"boolean","expected":"boolean","missing":"boolean"},
           [case("repair-test",128,eq("error",True),eq("failed",False),mode="any"),
            case("green",124,eq("expected",True),eq("missing",True)),case("investigate",123)],
           [([False,True,True,True],"green"),([True,False,True,True],"repair-test"),
            ([False,False,False,False],"repair-test"),([False,True,False,True],"investigate")],True)
    yield ("using-git-worktrees",16,49,"在已有隔离、子模块与授权状态间选择下一步",
           {"linked":"boolean","submodule":"boolean","consent":"string"},
           [case("reuse",37,eq("linked",True),eq("submodule",False)),case("create",45,eq("consent","yes")),
            case("in-place",49,eq("consent","no")),case("ask",45)],
           [([True,False,"no"],"reuse"),([True,True,"yes"],"create"),([False,False,"no"],"in-place"),
            ([True,True,"unknown"],"ask")],True)
    yield ("systematic-debugging",185,210,"校验修复结果与三次失败边界",
           {"tests":"boolean","regression":"boolean","fixed":"boolean","attempts":"integer"},
           [case("done",188,eq("tests",True),eq("regression",False),eq("fixed",True)),
            case("architecture",195,rule("attempts","gte",3)),case("investigate",194)],
           [([True,False,True,3],"done"),([True,True,True,2],"investigate"),
            ([False,False,False,3],"architecture"),([True,False,False,4],"architecture")],True)
    yield ("executing-plans",200,219,"根据步骤实测和规格决定继续、排错或修订",
           {"ran":"boolean","matched":"boolean","specConflict":"boolean","interfaceMismatch":"boolean"},
           [case("run",208,eq("ran",False)),case("next",211,eq("matched",True)),
            case("revise",214,eq("specConflict",True),eq("interfaceMismatch",True),mode="any"),case("debug",212)],
           [([False,True,False,False],"run"),([True,True,False,False],"next"),
            ([True,False,True,False],"revise"),([True,False,False,True],"revise"),
            ([True,False,False,False],"debug")],True)
    yield ("brainstorming",30,46,"区分小改动、方案选择、设计审批与计划",
           {"small":"boolean","chosen":"boolean","documented":"boolean","approved":"boolean"},
           [case("test-first",44,eq("small",True),eq("approved",True)),case("show-change",43,eq("small",True)),
            case("choose",32,eq("chosen",False)),case("document",34,eq("documented",False)),
            case("approve",35,eq("approved",False)),case("plan",36)],
           [([True,False,False,True],"test-first"),([True,False,False,False],"show-change"),
            ([False,False,False,False],"choose"),([False,True,False,False],"document"),
            ([False,True,True,False],"approve"),([False,True,True,True],"plan")],True)
    yield ("finishing-a-development-branch",29,112,"检查测试与分支状态，仅给出允许的收尾建议",
           {"failures":"integer","detached":"boolean","choice":"string","baseKnown":"boolean","localOnly":"boolean"},
           [case("stop",33,rule("failures","gt",0)),case("keep",101,eq("choice","keep")),
            case("ask-base",88,eq("baseKnown",False)),case("manual-check",59,eq("localOnly",True)),
            case("detached-options",106,eq("detached",True),eq("choice","merge")),
            case("propose-pr",100,eq("choice","pr")),case("propose-merge",99,eq("choice","merge")),case("choose",94)],
           [([1,True,"pr",True,False],"stop"),([0,True,"keep",False,False],"keep"),
            ([0,False,"merge",False,False],"ask-base"),([0,False,"merge",True,True],"manual-check"),
            ([0,True,"merge",True,False],"detached-options"),([0,True,"pr",True,False],"propose-pr"),
            ([0,False,"merge",True,False],"propose-merge"),([0,False,"?",True,False],"choose")],True)


def build(number,spec):
    slug,first,last,title,fields,cases,examples,fork = spec
    schema={k:dict(type=t,required=True) if isinstance(t,str) else t for k,t in fields.items()}
    nodes,edges,mapping=[],[],{}
    def node(i,kind,label,line,**cfg):
        nodes.append(dict(id=i,type=kind,label=label,**cfg))
        mapping[i]=[line-first+1]
    def edge(a,b,port="out",**cfg):
        edges.append(dict(source=a,target=b,port=port,**cfg))
    anchor=cases[0][1]
    node("start","start","输入检查",anchor,fields=schema)
    if fork:
        node("split","parallel","并行提取",anchor)
        edge("start","split")
        for idx,k in enumerate(fields):
            name="field"+str(idx)
            node(name,"python",k,next((line for _,line,g in cases if any(t["field"]==k for t in g["tests"])),anchor),
                 code="result = data["+json.dumps(k)+"]")
            edge("split",name)
            edge(name,"join",mapping={k:"$"})
        node("join","join","汇合判据",anchor,fields=schema)
        edge("join","decide")
    else:
        edge("start","decide")
    binary=len(cases)==2
    ports=["true","false"] if binary else [c[0] for c in cases[:-1]]+["default"]
    node("decide","condition" if binary else "branch","判断下一步",anchor,
         rules=[c[2] for c in cases[:-1]],**({} if binary else {"cases":ports[:-1]}))
    mapping["decide"]=sorted({c[1]-first+1 for c in cases[:-1]})
    for idx,(result,line,_) in enumerate(cases):
        name=f"result{idx}"
        node(name,"python",result,line,code='result = '+json.dumps({"action":result}))
        edge("decide",name,ports[idx])
        edge(name,"end")
    node("end","end","返回建议",cases[-1][1],fields={"action":dict(type="string",required=True)})
    desc=title+"。只输出 action 建议。输入字段 "+", ".join(k+" "+v["type"] for k,v in schema.items())
    flow=dict(name=f"case-{number:02}-{slug}",description=desc,nodes=nodes,edges=edges)
    return dict(flow=flow,sourceMap=mapping)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def samples(root,errors):
    for number,spec in enumerate(suite(),1):
        slug,first,last,title,fields,cases,examples,fork=spec
        if root is None:
            lines=SAMPLES[slug]
            if len(lines)!=len(cases):
                raise ValueError(f"{slug} 样本与分支数量不符")
            cases=[(action,i,rules) for i,(action,_,rules) in enumerate(cases,1)]
            spec=(slug,1,len(lines),title,fields,cases,examples,fork)
            source="\n".join(lines)
        else:
            path=root/slug/"SKILL.md"
            try:
                raw=path.read_text(encoding="utf-8")
            except (OSError,UnicodeError) as exc:
                errors.append(dict(path=path.as_posix(),lines=[first,last],error=str(exc)))
                continue
            lines=raw.splitlines()
            actual=digest(raw)
            if actual!=HASHES[slug]:
                changed=[n for n,h in sorted(LINE_HASHES[slug].items())
                         if n>len(lines) or digest(lines[n-1])[:12]!=h]
                errors.append(dict(path=path.as_posix(),lines=[first,last],changedReferences=changed,
                                   expected=HASHES[slug],actual=actual,error="原文哈希不匹配"))
                continue
            source="\n".join(lines[first-1:last])
        yield number,spec,source,build(number,spec)


def exercise(root,post,output,validator):
    results,errors=[],[]
    for number,spec,source,candidate in samples(root,errors):
        slug,first,last,title,fields,_,examples,_=spec
        sha=HASHES[slug] if root else digest(source)
        source=post("api/skill-preview",dict(source=source))["source"]
        plan=post("api/skill-proposal",dict(mode="review",source=source,candidate=candidate))
        assert not plan["issues"], (slug,plan["issues"])
        flow=plan["flow"]
        name=flow["name"]
        plan["examples"]=[dict(input=dict(zip(fields,x)),expected={"action":y}) for x,y in examples]
        plan["examples"].append(dict(input={},expected="缺失必填字段"))
        post("api/skill-proposal-save",plan)
        assert flow==post("api/read",dict(name=name))["flow"]
        rows=[]
        for params,expected in examples:
            value=dict(zip(fields,params))
            trial=post("run",dict(flow=flow,input=value))
            assert trial["output"]=={"action":expected},(slug,trial["output"],expected)
            skipped=[t["id"] for t in trial["trace"] if t["status"]=="skipped"]
            assert len(skipped)==len(spec[5])-1
            rows.append(dict(input=value,expected=trial["output"],skipped=skipped))
        blob=post("export",dict(flow=flow,proof=trial["proof"]))
        assert studio_unpack(blob)==flow
        with tempfile.TemporaryDirectory() as temp:
            with ZipFile(io.BytesIO(blob)) as z:
                z.extractall(temp)
            skill=Path(temp)/name
            if validator:
                subprocess.run([sys.executable,validator,skill],check=True,stdout=subprocess.PIPE)
            def cli(value):
                return subprocess.run([sys.executable,"-I",skill/"scripts/run.py"],input=encode(value),
                                      cwd=temp,capture_output=True,timeout=20,env={"PATH":os.defpath})
            for row in rows:
                r=cli(row["input"])
                assert r.returncode==0 and json.loads(r.stdout)==row["expected"],(name,r.stderr)
            error=cli({})
            assert error.returncode!=0 and next(iter(fields)) in error.stderr.decode(),(name,error.stderr)
        record=dict(name=name,source=slug,lines=[first,last],sha256=sha,mode="local" if root else "bundled",
                    warnings=plan.get("warnings",[]),
                    nodes=len(flow["nodes"]),edges=len(flow["edges"]),cases=rows,missing=error.stderr.decode().strip())
        print(name,record["nodes"],record["edges"],len(rows),record["missing"],flush=True)
        results.append(record)
        output.writestr(name+".zip",blob)
        output.writestr("workflows/"+name+".json",encode(flow))
    output.writestr("results.json",json.dumps(results,ensure_ascii=False,indent=2))
    output.writestr("errors.json",json.dumps(errors,ensure_ascii=False,indent=2))
    if root and not errors:
        output.write(Path(__file__).parent/"docs/skill-roundtrip.svg","skill-roundtrip.svg")
    for error in errors:
        print(json.dumps(error,ensure_ascii=False),file=sys.stderr)
    print("Validated",len(results),"skills,",sum(len(r["cases"]) for r in results),"positive +",
          len(results),"missing input,",len(errors),"skipped")
    return not errors


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("skills",type=Path,nargs="?",help="Optional local Skill directory. Defaults to bundled samples.")
    parser.add_argument("output",type=Path)
    parser.add_argument("--validator",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        server.store=Workspace(Path(tmp)/"roundtrip.sqlite")
        base=f"http://127.0.0.1:{server.server_port}"
        def post(path,b):
            req=Request(base+"/"+path,encode(b),{"Origin":base,"X-Skillloom":"1"})
            with urlopen(req,timeout=30) as response:
                return response.read() if path=="export" else json.load(response)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with ZipFile(args.output,"w",ZIP_DEFLATED) as output:
                if not exercise(args.skills,post,output,args.validator):
                    raise SystemExit(1)
        finally:
            server.shutdown()


if __name__=="__main__":
    main()

"""Private SQLite workspace. All state transitions use short, fenced transactions."""
import difflib
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import runner
import proposal
from runner import require


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(hash PRIMARY KEY, user UNIQUE);
CREATE TABLE IF NOT EXISTS models(id PRIMARY KEY, user, label, base, model, secret,
 temperature, maxTokens, preferred);
CREATE TABLE IF NOT EXISTS shares(model, user, PRIMARY KEY(model,user));
CREATE TABLE IF NOT EXISTS drafts(name PRIMARY KEY, owner, rev, flow);
CREATE TABLE IF NOT EXISTS origins(name PRIMARY KEY, source, mapping);
CREATE TABLE IF NOT EXISTS proposal_dependencies(name PRIMARY KEY, refs, operations);
CREATE TABLE IF NOT EXISTS proposal_examples(name PRIMARY KEY, samples);
CREATE TABLE IF NOT EXISTS grants(name, user, rights, PRIMARY KEY(name,user));
CREATE TABLE IF NOT EXISTS versions(name, version, author, created, flow, PRIMARY KEY(name,version));
CREATE TABLE IF NOT EXISTS revisions(name, rev, author, created, source, flow, PRIMARY KEY(name,rev));
CREATE TABLE IF NOT EXISTS release_info(name, version, source, note, PRIMARY KEY(name,version));
INSERT INTO revisions SELECT name,rev,NULL,NULL,NULL,flow FROM drafts d
 WHERE NOT EXISTS (SELECT 1 FROM revisions r WHERE r.name=d.name AND r.rev=d.rev);
CREATE TABLE IF NOT EXISTS jobs(id PRIMARY KEY, name, actor, version, input, period, due);
CREATE TABLE IF NOT EXISTS runs(id PRIMARY KEY, name, actor, version, requested, input, key, created,
 status, usage, lease, expires, output, error, UNIQUE(name,actor,key));
CREATE TABLE IF NOT EXISTS steps(run, path, kind, state, attempts, updated, output, port, due,
 note, PRIMARY KEY(run,path));
CREATE INDEX IF NOT EXISTS pending ON runs(status,expires);
CREATE INDEX IF NOT EXISTS history ON runs(name,created);
"""
RIGHTS = {"view", "edit", "run", "history"}
LEASE = 90
BUILTIN_CODEX = "codexlocal"


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def uid():
    return secrets.token_hex(10)


def allow(ok):
    if not ok:
        raise PermissionError("无权执行此操作")


def matches_builtin(model,builtin):
    return bool(builtin and model["base"]==builtin["base"] and model["model"]==builtin["model"])


def redact(x):
    if isinstance(x, dict):
        return {k: "***" if re.search(r"password|api.?key|token|secret|authorization|cookie|密码|密钥", k, re.I)
                else redact(v) for k, v in x.items()}
    if isinstance(x, list):
        return [redact(v) for v in x]
    if isinstance(x, str):
        return re.sub(r"(?i)(bearer +|sk-)[^\s]+", "***", x[:4096])
    return x


def rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    require(row is not None, "记录不存在")
    return dict(row)


def rights(db, name, user):
    d = db.execute("SELECT owner FROM drafts WHERE name=?", (name,)).fetchone()
    if d and d[0] == user:
        return RIGHTS | {"owner"}
    grant = db.execute("SELECT rights FROM grants WHERE name=? AND user=?", (name, user)).fetchone()
    return set(json.loads(grant[0])) if grant else set()


def version(db, name, number):
    return json.loads(one(db, "SELECT flow FROM versions WHERE name=? AND version=?", name, number)["flow"])


def snapshot(db, name, ref):
    if isinstance(ref,str) and re.fullmatch(r"r[1-9]\d*",ref):
        return json.loads(one(db,"SELECT flow FROM revisions WHERE name=? AND rev=?",name,int(ref[1:]))["flow"])
    require(type(ref) is int and ref>0, "版本编号无效")
    return version(db,name,ref)


def save_draft(db, name, user, rev, flow, source=None):
    data = dump(flow)
    if rev:
        db.execute("UPDATE drafts SET flow=?,rev=rev+1 WHERE name=?", (data,name))
    else:
        db.execute("INSERT INTO drafts VALUES(?,?,1,?)", (name,user,data))
    db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?)",(name,rev+1,user,time.time(),source,data))
    return dict(rev=rev+1)


class Workspace:
    def __init__(self, path, team=False):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        self.team = team
        self.codex_base = None
        self.codex_key = secrets.token_hex(32)
        self.archive_key = secrets.token_bytes(32)
        self.services = {}
        self.commands = {}
        self.service_inputs = {}
        with self.tx() as db:
            db.executescript(SCHEMA)
        self.register("sha256", lambda c: require(c == {}, "SHA256 无参数"), lambda user: True,
                      lambda c, x, key: hashlib.sha256(dump(x).encode()).hexdigest(),command="sha256")

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def register(self, name, validate, permitted, call, writes=False, *, command=None):
        require(name not in self.services, "重复服务")
        if command is not None:
            require(isinstance(command,str) and command.strip(),"请提供服务的操作标识")
            self.commands[name] = proposal.command_key(command)
        self.services[name] = (validate, permitted, call, writes)

    def issue(self, user):
        require(re.fullmatch(r"[\w.-]{1,64}", user), "用户名无效")
        token = secrets.token_urlsafe(32)
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO users VALUES(?,?)", (hashlib.sha256(token.encode()).hexdigest(), user))
        return token

    def authenticate(self, token):
        if not self.team:
            return "local"
        with self.tx() as db:
            r = db.execute("SELECT user FROM users WHERE hash=?", (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            allow(r)
            return r[0]

    def builtin_codex(self,user):
        if self.codex_base and not self.team and user=="local":
            return dict(id=BUILTIN_CODEX,base=self.codex_base,label="本机 Codex",model="codex-local",
                        longProposal=True,temperature=0,maxTokens=8192)

    def profile(self, user, ident, db=None):
        if ident==BUILTIN_CODEX:
            builtin=self.builtin_codex(user)
            allow(builtin)
            return dict(builtin,user=user,secret=self.codex_key)
        if db is None:
            with self.tx() as conn:
                return self.profile(user, ident, conn)
        row = db.execute("""SELECT * FROM models WHERE id=? AND
                          (user=? OR id IN (SELECT model FROM shares WHERE user=?))""", (ident,user,user)).fetchone()
        allow(row)
        config = dict(row)
        config["longProposal"] = matches_builtin(config,self.builtin_codex(user))
        if config["longProposal"]:
            config["secret"] = self.codex_key
        return config

    def check(self, flow, user, db=None):
        commands = {}
        if flow.get("name") and any(n["type"]=="business" for n in flow["nodes"]):
            if db is None:
                with self.tx() as conn:
                    return self.check(flow,user,conn)
            record = db.execute("SELECT operations FROM proposal_dependencies WHERE name=?",(flow["name"],)).fetchone()
            if record:
                commands = json.loads(record[0])
        for n in flow["nodes"]:
            if n["type"] in runner.NETWORK:
                runner.connection(n,user,self.team)
            if n["type"] == "business":
                require(n.get("service"), n["id"]+" 待绑定已授权服务，暂不能运行或发布")
                require(n["service"] in self.services, "服务未注册")
                validate, permitted, _, _ = self.services[n["service"]]
                allow(permitted(user))
                if n["id"] in commands:
                    op = commands[n["id"]]
                    options,_ = proposal.binding_options(self,user,flow,n,op)
                    require(n["service"] in options,
                            n["id"]+" 服务与原操作、参数或输入不匹配")
                validate(n.get("config", {}))
            if n["type"] == "llm" or (n["type"] == "skill" and "instructions" in n):
                if n.get("profile"):
                    config = self.profile(user, n["profile"], db)
                    allow(config["user"] == user or config["model"] == n["model"])
                elif self.team:
                    raise PermissionError("团队模式必须选择本人的模型配置")
            if n["type"] == "skill" and "workflow" in n:
                self.check(n["workflow"], user, db)
            if n["type"] == "llm":
                for tool in n.get("tools", []):
                    self.check(tool, user, db)

    def preview(self, user, flow, value):
        runner.validate(flow)
        self.check(flow, user)
        ctx = runner.Context(flow, lambda i: self.profile(user, i))
        ctx.isolated, ctx.user = self.team, user
        return runner.execute(flow, value, ctx)

    def debug(self, user, node, value, inputs=None):
        n = dict(node, id="debug")
        require(n["type"] not in runner.HOSTED, "托管节点请发布后测试")
        if n["type"] in ("start", "end", "parallel", "join"):
            runner.validate_fields(n.get("fields",{}))
            return dict(output=runner.typed(value,n.get("fields")), port="out")
        ports = {"condition": ["true", "false"], "branch": [*n.get("cases", []), "default"]}.get(n["type"], ["out"])
        flow = dict(name="debug", description="test", nodes=[dict(id="a", type="start"), n, dict(id="b", type="end")],
                    edges=[dict(source="a", port="out", target="debug")] +
                          [dict(source="debug", port=p, target="b") for p in ports])
        require(inputs is None or isinstance(inputs,dict), "inputs 需要 JSON 对象")
        runner.validate(flow,debug_inputs=inputs or {})
        self.check(flow, user)
        ctx = runner.Context(flow, lambda i: self.profile(user, i))
        ctx.isolated, ctx.user = self.team, user
        output, port = runner.evaluate(n, value, inputs or {}, ctx, "debug")
        return dict(output=output, port=port, events=ctx.events)

    def model_api(self, user, action, b):
        if action in ("modelTest", "suggest"):
            config = self.profile(user, b["id"])
            task = action == "suggest"
            prompt = ("Return only JSON with a nodes array. Each item must have type python, label, code. "
                      "Use data as input and assign result. No imports or external access. Task: "+b["task"]) if task else "Reply OK."
            reply = runner.chat(dict(type="llm", model=config["model"], prompt=prompt,
                                     temperature=config["temperature"], maxTokens=2048 if task else 16), "", config)
            if not task:
                return dict(ok=bool(reply.strip()))
            proposal = json.loads(reply)["nodes"]
            require(1 <= len(proposal) <= 8, "建议需含 1 至 8 个节点")
            nodes = []
            for n in proposal:
                require(n["type"] == "python", "不支持的建议类型")
                compile(n["code"], "suggestion", "exec")
                nodes.append(dict(type="python", label=str(n["label"]), code=n["code"]))
            return dict(nodes=nodes)
        with self.tx() as db:
            if action == "modelSave":
                base = b["base"].strip().rstrip("/")
                url = urlsplit(base)
                require(url.hostname and not (url.username or url.password or url.query or url.fragment)
                        and not re.search(r"[\s\\@]", base)
                        and (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost","127.0.0.1","::1"))),
                        "使用 HTTPS 或本机 HTTP 地址，不能包含凭据、查询参数和片段")
                if self.team and user != "admin":
                    allow(db.execute("SELECT 1 FROM models WHERE user='admin' AND base=?", (base,)).fetchone())
                label, model = b["label"].strip(), b["model"].strip()
                secret = b.get("secret","").strip()
                require(re.fullmatch(r"[!-~]*", secret), "密钥不能包含空格、换行或非 ASCII 字符")
                temp, tokens = b.get("temperature", 0.7), b.get("maxTokens", 2048)
                require(label and model and 0 <= temp <= 2 and type(tokens) is int and 1 <= tokens <= 65536,
                        "请检查配置名称、模型 ID、温度和最大输出")
                ident = uid()
                preferred = b.get("default") or not db.execute("SELECT 1 FROM models WHERE user=?", (user,)).fetchone()
                if preferred:
                    db.execute("UPDATE models SET preferred=0 WHERE user=?", (user,))
                db.execute("INSERT INTO models VALUES(?,?,?,?,?,?,?,?,?)",
                           (ident, user, label, base, model, secret, temp, tokens, int(preferred)))
                return dict(id=ident)
            if action in ("modelDefault", "modelDelete","modelGrant"):
                allow(b["id"]!=BUILTIN_CODEX)
                allow(self.profile(user, b["id"], db)["user"] == user)
                if action == "modelDelete":
                    db.execute("DELETE FROM models WHERE id=?", (b["id"],))
                    db.execute("DELETE FROM shares WHERE model=?", (b["id"],))
                elif action == "modelGrant":
                    allow(self.team and user != b["user"])
                    one(db,"SELECT user FROM users WHERE user=?",b["user"])
                    require(type(b["enabled"]) is bool, "授权状态无效")
                    sql = "INSERT OR IGNORE INTO shares VALUES(?,?)" if b["enabled"] else "DELETE FROM shares WHERE model=? AND user=?"
                    db.execute(sql, (b["id"],b["user"]))
                else:
                    db.execute("UPDATE models SET preferred=id=? WHERE user=?", (b["id"], user))
            models = rows(db, """SELECT id,label,base,model,temperature,maxTokens,user AS owner,
                          preferred AND user=? AS preferred,secret!='' AS keyed FROM models
                          WHERE user=? OR id IN (SELECT model FROM shares WHERE user=?)
                          ORDER BY preferred DESC,rowid DESC""", user,user,user)
            builtin=self.builtin_codex(user)
            for model in models:
                model["longProposal"] = matches_builtin(model,builtin)
                if model["owner"] == user:
                    model["shared"] = [r[0] for r in db.execute("SELECT user FROM shares WHERE model=?", (model["id"],))]
            # The proposal picker is independent of the saved default for ordinary nodes.
            first=models[0] if models else None
            selected=first
            old_codex = (first and urlsplit(first["base"]).hostname in ("127.0.0.1","localhost","::1")
                         and re.search(r"\bcodex\b",first["label"]+" "+first["model"],re.I|re.ASCII))
            if builtin and (not first or old_codex):
                selected=next((m for m in models if m["longProposal"]),builtin)
            return dict(models=models,codexBase=self.codex_base,builtinCodex=builtin,
                        proposalDefault=selected["id"] if selected else None)

    def archive_proof(self,user,flow):
        content = dump([user,dict(flow,name="")]).encode()
        return hmac.new(self.archive_key,content,hashlib.sha256).hexdigest()

    def skill_api(self,user,action,b):
        archive = bool(b.get("archive"))
        source = "" if archive else proposal.clean(b["source"])
        if action == "skill-preview":
            return dict(source=source)
        if archive:
            require(hmac.compare_digest(self.archive_proof(user,b["flow"]),b["archive"]),
                    "ZIP 工作流已改变，请重新选择文件")
        if action == "skill-proposal":
            plan = proposal.generate(self,user,b,source) if not archive else b
        else:
            plan = b
        with self.tx() as db:
            result = proposal.review(self,user,plan,source,db,archive)
            if archive:
                result["archive"] = b["archive"]
            if action != "skill-proposal-save":
                return result
            require(not result["issues"], "请先修复提案 · "+" / ".join(i["message"] for i in result["issues"]))
            flow = result["flow"]
            name = flow["name"]
            require(not db.execute("SELECT 1 FROM drafts WHERE name=?", (name,)).fetchone(),
                    "名称已存在，请使用新名称，原草稿未改变")
            require(len(dump(flow).encode())<3500000,"提案过大")
            save_draft(db,name,user,0,flow)
            if not archive:
                db.execute("INSERT INTO origins VALUES(?,?,?)",(name,source,dump(result["sourceMap"])))
                db.execute("INSERT INTO proposal_dependencies VALUES(?,?,?)",
                           (name,dump(result["dependencies"]),dump(result["operations"])))
                if "examples" in b:
                    samples = b["examples"]
                    require(isinstance(samples,list) and len(samples)<=50 and len(dump(samples))<=64000 and
                            all(isinstance(s,dict) and "input" in s and "expected" in s for s in samples),
                            "测试示例需包含 input 和 expected")
                    db.execute("INSERT INTO proposal_examples VALUES(?,?)",(name,dump(samples)))
            return dict(name=name,rev=1,pending=result["pending"],inputChecks=result["inputChecks"],
                        warnings=result["warnings"])

    def api(self, user, action, b):
        if action == "mcp-tools":
            node = b["node"]
            runner.network_options(node,discover=True)
            config = runner.connection(node,user,self.team,discover=True)
            return dict(tools=runner.mcp_call(node,config))
        if action in ("skill-preview","skill-proposal","skill-proposal-check","skill-proposal-save"):
            return self.skill_api(user,action,b)
        if action in ("models","modelSave","modelDelete","modelTest","modelDefault","modelGrant","suggest"):
            return self.model_api(user, action, b)
        if action == "debug":
            return self.debug(user, b["node"], b["input"], b.get("inputs"))
        if action == "debugVersion":
            with self.tx() as db:
                allow({"view","run"} <= rights(db,b["name"],user))
                flow = version(db,b["name"],b["version"])
                node = next((n for n in flow["nodes"] if n["id"] == b["node"]),None)
                require(node is not None,"节点不存在")
            return self.debug(user,node,b["input"],b.get("inputs"))
        if action == "inspect":
            runner.validate(b["flow"], hosted=True)
            self.check(b["flow"], user)
            return dict(ok=True)
        with self.tx() as db:
            if action == "list":
                return dict(user=user, team=self.team,
                            services=[k for k,v in self.services.items() if v[1](user)],
                            flows=[dict(r, rights=sorted(rights(db,r["name"],user)))
                                   for r in rows(db,"SELECT name,owner,rev FROM drafts")
                                   if rights(db,r["name"],user)])
            name = b["name"]
            require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and len(name)<=64, "工作流名称无效")
            perms = rights(db, name, user)
            if action == "save" and not db.execute("SELECT 1 FROM drafts WHERE name=?", (name,)).fetchone():
                require(b["rev"] == 0 and b["flow"]["name"] == name, "请检查草稿名称和版本")
                return save_draft(db,name,user,0,b["flow"])
            needed = {"read":"view", "diff":"view", "publish":"owner", "restore":"edit", "save":"edit",
                      "rollback":"owner",
                      "grant":"owner","trigger":"run","schedule":"run","unschedule":"run",
                      "tasks":"history","history":"history","detail":"history","retry":"run","approve":"owner","resolve":"owner"}
            allow(needed[action] in perms)
            draft = one(db, "SELECT * FROM drafts WHERE name=?", name)
            rev = draft["rev"]
            if action == "grant":
                require(set(b["rights"]) <= RIGHTS and b["user"] != draft["owner"], "授权参数无效")
                if self.team:
                    one(db, "SELECT user FROM users WHERE user=?", b["user"])
                db.execute("INSERT OR REPLACE INTO grants VALUES(?,?,?)", (name,b["user"],dump(b["rights"])))
                return dict(ok=True)
            if action == "read":
                origin = db.execute("SELECT * FROM origins WHERE name=?",(name,)).fetchone()
                examples = db.execute("SELECT samples FROM proposal_examples WHERE name=?",(name,)).fetchone()
                flow = json.loads(draft["flow"])
                if origin:
                    origin = dict(source=origin["source"],sourceMap=json.loads(origin["mapping"]),
                                  examples=json.loads(examples[0]) if examples else [])
                    deps = db.execute("SELECT * FROM proposal_dependencies WHERE name=?",(name,)).fetchone()
                    if deps:
                        ops = json.loads(deps["operations"])
                        origin.update(dependencies=json.loads(deps["refs"]),operations=ops,
                                      **proposal.binding_status(self,user,flow,ops))
                return dict(rev=rev, flow=flow, rights=sorted(perms),origin=origin,
                            revisions=rows(db, """SELECT rev,author,created,source FROM revisions
                                WHERE name=? ORDER BY rev DESC""", name),
                            versions=rows(db, """SELECT version,author,created,source,coalesce(note,'') AS note
                                FROM versions LEFT JOIN release_info USING(name,version)
                                WHERE name=? ORDER BY version DESC""", name),
                            grants=rows(db,"SELECT user,rights FROM grants WHERE name=?",name) if "owner" in perms else [])
            if action in ("publish","rollback"):
                latest = db.execute("SELECT coalesce(max(version),0) FROM versions WHERE name=?", (name,)).fetchone()[0]
                require(b.get("latest",latest) == latest, "发布版本已更新，请刷新后重试")
                note = b.get("note","")
                require(isinstance(note,str) and len(note)<=300, "发布说明最多 300 字")
                if action == "rollback":
                    require(b.get("latest")==latest and type(b["version"]) is int and 0<b["version"]<latest,
                            "请选择较早的发布版本并核对最新版")
                    flow, source = version(db,name,b["version"]), "v"+str(b["version"])
                else:
                    require(b["rev"] == rev, "草稿已更新，请重新载入后合并")
                    flow, source = json.loads(draft["flow"]), "r"+str(rev)
                runner.validate(flow, hosted=True)
                self.check(flow, user, db)
                db.execute("INSERT INTO versions VALUES(?,?,?,?,?)", (name,latest+1,user,time.time(),dump(flow)))
                db.execute("INSERT INTO release_info VALUES(?,?,?,?)",(name,latest+1,source,note.strip()))
                return dict(version=latest+1)
            if action in ("save","restore"):
                require(b["rev"] == rev, "草稿已更新，请重新载入后合并")
                ref = b["version"] if action=="restore" else None
                flow = b["flow"] if action=="save" else snapshot(db,name,ref)
                require(flow["name"] == name, "名称不匹配")
                return save_draft(db,name,user,rev,flow,"v"+str(ref) if type(ref) is int else ref)
            if action == "diff":
                def lines(f):
                    return json.dumps(f, indent=2, ensure_ascii=False, sort_keys=True).splitlines(True)
                old = snapshot(db,name,b["version"])
                newer = snapshot(db,name,b["to"]) if b.get("to") else json.loads(draft["flow"])
                return dict(diff="".join(difflib.unified_diff(lines(old),lines(newer),"published","target")), flow=old)
            if action in ("history","tasks"):
                query = "SELECT id,actor,version,status,created FROM runs WHERE name=?"
                if action == "tasks":
                    query += " AND status IN ('queued','running','waiting','unknown') ORDER BY created"
                else:
                    query += " ORDER BY created DESC LIMIT 100"
                return dict(runs=rows(db,query,name),
                            jobs=rows(db,"SELECT id,actor,version,period,due FROM jobs WHERE name=?",name))
            if action == "trigger":
                return self.enqueue(db,name,user,b)
            if action == "schedule":
                period = b["period"]
                require(type(period) is int and 10 <= period <= 31536000, "周期至少 10 秒")
                v = b.get("version",0)
                self.check(version(db,name,v or self.latest(db,name)), user, db)
                job = uid()
                db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?)", (job,name,user,v,dump(b["input"]),period,int(time.time())+period))
                return dict(id=job)
            if action == "unschedule":
                job = one(db, "SELECT * FROM jobs WHERE name=? AND id=?",name,b["id"])
                allow(job["actor"] == user or "owner" in perms)
                db.execute("DELETE FROM jobs WHERE id=?", (job["id"],))
                return dict(ok=True)
            rid = b["id"]
            run = one(db,"SELECT * FROM runs WHERE name=? AND id=?",name,rid)
            if action == "detail":
                steps = rows(db,"SELECT * FROM steps WHERE run=? ORDER BY rowid",rid)
                for s in steps:
                    s["output"] = json.loads(s["output"]) if s["output"] else None
                for k in ("output","input","usage"):
                    run[k] = json.loads(run[k]) if run[k] else None
                del run["lease"]
                usage = run.pop("usage")
                return dict(redact(dict(run,steps=steps)),usage=usage)
            if action == "retry":
                allow(user == run["actor"] or "owner" in perms)
                require(run["status"] == "failed", "仅能续跑已明确失败的任务")
                db.execute("UPDATE runs SET status='queued' WHERE id=?", (rid,))
                return dict(ok=True)
            step = one(db, "SELECT * FROM steps WHERE run=? AND path=?",rid,b["node"])
            if action == "approve":
                require(step["kind"] == "approval" and type(b["accept"]) is bool, "无效审批")
                state = "ok" if b["accept"] else "rejected"
                if step["state"] == state:
                    return dict(ok=True)
                require(run["status"] == "waiting" and step["state"] == "waiting", "审批状态已改变")
                output = step["output"]
            else:
                require(run["status"] == step["state"] == "unknown", "请先核实外部写入")
                require(b["decision"] in ("done","absent"), "请确认写入结果")
                state = "ok" if b["decision"] == "done" else "failed"
                output = dump(b["output"]) if state == "ok" else None
            port = "out"
            if state == "ok" and step["kind"] in ("condition","branch","round"):
                port = b.get("port")
                require(isinstance(port,str) and port, "请同时核实所选输出端口")
            db.execute("UPDATE steps SET state=?,output=?,port=?,updated=?,note=? WHERE run=? AND path=?",
                       (state,output,port,time.time(),user+" / "+action+" / "+state,rid,b["node"]))
            self.transition(db,rid,"queued")
            return dict(ok=True)

    def latest(self, db, name):
        v = db.execute("SELECT max(version) FROM versions WHERE name=?", (name,)).fetchone()[0]
        require(v, "请先发布版本")
        return v

    def enqueue(self, db, name, user, b):
        key, value, requested = b["key"], dump(b["input"]), b.get("version",0)
        require(isinstance(key,str) and key.strip() and len(key)<=160 and type(requested) is int, "触发标识或版本无效")
        old = db.execute("SELECT * FROM runs WHERE name=? AND actor=? AND key=?", (name,user,key)).fetchone()
        if old:
            require(old["input"] == value and old["requested"] == requested, "同一标识参数冲突")
            return dict(id=old["id"], version=old["version"], reused=True)
        v = requested or self.latest(db,name)
        self.check(version(db,name,v), user, db)
        rid = uid()
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,'queued','{}',NULL,0,NULL,NULL)",
                   (rid,name,user,v,requested,value,key,time.time()))
        return dict(id=rid,version=v,reused=False)

    def transition(self, db, rid, fallback, error=None, result=None):
        states = {r[0] for r in db.execute("SELECT state FROM steps WHERE run=?", (rid,))}
        status = next((s for s in ("unknown","rejected","waiting") if s in states),fallback)
        db.execute("UPDATE runs SET status=?,lease=NULL,expires=0,error=?,output=? WHERE id=?",
                   (status,error if status in ("failed","unknown") else None,result,rid))

    def claim(self):
        now = time.time()
        with self.tx() as db:
            for job in rows(db,"SELECT * FROM jobs WHERE due<=?",now):
                try:
                    allow("run" in rights(db,job["name"],job["actor"]))
                    self.enqueue(db,job["name"],job["actor"],dict(key=f"timer/{job['id']}/{job['due']}",
                                 version=job["version"],input=json.loads(job["input"])))
                except (PermissionError, ValueError):
                    db.execute("UPDATE jobs SET due=NULL WHERE id=?", (job["id"],))
                    continue
                db.execute("UPDATE jobs SET due=? WHERE id=?", (int(now)+job["period"],job["id"]))
            for row in rows(db,"SELECT id FROM runs WHERE status='running' AND expires<=?",now):
                rid = row["id"]
                db.execute("""UPDATE steps SET state=CASE WHEN kind IN ('write','request')
                              OR (? AND kind IN ('python','condition','branch','round')) THEN 'unknown'
                              ELSE 'failed' END WHERE run=? AND state='running'""", (not self.team,rid))
                self.transition(db,rid,"queued","租约过期，需核对外部调用")
            db.execute("""UPDATE steps SET state='ok' WHERE state='waiting' AND kind='wait' AND due<=?
                        AND run IN (SELECT id FROM runs WHERE status='waiting')""",(now,))
            db.execute("""UPDATE runs SET status='queued' WHERE status='waiting' AND NOT EXISTS
                        (SELECT 1 FROM steps WHERE run=runs.id AND state='waiting')""")
            run = db.execute("SELECT * FROM runs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if not run:
                return None
            lease = uid()
            db.execute("UPDATE runs SET status='running', lease=?, expires=? WHERE id=?", (lease,now+LEASE,run["id"]))
            return dict(run), lease, version(db,run["name"],run["version"])

    def work(self):
        claim = self.claim()
        if not claim:
            return False
        run, lease, flow = claim
        ctx = Durable(self,run,lease,flow)
        stop = threading.Event()
        def renew():
            while not stop.wait(LEASE/3):
                with self.tx() as db:
                    if not db.execute("UPDATE runs SET expires=? WHERE id=? AND lease=? AND expires>?",
                                      (time.time()+LEASE,run["id"],lease,time.time())).rowcount:
                        return
        heartbeat = threading.Thread(target=renew, daemon=True)
        heartbeat.start()
        output, error = None, None
        try:
            self.check(flow,run["actor"])
            output = dump(runner.execute(flow,json.loads(run["input"]),ctx)["output"])
        except Exception as exc:
            error = type(exc).__name__ if self.team else str(exc)[:500] or type(exc).__name__
        finally:
            stop.set()
        with self.tx() as db:
            if ctx.live(db):
                self.transition(db,run["id"],"failed" if error else "ok",error,output)
        return True


class Durable(runner.Context):
    hosted = True

    def __init__(self, store, run, lease, flow):
        self.store, self.run, self.lease = store, run, lease
        self.rid, self.user = run["id"], run["actor"]
        self.isolated = store.team
        super().__init__(flow,lambda i: store.profile(self.user,i))

    def live(self, db):
        return db.execute("SELECT 1 FROM runs WHERE id=? AND lease=? AND expires>?",
                          (self.rid,self.lease,time.time())).fetchone()

    def update(self, db, path, state, output=None, port=None, due=None, note=None):
        require(self.live(db), "租约已过期")
        db.execute("""UPDATE steps SET state=?,updated=?,output=?,port=?,due=?,note=?
                      WHERE run=? AND path=?""", (state,time.time(),dump(output),port,due,note,self.rid,path))

    def step(self, path, kind, run, cost=None):
        with self.store.tx() as db:
            require(self.live(db), "租约已过期")
            allow("run" in rights(db,self.run["name"],self.user))
            old = db.execute("SELECT * FROM steps WHERE run=? AND path=?", (self.rid,path)).fetchone()
            if old and old["state"] == "ok":
                return json.loads(old["output"]), old["port"]
            require(not old or old["state"] == "failed", "等待恢复")
            usage = json.loads(one(db,"SELECT usage FROM runs WHERE id=?",self.rid)["usage"])
            for k,v in (cost or dict(steps=1)).items():
                usage[k] = usage.get(k,0)+v
                require(usage[k] <= self.limits[k], f"{k} 超出运行预算")
            db.execute("UPDATE runs SET usage=? WHERE id=?", (dump(usage),self.rid))
            db.execute("""INSERT INTO steps VALUES(?,?,?,'running',1,?,NULL,NULL,NULL,NULL)
                          ON CONFLICT(run,path) DO UPDATE SET state='running',attempts=attempts+1,updated=excluded.updated""",
                       (self.rid,path,kind,time.time()))
        try:
            value, port = run()
            with self.store.tx() as db:
                self.update(db,path,"ok",value,port)
            return value, port
        except Exception as exc:
            with self.store.tx() as db:
                if self.live(db):
                    current = one(db,"SELECT state FROM steps WHERE run=? AND path=?",self.rid,path)
                    if current["state"] == "running":
                        uncertain = kind in ("write","request") and not isinstance(exc,runner.InitializationError)
                        self.update(db,path,"unknown" if uncertain else "failed",
                                    note=type(exc).__name__)
            raise

    def service(self, path, node, data):
        if node["type"] == "business":
            validate, allowed, call, writes = self.store.services[node["service"]]
            allow(allowed(self.user))
            config = node.get("config", {})
            validate(config)
            def invoke():
                return call(config,data,self.rid+"/"+path), "out"
            return self.step(path+"/call","write" if writes else "read",invoke,dict(tools=1))[0]
        due = time.time()+node["seconds"] if node["type"] == "wait" else None
        with self.store.tx() as db:
            self.update(db,path,"waiting",data,"out",due,node.get("message"))
        raise ValueError("等待恢复")

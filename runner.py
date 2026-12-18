"""Portable Skillloom runtime. Only run workflows whose code you trust."""
import ast
import json
import operator
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from graphlib import TopologicalSorter
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


TIMEOUT = 30
TYPES = {"start", "end", "parallel", "condition", "branch", "llm", "skill", "python"}
HOSTED = {"wait", "approval", "business"}
NETWORK = {"http","mcp"}
TYPES.update(HOSTED | NETWORK | {"iterate", "join"})
LIMITS = dict(steps=500, models=30, tokens=65536, tools=60)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def limits(flow):
    budget = flow.get("budget", {})
    require(isinstance(budget, dict) and all(k in LIMITS and type(v) is int and 0 < v <= LIMITS[k]
            for k, v in budget.items()), f"预算需为正整数，上限 {LIMITS}")
    return {**LIMITS, **budget}


FIELD_TYPES = {"string": (str,), "integer": (int,), "number": (float,int), "boolean": (bool,),
               "object": (dict,), "array": (list,)}
OPS = {"eq": operator.eq, "ne": operator.ne, "gt": operator.gt, "gte": operator.ge,
       "lt": operator.lt, "lte": operator.le, "contains": operator.contains,
       "notContains": lambda x,y: y not in x, "startsWith": str.startswith, "endsWith": str.endswith}


def validate_fields(fields):
    require(isinstance(fields,dict), "字段声明需要 JSON 对象")
    for key, spec in fields.items():
        require(re.fullmatch(r"[\w-]+",key) and isinstance(spec,dict)
                and spec.keys() <= {"type","default","required"} and spec.get("type") in FIELD_TYPES
                and type(spec.get("required",False)) is bool, f"字段声明无效 {key}")
        if "default" in spec:
            require(type(spec["default"]) in FIELD_TYPES[spec["type"]], f"{key} 默认值类型错误")


def typed(data, fields):
    if not fields:
        return data
    require(isinstance(data,dict), "需要对象，字段包括 " + ", ".join(fields))
    result = dict(data)
    for k, spec in fields.items():
        if k not in result and "default" in spec:
            result[k] = spec["default"]
        require(k in result or not spec.get("required"), f"请补充必填字段 {k}")
        if k in result:
            require(type(result[k]) in FIELD_TYPES[spec["type"]], f"{k} 需要 {spec['type']}")
    return result


def lookup(data, path):
    for key in [] if path == "$" else path.split("."):
        if isinstance(data, list) and key.isdigit() and int(key) < len(data):
            data = data[int(key)]
        elif isinstance(data,dict) and key in data:
            data = data[key]
        else:
            raise ValueError(f"缺少字段 {path}")
    return data


def validate_rules(node, count):
    rules = node["rules"]
    require("expression" not in node and isinstance(rules,list) and len(rules)==count,
            f"{node['id']}: 需要 {count} 组可视化条件，不能混用表达式")
    for rule in rules:
        require(rule["mode"] in ("all","any") and isinstance(rule["tests"],list)
                and 1 <= len(rule["tests"]) <= 32, "请配置且 / 或条件")
        for t in rule["tests"]:
            require(t["op"] in OPS and "value" in t and re.fullmatch(r"\$|[\w-]+(?:\.[\w-]+)*",t["field"]),
                    f"{node['id']}: 请检查字段、运算符和值")


def matches(rule, data):
    def test(t):
        x = lookup(data,t["field"])
        try:
            return OPS[t["op"]](x,t["value"])
        except TypeError as exc:
            raise ValueError(f"{t['field']} 的值不适用于 {t['op']}") from exc
    check = all if rule["mode"] == "all" else any
    return check(test(t) for t in rule["tests"])


def validate(flow, depth=0, hosted=False, debug_inputs=None):
    require(depth <= 4 and isinstance(flow, dict), "Invalid or deeply nested workflow")
    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", flow.get("name", ""))
            and len(flow["name"]) <= 64, "Skill 名称请使用小写英文、数字和连字符，最长 64 位")
    desc = flow.get("description", "")
    require(isinstance(desc, str) and desc.strip() and len(desc) <= 1024
            and not set("<>") & set(desc), "请填写 Skill 描述，最多 1024 字，不含尖括号")
    limits(flow)
    nodes = flow["nodes"]
    require(2 <= len(nodes) <= 100, "每个流程需要 2 到 100 个节点")
    ids = {n["id"] for n in nodes}
    require(len(ids) == len(nodes) and all(re.fullmatch(r"[A-Za-z][\w-]{0,63}", i) for i in ids),
            "节点 ID 无效或重复")
    for kind in ("start", "end"):
        require(sum(n["type"] == kind for n in nodes) == 1, f"需要恰好一个 {kind} 节点")
    incoming, outgoing = defaultdict(list), defaultdict(list)
    seen, targets = set(), defaultdict(set)
    for e in flow["edges"]:
        a, b = e["source"], e["target"]
        edge = a, b, e["port"]
        require(a in ids and b in ids and edge not in seen, "连线重复或指向不存在的节点")
        seen.add(edge)
        mapping = e.get("mapping", {})
        validate_fields(e.get("fields",{}))
        require(isinstance(mapping, dict), "映射必须是对象")
        if mapping:
            require(e.get("fields",{}).keys() <= mapping.keys(), f"{b}: 声明了未映射的目标字段")
        for dest, src in mapping.items():
            require(re.fullmatch(r"[\w-]+", dest) and isinstance(src, str)
                    and (src == "$" or re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", src)), f"{a}: 映射格式错误")
            require(dest not in targets[b], f"{b}: 重复目标字段 {dest}")
            targets[b].add(dest)
        incoming[b].append(e)
        outgoing[a].append(e)
    sorter = TopologicalSorter()
    for n in nodes:
        i, kind = n["id"], n["type"]
        require(kind in TYPES, f"{i}: 未知节点类型")
        if kind in NETWORK:
            network_options(n)
        if "fields" in n:
            require(kind in ("start","end","join","llm"), f"{i}: 此节点不支持字段声明")
            validate_fields(n["fields"])
        if kind == "join":
            require(len({e["source"] for e in incoming[i]}) >= 2, f"{i}: 汇合至少需要两个来源")
        if "rules" in n:
            require(kind in ("condition","branch"), f"{i}: 此节点不支持分支条件")
        require(kind == "llm" or "tools" not in n, "仅 LLM 节点可以绑定工具")
        require(hosted or kind not in HOSTED, f"{i}: 此节点需要在工作区发布运行，不能独立导出")
        require(not ({"apiKey","api_key","secret","base","baseUrl","authorization"} & n.keys()),
                "请通过模型设置管理接口和密钥")
        if targets[i]:
            require(all(e.get("mapping") for e in incoming[i]), f"{i}: 汇合时请为所有输入连线指定映射")
        require(bool(incoming[i]) == (kind != "start"), f"{i}: 请检查输入连线")
        sorter.add(i, *(e["source"] for e in incoming[i]))
        ports = [e["port"] for e in outgoing[i]]
        expected = [] if kind == "end" else ["out"]
        if kind == "parallel":
            require(len({e["target"] for e in outgoing[i]}) >= 2, f"{i}: 并行节点至少连接两个目标")
            expected *= len(ports)
        if kind in ("condition", "branch"):
            if "rules" in n:
                validate_rules(n,1 if kind=="condition" else len(n["cases"]))
            else:
                compile(n.get("expression", ""), i, "eval")
            expected = ["true", "false"]
            if kind == "branch":
                cases = n.get("cases", [])
                expected = [*cases, "default"]
                require(cases and all(isinstance(v, str) and v.strip() for v in cases)
                        and len(set(expected)) == len(expected), f"{i}: 分支值不能为空、重复或使用 default")
        require(sorted(ports) == sorted(expected), f"{i}: 请检查输出连线，需要 {expected}")
        if kind in ("python", "iterate"):
            require(n.get("code", "").strip(), f"{i}: 缺少脚本")
            compile(n["code"], i, "exec")
        if kind == "iterate":
            require(type(n["rounds"]) is int and 1 <= n["rounds"] <= 100, "轮次上限为 1 到 100")
            compile(n["until"], i, "eval")
        if kind in ("condition","branch","python","iterate") and "rules" not in n:
            upstream = {e["source"] for e in incoming[i]} if debug_inputs is None else set(debug_inputs)
            if kind == "iterate":
                upstream.add("round")
            fields = {"condition":["expression"],"branch":["expression"],"python":["code"],"iterate":["code","until"]}
            for key in fields[kind]:
                for ref in ast.walk(ast.parse(n[key])):
                    if (isinstance(ref,ast.Subscript) and isinstance(ref.ctx,ast.Load)
                            and isinstance(ref.value,ast.Name) and ref.value.id == "inputs"
                            and isinstance(ref.slice,ast.Constant) and isinstance(ref.slice.value,str)):
                        require(ref.slice.value in upstream, f"{i}: 不存在上游 {ref.slice.value}")
        if kind == "wait":
            require(type(n["seconds"]) is int and 1 <= n["seconds"] <= 2592000, "等待 1 到 2592000 秒")
        if kind == "approval":
            require(n["message"].strip(), "请填写审批事项")
        if kind == "llm" or (kind == "skill" and "instructions" in n):
            require(re.fullmatch("[a-z0-9]{0,32}", n.get("profile", "")), "模型配置 ID 无效")
            require(0 <= n.get("temperature", 1) <= 2 and type(n.get("maxTokens", 1)) is int
                    and 1 <= n.get("maxTokens", 1) <= 65536, "请检查温度和最大输出")
        if kind == "llm":
            require(n.get("model", "").strip() and n.get("prompt", "").strip(), f"{i}: 缺少模型或提示词")
            tools = n.get("tools", [])
            require(len(tools) <= 8 and len({t["name"] for t in tools}) == len(tools), "最多绑定 8 个不同技能")
            for tool in tools:
                validate(tool, depth + 1, hosted)
        if kind == "skill":
            if "instructions" in n:
                require("workflow" not in n and n["instructions"].strip() and n.get("model", "").strip(),
                        f"{i}: 指令型 Skill 需要模型和 SKILL.md")
            else:
                require("workflow" in n, f"{i}: 请导入 Skill")
                validate(n["workflow"], depth + 1, hosted)
    sorter.prepare()
    return sorter, incoming


# Run in a separate interpreter for timeout enforcement, not as a security sandbox.
CHILD = """
import contextlib, json, sys
data, inputs, code, expression, isolated = json.load(sys.stdin)
if isolated:
    import ctypes, resource, math, re, datetime, statistics, socket, hashlib
    resource.setrlimit(resource.RLIMIT_CPU, (10,10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1048576,1048576))
    if sys.platform != "darwin":
        raise RuntimeError("No hosted sandbox on this platform")
    error = ctypes.c_char_p()
    if ctypes.CDLL("/usr/lib/libsandbox.dylib").sandbox_init(b"(version 1)(deny default)", 0, ctypes.byref(error)):
        raise RuntimeError("Sandbox initialization failed")
scope = {"data": data, "inputs": inputs}
with contextlib.redirect_stdout(sys.stderr):
    if expression:
        result = eval(code, scope)
    else:
        exec(code, scope)
        if "result" not in scope:
            raise ValueError("Set result to a JSON value")
        result = scope["result"]
json.dump(result, sys.stdout, allow_nan=False)
"""


def script(data, inputs, node, isolated=False):
    expression = node["type"] != "python"
    code = node["expression" if expression else "code"]
    payload = json.dumps([data, inputs, code, expression, isolated], allow_nan=False)
    with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        proc = subprocess.Popen(
            [sys.executable, "-I", *(["-SB"] if isolated else []), "-X", "utf8", "-c", CHILD], cwd=cwd,
            stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
            start_new_session=True, env={} if isolated else {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ})
        try:
            proc.communicate(payload.encode(), timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            raise ValueError(f"Python timeout ({TIMEOUT}s)") from None
        stdout.seek(0)
        stderr.seek(0)
        out, err = stdout.read(), stderr.read()
    require(proc.returncode == 0, err.decode(errors="replace")[-1200:])
    return json.loads(out)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


MAX_RESPONSE = 4 * 1024 * 1024
PRIVATE_KEY = re.compile(r"authorization|cookie|password|token|secret|api[-_]?key|credential",re.I)


def network_options(node, discover=False):
    url = node.get("url","")
    require(isinstance(url,str) and re.fullmatch(r"[!-~]+",url) and not any(c in url for c in "\\?#{}"),
            "请填写固定 HTTP(S) 地址，查询参数请单独填写")
    parts = urlsplit(url)
    require(parts.scheme in ("https","http") and parts.hostname and parts.username is None
            and parts.port != 0, "地址无效或含凭据")
    timeout = node.get("timeout",30)
    require(type(timeout) is int and 1<=timeout<=60, "超时应为 1 到 60 秒")
    require(re.fullmatch(r"[\w.-]{0,64}",node.get("connection","")), "连接名称无效")
    if discover:
        require(node["type"]=="mcp","请选择 MCP 节点")
        return {}
    def parse(key, default):
        value = node.get(key, "")
        if not isinstance(value,str):
            return value
        if not value.strip():
            return default
        try:
            return json.loads(value)
        except ValueError as exc:
            raise ValueError(f"{key} 需要合法 JSON") from exc
    if node["type"]=="mcp":
        require(re.fullmatch(r"[\w.-]{1,128}",node.get("tool","")), "请填写 MCP 工具名")
        args = parse("arguments","{{data}}")
        require(isinstance(args,dict) or args=="{{data}}", "MCP 参数需要 JSON 对象")
        return dict(arguments=args)
    method = node.get("method","GET")
    require(method in ("GET","POST","PUT","PATCH","DELETE","HEAD"),"HTTP 方法无效")
    query, headers = parse("query",{}), parse("headers",{})
    require(isinstance(query,dict) and isinstance(headers,dict), "查询参数和请求头需要 JSON 对象")
    require(not any(PRIVATE_KEY.search(k) for k in [*query,*headers]),"凭据请通过命名连接配置")
    if node.get("connection"):
        require(all(k.lower() in ("accept","accept-language","x-request-id") for k in headers),
                "命名连接的请求头仅允许 Accept、Accept-Language 和 X-Request-Id")
    for k in headers:
        require(re.fullmatch(r"[a-zA-Z0-9-]+",k) and k.lower() not in
                {"host","connection","content-length","transfer-encoding","content-type","upgrade",
                 "origin","x-skillloom","expect","te","trailer"} and not k.lower().startswith("proxy-"),
                "不允许覆盖该请求头")
    opts = dict(query=query,headers=headers)
    if method not in ("GET","HEAD"):
        opts["body"] = parse("body","{{data}}")
    else:
        require(node.get("body","")=="","GET 和 HEAD 不支持请求体")
    return opts


def connection(node, user=None, team=False, discover=False):
    alias = node.get("connection")
    if not alias and not team:
        return {}
    configs = json.loads(os.environ.get("SKILLLOOM_CONNECTIONS","{}"))
    cfg = configs.get(alias) if alias else None
    mcp = node["type"]=="mcp"
    allowed = cfg.get("tools" if mcp else "methods") if isinstance(cfg,dict) else None
    operation = node.get("tool") if mcp else node.get("method","GET")
    if (not isinstance(allowed,list) or not allowed or cfg.get("type")!=node["type"]
            or cfg.get("url")!=node["url"] or (not discover and operation not in allowed)
            or (team and (not isinstance(cfg.get("users"),list) or user not in cfg["users"]))):
        raise PermissionError("连接未配置或无权使用该地址、方法或工具")
    parts = urlsplit(node["url"])
    require(parts.scheme=="https" or parts.hostname in ("localhost","127.0.0.1","::1"),
            "命名连接仅允许 HTTPS 或本机 HTTP")
    return cfg


def bind(value, data):
    if isinstance(value,dict):
        return {k:bind(v,data) for k,v in value.items()}
    if isinstance(value,list):
        return [bind(v,data) for v in value]
    if isinstance(value,str):
        match = re.fullmatch(r"\{\{data(?:\.([^{}]+))?\}\}",value)
        if match:
            return lookup(data,match[1] or "$")
    return value


def send_request(url, method, headers, timeout, payload=None):
    req = Request(url,payload,headers,method=method)
    try:
        return build_opener(NoRedirect).open(req,timeout=timeout)
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"HTTP {exc.code}") from None
    except OSError as exc:
        raise ValueError("请求失败或超时 · "+type(exc).__name__) from None


def read_body(response):
    data = response.read(MAX_RESPONSE+1)
    require(len(data)<=MAX_RESPONSE,"响应超过 4 MiB")
    return data


def http_call(node, opts, cfg):
    url, method = node["url"], node.get("method","GET")
    if opts["query"]:
        url += "?"+urlencode(opts["query"],doseq=True)
    headers = opts["headers"]
    require(all(isinstance(v,str) and re.fullmatch(r"[ -~]*",v) for v in headers.values()),
            "请求头值须为单行 ASCII 字符串")
    if cfg.get("token"):
        headers["Authorization"] = "Bearer "+cfg["token"]
    payload = None
    if "body" in opts:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(opts["body"],allow_nan=False).encode()
    def call():
        with send_request(url,method,headers,node.get("timeout",30),payload) as response:
            raw = read_body(response)
            mime = response.headers.get_content_type()
            if not raw:
                body = None
            elif mime=="application/json" or mime.endswith("+json"):
                body = json.loads(raw)
            elif "Content-Type" not in response.headers:
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = raw.decode()
            else:
                body = raw.decode(response.headers.get_content_charset() or "utf-8")
            return dict(status=response.status,body=body)
    return call


class InitializationError(ValueError):
    """No tool call has been sent. Safe to retry."""


def rpc_reply(response, ident):
    if response.headers.get_content_type()=="text/event-stream":
        remaining, lines = MAX_RESPONSE, []
        while True:
            raw = response.readline(remaining+1)
            remaining -= len(raw)
            require(remaining>=0,"MCP 响应超过 4 MiB")
            require(raw,"MCP 事件流缺少响应")
            line = raw.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                lines.append(line[5:].lstrip())
            if not line and lines:
                reply = json.loads(b"\n".join(lines))
                lines = []
                if reply.get("id")==ident and "method" not in reply:
                    break
    else:
        reply = json.loads(read_body(response))
    require(reply.get("jsonrpc")=="2.0" and reply.get("id")==ident,"MCP 响应编号或协议错误")
    require("error" not in reply,"MCP 请求失败 · "+str(reply.get("error",{}).get("code","")))
    require(isinstance(reply.get("result"),dict),"MCP 返回结果无效")
    return reply["result"]


def mcp_call(node, cfg, args=None):
    versions = ("2025-11-25","2025-06-18","2025-03-26")
    headers = {"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
    if cfg.get("token"):
        headers["Authorization"] = "Bearer "+cfg["token"]
    timeout = node.get("timeout",30)
    ident = 0

    def rpc(method, params=None):
        nonlocal ident
        msg = dict(jsonrpc="2.0",method=method)
        if params is not None:
            msg["params"] = params
        if method!="notifications/initialized":
            ident += 1
            msg["id"] = ident
        payload = json.dumps(msg,allow_nan=False).encode()
        with send_request(node["url"],"POST",headers,timeout,payload) as response:
            if "id" not in msg:
                require(response.status==202,"MCP 初始化通知未被接受")
                return
            session = response.headers.get("Mcp-Session-Id")
            if method=="initialize" and session:
                require(re.fullmatch(r"[!-~]+",session),"无效 MCP 会话")
                headers["Mcp-Session-Id"] = session
            return rpc_reply(response,ident)

    try:
        try:
            init = rpc("initialize",dict(protocolVersion=versions[0],capabilities={},
                                         clientInfo=dict(name="SkillLoom",version="1.0")))
            require(init.get("protocolVersion") in versions,"MCP 协议版本不兼容")
            require("tools" in init.get("capabilities",{}),"MCP 服务未声明工具能力")
            headers["MCP-Protocol-Version"] = init["protocolVersion"]
            rpc("notifications/initialized")
        except Exception as exc:
            raise InitializationError(f"MCP 初始化失败 · {exc}") from exc
        if args is not None:
            result = rpc("tools/call",dict(name=node["tool"],arguments=args))
            require(not result.get("isError"),"MCP 工具执行失败")
            require("structuredContent" in result or isinstance(result.get("content"),list),"MCP 工具缺少结果")
            return result.get("structuredContent",result.get("content"))
        tools, params = [], {}
        for _ in range(10):
            batch = rpc("tools/list",params)
            for tool in batch["tools"]:
                name = tool["name"]
                if not cfg or name in cfg["tools"]:
                    tools.append(dict(name=name,description=tool.get("description",""),
                                      inputSchema=tool.get("inputSchema",{})))
            if not batch.get("nextCursor"):
                return tools
            params = dict(cursor=batch["nextCursor"])
        raise ValueError("MCP 工具列表超过 10 页")
    finally:
        if "Mcp-Session-Id" in headers:
            try:
                send_request(node["url"],"DELETE",headers,min(timeout,3)).close()
            except (ValueError,OSError):
                # Session termination is optional and must not replay a completed tool.
                pass


def local_codex(config):
    return config.get("longProposal") is True and config["model"]=="codex-local" and bool(re.fullmatch(
        r"http://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/v1",config["base"]))


def chat(node, data, config=None, messages=None, *, proposal=False):
    if config is None:
        prefix = "SKILLLOOM_" + (node["profile"].upper()+"_" if node.get("profile") else "")
        base, key = os.getenv(prefix+"BASE_URL"), os.getenv(prefix+"API_KEY", "")
        require(base or (key and not node.get("profile")), "请设置 "+prefix+"BASE_URL 和对应 API_KEY")
        base = base or "https://api.openai.com/v1"
    else:
        base, key = config["base"], config["secret"]
    if messages is None:
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        if node["type"] == "skill":
            messages = [{"role": "system", "content": node["instructions"]},
                        {"role": "user", "content": text}]
        else:
            messages = [{"role": "user", "content": node["prompt"].replace("{{data}}", text)}]
    body = {"model": node["model"], "messages": messages}
    if "responseFormat" in node:
        body["response_format"] = node["responseFormat"]
    if "temperature" in node:
        body["temperature"] = node["temperature"]
    if "maxTokens" in node:
        body["max_tokens"] = node["maxTokens"]
    if node.get("tools"):
        body["tools"] = [dict(type="function", function=dict(name=t["name"], description=t["description"],
                         parameters=dict(type="object", properties=dict(data={}), required=["data"])))
                         for t in node["tools"]]
    headers = {"Content-Type": "application/json"}
    local = config is not None and local_codex(config) and node["model"]==config["model"]
    if proposal and local:
        headers["X-Skillloom-Purpose"] = "skill-proposal"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
    opener = build_opener(NoRedirect, ProxyHandler({})) if local else build_opener(NoRedirect)
    with opener.open(req, timeout=315 if proposal and local else 60) as response:
        message = json.loads(response.read(4194304))["choices"][0]["message"]
    if node.get("tools"):
        return message
    content = message["content"]
    require(isinstance(content, str), "Expected a text response")
    return content


class Context:
    hosted = isolated = False
    user = None

    def __init__(self, flow, profile=None):
        self.limits = limits(flow)
        self.profile = profile
        self.usage = defaultdict(int)
        self.lock = threading.Lock()
        self.events = []

    def step(self, path, kind, run, cost=None):
        cost = cost or {"steps": 1}
        with self.lock:
            for key, value in cost.items():
                require(self.usage[key]+value <= self.limits[key], f"{key} 超出运行预算")
            for key, value in cost.items():
                self.usage[key] += value
        result = run()
        if "/" in path:
            self.events.append(dict(id=path, type=kind))
        return result


def model(node, data, ctx, path):
    config = ctx.profile(node["profile"]) if node.get("profile") and ctx.profile else None
    tools = {t["name"]: t for t in node.get("tools", [])}
    messages = None
    if tools:
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        messages = [dict(role="user", content=node["prompt"].replace("{{data}}", text))]
    for index in range(8):
        request = dict(node, maxTokens=node.get("maxTokens", 2048))
        response, _ = ctx.step(f"{path}/model{index}", "request",
                               lambda: (chat(request, data, config, messages), "out"),
                               dict(models=1, tokens=request["maxTokens"]))
        if not tools:
            return response
        if not response.get("tool_calls"):
            require(isinstance(response.get("content"), str), "模型未返回文本")
            return response["content"]
        messages.append(response)
        for j, call in enumerate(response["tool_calls"]):
            name = call["function"]["name"]
            require(name in tools, "模型请求了未授权的技能")
            arg = json.loads(call["function"]["arguments"])["data"]
            key = f"{path}/tool{index}-{j}-{name}"
            output, _ = ctx.step(key, "tool", lambda: (execute(tools[name], arg, ctx, key+"/")["output"], "out"),
                                 dict(tools=1))
            messages.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(output, ensure_ascii=False)))
    raise ValueError("模型调用达到 8 轮上限")


def evaluate(node, data, inputs, ctx, path):
    kind = node["type"]
    if kind in NETWORK:
        opts = bind(network_options(node),data)
        cfg = connection(node,ctx.user,ctx.isolated)
        if kind=="mcp":
            require(isinstance(opts["arguments"],dict),"MCP 参数需要 JSON 对象")
            def call():
                return mcp_call(node,cfg,opts["arguments"])
            effect = "write"
        else:
            call = http_call(node,opts,cfg)
            effect = "read" if node.get("method","GET") in ("GET","HEAD") else "write"
        return ctx.step(path+"/call",effect,lambda: (call(),"out"),dict(tools=1))
    if kind in ("start","end","join"):
        return typed(data,node.get("fields")), "out"
    if "rules" in node:
        for k, rule in enumerate(node["rules"]):
            if matches(rule,data):
                return data, "true" if kind == "condition" else node["cases"][k]
        return data, "false" if kind == "condition" else "default"
    if kind == "python":
        return script(data, inputs, node, ctx.isolated), "out"
    if kind == "iterate":
        for j in range(1, node["rounds"]+1):
            args = dict(inputs, round=j)
            def iteration():
                value = script(data, args, dict(type="python", code=node["code"]), ctx.isolated)
                stop = script(value, args, dict(type="condition", expression=node["until"]), ctx.isolated)
                return value, "stop" if stop else "more"
            data, port = ctx.step(f"{path}/round{j}", "round", iteration)
            if port == "stop":
                return data, "out"
        raise ValueError("达到轮次上限，停止条件仍未满足")
    if kind == "condition":
        return data, "true" if script(data, inputs, node, ctx.isolated) else "false"
    if kind == "branch":
        key = str(script(data, inputs, node, ctx.isolated))
        return data, key if key in node["cases"] else "default"
    if kind == "llm" or (kind == "skill" and "instructions" in node):
        answer = model(node, data, ctx, path)
        if node.get("fields"):
            answer = typed(json.loads(answer),node["fields"])
        return answer, "out"
    if kind == "skill":
        return execute(node["workflow"], data, ctx, path+"/")["output"], "out"
    if kind in HOSTED:
        return ctx.service(path, node, data), "out"
    return data, "out"


def mapped(edges, inputs):
    if not edges[0].get("mapping"):
        values = {e["source"]:typed(inputs[e["source"]],e.get("fields")) for e in edges}
        return next(iter(values.values())) if len(values) == 1 else values
    obj = {}
    for edge in edges:
        try:
            part = {}
            for dest,src in edge["mapping"].items():
                try:
                    part[dest] = lookup(inputs[edge["source"]],src)
                except ValueError:
                    if "default" not in edge.get("fields",{}).get(dest,{}):
                        raise
            require(not obj.keys() & part.keys(), "映射字段冲突")
            obj.update(typed(part,edge.get("fields")))
        except ValueError as exc:
            raise ValueError(f"{edge['source']}: {exc}") from exc
    return obj


def execute(flow, value, ctx=None, prefix=""):
    ctx = ctx or Context(flow)
    sorter, incoming = validate(flow, hosted=ctx.hosted)
    nodes = {n["id"]: n for n in flow["nodes"]}
    results, ports, running, trace = {}, {}, {}, []
    origin = time.monotonic()

    def elapsed():
        return round((time.monotonic() - origin) * 1000, 2)

    def run(node, edges, inputs):
        start = elapsed()
        path = prefix + node["id"]
        try:
            def process():
                data = value if not inputs else mapped(edges, inputs)
                return evaluate(node, data, inputs, ctx, path)
            output, port = ctx.step(path, node["type"], process)
            return output, port, start, elapsed()
        except Exception as exc:
            raise ValueError(f"{node['id']}: {exc}") from exc

    with ThreadPoolExecutor(max_workers=8) as pool:
        while sorter.is_active():
            for i in sorter.get_ready():
                edges = [e for e in incoming[i] if ports.get(e["source"]) == e["port"]]
                inputs = {e["source"]: results[e["source"]] for e in edges}
                if not inputs and incoming[i]:
                    if ctx.hosted:
                        ctx.step(prefix+i, "skipped", lambda: (None, None), {"steps": 0})
                    trace.append(dict(id=i, status="skipped"))
                    sorter.done(i)
                else:
                    running[pool.submit(run, nodes[i], edges, inputs)] = i
            if running:
                for future in wait(running, return_when=FIRST_COMPLETED).done:
                    i = running.pop(future)
                    results[i], ports[i], start, end = future.result()
                    trace.append(dict(id=i, status="ok", output=results[i], port=ports[i],
                                      start=start, end=end))
                    sorter.done(i)
    last = next(i for i, n in nodes.items() if n["type"] == "end")
    require(last in results, "未到达结束节点")
    return dict(output=results[last], trace=trace, duration=elapsed(), events=ctx.events, usage=dict(ctx.usage))


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "workflow.json"
    try:
        workflow = json.loads(path.read_text(encoding="utf-8"))
        print(json.dumps(execute(workflow, json.load(sys.stdin))["output"], allow_nan=False))
    except Exception as error:
        sys.exit(str(error))

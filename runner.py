"""Portable Skillloom runtime. Only run workflows whose code you trust."""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from graphlib import TopologicalSorter
from pathlib import Path
from urllib.request import Request, urlopen


TIMEOUT = 30
TYPES = {"start", "end", "parallel", "condition", "branch", "llm", "skill", "python"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(flow, depth=0):
    require(depth <= 4 and isinstance(flow, dict), "Invalid or deeply nested workflow")
    require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", flow.get("name", ""))
            and len(flow["name"]) <= 64, "Skill 名称请使用小写英文、数字和连字符，最长 64 位")
    desc = flow.get("description", "")
    require(isinstance(desc, str) and desc.strip() and len(desc) <= 1024
            and not set("<>") & set(desc), "请填写 Skill 描述，最多 1024 字，不含尖括号")
    nodes = flow["nodes"]
    require(2 <= len(nodes) <= 100, "每个流程需要 2 到 100 个节点")
    ids = {n["id"] for n in nodes}
    require(len(ids) == len(nodes) and all(re.fullmatch(r"[A-Za-z][\w-]{0,63}", i) for i in ids),
            "节点 ID 无效或重复")
    for kind in ("start", "end"):
        require(sum(n["type"] == kind for n in nodes) == 1, f"需要恰好一个 {kind} 节点")
    incoming, outgoing = defaultdict(list), defaultdict(list)
    for e in flow["edges"]:
        a, b = e["source"], e["target"]
        require(a in ids and b in ids and e not in incoming[b], "连线重复或指向不存在的节点")
        incoming[b].append(e)
        outgoing[a].append(e)
    sorter = TopologicalSorter()
    for n in nodes:
        i, kind = n["id"], n["type"]
        require(kind in TYPES, f"{i}: 未知节点类型")
        require(bool(incoming[i]) == (kind != "start"), f"{i}: 请检查输入连线")
        sorter.add(i, *(e["source"] for e in incoming[i]))
        ports = [e["port"] for e in outgoing[i]]
        expected = [] if kind == "end" else ["out"]
        if kind == "parallel":
            require(len({e["target"] for e in outgoing[i]}) >= 2, f"{i}: 并行节点至少连接两个目标")
            expected *= len(ports)
        if kind in ("condition", "branch"):
            compile(n.get("expression", ""), i, "eval")
            expected = ["true", "false"]
            if kind == "branch":
                cases = n.get("cases", [])
                expected = [*cases, "default"]
                require(cases and all(isinstance(v, str) and v.strip() for v in cases)
                        and len(set(expected)) == len(expected), f"{i}: 分支值不能为空、重复或使用 default")
        require(sorted(ports) == sorted(expected), f"{i}: 请检查输出连线，需要 {expected}")
        if kind == "python":
            require(n.get("code", "").strip(), f"{i}: 缺少脚本")
            compile(n["code"], i, "exec")
        if kind == "llm":
            require(n.get("model", "").strip() and n.get("prompt", "").strip(), f"{i}: 缺少模型或提示词")
        if kind == "skill":
            if "instructions" in n:
                require("workflow" not in n and n["instructions"].strip() and n.get("model", "").strip(),
                        f"{i}: 指令型 Skill 需要模型和 SKILL.md")
            else:
                require("workflow" in n, f"{i}: 请导入 Skill")
                validate(n["workflow"], depth + 1)
    sorter.prepare()
    return sorter, incoming


# Run in a separate interpreter for timeout enforcement, not as a security sandbox.
CHILD = """
import contextlib, json, sys
data, inputs, code, expression = json.load(sys.stdin)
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


def script(data, inputs, node):
    expression = node["type"] != "python"
    code = node["expression" if expression else "code"]
    payload = json.dumps([data, inputs, code, expression], allow_nan=False)
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "-c", CHILD], cwd=cwd,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, env={k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ})
        try:
            out, err = proc.communicate(payload.encode(), timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            raise ValueError(f"Python timeout ({TIMEOUT}s)") from None
    require(proc.returncode == 0, err.decode(errors="replace")[-1200:])
    return json.loads(out)


def chat(node, data):
    base = os.getenv("SKILLLOOM_BASE_URL", "https://api.openai.com/v1")
    key = os.getenv("SKILLLOOM_API_KEY", "")
    require(key or os.getenv("SKILLLOOM_BASE_URL"), "请设置 SKILLLOOM_API_KEY 或本地 SKILLLOOM_BASE_URL")
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    if node["type"] == "skill":
        messages = [{"role": "system", "content": node["instructions"]},
                    {"role": "user", "content": text}]
    else:
        messages = [{"role": "user", "content": node["prompt"].replace("{{data}}", text)}]
    body = {"model": node["model"], "messages": messages}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
    with urlopen(req, timeout=60) as response:
        content = json.load(response)["choices"][0]["message"]["content"]
    require(isinstance(content, str), "Expected a text response")
    return content


def evaluate(node, data, inputs):
    kind = node["type"]
    if kind == "python":
        return script(data, inputs, node), "out"
    if kind == "condition":
        return data, "true" if script(data, inputs, node) else "false"
    if kind == "branch":
        key = str(script(data, inputs, node))
        return data, key if key in node["cases"] else "default"
    if kind == "llm" or (kind == "skill" and "instructions" in node):
        return chat(node, data), "out"
    if kind == "skill":
        return execute(node["workflow"], data)["output"], "out"
    return data, "out"


def execute(flow, value):
    sorter, incoming = validate(flow)
    nodes = {n["id"]: n for n in flow["nodes"]}
    results, ports, running, trace = {}, {}, {}, []
    origin = time.monotonic()

    def elapsed():
        return round((time.monotonic() - origin) * 1000, 2)

    def run(node, inputs):
        start = elapsed()
        data = value if not inputs else next(iter(inputs.values())) if len(inputs) == 1 else inputs
        try:
            output, port = evaluate(node, data, inputs)
            return output, port, start, elapsed()
        except Exception as exc:
            raise ValueError(f"{node['id']}: {exc}") from exc

    with ThreadPoolExecutor(max_workers=8) as pool:
        while sorter.is_active():
            for i in sorter.get_ready():
                inputs = {e["source"]: results[e["source"]] for e in incoming[i]
                          if ports.get(e["source"]) == e["port"]}
                if not inputs and incoming[i]:
                    trace.append(dict(id=i, status="skipped"))
                    sorter.done(i)
                else:
                    running[pool.submit(run, nodes[i], inputs)] = i
            if running:
                for future in wait(running, return_when=FIRST_COMPLETED).done:
                    i = running.pop(future)
                    results[i], ports[i], start, end = future.result()
                    trace.append(dict(id=i, status="ok", output=results[i], port=ports[i],
                                      start=start, end=end))
                    sorter.done(i)
    last = next(i for i, n in nodes.items() if n["type"] == "end")
    require(last in results, "未到达结束节点")
    return dict(output=results[last], trace=trace, duration=elapsed())


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "workflow.json"
    try:
        workflow = json.loads(path.read_text(encoding="utf-8"))
        print(json.dumps(execute(workflow, json.load(sys.stdin))["output"], allow_nan=False))
    except Exception as error:
        sys.exit(str(error))

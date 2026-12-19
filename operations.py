"""Read-only operations explicitly installed by the Studio operator."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import runner
from proposal import command_key
from runner import require


def _register_download(store,name,spec):
    require(set(spec)=={"type","hosts","users"},"下载服务仅接受受信域名和授权用户")
    hosts=spec["hosts"]
    domain=r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
    require(isinstance(hosts,list) and hosts and all(
        isinstance(h,str) and len(h)<=253 and re.fullmatch(domain,h,re.ASCII|re.I) for h in hosts),
        "请列出允许下载轨迹的完整域名")
    trusted={h.lower() for h in hosts}
    users=frozenset(spec["users"])

    def validate(config):
        require(config=={},"下载来源由服务端固定")

    def call(config,data,key):
        validate(config)
        url=data.get("TraceFileDownloadUrl") if isinstance(data,dict) else None
        require(isinstance(url,str) and len(url)<=8192 and re.fullmatch(r"[!-~]+",url)
                and "\\" not in url and "#" not in url,"请提供有效的 TraceFileDownloadUrl")
        parts=urlsplit(url)
        require(parts.scheme=="https" and parts.netloc.lower() in trusted and parts.path.startswith("/"),
                "轨迹地址不在已授权的 HTTPS 来源中")
        # The shared HTTP client rejects redirects and bounds the response to 4 MiB.
        with runner.send_request(url,"GET",{"Accept":"application/json"},15) as response:
            body=runner.read_body(response)
        try:
            trace=json.loads(body.decode("utf-8"))
            json.dumps(trace,allow_nan=False)
        except (ValueError,RecursionError):
            raise ValueError("下载内容不是有效的轨迹 JSON") from None
        require(isinstance(trace,(dict,list)),"下载的轨迹必须是 JSON 对象或数组")
        return {"trace":trace}

    store.register(name,validate,lambda user:user in users,call,command="TraceFileDownloadUrl")
    store.service_inputs[name]={"TraceFileDownloadUrl":("string",)}


def register(store,root,name,spec):
    require(isinstance(spec,dict),"操作配置无效")
    users=spec.get("users")
    require(isinstance(users,list) and users and all(isinstance(u,str) and u for u in users),
            "请明确列出允许调用的工作区用户")
    if spec.get("type")=="trace_download":
        return _register_download(store,name,spec)
    require(set(spec)<={"command","users","stdin"},"操作配置无效")
    stdin=spec.get("stdin")
    require(stdin is None or isinstance(stdin,str) and stdin,"请指定标准输入对应的数组字段")
    command=spec.get("command")
    require(isinstance(command,str) and command.strip(),"操作缺少固定命令")
    filename,*args=shlex.split(command_key(command))
    if args[:2]==["--prism","<trace>"]:
        if args[2:]==["--review-json","-"]:
            require(stdin=="review","评审操作必须通过标准输入传入 review 数组")
        elif args[2:] in ([],["--inspect"]):
            require(stdin is None,"检查轨迹和直接评分操作不接受标准输入")
    script=(root/filename).resolve()
    require(not Path(filename).is_absolute() and script.is_relative_to(root.resolve())
            and script.suffix==".py" and script.is_file(),"只允许配置目录中的已部署 Python 脚本")

    def validate(config):
        require(config=={},"脚本路径和参数由服务端固定")

    def call(config,data,key):
        validate(config)
        require(isinstance(data,dict),"脚本操作需要 JSON 对象")
        payload=b""
        if stdin:
            require(isinstance(data.get(stdin),list),"请提供数组字段 "+stdin)
            payload=json.dumps(data[stdin],ensure_ascii=False).encode()
        with tempfile.TemporaryDirectory() as tmp:
            argv=[sys.executable,"-E","-s","-B",str(script)]
            for index,arg in enumerate(args):
                field=re.fullmatch(r"<([A-Za-z_]\w*)>",arg)
                if field:
                    value=data.get(field[1])
                    require(isinstance(value,(dict,list)),"请提供对象或数组字段 "+field[1])
                    path=Path(tmp)/f"input-{index}.json"
                    path.write_bytes(json.dumps(value,ensure_ascii=False).encode())
                    arg=str(path)
                argv.append(arg)
            run=subprocess.run(argv,cwd=tmp,input=payload,timeout=30,env={"PATH":os.defpath},
                               stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            require(run.returncode==0,"脚本操作失败 · "+name)
            require(len(run.stdout)<=4194304,"脚本输出不能超过 4 MiB")
            return json.loads(run.stdout)

    store.register(name,validate,lambda user:user in users,call,command=command)
    inputs={arg[1:-1]:("object","array") for arg in args if re.fullmatch(r"<[A-Za-z_]\w*>",arg)}
    if stdin:
        inputs[stdin]=("array",)
    store.service_inputs[name]=inputs


def install(store,manifest):
    data=json.loads(manifest.read_text(encoding="utf-8"))
    require(isinstance(data,dict),"操作清单必须为 JSON 对象")
    for name,spec in data.items():
        register(store,manifest.resolve().parent,name,spec)

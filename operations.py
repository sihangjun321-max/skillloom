"""Read-only Python operations explicitly installed by the Studio operator."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from proposal import command_key
from runner import require


def register(store,root,name,spec):
    require(isinstance(spec,dict) and set(spec)<={"command","users","stdin"},"操作配置无效")
    users=spec.get("users")
    require(isinstance(users,list) and users and all(isinstance(u,str) and u for u in users),
            "请明确列出允许调用的工作区用户")
    stdin=spec.get("stdin")
    require(stdin is None or isinstance(stdin,str) and stdin,"请指定标准输入对应的数组字段")
    command=spec.get("command")
    require(isinstance(command,str) and command.strip(),"操作缺少固定命令")
    filename,*args=shlex.split(command_key(command))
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

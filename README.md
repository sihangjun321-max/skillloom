# SkillLoom

An open-source visual workflow builder for AI agents. Drag and drop Python scripts, LLMs, and skills, orchestrate conditional branches and parallel execution, then export verified workflows as runnable skills with one click.

在浏览器里连接节点，在本机执行工作流。验证通过后，点击 **导出 Skill**，即可下载带有 `SKILL.md`、流程定义和 Python 运行器的 ZIP。解压后可以离开编辑器独立使用。

The editor and exported runner share the same Python engine. The included demo works offline.

![SkillLoom 编辑器中的用户反馈分析示例](docs/editor.png)

## 快速开始

需要 Python 3.10 或更新版本，以及现代浏览器。运行编辑器不依赖第三方 Python 包或 Node.js。

```sh
git clone https://github.com/sihangjun321-max/skillloom.git
cd skillloom
python3 studio.py
```

macOS 也可双击 `SkillLoom.command` 启动。浏览器会打开 [本地编辑器](http://127.0.0.1:8765/)。可使用 `--no-browser` 关闭自动打开，或用 `--port 9000` 更换端口。按 Ctrl+C 关闭服务。

1. 打开示例，点击 **运行验证**。三个任务并行提取关键词、判断紧急程度和统计字数。右侧显示结果、耗时和跳过的路径。
2. 点击 **导出 Skill**，解压下载的 `feedback-digest.zip`。
3. 在解压目录运行以下命令。标准输入和输出各使用一个 JSON 值。

```sh
cd feedback-digest
printf '%s\n' '"登录时闪退"' | python3 scripts/run.py
```

结果等价于以下 JSON。

```json
{"keywords":["登录","闪退"],"priority":"高","length":5}
```

支持目录式 Skill 的客户端可加载整个 `feedback-digest/` 目录。客户端必须允许执行本机 Python。也可以在另一个工作流的 Skill 节点重新导入 ZIP。

## 自己搭建流程

点击顶部流程名，新建、载入示例、下载 JSON 或导入旧项目。浏览器仅自动保存当前草稿和测试输入，清除站点数据会丢失草稿。切换项目之前请先下载 JSON 备份。

将节点拖入画布，点选右侧输出圆点，再点击下游的输入圆点。也可以拖线连接。点击已有连线可删除。拖动空白区域平移，滚轮缩放，使用顶部箭头撤销和重做。

| 节点 | 配置与行为 |
| --- | --- |
| 开始 | 唯一入口。设置测试 JSON、Skill 名称和触发描述。描述中请写明输入结构。 |
| Python 脚本 | 读取 `data`，给 `result` 赋一个可序列化的 JSON 值。例子为 `result = data["title"].strip()`。 |
| LLM 模型 | 填模型 ID 和提示词，用 `{{data}}` 引用输入。输出为模型回复文本。 |
| Skill 技能 | 导入本工具的 ZIP / JSON 运行嵌套流程，或导入纯指令 `SKILL.md` 作为模型系统提示词。Markdown 模式不加载脚本和引用文件。 |
| 判断 | 计算 Python 表达式，如 `data["score"] >= 60`，按真假走 `true` 或 `false`。 |
| 分支 | 将表达式结果转为字符串，匹配一个分支值。例如根据 `data["lang"]` 匹配 `zh,en`，其余走 `default`。 |
| 并行 | 从同一输出点连到至少两个不同任务。每个任务接收相同输入。 |
| 结束 | 唯一出口。返回选中路径的结果，多路同时到达时按上游 ID 汇总。 |

判断和分支会原样传入数据。每个输出都要连接。多条路径可接到同一输入点，执行器等所有上游完成或跳过后才运行该节点。只有一个有效输入时，`data` 直接等于该值。多个有效输入时，它是以节点 ID 为键的对象。Python 和表达式中的 `inputs` 始终为以有效上游 ID 为键的对象。

例如并行执行 `price` 和 `count` 后，接一个 Python 节点求总价。请用右侧显示的真实节点 ID 替换示例中的 ID。

```python
result = inputs["price"] * inputs["count"]
```

## 模型设置

LLM 节点和纯指令 Skill 使用兼容 OpenAI Chat Completions 的服务。启动编辑器前设置环境变量。使用本地模型时，可按服务实际地址设置以下示例，并在节点中填写已安装的模型 ID。

```sh
export SKILLLOOM_BASE_URL=http://127.0.0.1:11434/v1
python3 studio.py
```

需要认证时在当前进程环境中提供 `SKILLLOOM_API_KEY`。未指定服务地址时使用 `https://api.openai.com/v1`，并要求提供密钥。运行导出的 Skill 时也需配置同样的环境。密钥不会自动写入流程或 ZIP。提示词和引用的数据会发送给所选服务商，可能产生费用。

## 验证与边界

- 仅在可信设备上使用，服务固定监听 IPv4 回环地址。不要将端口转发到网络。任何拥有本机访问权限的程序都可能调用运行接口。
- **Python 节点、判断和分支会执行真实代码。** 子进程使用临时工作目录和精简环境，仍有当前用户的文件和网络权限。执行前请检查所有代码、提示词和嵌套流程。不要运行来源不明的工作流。
- 每个流程最多 100 个节点，每层最多 8 个工作线程，可再嵌套 4 层。仅支持无环图。请求上限 4 MiB，单个 Python 子进程限时 30 秒，模型网络超时设为 60 秒。自定义依赖需单独安装。
- 验证会真实执行当前输入选中的路径。其他路径只做结构和语法检查。发布前请更换输入覆盖各条分支。失败不会回滚已经发生的文件写入或网络操作。
- 编辑器用进程内签名绑定成功运行的流程。修改后需要重新验证，重启服务后旧签名失效。ZIP 不包含单独的测试输入、输出或运行记录，会包含节点内填写的全部代码、文本和嵌套流程。

## 开发和测试

`web/` 包含静态编辑器和示例，`studio.py` 负责本地 HTTP 服务与打包，`runner.py` 负责图校验、调度和节点执行。运行测试无需外部模型账号。

```sh
python3 -m unittest -v
```

可选浏览器测试需要 Node.js 和 Playwright。在默认端口启动编辑器后，另开终端执行以下命令。

```sh
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node smoke.cjs
```

## 许可

本项目采用 [Apache License 2.0](LICENSE)。分享工作流前请核对所嵌入脚本和技能的使用许可。

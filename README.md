# MiniHarness

MiniHarness 用 Python 实现了一个能连续调用工具、保存会话并从中断处继续执行的 Agent。设备、电商和客服三个助手共用同一个执行循环，各自注册可用的工具。

## 启动

需要 **Python 3.11 或更高版本**。首次安装依赖需要联网。

**Windows**　[下载源码](https://github.com/xiaoyedengAI619/MiniHarness/archive/refs/heads/main.zip)，完整解压后双击 **一键启动.cmd**。脚本会创建 `.venv`、安装依赖并打开 [本地工作台](http://127.0.0.1:8765/)。使用期间保留启动窗口，在窗口中按 Ctrl+C 停止服务。

**macOS / Linux**　在项目根目录运行

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -X utf8 main.py
```

如果已有旧版本在运行，先停止旧服务。端口被其他程序占用时，可用安装了依赖的 Python 运行 `python -X utf8 webapp.py --direct --port 8766`。

## 试一次工具调用

未配置密钥时，网页会打开「模型设置」。选择 **免 Key 体验**，可以看到每一步的执行日志。演示使用预设的模型回复，Python 实际执行本地工具，结果不写入对话或待办。

| 演示 | 工具调用 | 预期结果 |
| --- | --- | --- |
| 设备续航 | `search` → `calculator` | 设备 A 可用能量 24 Wh，平均功耗 6 W，理论续航 4 小时 |
| 订单查询 | `search` → `calculator` | 订单 123456 的商品单价 129 元，数量 2，总额 258 元 |
| 短信预览 | `simulate_sms` | 显示骑手端短信样例，不发送真实短信 |

### 联网对话

1. 在「模型设置」里填入自己的 DeepSeek API Key，点击「验证并获取模型」。验证只请求模型列表。
2. 选择支持工具调用的模型，点击「使用此模型」。之后点输入框左下角的模型名即可切换，下一次提问生效。
3. 选择设备助手，发送 **查询设备 A 的理论续航，再把结果记入待办**。展开回复下方的工具记录，点右上角「待办」核对结果。
4. 点「新对话」后查看待办，再从左侧选回原对话。新对话的列表为空，原对话仍保留刚才的记录。

网页临时密钥按浏览器保存在本机服务内存中，点击「清除临时配置」或停止服务即可清除。关闭网页不会停止服务。联网对话会向模型发送当前问题、相关历史和工具结果，可能产生费用。请勿把密钥输入聊天框或提交到仓库。

### 命令行与测试

以下命令使用已安装依赖的 Python。Windows 一键启动后，可在项目目录用 `.\.venv\Scripts\python.exe` 替换 `python`。

```sh
python -X utf8 main.py --scenario device --verbose
python -X utf8 -m unittest -v tests.test_acceptance
python -X utf8 -m unittest
```

这三条命令无需密钥。第一条会展示设备 A 的完整调用过程，以及设备 B 缺少功耗时的追问。验收测试覆盖跨窗口追问、200 轮历史压缩和最后一步阻止写入。

命令行联网时，将 `.env.example` 复制为 `.env`，填写 `DEEPSEEK_API_KEY` 和可选的 `DEEPSEEK_MODEL`。同名非空环境变量优先。网页临时配置不会写入此文件。

```sh
python -X utf8 main.py --scenario device --chat --window A
```

可将 `device` 换成 `shop` 或 `support`。聊天中用 `/trace` 切换日志，`/resume` 恢复当前窗口未完成的轮次，`/exit` 退出。

## 架构

### 目录导航

| 目录 | 内容 |
| --- | --- |
| [runtime/](runtime/) | Agent 循环、模型适配、任务规划、上下文和会话管理 |
| [tools/](tools/) | 工具注册表、计算器、待办、时间、天气和短信预览 |
| [scenarios/](scenarios/) | 设备、电商、客服三个助手的提示词、工具组合和离线示例 |
| [web/](web/) | 网页模板、样式和交互脚本 |
| [tests/](tests/) | [验收测试](tests/test_acceptance.py)、[运行时](tests/engine/)、[工具与场景](tests/features/)、[接口与网页](tests/interfaces/) |
| [docs/](docs/) | 架构设计与实验记录 |

### 一轮对话如何执行

[网页](webapp.py)和[命令行](main.py)按[场景](scenarios/config.py)创建工具注册表，将当前会话交给 [agent.drive](runtime/agent.py)。以设备 A 为例，一轮对话可能经过三次模型请求。

```text
用户问续航
  ├─ 第一次请求 → 模型选择 search      → 查询设备 A，返回 24 Wh 和 6 W
  ├─ 第二次请求 → 模型选择 calculator  → 计算 24 ÷ 6，返回 4
  └─ 第三次请求 → 模型给出最终回答     → 保存本轮，返回“约 4 小时”
```

[模型适配器](runtime/llm.py)解析回复。[工具注册表](tools/registry.py)提供工具名称、描述和参数 Schema，并在执行时校验参数。[意图检查](runtime/verify.py)针对待办写入、天气城市和短信角色等核对原始请求。程序先检查整批调用是否超出预算，再逐项执行，按调用编号把结果交回模型。普通轮次默认最多请求模型 8 次、处理 12 条工具调用。

### 什么时候读取记忆

开始或恢复一轮对话时，[Session](runtime/session.py)读取当前会话已完成的历史。每次请求模型前，[context.py](runtime/context.py)重新组装消息，顺序如下。

```text
系统提示 → 较早轮次的摘录 → 近期完整对话 → 本轮用户输入、工具请求和回执
```

默认预算为 16,000 个序列化字符，不含工具定义。优先保留本轮和近期完整轮次，较早的内容按剩余空间摘录或省略。压缩只影响发送给模型的内容，SQLite 保留原记录。待办状态通过工具重新查询。

网页使用 `web.sqlite3`，命令行默认使用 `miniharness.sqlite3`。会话按用户、窗口、场景和运行模式隔离，网页还区分浏览器 Cookie。侧栏索引保存在浏览器本地，清除站点数据可能失去旧对话入口。数据以明文保存在本机，适合单用户本地运行。

### 中断恢复和长任务

工具执行前保存调用编号，每完成一项就保存回执。恢复时跳过已有回执的调用。[待办写入](tools/todo.py)与对应回执在同一个 SQLite 事务里提交。即使提交后、更新对话前程序退出，重放同一操作编号和相同参数也能取回原结果。网页可点「继续执行」，结束该轮不会撤销已提交的写入。

在联网对话中输入 `/plan 先用计算器算 17 × 23，再把结果加 9`，可启用[分步执行](runtime/planner.py)。首次规划不给模型工具，之后各步骤按顺序复用同一个循环。只有尚未使用工具且明确报告任务过于复杂的步骤可以继续拆分。整份计划默认最多请求模型 50 次、处理 100 条工具调用。

更多设计取舍和实验见[架构说明](docs/ARCHITECTURE.md)。

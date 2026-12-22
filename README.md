# MiniHarness

用 Python 从零实现的单 Agent 运行时。模型选择工具，程序校验请求、执行工具、保存检查点，并把结果按调用编号交回模型。设备、电商和客服三个场景共用一个循环。项目未使用现成的 Agent 框架。

[五道架构题](ARCHITECTURE.md) · [AI 辅助记录](AI_USAGE.md) · [核心循环](agent.py) · [关键验收测试](test_acceptance.py)

**直接打开网页**　安装下方依赖后，运行 `python main.py` 或在编辑器中直接运行 `main.py`。默认浏览器会打开 [本地聊天页](http://127.0.0.1:8765/)。首页无需密钥，联网聊天需先配置 `.env`。

在左栏或窄屏顶部直接选择设备、电商或客服助手。同一页面内切回助手会回到刚才的窗口，未发送的草稿也会保留。刷新或关闭页面会清除草稿。点击“新对话”可在当前助手下另开窗口。

## 快速验收（无需模型密钥）

在项目目录用 Python 3.14 和 PowerShell 执行。建议在虚拟环境中安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 main.py --scenario device --verbose
.\.venv\Scripts\python.exe -X utf8 main.py --scenario support --verbose
.\.venv\Scripts\python.exe -X utf8 -m unittest -v test_acceptance
.\.venv\Scripts\python.exe -X utf8 -m unittest
```

演示中设备 A 的可用能量为 24 Wh，平均功耗为 6 W，理论续航 4 小时。B 缺少功耗，助手追问。离线脚本模拟模型的选择，Python 实际执行工具。测试使用临时库或内存库，无需 .env，不读取已有聊天。

**客服助手**　网页中选择“客服助手”，或运行上面的 `support` 离线演示。订单 123456 先查询再计算，得到 258 元。问“没收到验证码怎么办？”只给排查建议。输入“模拟给骑手发送验证码”可预览短信，也可把“骑手”换成“用户”或“商家”。请勿输入真实手机号或验证码，聊天记录会保存在本地，联网聊天还会把输入发给模型。

[客服场景](scenarios/support.py) 每次调用 `shop.build_registry()` 都会得到一份新的工具注册表。它复用订单查询、退货规则和计算器，只给自己的注册表增加 `simulate_sms`。联网模式下，[意图检查](verify.py) 会核对当前请求和角色。[短信服务](sms.py) 只拼接预览文本，不生成有效验证码，也不联系运营商。普通对话和计划子任务仍共用 `agent.drive()`。

| 验收场景 | 可观察的结果 |
| --- | --- |
| 窗口 A 计算并保存，换到 B，再回到 A | A 保存 391，B 为空，A 继续加 9 得 400，待办仍只有一条 |
| 将 200 轮历史限制在 3,000 字符预算内 | 保留初始目标、基准值 391 和最后一轮，没有孤立工具回执 |
| 最后一次请求要求写入 | 本轮停止，待办和操作表均无新增记录 |

下文的 `python` 指安装了依赖的解释器。使用虚拟环境时可继续用 `.\.venv\Scripts\python.exe`。

## 运行时如何工作

```text
用户输入 → 读取当前窗口 → 组装上下文 → 请求模型
                             ↑           ├─ 最终回答 → 本轮完成
                             │           └─ 工具请求 → 校验调用与剩余预算
                             └─ 保存回执 ← 执行工具 ← 保存调用检查点
```

| 代码 | 职责 |
| --- | --- |
| [agent.py](agent.py) · [llm.py](llm.py) | 运行循环、响应解析、步数限制与恢复 |
| [planner.py](planner.py) · [task_policy.py](task_policy.py) | 计划模式入口、任务拆解、错误分类和全局预算 |
| [retry.py](retry.py) | 从本轮回执恢复错误记录，识别重复失败的工具请求 |
| [tools.py](tools.py) · [verify.py](verify.py) | 从注册表生成 Schema，执行前检查权限、参数和明确的意图约束 |
| [session.py](session.py) · [context.py](context.py) | 保存 SQLite 快照和操作回执，在模型调用前控制输入长度 |
| [todo.py](todo.py) · [everyday.py](everyday.py) · [scenarios](scenarios/) | 待办、时间、天气与本地模拟查询 |

每次请求按顺序放入系统指令、可选个人资料、旧轮次摘录、近期完整对话和本轮消息。待办状态通过工具读取当前数据库。工具回执随本轮消息发送，操作记录仅用于防重和恢复。

## 本地网页

如果要使用真实模型，将 .env.example 复制为 .env 后只在 .env 填写自己的模型密钥。已有 .env 时请保留原文件。

```powershell
python -X utf8 main.py
```

启动后请保留服务所在的终端，按 Ctrl+C 停止。默认端口已有 MiniHarness 服务时，重复运行会直接打开已有页面，沿用原服务的配置。无参数启动默认直连模型。需要使用环境代理时先停止原服务，再运行 `python webapp.py`。网页入口也支持 `--direct`、`--port`、`--db`，以及只启动服务的 `--no-browser`。默认数据库位于项目目录。这个本机单用户演示不提供登录或公网部署能力。服务按请求顺序执行，等待模型时其他请求会排队。

新对话会获得独立的窗口号，切换助手也会开新对话。浏览器本地保存窗口号和标题，网页历史、待办和检查点写入 web.sqlite3，与 CLI 默认数据库分开。展开回复下方的工具调用可查结果状态。点击快捷问题后仍可编辑，按 Enter 发送。

**本地数据说明**　首次访问网页会设置浏览器 Cookie。不同浏览器即使使用相同窗口号也有各自的历史、待办和中断任务。同一浏览器共享 Cookie 的标签页属于同一个用户。清除 Cookie 会失去旧会话入口，清除站点存储会丢失侧栏索引。旧版未记录浏览器归属的聊天仍在数据库中，新版不自动载入。请保留原数据库。该设计只适用于本地单用户演示。

## 分步执行长任务

在网页或联网聊天中输入下面的整行即可。普通消息仍然走原来的单轮流程，长文本不会自动触发规划。规划会额外请求模型，可能产生费用。

```text
/plan 请用计算器先计算 17 × 23，再把上一步的结果加 9，只需要这两步。
```

一次真实模型测试中，模型先给出两步计划，第一步调用计算器得到 391，第二步直接给出 400。共 4 次模型请求、1 条工具回执。每次运行的工具选择可能不同。命令行可用 `/trace` 查看每步执行情况。

1. 首次规划不给模型工具，程序检查任务列表并分配编号。子任务按顺序共用 `agent.drive`，每步接收用户原话、当前任务和此前各完成项的前 500 个字符。程序按顺序拼接结果，复杂汇总可由计划安排到最后一步。
2. 只有当前步骤在调用工具前明确报告 `task_too_complex`，才可拆成至少两个更小的步骤。已完成项不会重跑。相同标题会被拒绝，语义相近的不同标题仍可能重复。
3. 初始规划计入总预算。默认每个节点最多请求模型 8 次、处理 12 条工具回执。整份计划上限为 50 次模型请求、100 条工具回执、20 个子任务、3 层深度。已被拆分的父任务也占名额。规划根节点深度为 0，不占子任务名额。
4. 参数错误交给模型纠正。临时网络问题保留检查点，可用网页“继续执行”或聊天中的 `/resume`。信息不足、权限不足或预算耗尽会结束本轮并列出已完成结果，补充条件后可另开请求。已提交的写入不会自动撤销。
5. 模型提出的子任务无法授予新权限。计划内新增待办需按 `/plan 添加 读书；添加 跑步` 这样的格式逐项写明，分隔符为中文分号、英文分号或换行。动态生成的待办内容请核对后另发普通指令。写入按根轮次防重，调用编号会加节点前缀。

SQLite 的 `plans` 表保存节点快照，与 `turns` 的步数一起提交。后续普通对话只读用户请求和计划结果。页面可以展开工具名与状态。仅支持单进程串行执行，不提供并行调度或整个计划的原子回滚。模型给出的自然语言结果仍需核实。

无需密钥可运行 `python -X utf8 -m unittest -v test_planner test_task_policy`。其中一项测试让五个步骤各执行一次运算，在每项最多两次模型请求的条件下完成总共 11 次请求。另有测试模拟写入成功但保存检查点前崩溃。

## 可选的跨窗口记忆

默认没有个人资料。网页右上角打开“记忆”，填写昵称或选择回答风格，再点“保存设置”。新建对话后问“我的昵称是什么？”。只说“我叫……”不会自动存入跨窗口记忆。清空两项并保存可以删除共享资料，已出现在旧消息中的文字仍保留。

命令行在 `--chat` 中使用以下本地命令。它们不会调用模型，也不记入聊天。

```text
/memory 昵称 小夜灯
/memory 风格 分步骤
/memory
/forget 昵称
/forget 风格
```

回答风格可选简洁、详细或分步骤。个人资料明文存入本地 SQLite 的 profiles 表，后续联网请求会携带已保存的内容。资料按同一数据库、用户和运行模式共享，网页另用浏览器 Cookie 区分。清除 Cookie 会失去原资料入口，请先在页面清空资料。网页和命令行默认使用不同的数据库。浏览器标识只用于本地演示，不替代登录认证。

聊天、工具回执、待办和中断任务仍按窗口和场景隔离。不会从其他窗口读取聊天或把城市、位置作为共享记忆。检查隔离时可用全新窗口，避免旧对话中提过的名字影响判断。

## 试试时间和天气

1. 输入“现在是北京时间几点，星期几？”。current_time 使用系统时钟和 IANA 时区，默认 Asia/Shanghai。
2. 输入“现在天气如何？”。没有提供城市时先追问，然后回复“广州”。weather 只允许查询本条用户输入中出现的城市名，不读取 GPS 或根据 IP 定位。若地名有歧义或无结果，请改用明确的城市名。不要输入家庭住址。
3. 在设备助手中输入“查设备 A 的理论续航，再创建实测待办”。检查回复下的调用顺序和右上方待办。

时间与天气工具只在联网模式注册。模型由 DeepSeek 提供，当前对话上下文会发给模型。天气查询将城市名交给 [Open-Meteo 地理编码](https://open-meteo.com/en/docs/geocoding-api)，再用城市坐标取得[当前天气](https://open-meteo.com/en/docs)。数据为模型估计值，按城市当地时间展示。示例使用[非商业免费接口](https://open-meteo.com/en/terms)，天气数据来源 Open-Meteo，地名来源 GeoNames。

默认隐藏执行日志。切换到订单演示可运行 `python -X utf8 main.py --scenario shop --verbose`。在 --chat 中输入 /trace 可随时开关日志，不调用模型，也不写入会话。

## 跟读一次设备查询

1. **main.py** 根据 --scenario 选择模块，创建注册表并将提示词、模型、注册表交给 run_turn。这种在外部准备好依赖再传给函数的写法叫依赖注入。
2. **agent.py** 先放入 system 和 user 两条消息。registry.schemas() 生成当前场景的工具说明。模型收到的是参数格式与描述，Python 函数留在本地。
3. **scenarios/device.py** 的离线脚本请求 search。运行时先保存 assistant 的请求，再用 registry.execute() 查找并执行函数，把带相同编号 s1 的 tool 消息追加到历史。
4. **tools.py** 用同一个实例生成工具说明和查找执行函数。未注册名称在解析参数前就被拒绝。合法名称还要通过 Pydantic 参数校验。订单和设备都叫 search，但只接受各自的参数。
5. **第二次请求**收到四条消息。脚本从查询结果取出 24 和 6，发起编号 c2 的除法。**第三次请求**收到六条消息，读出结果并回答。设备 B 在第二次请求时改为追问，因此没有 c2。

## 三个可以自己验证的预测

- 运行 `python -X utf8 main.py --scenario device --steps 2`。第一次查询已执行，第二次请求提出计算。剩余预算不足以再把计算结果交给模型，程序在执行除法前停止，退出码非零。
- 运行 `python -X utf8 -m unittest -v test_registry.ScenarioTests.test_device_uses_actual_power_or_asks`。测试临时把 A 的功耗改成 3 W，结果应为 8 小时。测试结束自动还原。
- 运行 `python -X utf8 -m unittest -v test_registry.RegistryTests.test_only_advertised_tools_can_run`。同一条格式正确的查询交给两个注册表，只有开放了 search 的实例能执行。只从说明中隐藏名称无法阻止调用，真正的检查在 execute 中。

## 可选的真实模型

联网模式从项目根目录的 .env 读取 DEEPSEEK_API_KEY 和可选的 DEEPSEEK_MODEL，同名非空进程环境变量优先。不要把密钥放到 .env.example、代码、聊天、提交历史或截图中。真实请求将发送问题和工具回执，可能产生费用，请只用虚构数据。

```powershell
python -X utf8 main.py --scenario device --live "请估算设备 A 可以连续工作几小时。"
python -X utf8 main.py --scenario device --chat --window A --verbose
```

参考 [DeepSeek 工具调用文档](https://api-docs.deepseek.com/zh-cn/guides/tool_calls)。test_client.py 使用本地模拟 HTTP 检查 SDK 消息格式。默认沿用环境代理。如允许直连，可加 --direct，仅本次模型客户端忽略环境配置（包括代理和自定义 CA 环境变量），仍启用 TLS 证书验证。

真实模型验收使用 deepseek-flash 和 SQLite 内存库。三轮对话共 8 次请求。模型先调用 search → calculator → todo.add，算出 4 小时并创建一条待办。追问时调用 todo.list，编号和状态与数据库一致。查询 B 后因缺少功耗而追问，未新增待办。设备参数来自本地模拟数据，模型响应可能随运行而变化。

## 持久化演示

单独指定 `--scenario device`、`--scenario shop` 或 `--scenario support` 运行的演示保持无状态。以下命令使用同一个本地数据库，每次启动都是一个新进程。模型响应由教学脚本提供，查询、计算和数据库写入实际执行。

```powershell
python -X utf8 main.py --offline "估算 A 并记待办" --scenario device --window a
python -X utf8 main.py --offline "列表" --scenario device --window b
python -X utf8 main.py --offline "列表" --scenario device --window a
python -X utf8 main.py --offline "完成 1" --scenario device --window a
python -X utf8 main.py --offline "估算 B 并记待办" --scenario device --window a
```

全新数据库中 A 的理论值为 4 小时，创建的待办编号为 1。已有数据时用列表中的实际编号。窗口 b 看不到这条记录。B 缺少功耗，仅追问。另可试“添加 学习 Python”“取消 1”“刚才说了什么”，或在 shop 场景输入“未发货就记待办 123456”。这些指令只验证固定路径，开放式对话请用 --chat。

使用 --user、--window、--scenario 和运行模式共同隔离数据。--live、--chat 和 --resume 共享同一联网空间，可能向模型发送该空间的历史。--offline 和 --retry-offline 使用独立的教学空间。--db 可指定文件，默认 miniharness.sqlite3。数据明文保存在本地，本地标识不具备身份认证功能。

## 中断、回执与恢复

1. session.py 用 turns 存整轮消息、模型请求次数和状态。每个窗口只允许一个活动轮次。调用前先保存 assistant 请求，完成每个工具后再存回执。恢复时按已有回执数量跳过该批已完成的前缀。
2. todo.py 仅接受业务字段。写入前用窗口、轮次和调用编号登记独立操作编号。空回执表示待核实。事务内修改 todos、回读核对，并将结果写入 operations。任一步失败一同回滚。SQLite 锁冲突最多尝试三次。
3. 如提交后进程退出，用同样的数据库、用户、窗口与场景运行 --retry-offline 或 --resume。相同编号和参数直接取回原结果。参数冲突拒绝。同轮新编号但相同参数返回 possible_duplicate，未再次写入。确需两条时请在下一轮明确添加。不同措辞的语义重复无法自动识别。
4. --abandon offline 或 --abandon live 会停止对应的未完成轮次，不撤销已提交的动作。预算耗尽或响应结构错误会结束该轮。外部服务的写入不受本地事务保护。

可运行以下测试模拟提交前失败和提交后中断。

```powershell
python -X utf8 -m unittest -v test_session.PersistenceTests.test_receipt_failure_rolls_back_and_reuses_id
python -X utf8 -m unittest -v test_session.PersistenceTests.test_crash_after_commit_before_checkpoint
```

## 重复错误与超时

如果模型先请求 `1 ÷ 0`，接着又请求 `1 ÷ 0` 和 `17 × 23`，第二次除法直接复用错误，乘法仍算出 391。三条请求各有一条对应调用编号的回执。只有整批都命中已有错误时，程序才会在保存该批回执后提前结束，不再请求模型。已提交的待办仍然有效。

- 错误记录仅在本轮有效。工具名称和参数决定是否重复，合法 JSON 的字段顺序和空白不影响判断。参数变更会重新检查。恢复时从本轮消息重建记录，无需新增表。
- 只复用参数不合法、除零等明确列出的错误。成功操作和临时网络故障不复用。每条回执都占用一个工具名额，包括复用的错误。待办写入防重仍依靠 SQLite 事务和操作编号。
- 模型请求超时后，若还有步数，等待半秒自动重试一次，重试也占一步，可能产生额外模型费用。天气查询只重试超时的那次 GET，最多一次。普通 HTTP 错误不会触发这两种自动重试。

运行 `python -X utf8 -m unittest -v test_retry test_client test_everyday` 可离线复测。模型和天气接口的超时由本地测试模拟。

## 上下文和边界

context.py 每轮读取当前空间的已完成历史。优先保留系统提示、本轮消息与最近完整轮次，剩余空间放旧问答摘录和结构化的历史工具值（设备参数、订单号、单价、计算结果、待办编号）。--budget 默认 16000，按消息序列化字符数近似计算，未计入工具定义。摘录可能丢失细节。若本轮自身超限，可在命令行调高预算后恢复。待办状态以 list 查询为准。

verify.py 在联网模式逐个检查工具调用。查询待办可以直接执行，新增要求本条消息中有明确的添加指令。完成和取消要求编号、目标状态都吻合。建议使用“添加 读书”“完成 2”“取消 2”。只读请求中的写操作会返回 `intent_mismatch`，不会登记操作或改动待办。规则只识别部分中文表达，复杂指令可能需要拆开，也无法通用验证新增内容是否准确。可运行 `python -X utf8 -m unittest -v test_boundaries` 检查同批误写和跨浏览器隔离。

verify.py 也检查天气城市，纯二元算式会按原操作数复算返回值。llm.py 识别可选 reasoning_content 字段是否存在，不保存或展示原始推理。模型请求仍使用非思考模式。

普通轮次默认最多 8 次模型请求和 12 次工具调用。仅支持一个进程顺序驱动同一窗口。工具来自可信的本地代码，不提供进程沙箱。回读验证只覆盖本地待办变更，未对自然语言意图或模型最终回答做通用验证。

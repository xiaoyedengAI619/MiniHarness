# MiniHarness · 可切换场景的 Agent 循环

一个手写 Python 运行时，负责模型请求、工具调用校验、执行预算与消息配对。同一个 run_turn 支持订单助手和设备助手。离线演示用固定脚本模拟模型，工具由 Python 实际执行。

## 运行

开发环境为 Python 3.14。离线工具参数校验依赖 Pydantic 2。安装依赖后在项目根目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python -X utf8 main.py --scenario device
python -X utf8 main.py --scenario shop
python -X utf8 -m unittest -v
```

设备 A 的示例能量为 24 Wh，平均功耗 6 W，忽略转换损耗时理论续航为 4 小时。设备 B 缺少功耗，程序追问后结束本轮。订单示例覆盖问候、计算、查单后算总额和订单不存在。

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

从进程环境读取 DEEPSEEK_API_KEY，可选 DEEPSEEK_MODEL。程序不会自动加载 .env。不要把密钥放到代码、聊天、提交历史或截图中。真实请求将发送问题和工具回执，可能产生费用，请只用虚构数据。

```powershell
python -X utf8 main.py --scenario device --live "请估算设备 A 可以连续工作几小时。"
```

参考 [DeepSeek 工具调用文档](https://api-docs.deepseek.com/zh-cn/guides/tool_calls)。test_client.py 使用本地模拟 HTTP 检查 SDK 消息格式。真实模型自主选择工具仍待联网验证。

## 当前边界

每轮最多 8 次模型请求和 12 次工具调用。每次输入从空历史开始，尚未实现跨轮追问、Todo、持久化或压缩。注册表适用于可信的本地工具，不提供进程级沙箱。

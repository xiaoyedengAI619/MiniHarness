# MiniHarness · 工具注册与串联调用

Python 命令行原型。核心循环由 Python 实现，模型客户端只负责收发消息。离线演示使用固定模型响应，计算器执行真实运算。此版本每条输入从空历史开始。

## 运行

在项目目录执行，离线工具校验依赖 Pydantic 2。开发环境为 Python 3.14。

```powershell
python -m pip install -r requirements.txt
python -X utf8 main.py
python -X utf8 -m unittest -v
```

体验停止条件可运行 `python -X utf8 main.py --steps 1`。问候只需一次请求，能正常结束。计算器需要第二次请求来组织回答，模型请求次数用完时，会在计算前退出并返回非零状态。

## 如何读第一条工具调用

1. 从 main.py 的 main 开始，找到传给 run_turn 的 demo_model。把模型作为参数传递，可以不联网测试同一个循环。
2. 打开 agent.py 的 run_turn。最开始是系统指令和用户问题两条消息。第一次模型响应请求工具，带有编号 c1 和参数字符串。
3. 看 tools.py 中的 execute 如何把字符串转成受限参数。计算器只运行四种已注册运算，使用 Decimal，拒绝除零和非法参数。
4. 回到 run_turn，先追加 assistant 的调用请求，再追加 role 为 tool 的结果，编号仍为 c1。现在有四条消息。
5. 在 llm.py 看 demo_model 第二次如何读取计算结果。模型这次给出文本，循环才返回。

练习：仅将 llm.py 中演示乘数 23 改成 24，预测输出和失败的测试。运行后还原。再思考为什么问题文字和工具参数不一致时，运行时仍按参数执行。

## 查单后计算

运行默认演示时，第三个问题会触发三次模型请求和两次工具调用。

1. 离线脚本请求 search，编号 s1。虚构订单 123456 返回单价 129 元和数量 2。
2. 脚本读取 s1 的 data，用单价和数量构造 calculator 请求 c2。
3. 脚本读取 c2 的 value，回答 258 元。若查询 000000 返回 NOT_FOUND，直接提示核对订单号。

tools.py 的 REGISTRY 为每个工具保存描述、参数类型和执行函数。TOOLS 将允许调用的工具告诉模型。execute 在本地再次校验，因为模型仍可能输出未注册的名称或错误参数。成功回执包含 ok 和 data，失败回执包含 ok 和 error。search 仅精确匹配本地示例订单和“退货”规则。订单总额只算单价乘数量，暂不计运费和优惠。

练习时运行 `python -X utf8 -m unittest -v test_tools`，观察 test_order_uses_returned_values 如何临时改动订单数据。再解释为什么新增工具无需在 agent.py 的循环里增加分支。

## 可选的真实模型

运行 `python -m pip install -r requirements.txt`。安装后，test_client.py 会使用 SDK 和本地模拟传输测试消息配对，没有安装则跳过此项。参考 [DeepSeek 工具调用文档](https://api-docs.deepseek.com/zh-cn/guides/tool_calls)。

真实模式从进程环境变量 DEEPSEEK_API_KEY 读取密钥，DEEPSEEK_MODEL 可选。示例文件只列变量名，程序不会自动加载 .env。密钥不要贴进聊天、代码、截图或提交历史。真实请求会向服务商发送问题和工具结果并可能计费，请仅用虚构数据。

```powershell
python -X utf8 main.py --live "订单 123456 一共多少钱？"
```

## 当前边界

当前支持单轮内多步调用，默认每轮最多 8 次模型请求、12 次工具调用。真实客户端使用非思考模式，暂未实测线上响应。尚无多轮记忆、持久化、联网搜索、待办或上下文压缩。演示的固定响应不能证明真实模型会选对工具。

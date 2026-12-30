# 聚宽信号 → BlueStacks 同花顺模拟交易

第一版完成了模拟表单的自动填写和回读。你可以先看图，再跑一次只填表的命令。聚宽抓取逻辑留到下一步设计。

![从聚宽信号到模拟委托](docs/architecture.svg)

[单独打开架构图](docs/architecture.svg) · [聚宽数据约定](docs/signals.md) · [执行原理、故障处理和测试](docs/operations.md)

## 第一次跑，先看草稿

1. 在 BlueStacks 打开同花顺普通版，进入「交易 → 模拟」。看见「模拟练习区」后关掉活动弹窗。也可以从该账户的模拟买入或卖出表单开始。
2. 在 Mac 终端依次执行下面的命令。只用 Python 标准库和 BlueStacks 自带的 ADB。已在本机 Python 3.14、BlueStacks Air 5.21.795、同花顺 11.69.03 上验证。

```bash
cd ~/workspace/jq-blue-trader
python3 -m trader inspect
mkdir -p inbox
python3 -m trader example buy > inbox/buy.json
cat inbox/buy.json
python3 -m trader check inbox/buy.json
python3 -m trader fill inbox/buy.json
```

3. 等待终端显示“模拟表单回读一致。未点击提交。”期间不要切换 App、点击屏幕或同时运行其他自动化工具。每次读取控件树需要几秒，完整流程可能要半分钟。
4. 在屏幕上对照文件检查方向、股票、价格和数量。可以手动清空数量或返回。**不要在手动提交后再执行 send**，程序无法检测你在 App 中的手工操作。

示例取自调试数据，600000、11.00 元、100 股只用于验证输入。日期由 example 按北京时间生成，价格不会自动刷新。若价格已经越过页面显示的涨跌停范围，脚本会停，请先核查模拟报价。调试卖出时将 example buy 改成 example sell 并另存为 sell.json，没有可卖股数会被拦截。

## 选择执行深度

| 命令 | 做什么 | 是否可能产生模拟委托 |
|---|---|---|
| `example buy` / `example sell` | 打印当天的示例 JSON | 否 |
| `check 文件` | 离线检查字段和金额 | 否 |
| `inspect` | 只读检查模拟器和页面 | 否 |
| `fill 文件` | 打开对应方向、填单、回读，不触碰提交按钮 | 否 |
| `send 文件 --confirm-sim 编号` | 重新校验、填单、记账，点击一次标有「模拟炒股」的按钮 | **是** |
| `history` / `resolve` | 查询和登记本地核对结果 | 否 |

所有命令都以 `python3 -m trader` 开头。项目没有定时任务，不会监视目录自动下单。每次调用只处理一个文件。

**实测范围**　模拟器买入填单和卖出数量不足拦截已通过。提交路径只做了离线测试，未向同花顺发出委托。App 如有二次确认，需要你自行核对。当前没有自动确认、成交对账、撤单或实盘功能。首次使用 send 前请阅读[核对流程](docs/operations.md)。

## 从哪里读代码

| 文件 | 先看这里 |
|---|---|
| [trader/__main__.py](trader/__main__.py) | `main` 根据命令选择执行深度 |
| [trader/signal.py](trader/signal.py) | `Signal.validate` 定义允许的信号 |
| [trader/execution.py](trader/execution.py) | `Executor.fill` 依次完成选股、填价、填量和回读，`send_simulated` 单独控制提交 |
| [trader/screen.py](trader/screen.py) | `Screen` 把同花顺界面的控件翻译为股票、方向和数量 |
| [trader/device.py](trader/device.py) | `Device` 连接本机 127.0.0.1:5555，读取页面并点击控件中心 |
| [trader/journal.py](trader/journal.py) | `reserve` 在点击前保存一条待核对记录 |
| [tests/test_trader.py](tests/test_trader.py) | 构造页面，离线演练成功和失败路径 |

要暂停后续操作，在项目目录运行 `touch STOP`。恢复前核对当前表单与委托，确认安全后把 STOP 改名移走。已经送达模拟器的点击不会被撤销。

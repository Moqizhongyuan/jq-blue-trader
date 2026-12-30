# 明天接聚宽时，爬虫需要输出什么

交易脚本不依赖页面结构。爬虫只要把一条**已经确定的模拟委托**写进 UTF-8 JSON，接着调用 `check` 就能验证接口。HTML、登录凭据、Cookie、验证码都不需要传给交易端。

## 一份文件一笔

```json
{
  "id": "jq-20261230-001",
  "date": "2026-12-30",
  "code": "600000",
  "name": "浦发银行",
  "side": "BUY",
  "limit": "11.00",
  "shares": 100
}
```

| 字段 | 类型 | 约定 |
|---|---|---|
| id | 字符串 | 1 至 64 个英文字母、数字、下划线或短横线。同一条指令无论抓几次，编号都要一致 |
| date | 字符串 | 计划执行日，北京时间 YYYY-MM-DD。过期或未来日期拒绝执行 |
| code | 字符串 | 6 位数字，保留开头的零。当前只放行 600、601、603、605、000、001、002、003 开头的代码 |
| name | 字符串 | 必须与同花顺页面展示的股票名称完全一致 |
| side | 字符串 | BUY 买入，SELL 卖出 |
| limit | 字符串 | 每股限价，单位元，两位小数。禁止使用复权价格直接下单 |
| shares | 整数 | 本次增减的股数。当前限定 100 到 10000 股，100 股的整数倍 |

这些范围和单笔 2 万元上限是第一版的项目设置，集中在 [Signal.validate](../trader/signal.py)。金额按限价乘股数校验，未计费用。当前不校验交易日历、时段、停牌状态、累计仓位或信号在当天是否过时。日期相同不保证信号仍然有效。

## 爬虫设计时先弄清两件事

1. **页面是交易指令还是目标持仓？** 例如页面写“目标 1000 股”，账户已有 700 股，另有 100 股买入委托未成交。若策略规定把未成交单计入目标，待买量才是 200 股。只有明确账户状态和策略规则后才能计算差量。缺持仓、缺价格、方向含糊时保留原始信息供核查，不生成可执行文件。
2. **如何判断一条信号是否已经处理？** 优先使用来源的持久编号。没有编号时约定由策略、执行日、源记录序号组合，不用每次抓取的当前时刻。脚本还会拦截同一天、同代码、同方向、同价格和同股数的重复提交，即便换了编号也会拦截。

## 爬虫与交易端分开调试

以下示例在项目根目录运行。它把已解析好的字典写入临时文件，再一次性改成最终文件名，避免读到写了一半的数据。爬虫仅写文件，不传递任何 ADB 命令、运行模式或确认参数。

```python
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from trader.signal import Signal

def export_signal(row):
    signal = Signal(**row)
    signal.validate()
    folder = Path("inbox")
    folder.mkdir(exist_ok=True)
    target = folder / f"{signal.id}.json"
    with NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as f:
        json.dump(row, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(target)
    return target
```

先对指定文件运行 `python3 -m trader check 文件路径`。输出校验通过后，再单独用 fill 对照模拟表单。接口不接受额外字段、重复 JSON 键、批量列表、买卖百分比或市价指令。

[返回操作指南](../README.md)

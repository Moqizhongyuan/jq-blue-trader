"""爬虫和交易端之间唯一的数据协议。金额计算使用 Decimal。"""
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path


class Stop(Exception):
    """无法确认下一步时停止，交给使用者核查。"""


def require(ok, message):
    if not ok:
        raise Stop(message)


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def unique_keys(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 有重复字段")
    return dict(pairs)


@dataclass(frozen=True)
class Signal:
    id: str
    date: str
    code: str
    name: str
    side: str
    limit: str
    shares: int

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        require(type(data) is dict and set(data) == set(cls.__annotations__),
                "每个文件只放一条信号，字段请对照 examples/buy.json")
        order = cls(**data)
        order.validate()
        return order

    def validate(self):
        for field, value in asdict(self).items():
            if field != "shares":
                require(type(value) is str, f"{field} 必须是字符串")
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.id), "非法信号编号")
        require(self.date == today(), "执行日期必须是今天（北京时间）")
        require(self.side in ("BUY", "SELL"), "方向必须是 BUY 或 SELL")
        require(re.fullmatch(r"(?:600|601|603|605|000|001|002|003)[0-9]{3}", self.code),
                "当前只支持配置范围内的沪深主板股票代码")
        require(0 < len(self.name) <= 20 and self.name.strip() == self.name, "股票名称为空或格式错误")
        require(re.fullmatch(r"(?:0|[1-9][0-9]{0,4})\.[0-9]{2}", self.limit)
                and self.price > 0, "限价须为正数，并保留两位小数")
        require(type(self.shares) is int and 0 < self.shares <= 10000 and self.shares % 100 == 0,
                "当前仅接受 100 至 10000 股，且须为 100 的整数倍")
        require(self.amount <= 20000, "超过项目单笔限额 20000 元")

    @property
    def price(self):
        return Decimal(self.limit)

    @property
    def amount(self):
        return self.price * self.shares

    @property
    def action(self):
        return {"BUY": "买入", "SELL": "卖出"}[self.side]

    def summary(self):
        return (f"{self.id}  模拟{self.action} {self.code} {self.name}  "
                f"{self.shares} 股 × {self.limit} 元 = {self.amount} 元（未计费用）")

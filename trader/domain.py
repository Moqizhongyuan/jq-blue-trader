"""交易域。这里不访问文件、数据库或设备。"""
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Literal, Optional


class Stop(Exception):
    """无法确认下一步时停止，交给使用者核查。"""


def require(ok, message):
    if not ok:
        raise Stop(message)


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


@dataclass(frozen=True)
class Order:
    id: str
    date: str
    code: str
    name: str
    side: str
    limit: str
    shares: int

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
        return (f"{self.id}  {self.action} {self.code} {self.name}  "
                f"{self.shares} 股 × {self.limit} 元 = {self.amount} 元（未计费用）")

    def check_price_range(self, low: Decimal, high: Decimal):
        require(0 < low <= self.price <= high, f"限价超出页面范围 {low} 至 {high}")

    def check_quantity(self, available: int):
        label = "可买" if self.side == "BUY" else "可卖"
        require(type(available) is int and available >= self.shares,
                f"可用数量不足，页面显示{label}{available}股")


@dataclass(frozen=True)
class Balance:
    """人民币账户资金快照。时间是读取时刻。"""
    account_tail: str
    total_assets: Decimal
    market_value: Decimal
    available_cash: Decimal
    withdrawable_cash: Decimal
    floating_pnl: Decimal
    observed_at: datetime

    def __post_init__(self):
        require(isinstance(self.account_tail, str) and re.fullmatch(r"[0-9]{4}", self.account_tail),
                "交易账号尾号无效")
        for amount in (self.total_assets, self.market_value, self.available_cash,
                       self.withdrawable_cash, self.floating_pnl):
            require(isinstance(amount, Decimal) and amount.is_finite()
                    and amount.as_tuple().exponent >= -2, "无效的账户金额")

        require(min(self.total_assets, self.market_value, self.available_cash,
                    self.withdrawable_cash) >= 0, "普通账户金额不能为负")

    def check_funds(self, order: Order):
        require(order.side == "BUY", "仅买入预检资金")
        require(order.amount <= self.available_cash, "可用资金不足（按限价乘股数，未计费用）")


@dataclass(frozen=True)
class Draft:
    """设备已回读的草稿，绝不代表委托已受理。"""
    order: Order
    account_tail: str
    available_shares: int

    def verify(self, expected: Order, account: str):
        expected.validate()
        require(self.account_tail == account, "交易账户发生变化")
        require(self.order == expected, "草稿与原委托不一致")
        expected.check_quantity(self.available_shares)


@dataclass(frozen=True)
class Submission:
    """委托回执。已提交仍可能未成交。"""
    order: Order
    status: Literal["SUBMITTED", "REJECTED", "UNKNOWN"]
    message: str
    entrust_id: Optional[str] = None

    def __post_init__(self):
        require(self.status in ("SUBMITTED", "REJECTED", "UNKNOWN"), "未知委托状态")
        require(bool(self.entrust_id) == (self.status == "SUBMITTED"), "委托编号与回执状态不符")


@dataclass(frozen=True)
class CancelTarget:
    entrust_id: str
    order_id: str
    day: str
    account: str
    code: str
    action: str
    limit: str
    shares: int
    reserved: str
    received: str


@dataclass(frozen=True)
class Cancellation:
    entrust_id: str
    status: Literal["CANCELLED", "REJECTED", "UNKNOWN"]
    message: str

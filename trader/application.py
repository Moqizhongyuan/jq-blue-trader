"""交易用例与端口。策略只需要 TradingService，无需知道手机控件和 SQL。"""
from typing import Protocol

from .domain import Balance, Draft, Order, require


class TradingPort(Protocol):
    def balance(self) -> Balance: ...
    def prepare(self, order: Order, account: str) -> Draft: ...
    def review(self, order: Order, account: str) -> Draft: ...
    def click_once(self, order: Order, account: str) -> None: ...


class OrderJournal(Protocol):
    def check(self, order: Order) -> None: ...
    def reserve(self, order: Order, account: str) -> None: ...


class TradingService:
    def __init__(self, port: TradingPort, journal: OrderJournal):
        self.port = port
        self.journal = journal
        self._account_tail = None

    def balance(self) -> Balance:
        snapshot = self.port.balance()
        if self._account_tail is None:
            self._account_tail = snapshot.account_tail
        require(snapshot.account_tail == self._account_tail, "会话期间模拟账户发生变化")
        return snapshot

    def buy(self, order: Order) -> Draft:
        require(order.side == "BUY", "买入用例只接受 BUY")
        return self.fill(order)

    def sell(self, order: Order) -> Draft:
        require(order.side == "SELL", "卖出用例只接受 SELL")
        return self.fill(order)

    def fill(self, order: Order) -> Draft:
        order.validate()
        self.journal.check(order)
        snapshot = self.balance()
        if order.side == "BUY":
            snapshot.check_funds(order)
        draft = self.port.prepare(order, snapshot.account_tail)
        draft.verify(order, snapshot.account_tail)
        return draft

    def send(self, order: Order, confirmation: str) -> None:
        """单独、显式的模拟提交用例。绝不根据点击推断结果。"""
        order.validate()
        require(confirmation == order.id, "请提供与信号编号一致的 --confirm-sim")
        draft = self.fill(order)
        self.port.review(order, draft.account_tail).verify(order, draft.account_tail)
        self.journal.reserve(order, draft.account_tail)
        self.port.click_once(order, draft.account_tail)

"""交易用例与端口。策略只需要 TradingService，无需知道手机控件和 SQL。"""
import re
from subprocess import SubprocessError
from typing import Protocol
from xml.etree.ElementTree import ParseError

from .domain import Balance, Cancellation, CancelTarget, Draft, Order, Stop, Submission, require


class TradingPort(Protocol):
    mode: str
    def balance(self) -> Balance: ...
    def prepare(self, order: Order, account: str) -> Draft: ...
    def review(self, order: Order, account: str) -> Draft: ...
    def click_once(self, order: Order, account: str) -> None: ...
    def submit(self, order: Order, account: str) -> Submission: ...
    def prepare_cancel(self, target: CancelTarget) -> tuple: ...
    def confirm_cancel(self, target: CancelTarget, dialog: tuple) -> Cancellation: ...


class OrderJournal(Protocol):
    def check(self, order: Order) -> None: ...
    def reserve(self, order: Order, account: str) -> None: ...
    def finish(self, result: Submission) -> None: ...
    def cancel_target(self, entrust_id: str) -> CancelTarget: ...
    def reserve_cancel(self, target: CancelTarget) -> None: ...
    def finish_cancel(self, target: CancelTarget, result: Cancellation) -> None: ...


class TradingService:
    def __init__(self, port: TradingPort, journal: OrderJournal):
        self.port = port
        self.journal = journal
        self._account_tail = None

    @property
    def mode(self) -> str:
        return self.port.mode

    def balance(self) -> Balance:
        snapshot = self.port.balance()
        if self._account_tail is None:
            self._account_tail = snapshot.account_tail
        require(snapshot.account_tail == self._account_tail, "会话期间交易账户发生变化")
        return snapshot

    # TODO: 接入决策域时，通过 ADB 查询同花顺的持仓、委托状态和成交记录，
    # 由决策域据此生成 Order。当前测试先手动构造 Order。
    def buy(self, order: Order) -> Submission:
        """向当前交易环境提交买单并读取回执。只预览请调用 fill。"""
        require(order.side == "BUY", "买入用例只接受 BUY")
        return self._trade(order)

    def sell(self, order: Order) -> Submission:
        """向当前交易环境提交卖单并读取回执。只预览请调用 fill。"""
        require(order.side == "SELL", "卖出用例只接受 SELL")
        return self._trade(order)

    def cancel(self, entrust_id: str) -> Cancellation:
        """仅撤销本机有明确合同号的当日单笔模拟委托。"""
        require(self.mode == "simulation", "实盘撤单尚不能核实合同号，已停止")
        require(isinstance(entrust_id, str) and re.fullmatch(r"[0-9]{1,32}", entrust_id),
                "请输入完整的数字合同号")
        target = self.journal.cancel_target(entrust_id)
        require(self._account_tail in (None, target.account), "会话期间交易账户发生变化")
        dialog = self.port.prepare_cancel(target)
        self._account_tail = target.account
        self.journal.reserve_cancel(target)
        try:
            result = self.port.confirm_cancel(target, dialog)
            require(result.entrust_id == entrust_id, "撤单回执合同号不符")
        except (Stop, OSError, SubprocessError, ParseError) as exc:
            return Cancellation(entrust_id, "UNKNOWN", f"{exc}。请核对当日委托，禁止重发")
        if result.status != "UNKNOWN":
            self.journal.finish_cancel(target, result)
        return result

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
        """保留命令行单次点击语义，后续由人核对。"""
        require(self.mode == "simulation", "--confirm-sim 只能用于模拟交易")
        order.validate()
        require(confirmation == order.id, "请提供与信号编号一致的 --confirm-sim")
        account = self._reserve(order)
        self.port.click_once(order, account)

    def _reserve(self, order: Order) -> str:
        draft = self.fill(order)
        self.port.review(order, draft.account_tail).verify(order, draft.account_tail)
        self.journal.reserve(order, draft.account_tail)
        return draft.account_tail

    def _trade(self, order: Order) -> Submission:
        account = self._reserve(order)
        try:
            result = self.port.submit(order, account)
            require(result.order == order, "回执与原委托不一致")
        except (Stop, OSError, SubprocessError, ParseError) as exc:
            return Submission(order, "UNKNOWN", f"{exc}。请核对当前账户的委托，禁止重发")
        if result.status != "UNKNOWN":
            self.journal.finish(result)
        return result

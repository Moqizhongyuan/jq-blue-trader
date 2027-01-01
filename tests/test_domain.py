"""用合成持仓页和内存端口验证交易用例，不需要模拟器。"""
from dataclasses import replace
from decimal import Decimal
import json
from unittest import TestCase
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
from io import StringIO

from trader.application import TradingService, OrderJournal, TradingPort
from trader.domain import Draft, Stop
from trader.execution import Executor
from trader.screen import Screen, by_id
from trader.__main__ import main
from tests.test_trader import FakeDevice, form, holdings, order, node


class BalanceTests(TestCase):
    def test_read_cells_by_label(self):
        b = Screen(holdings()).balance()
        self.assertEqual(b.total_assets, Decimal("10000.00"))
        self.assertEqual(b.market_value, Decimal("6000.00"))
        self.assertEqual(b.available_cash, Decimal("2000.00"))
        self.assertEqual(b.withdrawable_cash, Decimal("500.00"))
        self.assertEqual(b.floating_pnl, Decimal("-30.01"))
        self.assertIsNotNone(b.observed_at.tzinfo)

    def test_reject_corrupt_amounts(self):
        for text in ("", "--", "**", "NaN", "1,3.00", "20.002", "-1.00", "12元"):
            with self.subTest(text), self.assertRaises(Stop):
                Screen(holdings(cash=text)).balance()

    def test_reject_wrong_context(self):
        with self.assertRaises(Stop):
            Screen(holdings(currency="港币账户")).balance()
        root = holdings()
        cell = by_id(root, "keyong_cell_item")
        by_id(cell, "capital_cell_title").set("text", "总资产")
        with self.assertRaises(Stop):
            Screen(root).balance()
        root = holdings()
        node(by_id(root, "keyong_cell_item"), "capital_cell_value", "1.00")
        with self.assertRaises(Stop):
            Screen(root).balance()

    def test_navigate_and_protect_existing_quantity(self):
        device = FakeDevice(form())
        with self.assertRaisesRegex(Stop, "草稿"):
            Executor(device).balance()
        self.assertEqual(device.actions, [])
        start = form(shares="数量")
        node(by_id(start, "frame_layout"), "btn", "持仓")
        with self.assertRaisesRegex(Stop, "账户发生变化"):
            Executor(FakeDevice(start, holdings(account="**9876"))).balance()

    def test_balance_json(self):
        output = StringIO()
        with patch("trader.__main__.trading") as connect, patch("sys.argv", ["trader", "balance", "--json"]), redirect_stdout(output):
            connect.return_value.__enter__.return_value.balance.return_value = Screen(holdings()).balance()
            connect.return_value.__enter__.return_value.mode = "simulation"
            main()
        data = json.loads(output.getvalue())
        self.assertNotIn("account_tail", data)
        self.assertEqual(data["available_cash"], "2000.00")


class TradingTests(TestCase):
    def setUp(self):
        self.log = Mock(spec=OrderJournal)
        self.port = Mock(spec=TradingPort)
        self.port.balance.return_value = Screen(holdings()).balance()
        self.app = TradingService(self.port, self.log)

    def test_strategy_cannot_accidentally_switch_accounts(self):
        self.app.balance()
        self.port.balance.return_value = Screen(holdings(account="**9876")).balance()
        with self.assertRaisesRegex(Stop, "会话期间"):
            self.app.buy(order())
        self.port.prepare.assert_not_called()

    def test_buy_checks_cash_not_assets(self):
        self.port.balance.return_value = Screen(holdings("1099.99")).balance()
        with self.assertRaisesRegex(Stop, "可用资金不足"):
            self.app.buy(order())
        self.port.prepare.assert_not_called()
        self.log.reserve.assert_not_called()

    def test_fill_both_sides_draft_only(self):
        for side in ("BUY", "SELL"):
            cmd = replace(order(), side=side)
            cash = "0.00" if side == "SELL" else "1100.00"
            self.port.balance.return_value = Screen(holdings(cash)).balance()
            draft = Draft(cmd, "1234", 100)
            self.port.prepare.return_value = draft
            self.assertEqual(self.app.fill(cmd), draft)
        self.log.reserve.assert_not_called()
        self.port.click_once.assert_not_called()

    def test_side_mismatch(self):
        with self.assertRaises(Stop):
            self.app.sell(order())
        with self.assertRaises(Stop):
            self.app.buy(replace(order(), side="SELL"))
        self.port.balance.assert_not_called()

    def test_changed_account_and_bad_draft(self):
        for bad in (Draft(order(), "0000", 100), Draft(order(), "1234", 0),
                    Draft(replace(order(), shares=200), "1234", 1000)):
            self.port.prepare.return_value = bad
            with self.assertRaises(Stop):
                self.app.fill(order())

    def test_switch_before_order(self):
        device = FakeDevice(holdings(), holdings(account="**9876"))
        with self.assertRaisesRegex(Stop, "账户发生变化"):
            TradingService(Executor(device), self.log).buy(order())
        self.assertEqual(device.actions, [])

    def test_last_read_prevents_click(self):
        device = FakeDevice(holdings(), holdings(), form(), form(), form(shares="200"))
        with self.assertRaisesRegex(Stop, "回读不符"):
            TradingService(Executor(device), self.log).send(order(), order().id)
        self.log.reserve.assert_called_once()
        self.assertEqual(device.actions, ["btn"])

    def test_sell_with_sufficient_shares(self):
        sell = replace(order(), side="SELL")
        frame = form(action="卖出", capacity="可卖1,000股", shares="数量")
        device = FakeDevice(holdings("0.00"), holdings("0.00"), frame,
                            form(action="卖出", capacity="可卖1,000股", shares="数量", focus="stockvolume"),
                            form(action="卖出", capacity="可卖1,000股"))
        draft = TradingService(Executor(device), self.log).fill(sell)
        self.assertEqual(draft.available_shares, 1000)
        self.assertEqual(device.actions, ["btn", "", "100"])

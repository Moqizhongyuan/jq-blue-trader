"""用临时配置和合成页面验证环境切换，不连接同花顺。"""
from contextlib import ExitStack
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.test_submission import WindowDevice, dialog
from tests.test_trader import FakeDevice, holdings, form, order
from trader.__main__ import main
from trader.device import Device
from trader.domain import Stop
from trader.journal import journal
from trader.screen import by_id, Screen
from trader.session import trading


def live_holdings(broker="平安证券", account="**1234"):
    root = holdings(account=account)
    by_id(root, "page_title_view").set("text", broker)
    return root


def live_form(cmd, broker="平安证券"):
    capacity = "可买500股" if cmd.side == "BUY" else "可卖100股"
    return form(action=cmd.action, capacity=capacity, title=broker, label=f"{cmd.action}({broker})")


class ModeTests(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ))
        os.environ.pop("BLUE_TRADER_ACCOUNTS", None)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.config = root / "trading.json"
        self.state = root / "state"
        stack.enter_context(patch("trader.device.ROOT", root))
        stack.enter_context(patch("trader.device.EMBEDDED", False))
        stack.enter_context(patch("trader.config.CONFIG", self.config))
        stack.enter_context(patch("trader.session.STATE", self.state))
        stack.enter_context(patch("trader.__main__.STATE", self.state))
        self.device = stack.enter_context(patch("trader.session.Device"))

    def test_invalid_config_never_connects(self):
        for data in (None, "", "null", "[]", "{}", '{"mode":false}', '{"mode":"LIVE"}',
                     '{"mode":"live","broker":null}', '{"mode":"live","broker":"其他证券"}',
                     '{"mode":"live","broker":"平安证券","broker":"平安证券"}',
                     '{"mode":"live","mode":"simulation"}', '{"mode":"live","unexpected":1}'):
            if data is not None:
                self.config.write_text(data)
            with self.subTest(data), self.assertRaisesRegex(Stop, "trading.json"), trading():
                self.fail("无效配置不应开启会话")
        self.device.assert_not_called()

    def test_simulation_refuses_live_and_live_refuses_simulation(self):
        self.config.write_text('{"mode":"simulation"}')
        self.device.return_value = FakeDevice(live_holdings())
        with trading() as service:
            self.assertEqual(service.mode, "simulation")
            with self.assertRaises(Stop):
                service.buy(order())
        self.assertEqual(self.device.return_value.actions, [])
        self.config.write_text('{"mode":"live"}')
        for frame in (holdings(), form(), live_form(order()), live_holdings("交易"), live_holdings("模拟证券")):
            self.device.return_value = FakeDevice(frame)
            with self.subTest(frame), self.assertRaises(Stop), trading():
                self.fail("未验证实盘持仓页")
            self.assertEqual(self.device.return_value.actions, [])
        self.assertFalse((self.state / "live").exists())

    def test_only_ping_an_can_start_live_session(self):
        for config in ('{"mode":"live"}', '{"mode":"live","broker":"平安证券"}'):
            self.config.write_text(config)
            for broker in ("其他证券", "平安证券登录", "平安", "非平安证券"):
                self.device.return_value = FakeDevice(live_holdings(broker))
                with self.subTest(config=config, broker=broker), self.assertRaisesRegex(Stop, "平安证券"), trading():
                    self.fail("不能使用其他券商启动实盘会话")
                self.assertEqual(self.device.return_value.actions, [])
        self.assertFalse((self.state / "live").exists())

    def test_simulation_commands_never_submit_live(self):
        self.config.write_text('{"mode":"live"}')
        with patch("sys.argv", ["trader", "send", "x.json", "--confirm-sim", "demo"]):
            with self.assertRaisesRegex(Stop, "mode=live"):
                main()
        self.device.assert_not_called()
        self.device.return_value = FakeDevice(live_holdings())
        with trading() as service, self.assertRaisesRegex(Stop, "只能用于模拟"):
            service.send(order(), order().id)
        self.assertEqual(self.device.return_value.actions, [])

    def test_live_uses_adb_and_separate_records(self):
        self.config.write_text('{"mode":"live","broker":"平安证券"}')
        for side in ("BUY", "SELL"):
            cmd = replace(order(), id=side, side=side)
            frame = live_form(cmd)
            device = WindowDevice(live_holdings(), live_holdings(), live_holdings(), frame, frame, frame,
                                  dialog(cmd), dialog(cmd, "委托已提交，合同号为：12345"), initial_reads=6)
            self.device.return_value = device
            with trading() as service:
                self.assertEqual(service.mode, "live")
                submit = service.buy if side == "BUY" else service.sell
                self.assertEqual(submit(cmd).entrust_id, "12345")
                with self.assertRaisesRegex(Stop, "不重复"):
                    submit(cmd)
            self.device.assert_called_with(mode="live")
            self.assertEqual(device.actions, ["btn", "btn_transaction", "确认" + cmd.action, "确定"])
        self.assertFalse((self.state / "orders.sqlite3").exists())
        with journal(self.state / "live") as db:
            self.assertEqual(db.execute("SELECT id,status FROM orders ORDER BY id").fetchall(),
                             [("BUY", "SUBMITTED"), ("SELL", "SUBMITTED")])

    def test_live_requires_stable_broker_account_and_button(self):
        self.config.write_text('{"mode":"live"}')
        for frame in (live_holdings("乙方证券"), live_holdings(account="**9999")):
            self.device.return_value = FakeDevice(live_holdings(), frame)
            with trading() as service, self.assertRaisesRegex(Stop, "实盘券商不符|账户发生变化"):
                service.buy(order())
            self.assertEqual(self.device.return_value.actions, [])
        for label in ("买入", "买入(模拟炒股)", "买入(乙方证券)", "卖出(平安证券)"):
            with self.subTest(label), self.assertRaises(Stop):
                Screen(form(title="平安证券", label=label), mode="live")

    def test_broker_change_before_submit_stops_click(self):
        self.config.write_text('{"mode":"live","broker":"平安证券"}')
        cmd = order()
        frame = live_form(cmd)
        device = WindowDevice(live_holdings(), live_holdings(), live_holdings(), frame, frame,
                              live_form(cmd, "其他证券"), initial_reads=6)
        self.device.return_value = device
        with trading() as service:
            result = service.buy(cmd)
            self.assertEqual(result.status, "UNKNOWN")
            self.assertIn("实盘券商不符", result.message)
        self.assertEqual(device.actions, ["btn"])

    def test_config_change_stops_device_input(self):
        self.config.write_text('{"mode":"simulation"}')
        with patch.object(Device, "__init__", return_value=None):
            device = Device()
        device.mode = "live"
        with patch.object(device, "adb", return_value="mCurrentFocus=com.hexin.plat.android/.Hexin") as adb:
            with self.assertRaisesRegex(Stop, "交易环境已改变"):
                device.input("tap", "1", "1")
            adb.assert_called_once_with("shell", "dumpsys", "window")

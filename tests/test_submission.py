"""一次调用买卖的离线演练。仅使用合成页面和临时账本。"""
from contextlib import ExitStack, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from trader.__main__ import main
from trader.application import TradingService
from trader.device import Device, trading_windows, volume_keypad
from trader.domain import Draft, Stop
from trader.execution import Executor
from trader.journal import SQLiteJournal, journal
from trader.screen import by_id, matches
from tests.test_trader import FakeDevice, form, holdings, node, order


def page(cmd):
    return form(action=cmd.action, capacity="可买500股" if cmd.side == "BUY" else "可卖100股")


def dialog(cmd, message=None, title=None, extra=False):
    root = ET.Element("hierarchy")
    box = node(root, "content")
    if message is None:
        box = node(box, "dialog_layout")
        node(box, "dialog_title", title or f"委托{cmd.action}确认")
        for key, label, text in [("stock_name", "名称", cmd.name), ("stock_code", "代码", cmd.code),
                                 ("number", "数量", str(cmd.shares)), ("price", "价格", cmd.limit)]:
            node(box, key, label)
            node(box, key + "_value", text)
        node(box, "confirm_tips", "您是否确认以上委托？")
        node(box, "cancel_btn", "取消", clickable="true")
        node(box, "ok_btn", "确认" + cmd.action, clickable="true", enabled="true")
    else:
        node(box, "dialog_title", title or "系统信息")
        node(box, "prompt_content", message)
        node(box, "ok_btn", "确定", clickable="true", enabled="true")
    if extra:
        node(root[0], "overlay", "意外弹层", clickable="true")
    return root


class WindowDevice(FakeDevice):
    def __init__(self, *frames, initial_reads=5):
        super().__init__(*frames)
        windows = [("base",)]
        for frame in frames[initial_reads:]:
            layout = ("base",) if matches(frame, "frame_layout") else ("popup", "base")
            windows.extend([layout, layout])
        self.layouts = iter(windows)

    def windows(self):
        return next(self.layouts)

    def tap(self, n, *, expected_windows=None):
        self.actions.append(n.get("text") if n.get("resource-id").endswith("/ok_btn")
                            else n.get("resource-id").split("/")[-1])


class SubmissionTests(TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

    def service(self, cmd, *responses):
        folder = self.stack.enter_context(TemporaryDirectory())
        self.db = self.stack.enter_context(journal(Path(folder)))
        device = WindowDevice(holdings(), holdings(), page(cmd), page(cmd), page(cmd), *responses)
        return TradingService(Executor(device), SQLiteJournal(self.db)), device

    def test_single_call_each_side(self):
        for side in ("BUY", "SELL"):
            cmd = replace(order(), id=side, side=side)
            app, device = self.service(cmd, dialog(cmd), page(cmd), dialog(cmd, "委托已提交，合同号为：0012"))
            result = (app.buy if side == "BUY" else app.sell)(cmd)
            self.assertEqual((result.status, result.entrust_id), ("SUBMITTED", "0012"))
            self.assertEqual(self.db.execute("SELECT status,entrust_id FROM orders WHERE id=?",
                                             (side,)).fetchone(), ("SUBMITTED", "0012"))
            with self.assertRaises(Stop):
                (app.buy if side == "BUY" else app.sell)(cmd)
            self.assertEqual(device.actions, ["btn", "btn_transaction", "确认" + cmd.action, "确定"])

    def test_rejection_without_confirmation(self):
        app, device = self.service(order(), dialog(order(), "委托失败：资金不足"))
        self.assertEqual(app.buy(order()).status, "REJECTED")
        self.assertEqual(device.actions, ["btn", "btn_transaction", "确定"])

    def test_untrusted_dialog_never_confirmed(self):
        cmd = order()
        bad_button = dialog(cmd)
        by_id(bad_button, "ok_btn").set("text", "确认卖出")
        for bad in (bad_button, dialog(cmd, extra=True), dialog(cmd, "委托已提交，合同号为："),
                    dialog(cmd, title="委托卖出确认"), dialog(cmd, "委托成功"),
                    dialog(replace(cmd, limit="11.01")), dialog(replace(cmd, shares=200)),
                    dialog(replace(cmd, code="600001")), dialog(replace(cmd, name="其他"))):
            with self.subTest(bad):
                app, device = self.service(cmd, bad)
                self.assertEqual(app.buy(cmd).status, "UNKNOWN")
                with self.assertRaisesRegex(Stop, "核对"):
                    app.buy(replace(cmd, id="next", shares=200))
                self.assertEqual(device.actions, ["btn", "btn_transaction"])

    def test_repeated_confirmation_and_missing_receipt(self):
        cmd = order()
        for responses in ((dialog(cmd), dialog(cmd)), (dialog(cmd), page(cmd), page(cmd), page(cmd))):
            app, device = self.service(cmd, *responses)
            self.assertEqual(app.buy(cmd).status, "UNKNOWN")
            self.assertEqual(device.actions.count("确认买入"), 1)

    def test_different_base_window(self):
        app, device = self.service(order(), dialog(order()))
        device.layouts = iter([("base",), ("popup", "other")])
        self.assertEqual(app.buy(order()).status, "UNKNOWN")
        self.assertEqual(device.actions, ["btn", "btn_transaction"])

    def test_window_order_and_focus(self):
        name = "u0 com.hexin.plat.android/com.hexin.plat.android.Hexin"
        dump = (f"mCurrentFocus=Window{{a1 {name}}}\n"
                f"Window #7 Window{{a1 {name}}}:\nWindow #8 Window{{b1 {name}}}:")
        self.assertEqual(trading_windows(dump), ("a1", "b1"))
        with self.assertRaises(Stop):
            trading_windows(dump.replace("Focus=Window{a1", "Focus=Window{c1"))

    def test_keypad_does_not_relax_submit_window_guard(self):
        name = "u0 com.hexin.plat.android/com.hexin.plat.android.Hexin"
        dump = (f"mCurrentFocus=Window{{b {name}}}\nWindow #5 Window{{a {name}}}:\n"
                "mAttrs={(fillxwrap) gr=BOTTOM CENTER_VERTICAL ty=APPLICATION fmt=TRANSPARENT\n"
                "fl=NOT_FOCUSABLE SPLIT_TOUCH\nisVisible=true\n"
                f"Window #7 Window{{b {name}}}:\nmAttrs={{ty=BASE_APPLICATION}}")
        self.assertEqual(volume_keypad(dump), ("a", "b"))
        with self.assertRaises(Stop):
            trading_windows(dump)
        for marker in ("BOTTOM", "NOT_FOCUSABLE", "isVisible=true", "ty=BASE_APPLICATION"):
            self.assertIsNone(volume_keypad(dump.replace(marker, "")))
        device = Device.__new__(Device)
        device.mode = "live"
        with self.assertRaises(Stop):
            device.dismiss_volume_keypad()
        device.mode = "simulation"
        with patch.object(device, "adb", side_effect=[dump, dump.replace("Window{a ", "Window{c ")]) as adb, \
                patch("trader.device.check_device"), patch("trader.device.check_stop"), \
                self.assertRaisesRegex(Stop, "窗口已变化"):
            device.dismiss_volume_keypad()
        self.assertEqual(adb.call_count, 2)

    def test_sell_with_keypad_after_cancellation(self):
        from tests.test_cancellation import listing
        start = listing("全部撤单")
        node(by_id(start, "frame_layout"), "btn", "持仓")
        cmd = replace(order(), side="SELL")
        focused = page(cmd)
        by_id(focused, "stockvolume")[0].set("focused", "true")
        device = WindowDevice(start, holdings(), holdings(), focused, page(cmd), page(cmd), page(cmd),
                              dialog(cmd), dialog(cmd, "委托已提交，合同号为：0013"), initial_reads=7)
        folder = self.stack.enter_context(TemporaryDirectory())
        db = self.stack.enter_context(journal(Path(folder)))
        service = TradingService(Executor(device), SQLiteJournal(db))
        with patch.object(device, "dismiss_volume_keypad", create=True, return_value=True) as dismiss:
            result = service.sell(cmd)
        dismiss.assert_called_once()
        self.assertEqual((result.status, result.entrust_id), ("SUBMITTED", "0013"))
        self.assertEqual(device.actions.count("确认卖出"), 1)

    def test_disconnect_after_reservation(self):
        app, device = self.service(order())
        with patch.object(device, "tap", side_effect=[None, TimeoutError()]):
            self.assertEqual(app.buy(order()).status, "UNKNOWN")
        self.assertEqual(self.db.execute("SELECT status FROM orders").fetchone(), ("UNKNOWN",))

    def test_receipt_survives_dismiss_failure(self):
        app, device = self.service(order(), dialog(order(), "委托已提交，合同号为：0012"))
        with patch.object(device, "tap", side_effect=[None, None, TimeoutError()]):
            result = app.buy(order())
        self.assertEqual(result.status, "SUBMITTED")
        self.assertIn("手动关闭", result.message)
        self.assertEqual(self.db.execute("SELECT entrust_id FROM orders").fetchone(), ("0012",))

    def test_old_journal_keeps_pending_rows(self):
        folder = Path(self.stack.enter_context(TemporaryDirectory()))
        db = sqlite3.connect(folder / "orders.sqlite3")
        db.execute("CREATE TABLE orders(id TEXT PRIMARY KEY, status TEXT)")
        db.execute("INSERT INTO orders VALUES('old', 'UNKNOWN')")
        db.commit()
        db.close()
        for _ in range(2):
            with journal(folder) as migrated:
                self.assertEqual(migrated.execute("SELECT id,status,entrust_id FROM orders").fetchall(),
                                 [("old", "UNKNOWN", None)])
                with self.assertRaisesRegex(Stop, "核对"):
                    SQLiteJournal(migrated).check(order())

    @patch("trader.__main__.trading_mode", return_value="simulation")
    def test_cli_remains_preview(self, _mode):
        for side in ("buy", "sell"):
            args = ["trader", side, "--id", "demo", "--code", "600000", "--name", "浦发银行",
                    "--limit", "11.00", "--shares", "100", "--json"]
            with patch("sys.argv", args), patch("trader.__main__.trading") as session, redirect_stdout(StringIO()) as out:
                service = session.return_value.__enter__.return_value
                service.mode = "simulation"
                service.fill.return_value = Draft(replace(order(), side=side.upper()), "1234", 100)
                main()
                self.assertIn("DRAFT", out.getvalue())
                service.fill.assert_called_once()
                service.buy.assert_not_called()
                service.sell.assert_not_called()

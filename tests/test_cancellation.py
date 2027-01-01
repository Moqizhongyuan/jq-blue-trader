"""模拟撤单的离线控件和账户核对测试。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from xml.etree.ElementTree import Element

from tests.test_trader import FakeDevice, form, holdings, node, order
from trader.application import TradingService
from trader.domain import Stop, Submission
from trader.execution import Executor
from trader.journal import SQLiteJournal, journal
from trader.screen import Screen, by_id


def listing(status="未成交"):
    root = Element("hierarchy")
    frame = node(root, "frame_layout")
    node(frame, "page_title_view", "模拟炒股")
    node(frame, "account_info_view", "**1234")
    node(frame, "btn", "撤单", selected="true")
    view = node(frame, "chedan_recycler_view")
    row = node(view, "single", clickable="true")
    for key, text in (("result0", "浦发银行"), ("result1", "10:01:01"), ("result2", "11.000"),
                      ("first_tv", "100"), ("second_tv", "0"), ("result6", "买入"), ("result7", status)):
        node(row, key, text)
    node(view, "quanche_tv", "全撤", clickable="true")
    return root


def confirmation():
    root = Element("hierarchy")
    for key, text in (("title_view", "委托撤单确认"), ("option_textview", "操作  撤买入单"),
                      ("stockname_textview", "名称  浦发银行"), ("stockcode_textview", "代码  600000"),
                      ("ordernumber_textview", "数量  100"), ("orderprice_textview", "价格  11.000"),
                      ("tips_textview", "您是否确认以上撤单？")):
        node(root, key, text)
    node(root, "option_chedan", "撤单", clickable="true")
    node(root, "option_chedan_and_buy", "撤单后继续买入", clickable="true")
    node(root, "option_cancel", "取消", clickable="true")
    return root


class CancelTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx = journal(Path(tmp.name))
        db = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.log = SQLiteJournal(db)
        self.log.reserve(order(), "1234")
        self.log.finish(Submission(order(), "SUBMITTED", "已提交", "00123"))
        with db:
            db.execute("""UPDATE orders SET created_utc=day||' 02:01:00',
                          resolved_utc=day||' 02:01:04'""")

    def service(self, *frames, mode="simulation"):
        self.device = FakeDevice(*frames)
        self.device.windows = Mock(side_effect=[("base",), ("dialog", "base"),
                                                ("dialog", "base"), ("base",)])
        return TradingService(Executor(self.device, mode=mode), self.log)

    def test_cancel_once_and_preserve_submission(self):
        start = holdings()
        node(by_id(start, "frame_layout"), "btn", "撤单")
        service = self.service(start, listing(), confirmation(), confirmation(), listing("全部撤单"))
        result = service.cancel("00123")
        self.assertEqual((result.status, result.entrust_id), ("CANCELLED", "00123"))
        with self.assertRaises(Stop):
            service.cancel("00123")
        self.assertEqual(self.device.actions, ["btn", "single", "option_chedan"])
        self.assertEqual(self.log.db.execute("SELECT status FROM orders").fetchone(), ("SUBMITTED",))
        self.assertEqual(self.log.db.execute("SELECT status FROM cancellations").fetchone(), ("CANCELLED",))

    def test_live_and_invalid_contracts_never_tap(self):
        for mode, key in (("live", "00123"), ("simulation", "123"), ("simulation", None),
                          ("simulation", "00123\n")):
            with self.assertRaises(Stop):
                self.service(mode=mode).cancel(key)
            self.assertEqual(self.device.actions, [])

    def test_ambiguous_or_changed_row_never_opens(self):
        duplicate = listing()
        by_id(duplicate, "chedan_recycler_view").append(deepcopy(by_id(duplicate, "single")))
        for page in (duplicate, listing("已成交"), listing("部分成交"), form()):
            with self.assertRaises(Stop):
                self.service(page).cancel("00123")
            self.assertFalse(self.device.actions)
        for key, text in (("result1", "09:55:00"), ("account_info_view", "**9999"),
                          ("second_tv", "1"), ("first_tv", "200"), ("result2", "12.000")):
            page = listing()
            by_id(page, key).set("text", text)
            with self.assertRaises(Stop):
                self.service(page).cancel("00123")
            self.assertFalse(self.device.actions)

    def test_recheck_code_before_confirmation(self):
        changed = confirmation()
        by_id(changed, "stockcode_textview").set("text", "代码  600001")
        service = self.service(listing(), confirmation(), changed)
        self.assertEqual(service.cancel("00123").status, "UNKNOWN")
        self.assertEqual(self.device.actions, ["single"])

    def test_missing_result_blocks_retries(self):
        result = listing("全部撤单")
        by_id(result, "result1").set("text", "10:01:02")
        service = self.service(listing(), confirmation(), confirmation(), result)
        self.assertEqual(service.cancel("00123").status, "UNKNOWN")
        with self.assertRaises(Stop):
            service.cancel("00123")
        self.assertEqual(self.device.actions, ["single", "option_chedan"])

    def test_changed_window_never_confirms(self):
        service = self.service(listing(), confirmation())
        self.device.windows = Mock(side_effect=[("base",), ("dialog", "base"), ("other", "base")])
        self.assertEqual(service.cancel("00123").status, "UNKNOWN")
        self.assertEqual(self.device.actions, ["single"])

    def test_ping_an_holdings_and_direction(self):
        root = holdings()
        frame = by_id(root, "frame_layout")
        by_id(frame, "page_title_view").set("text", "平安证券")
        frame.remove(by_id(frame, "currency_text"))
        label = node(node(node(frame, "assetCardTopParentView"), "llAGu"), "", "人民币账户A股")
        self.assertEqual(Screen(root, mode="live").balance().account_tail, "1234")
        label.set("text", "港股")
        with self.assertRaises(Stop):
            Screen(root, mode="live")
        for action in ("买入", "卖出"):
            page = form(action=action, title="平安证券")
            button = by_id(page, "btn_transaction")
            button.set("clickable", "true")
            button.remove(by_id(button, "text"))
            label = node(node(button, "button_container"), "", action, clickable="true")
            self.assertEqual(Screen(page, mode="live").side, action)
            label.set("text", "卖出" if action == "买入" else "买入")
            with self.assertRaises(Stop):
                Screen(page, mode="live")

"""离线测试。控件树是按实测结构构造的，不含用户账号，不连接 BlueStacks。"""
from dataclasses import replace
import io
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from trader.device import parse_xml, PACKAGE, check_stop
from trader.execution import Executor, send_simulated
from trader.journal import journal, exclusive, available, reserve, resolve
from trader.screen import Screen
from trader.signal import Signal, Stop, today


def order():
    return Signal("test-01", today(), "600000", "浦发银行", "BUY", "11.00", 100)


def node(parent, key, text="", cls="TextView", **attrs):
    return ET.SubElement(parent, "node", {"resource-id": PACKAGE + ":id/" + key,
                         "text": text, "class": "android.widget." + cls, "package": PACKAGE, **attrs})


def form(action="买入", code="600000", name="浦发银行", limit="11.00", shares="100",
         title="模拟炒股", label=None, capacity="可买500股", account="**1234",
         focus=None, popup=False):
    root = ET.Element("hierarchy")
    top = node(root, "content")
    if popup:
        node(top, "alert", "其他操作", clickable="true")
    if focus == "search":
        dialog = node(node(top, "dialogplus_content_container"), "dialogplus_view_container")
        node(dialog, "ll_search_out")
        node(node(dialog, "content_stock"), "auto_stockcode", "股票代码/简拼", "EditText", focused="true")
    frame = node(top, "frame_layout")
    node(frame, "page_title_view", title)
    node(frame, "account_info_view", account)
    for side in ("买入", "卖出"):
        node(frame, "btn", side, selected=str(side == action).lower())
    node(frame, "auto_stockcode", code, "EditText")
    node(frame, "stockname", name)
    for key, val in (("stockprice", limit), ("stockvolume", shares)):
        node(node(frame, key), "", val, "EditText", focused=str(focus == key).lower())
    node(frame, "dietingprice", "10.23")
    node(frame, "zhangtingprice", "12.51")
    node(frame, "couldbuy", capacity)
    node(node(frame, "btn_transaction"), "text", label or action + "(模拟炒股)")
    return parse_xml(ET.tostring(root, encoding="unicode"))


def holdings(cash="2,000.00", account="**1234", currency="人民币账户 A股"):
    root = ET.Element("hierarchy")
    frame = node(root, "frame_layout")
    node(frame, "page_title_view", "模拟炒股")
    node(frame, "account_info_view", account)
    node(frame, "currency_text", currency)
    for side in ("买入", "卖出", "持仓"):
        node(frame, "btn", side, selected=str(side == "持仓").lower())
    for key, title, amount in [("zzc", "总资产", "10,000.00"), ("zsz", "总市值", "6,000.00"),
                               ("keyong", "可用", cash), ("kequ", "可取", "500.00"),
                               ("fdyk", "浮动盈亏", "-30.01")]:
        cell = node(frame, key + "_cell_item")
        node(cell, "capital_cell_title", title)
        node(cell, "capital_cell_value", amount)
    return parse_xml(ET.tostring(root, encoding="unicode"))


class FakeDevice:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.actions = []

    def read(self):
        return next(self.frames)

    def windows(self):
        return ("base",)

    def tap(self, n, *, expected_windows=None):
        self.actions.append(n.get("resource-id").split("/")[-1])

    def clear(self):
        self.actions.append("清空")

    def type_number(self, text):
        self.actions.append(text)


class Validation(TestCase):
    def test_signals(self):
        order().validate()
        for change in [dict(code="600000;"), dict(name=" "), dict(side="buy"),
                       dict(date="2000-01-01"), dict(shares=True), dict(shares=101),
                       dict(shares=-100), dict(limit="NaN"), dict(limit=11.00),
                       dict(limit="1.000"), dict(limit="0.00"), dict(limit="200.01")]:
            with self.subTest(change), self.assertRaises(Stop):
                replace(order(), **change).validate()

    def test_json(self):
        with TemporaryDirectory() as td:
            p = Path(td) / "in.json"
            p.write_text('{"id":"a","id":"b"}')
            with self.assertRaisesRegex(Stop, "重复"):
                Signal.load(p)

    def test_page_guards(self):
        for change in [dict(title="证券交易"), dict(label="买入"), dict(label="卖出(模拟炒股)"),
                       dict(account=""), dict(popup=True), dict(action="撤单")]:
            with self.subTest(change), self.assertRaises(Stop):
                Screen(form(**change))
        with self.assertRaises(Stop):
            parse_xml('<hierarchy><node package="other"/></hierarchy>')
        with self.assertRaises(Stop):
            Screen(form()).checked("9999")
        bad = form()
        node(bad[0][0], "page_title_view", "模拟炒股")
        with self.assertRaises(Stop):
            Screen(bad)

    def test_readback(self):
        Screen(form()).verify(order())
        for change in [dict(code="600001"), dict(name="其他股票"), dict(shares="1000"),
                       dict(limit="1.00"), dict(capacity="可买0股"), dict(capacity="可买-")]:
            with self.subTest(change), self.assertRaises(Stop):
                Screen(form(**change)).verify(order())
        with self.assertRaisesRegex(Stop, "范围"):
            Screen(form()).verify(replace(order(), limit="12.52"))

    def test_buy_script(self):
        blank = dict(code="股票代码/简拼", shares="数量", limit="价格")
        auto = dict(limit="11.38", shares="数量")
        phone = FakeDevice(form(**blank), form(**blank, focus="search"),
                           form(**auto), form(**auto, focus="stockprice"),
                           form(limit="价格", shares="数量", focus="stockprice"),
                           form(shares="数量"), form(shares="数量", focus="stockvolume"), form())
        Executor(phone).fill(order())
        self.assertEqual(phone.actions, ["auto_stockcode", "600000", "", "清空", "11.00", "", "100"])

    def test_sell(self):
        sell = replace(order(), side="SELL")
        phone = FakeDevice(form(), form(action="卖出", capacity="可卖100股"))
        Executor(phone).fill(sell)
        self.assertEqual(phone.actions, ["btn"])
        empty = FakeDevice(form(action="卖出", capacity="可卖0股"))
        with self.assertRaisesRegex(Stop, "不足"):
            Executor(empty).fill(sell)
        self.assertFalse(empty.actions)

    def test_stop_and_lock(self):
        with TemporaryDirectory() as td, patch("trader.device.ROOT", Path(td)):
            with exclusive(Path(td)):
                with self.assertRaises(Stop), exclusive(Path(td)):
                    pass
            (Path(td) / "STOP").touch()
            with self.assertRaises(Stop):
                check_stop()


class JournalTests(TestCase):
    def test_send_once(self):
        with TemporaryDirectory() as td, journal(Path(td)) as db, redirect_stdout(io.StringIO()):
            fake = FakeDevice(holdings(), holdings(), form(), form(), form())
            executor = Executor(fake)
            with self.assertRaises(Stop):
                send_simulated(executor, order(), db, "wrong")
            send_simulated(executor, order(), db, order().id)
            with self.assertRaises(Stop):
                send_simulated(executor, order(), db, order().id)
            self.assertEqual(fake.actions, ["btn", "btn_transaction"])
            resolve(db, order().id, "RECORDED")
            with self.assertRaises(Stop):
                available(db, replace(order(), id="different"))
            with self.assertRaises(Stop):
                available(db, replace(order(), limit="11.10"))

    def test_last_second_change(self):
        with TemporaryDirectory() as td, journal(Path(td)) as db:
            fake = FakeDevice(holdings(), holdings(), form(), form(limit="11.23"))
            with self.assertRaises(Stop):
                send_simulated(Executor(fake), order(), db, order().id)
            self.assertEqual(fake.actions, ["btn"])
            available(db, order())

    def test_crash_during_click(self):
        with TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            with journal(Path(td)) as db:
                fake = FakeDevice(holdings(), holdings(), form(), form(), form())
                with patch.object(fake, "tap", side_effect=[None, TimeoutError()]), self.assertRaises(TimeoutError):
                    send_simulated(Executor(fake), order(), db, order().id)
            with journal(Path(td)) as db:
                other = replace(order(), id="next", shares=200)
                with self.assertRaisesRegex(Stop, "核对"):
                    reserve(db, other, "1234")
                resolve(db, order().id, "NOT_FOUND")
                available(db, other)
                with self.assertRaises(Stop):
                    available(db, order())

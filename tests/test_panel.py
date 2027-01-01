"""桌面设置与投屏测试只使用临时文件、合成控件和模拟的 ADB。"""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os
import shlex
import struct
import subprocess
import sys
import time

from tests.test_mode import live_holdings
from tests.test_trader import FakeDevice, holdings, order
from trader import config, mirror, panel
from trader.domain import Stop
from trader.journal import exclusive
from trader.session import trading


class PanelTests(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ))
        os.environ.pop(config.ACCOUNTS_ENV, None)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.state = root / "state"
        self.path = root / "trading.json"
        self.path.write_text('{"mode":"simulation","broker":"平安证券"}')
        stack.enter_context(patch("trader.config.CONFIG", self.path))
        stack.enter_context(patch("trader.device.ROOT", root))
        stack.enter_context(patch("trader.device.EMBEDDED", False))
        stack.enter_context(patch("trader.mirror.EMBEDDED", False))
        for name in ("panel", "session", "mirror"):
            stack.enter_context(patch(f"trader.{name}.STATE", self.state))
        self.snapshot = panel.handle(dict(action="load"))

    def change(self, action, mode="simulation", **kwargs):
        self.snapshot = panel.handle(dict(action=action, mode=mode, before=self.snapshot, **kwargs))
        return self.snapshot

    def add(self, mode="simulation", tail="0123"):
        return self.change("add", mode, name="常用账户", tail=tail)["accounts"][-1]["id"]

    def test_switch_profiles_and_modes(self):
        first, second, live = self.add(), self.add(tail="9999"), self.add("live")
        self.assertEqual(config.trading_target(), ("simulation", None))
        self.change("apply", id=first)
        self.assertEqual(config.trading_target(), ("simulation", "0123"))
        self.change("apply", id=second)
        with self.assertRaises(Stop):
            self.change("remove", id=second)
        self.change("remove", id=first)
        with self.assertRaises(Stop):
            self.change("apply", "live", id=live)
        self.assertEqual(config.trading_target(), ("simulation", "9999"))
        self.change("apply", "live", id=live, confirm_live=True)
        self.assertEqual(config.trading_target(), ("live", "0123"))
        self.assertNotIn("0123", self.path.read_text())
        self.assertNotIn("常用账户", self.path.read_text())
        self.assertEqual(self.snapshot["account_ids"]["simulation"], second)
        config.profiles_path().unlink()
        with self.assertRaises(Stop):
            config.trading_target()

    def test_runtime_accounts_and_selection(self):
        sim = dict(name="模拟测试", mode="simulation", tail="0001")
        live = dict(name="实盘测试", mode="live", tail="0001")
        original = self.path.read_bytes()
        os.environ[config.ACCOUNTS_ENV] = json.dumps([sim, live])
        self.snapshot = panel.handle(dict(action="load"))
        self.assertTrue(self.snapshot["env_accounts"])
        first, second = [row["id"] for row in self.snapshot["accounts"]]
        self.assertNotEqual(first, second)
        with self.assertRaises(Stop):
            self.add()
        with self.assertRaises(Stop):
            self.change("remove", id=first)
        with self.assertRaises(Stop):
            self.change("apply", "live", id=first, confirm_live=True)
        with self.assertRaises(Stop):
            self.change("apply", "live", id=second)
        self.change("apply", "live", id=second, confirm_live=True)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(config.profiles_path().exists())
        self.assertNotIn("实盘测试", config.local_settings_path().read_text(encoding="utf-8"))
        os.environ[config.ACCOUNTS_ENV] = json.dumps([live, sim])
        self.assertEqual(config.trading_target(), ("live", "0001"))
        with self.assertRaisesRegex(Stop, "刷新"):
            self.change("apply", id=first)
        os.environ[config.ACCOUNTS_ENV] = "[]"
        with self.assertRaisesRegex(Stop, "找不到"):
            config.trading_target()

    def test_environment_priority_and_errors(self):
        self.add()
        row = dict(name="测试", mode="live", tail="1000", id="a"*32)
        dotenv = self.path.with_name(".env")
        dotenv.write_text(f"OTHER=x\n{config.ACCOUNTS_ENV}='{json.dumps([row])}'\n", encoding="utf-8")
        self.assertEqual(config.profiles(), [row])
        os.environ[config.ACCOUNTS_ENV] = "[]"
        self.assertEqual(config.profiles(), [])
        for value in ["", "null", "{}", "[invalid", '[{"id":1,"id":2}]',
                      json.dumps([row, row]), json.dumps([dict(row, tail="12345")]),
                      json.dumps([dict(row, password="private-test")])]:
            os.environ[config.ACCOUNTS_ENV] = value
            with self.assertRaises(Stop) as error:
                panel.handle(dict(action="load"))
            self.assertNotIn("private-test", str(error.exception))
        os.environ.pop(config.ACCOUNTS_ENV)
        dotenv.write_text(f"{config.ACCOUNTS_ENV}=[]\n{config.ACCOUNTS_ENV}=[]\n")
        with self.assertRaisesRegex(Stop, "重复"):
            config.profiles()

    def test_env_live_requires_explicit_selection(self):
        self.path.write_text('{"mode":"live"}')
        os.environ[config.ACCOUNTS_ENV] = "[]"
        with self.assertRaisesRegex(Stop, "选择实盘账户"):
            config.trading_target()

    def test_validation_and_stale_window(self):
        old = self.snapshot
        key = self.add()
        for tail in ("0123", "00000", "1", "****", "１２３４"):
            with self.assertRaises(Stop):
                self.add(tail=tail)
        with self.assertRaisesRegex(Stop, "刷新"):
            panel.handle(dict(action="apply", mode="simulation", id=key, before=old))
        with self.assertRaises(Stop):
            self.change("apply", "live", id=key, confirm_live=True)
        with exclusive(self.state), self.assertRaises(Stop):
            self.change("apply", id=key)

    def test_wrong_account_stops_before_any_click(self):
        for mode, frame in (("simulation", holdings()), ("live", live_holdings())):
            key = self.add(mode)
            self.change("apply", mode, id=key, confirm_live=True)
            device = FakeDevice(frame)
            with patch("trader.session.Device", return_value=device), self.assertRaisesRegex(Stop, "尾号不符"):
                with trading() as service:
                    service.buy(order())
            self.assertEqual(device.actions, [])

    def test_read_does_not_modify_the_active_config(self):
        with patch("trader.panel.Device", return_value=FakeDevice(live_holdings())):
            self.assertEqual(panel.handle(dict(action="read", mode="live")), {"tail": "1234"})
        self.assertEqual(config.trading_target(), ("simulation", None))

    def test_mirror_suppresses_changed_window(self):
        mock = b"\x89PNG\r\n\x1a\n" + bytes(8) + struct.pack(">II", 1080, 1920)
        with patch.object(mirror, "focus", side_effect=["a", "b"]), \
                patch("subprocess.check_output", return_value=mock), self.assertRaises(Stop):
            mirror.capture()

    @patch("trader.mirror.run")
    def test_startup_keeps_open_trader(self, run):
        run.side_effect = ["connected", "1", "mCurrentFocus=Window{abc u0 com.hexin.plat.android/.Hexin}"]
        mirror.open_trader()
        self.assertEqual(run.call_count, 3)

    @patch("trader.mirror.EMBEDDED", True)
    @patch("trader.mirror.run")
    def test_startup_embedded_uses_explicit_activity(self, run):
        run.side_effect = ["connected", "1", "mCurrentFocus=null", "Status: ok"]
        mirror.open_trader()
        self.assertIn("com.hexin.plat.android/.LogoEmptyActivity", run.call_args.args)

    @patch("trader.mirror.EMBEDDED", True)
    @patch("trader.mirror.time.time", return_value=100)
    @patch("trader.mirror.focus", return_value="aa")
    @patch("trader.mirror.subprocess.run")
    def test_embedded_click(self, run, focus, clock):
        event = dict(frame=dict(width=720, height=1280, start=99.6, window="aa", embedded=True),
                     points=[190, 950])
        mirror.gesture(event)
        self.assertEqual(run.call_args.kwargs["input"], b"input tap 190 950\n")
        event["frame"]["start"] = 98
        with self.assertRaisesRegex(Stop, "过期"):
            mirror.gesture(event)
        run.assert_called_once()

    @patch("trader.mirror.EMBEDDED", True)
    @patch("trader.mirror.focus", return_value="aa")
    @patch("trader.mirror.run")
    @patch("trader.mirror.subprocess.run")
    def test_keyboard_forwards_text_and_edit_keys(self, send, read, focus):
        read.return_value = ("mServedInputConnection=RemoteInputConnectionImpl{finished=false}\n"
                             "mInputEditorInfo:\n    inputType=0x90001 imeOptions=0x0")
        send.return_value.returncode = 0
        event = dict(action="keyboard", frame=dict(start=time.time(), window="aa", embedded=True))
        text = "a b';& $HOME %s!"
        mirror.gesture(dict(event, text=text))
        commands = send.call_args.kwargs["input"].decode().splitlines()
        self.assertEqual([shlex.split(line) for line in commands],
                         [["input", "text", "a b';& $HOME %"], ["input", "text", "s!"]])
        mirror.gesture(dict(event, key="Backspace"))
        self.assertEqual(send.call_args.kwargs["input"], b"input keyevent KEYCODE_DEL\n")
        mirror.gesture(dict(event, text="键盘输入"))
        self.assertEqual(send.call_args.args[0][-1], "--paste")
        self.assertNotIn("键盘输入", str(send.call_args.args))
        self.assertEqual(json.loads(send.call_args.kwargs["input"])["text"], "键盘输入")

    @patch("trader.mirror.EMBEDDED", True)
    @patch("trader.mirror.focus", return_value="aa")
    @patch("trader.mirror.run")
    @patch("trader.mirror.subprocess.run")
    def test_keyboard_rejects_unsafe_input(self, send, read, focus):
        frame = dict(start=time.time(), window="aa", embedded=True)
        event = dict(action="keyboard", frame=frame)
        ime = "mServedInputConnection=RemoteInputConnectionImpl{finished=false}\nmInputEditorInfo: inputType=0x"
        read.return_value = ime + "1"
        for change in (dict(key="HOME"), dict(text="a\nb"), dict(text="a" * 1025),
                       dict(key="Enter", text="abc"), dict(key="Enter", frame=dict(frame, window="bb")),
                       dict(key="Enter", frame=dict(frame, start=0))):
            with self.assertRaises(Stop):
                mirror.gesture(dict(event, **change))
        for state in ("", ime + "0", ime.replace("false", "true") + "1", ime + "80081", ime + "12"):
            read.return_value = state
            with self.assertRaises(Stop):
                mirror.gesture(dict(event, key="Enter"))
        send.assert_not_called()

    @patch("trader.mirror.time.sleep")
    @patch("trader.mirror.run")
    def test_startup_waits_then_sends_one_launch_intent(self, run, sleep):
        run.side_effect = ["connecting", "0", "connected", "1", "mCurrentFocus=Window{d u0 launcher/.Home}", "Starting"]
        mirror.open_trader()
        sleep.assert_called_once()
        calls = [c.args for c in run.call_args_list if "am" in c.args]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][-2:], ("-p", "com.hexin.plat.android"))

    @patch("trader.mirror.frame_time", side_effect=[0, 61])
    @patch("trader.mirror.run", side_effect=Stop("offline"))
    def test_startup_timeout(self, run, clock):
        with self.assertRaisesRegex(Stop, "启动超时"):
            mirror.open_trader()
        run.assert_called_once()

    def test_frame_time_is_shared_between_processes(self):
        # 让当前进程比子进程早启动，覆盖 macOS Python 3.9 的跨进程时间偏差。
        time.sleep(0.08)
        start = mirror.frame_time()
        child = subprocess.check_output(
            [sys.executable, "-B", "-c", "from trader.mirror import frame_time; print(frame_time())"],
            cwd=Path(mirror.__file__).resolve().parents[1], text=True)
        self.assertLessEqual(start, float(child))
        self.assertLessEqual(float(child), mirror.frame_time())

    @patch("trader.mirror.frame_time", return_value=12)
    @patch("trader.mirror.focus", return_value="a")
    @patch("trader.mirror.subprocess.run")
    def test_mirror_gestures(self, run, focus, clock):
        frame = dict(width=1080, height=1920, start=11, window="a")
        for points in ([1080, 2], [5, -1], [3, 4, 5], [4.2, 5]):
            with self.assertRaises(Stop):
                mirror.gesture(dict(frame=frame, points=points))
        for change in (dict(window="b"), dict(start=9), dict(start=10), dict(start=12.1)):
            with self.assertRaises(Stop):
                mirror.gesture(dict(frame={**frame, **change}, points=[2, 3]))
        with exclusive(self.state), self.assertRaises(Stop):
            mirror.gesture(dict(frame=frame, points=[2, 3]))
        run.assert_not_called()
        mirror.gesture(dict(frame=frame, points=[540, 960]))
        self.assertEqual(run.call_args.kwargs["input"], b"input tap 540 960\n")
        mirror.gesture(dict(frame=frame, points=[5, 4, 3, 2]))
        self.assertEqual(run.call_args.kwargs["input"], b"input swipe 5 4 3 2 300\n")

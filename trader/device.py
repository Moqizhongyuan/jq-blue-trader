"""所有读取、交易和手动操作固定连接同一设备。"""
import os
import re
import sys
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .config import trading_target, without_accounts
from .domain import require

PACKAGE = "com.hexin.plat.android"
VERSION = "11.69.03"
ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state"
ANDROID = STATE / "android"
WINDOWS = sys.platform == "win32"
SDK = Path(os.environ.get("BLUE_TRADER_SDK", ANDROID / "sdk")).resolve()
EMBEDDED = (WINDOWS or (ANDROID / "enabled").exists() or "BLUE_TRADER_SDK" in os.environ
            or (sys.platform == "darwin" and not Path("/Applications/BlueStacks.app").exists()))
ADB = ([str(SDK / "platform-tools" / ("adb.exe" if WINDOWS else "adb")), "-P", "15038"] if EMBEDDED
       else ["/Applications/BlueStacks.app/Contents/MacOS/hd-adb"])
SERIAL = "127.0.0.1:5573" if EMBEDDED else "127.0.0.1:5555"
AVD = "BlueTrader"


def check_device():
    if EMBEDDED:
        name = run("-s", SERIAL, "shell", "getprop", "ro.boot.qemu.avd_name").strip()
        require(name == AVD, "未连接到 Blue Trader 专属模拟器")


def check_stop():
    require(not (ROOT / "STOP").exists(), "检测到 STOP 文件，已停止发送指令")


def run(*args):
    result = subprocess.run([*ADB, *args], capture_output=True, timeout=18, env=without_accounts(),
                            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
    require(result.returncode == 0, "ADB 调用失败，请检查模拟器连接")
    return result.stdout.decode("utf-8", errors="replace")


def parse_xml(raw):
    start, end = raw.find("<hierarchy"), raw.find("</hierarchy>")
    require(0 <= start < end, "未读到控件树，请保持屏幕亮起并等待页面稳定")
    tree = ET.fromstring(raw[start:end + len("</hierarchy>")])
    require(len(tree) == 1 and all(n.get("package") == PACKAGE for n in tree.iter("node")),
            "请保持同花顺普通版在前台，关闭其他窗口")
    return tree


def trading_windows(dump):
    """返回同花顺前台窗口到主窗口的标识，拒绝切换应用或多层对话框。"""
    activity = re.escape(PACKAGE + "/" + PACKAGE + ".Hexin")
    ids = re.findall(r"Window #\d+ Window\{(\w+) u0 " + activity + r"\}:", dump)
    focus = re.search(r"mCurrentFocus=Window\{(\w+) u0 " + activity + r"\}", dump)
    require(focus and ids and ids[0] == focus[1] and len(ids) <= 2, "同花顺前台窗口异常")
    return tuple(ids)


def volume_keypad(dump):
    """同花顺自带数字键盘是主窗口上方不获取焦点的底部窗口。"""
    activity = re.escape(PACKAGE + "/" + PACKAGE + ".Hexin")
    parts = re.split(r"(?m)^\s*Window #\d+ Window\{", dump)
    windows = [part for part in parts[1:] if re.match(r"\w+ u0 " + activity + r"\}:", part)]
    if len(windows) != 2:
        return None
    panel, base = windows
    ids = (panel.split()[0], base.split()[0])
    if (f"mCurrentFocus=Window{{{ids[1]} u0 {PACKAGE}/{PACKAGE}.Hexin}}" in dump
            and "ty=BASE_APPLICATION" in base and "ty=APPLICATION " in panel
            and "(fillxwrap) gr=BOTTOM CENTER_VERTICAL" in panel
            and "fl=NOT_FOCUSABLE " in panel and "isVisible=true" in panel):
        return ids
    return None


class Device:
    expected_tail = None

    def __init__(self, *, mode="simulation"):
        self.mode = mode
        run("connect", SERIAL)
        require(self.adb("get-state").strip() == "device", "模拟器未连接")
        check_device()
        info = self.adb("shell", "dumpsys", "package", PACKAGE)
        require(f"versionName={VERSION}" in info.split(), f"只适配同花顺 {VERSION}，升级后须重新核对控件")

    def adb(self, *args):
        return run("-s", SERIAL, *args)

    def read(self):
        return parse_xml(self.adb("exec-out", "uiautomator", "dump", "/dev/tty"))

    def windows(self):
        return trading_windows(self.adb("shell", "dumpsys", "window"))

    def dismiss_volume_keypad(self):
        require(self.mode == "simulation", "仅在模拟交易收起数字键盘")
        dump = self.adb("shell", "dumpsys", "window")
        ids = volume_keypad(dump)
        if ids is None:
            require(len(trading_windows(dump)) == 1, "填单后存在其他窗口")
            return False
        self.input("keyevent", "KEYCODE_BACK", keypad=ids)
        require(self.windows() == (ids[1],), "数字键盘未收起或主窗口变化")
        return True

    def input(self, *parts, expected_windows=None, keypad=None):
        check_stop()
        check_device()
        focus = self.adb("shell", "dumpsys", "window")
        if keypad is not None:
            require(parts == ("keyevent", "KEYCODE_BACK") and volume_keypad(focus) == keypad,
                    "数字键盘窗口已变化")
        if expected_windows is not None:
            require(trading_windows(focus) == expected_windows, "点击前交易窗口发生变化")
        require(any("mCurrentFocus=" in line and PACKAGE + "/" in line
                    for line in focus.splitlines()), "前台窗口改变，已中止")
        check_stop()
        require(trading_target() == (self.mode, self.expected_tail), "交易环境已改变或账户已切换，请重新打开会话")
        self.adb("shell", "input", *parts)
        time.sleep(0.35)

    def tap(self, node, *, expected_windows=None):
        require(node.get("enabled") == "true" and node.get("clickable") == "true",
                "控件不可点击")
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        require(bounds, "控件位置未知")
        x, y, right, bottom = map(int, bounds.groups())
        require(right > x and bottom > y, "控件不可见")
        self.input("tap", str((x + right) // 2), str((y + bottom) // 2), expected_windows=expected_windows)

    def clear(self):
        self.input("keyevent", "KEYCODE_MOVE_END", *(["KEYCODE_DEL"] * 12))

    def type_number(self, value):
        require(re.fullmatch(r"[0-9]+(?:\.[0-9]{2})?", value), "仅允许输入数字或价格")
        self.input("text", value)

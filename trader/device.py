"""只连接本机 BlueStacks 默认实例。所有按键来自固定操作，输入限数字和小数点。"""
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .signal import require

ADB = "/Applications/BlueStacks.app/Contents/MacOS/hd-adb"
SERIAL = "127.0.0.1:5555"
PACKAGE = "com.hexin.plat.android"
VERSION = "11.69.03"
ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state"


def check_stop():
    require(not (ROOT / "STOP").exists(), "检测到 STOP 文件，已停止发送指令")


def run(*args):
    result = subprocess.run([ADB, *args], capture_output=True, timeout=18)
    require(result.returncode == 0, "ADB 调用失败，请检查 BlueStacks 和调试开关")
    return result.stdout.decode("utf-8", errors="replace")


def parse_xml(raw):
    start, end = raw.find("<hierarchy"), raw.find("</hierarchy>")
    require(0 <= start < end, "未读到控件树，请保持屏幕亮起并等待页面稳定")
    tree = ET.fromstring(raw[start:end + len("</hierarchy>")])
    require(len(tree) == 1 and all(n.get("package") == PACKAGE for n in tree.iter("node")),
            "请保持同花顺普通版在前台，关闭其他窗口")
    return tree


class Device:
    def __init__(self):
        run("connect", SERIAL)
        require(self.adb("get-state").strip() == "device", "BlueStacks 未连接")
        info = self.adb("shell", "dumpsys", "package", PACKAGE)
        require(f"versionName={VERSION}" in info.split(), f"只适配同花顺 {VERSION}，升级后须重新核对控件")

    def adb(self, *args):
        return run("-s", SERIAL, *args)

    def read(self):
        return parse_xml(self.adb("exec-out", "uiautomator", "dump", "/dev/tty"))

    def input(self, *parts):
        check_stop()
        focus = self.adb("shell", "dumpsys", "window", "windows")
        if "mCurrentFocus=" not in focus:
            focus = self.adb("shell", "dumpsys", "window")
        require(any("mCurrentFocus=" in line and PACKAGE + "/" in line
                    for line in focus.splitlines()), "前台窗口改变，已中止")
        check_stop()
        self.adb("shell", "input", *parts)
        time.sleep(0.35)

    def tap(self, node):
        require(node.get("enabled") == "true" and node.get("clickable") == "true",
                "控件不可点击")
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        require(bounds, "控件位置未知")
        x, y, right, bottom = map(int, bounds.groups())
        require(right > x and bottom > y, "控件不可见")
        self.input("tap", str((x + right) // 2), str((y + bottom) // 2))

    def clear(self):
        self.input("keyevent", "KEYCODE_MOVE_END", *(["KEYCODE_DEL"] * 12))

    def type_number(self, value):
        require(re.fullmatch(r"[0-9]+(?:\.[0-9]{2})?", value), "仅允许输入数字或价格")
        self.input("text", value)

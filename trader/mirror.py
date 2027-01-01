"""通过本地管道传输画面、手势和键盘输入。"""
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import time

from .device import ADB, ANDROID, EMBEDDED, PACKAGE, SERIAL, STATE, check_device, check_stop, run
from .domain import Stop, require
from .journal import exclusive


def frame_time():
    # macOS 系统 Python 3.9 的 monotonic() 以各进程启动时间为基准。
    # 截图和手势在独立进程内执行，直接使用系统共享的单调时钟。
    if sys.platform == "win32":
        return time.monotonic()
    return time.clock_gettime(time.CLOCK_MONOTONIC)


def start_player():
    check_stop()
    if EMBEDDED:
        from .emulator import start
        start()
        return
    subprocess.run(["open", "-g", "/Applications/BlueStacks.app"], check=True, timeout=8)


def open_trader():
    """等待模拟器启动。只在需要时发送一次系统桌面启动请求。"""
    deadline = frame_time() + 60
    while True:
        check_stop()
        try:
            run("connect", SERIAL)
            if run("-s", SERIAL, "shell", "getprop", "sys.boot_completed").strip() == "1":
                break
        except (Stop, subprocess.SubprocessError):
            pass
        require(frame_time() < deadline, "模拟器启动超时，请检查 ADB 连接")
        time.sleep(1)
    with exclusive(STATE):
        check_stop()
        check_device()
        dump = run("-s", SERIAL, "shell", "dumpsys", "window", "displays")
        if PACKAGE + "/" in dump.partition("mCurrentFocus=")[2].split("\n", 1)[0]:
            return
        if EMBEDDED:
            result = run("-s", SERIAL, "shell", "am", "start", "-W", "-n",
                         PACKAGE + "/.LogoEmptyActivity", "-a", "android.intent.action.MAIN",
                         "-c", "android.intent.category.LAUNCHER")
            require("Status: ok" in result, "无法启动同花顺，请检查普通版安装状态")
            return
        require("mCurrentFocus=Window{" in dump, "模拟器窗口尚未就绪")
        check_stop()
        result = run("-s", SERIAL, "shell", "am", "start", "-a", "android.intent.action.MAIN",
                     "-c", "android.intent.category.LAUNCHER", "-f", "0x10200000", "-p", PACKAGE)
        require("Error" not in result and "Exception" not in result, "无法启动同花顺，请检查是否已安装普通版")


def focus():
    dump = run("-s", SERIAL, "shell", "dumpsys", "window", "displays")
    package = r"[^}]+" if EMBEDDED else re.escape(PACKAGE) + r"/[^}]+"
    match = re.search(r"mCurrentFocus=Window\{(\w+) u0 " + package + r"\}", dump)
    require(match, "模拟器正在切换窗口")
    return match[1]


def capture():
    window = focus()
    start = time.time() if EMBEDDED else frame_time()
    data = subprocess.check_output([*ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                                   stderr=subprocess.DEVNULL, timeout=5)
    require(data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24, "暂时无法读取画面")
    require(window == focus(), "页面正在切换")
    width, height = struct.unpack(">II", data[16:24])
    return dict(window=window, width=width, height=height, start=start, embedded=EMBEDDED), data


EDIT_KEYS = {
    "Backspace": "DEL", "Delete": "FORWARD_DEL", "Enter": "ENTER",
    "ArrowUp": "DPAD_UP", "ArrowDown": "DPAD_DOWN",
    "ArrowLeft": "DPAD_LEFT", "ArrowRight": "DPAD_RIGHT",
    "Home": "MOVE_HOME", "End": "MOVE_END",
}


def keyboard(event):
    require(EMBEDDED, "仅内嵌模拟器支持键盘")
    # Android 13 的当前编辑连接。没有输入框时，回车可能触发页面按钮。
    ime = run("-s", SERIAL, "shell", "dumpsys", "input_method")
    editor = re.search(r"mInputEditorInfo:\s+inputType=0x([0-9a-fA-F]+)", ime)
    require(editor and int(editor[1], 16) and
            re.search(r"mServedInputConnection=RemoteInputConnectionImpl\{[^\n]*finished=false", ime),
            "请先点击模拟器中的输入框")
    require(int(editor[1], 16) & 0xfff not in (0x81, 0x91, 0xe1, 0x12), "密码请使用屏幕键盘")
    check_stop()
    key, text = event.get("key"), event.get("text")
    if key is not None:
        require(isinstance(key, str) and key in EDIT_KEYS and text is None, "不支持此按键")
        command = "input keyevent KEYCODE_" + EDIT_KEYS[key]
    else:
        require(isinstance(text, str) and 0 < len(text) <= 1024 and text.isprintable(),
                "请使用不超过 1024 个字符的单行文本")
        if not text.isascii():
            # 内容只走本地管道，避免出现在进程参数和错误日志里。
            node = os.environ.get("BLUE_TRADER_NODE") or (ANDROID / "node" if (ANDROID / "node").exists() else "node")
            result = subprocess.run([node, "ui/display.cjs", "--paste"],
                                    input=json.dumps(event).encode(), capture_output=True, timeout=5)
            require(result.returncode == 0, "模拟器未能粘贴文字，请核对输入框")
            return
        # Android input text 会把 %s 解释为空格，将字面量拆开传入。
        command = "\n".join("input text " + shlex.quote(part)
                            for part in re.split(r"(?<=%)(?=s)", text))
    check_stop()
    result = subprocess.run([*ADB, "-s", SERIAL, "shell", "-T"],
                            input=(command + "\n").encode(), capture_output=True, timeout=5)
    require(result.returncode == 0, "模拟器键盘输入失败")


def gesture(event):
    with exclusive(STATE):
        check_stop()
        check_device()
        frame = event["frame"]
        require(frame["window"] == focus(), "窗口已切换，本次操作已取消")
        require(bool(frame.get("embedded")) == EMBEDDED, "模拟器已切换")
        now = time.time() if EMBEDDED else frame_time()
        require(0 <= now - frame["start"] < 2, "画面已过期，请等待刷新")
        if event.get("action") == "keyboard":
            keyboard(event)
            return
        if event.get("action") == "key":
            require(EMBEDDED and event.get("key") in ("HOME", "BACK"), "不支持此按键")
            run("-s", SERIAL, "shell", "input", "keyevent", "KEYCODE_" + event["key"])
            return
        points = event["points"]
        require(len(points) in (2, 4) and all(type(n) is int and 0 <= n < bound
                for n, bound in zip(points, [frame["width"], frame["height"]] * 2)), "手势超出屏幕")
        command = ["tap", *points] if len(points) == 2 else ["swipe", *points, 300]
        # 使用标准输入传递手势，避免点按位置出现在主机进程参数中。
        check_stop()
        subprocess.run([*ADB, "-s", SERIAL, "shell", "-T"],
                       input=("input " + " ".join(map(str, command)) + "\n").encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        if request["action"] == "startup":
            start_player()
            open_trader()
            print(json.dumps({"embedded": EMBEDDED}))
        elif request["action"] == "frame":
            info, image = capture()
            sys.stdout.buffer.write(json.dumps(info).encode() + b"\n" + image)
        elif request["action"] in ("gesture", "key", "keyboard"):
            gesture(request)
            print("{}")
        elif request["action"] == "connect":
            run("connect", SERIAL)
            print("{}")
    except (Stop, OSError, ValueError, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, Stop) else "请检查模拟器和 ADB 连接"
        print(json.dumps({"error": message}))

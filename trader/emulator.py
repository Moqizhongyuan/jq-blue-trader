"""开发机上的专属 Android 虚拟设备，不依赖 BlueStacks。"""
import os
import platform
import socket
import subprocess
import time
from contextlib import closing

from .config import without_accounts
from .device import ADB, ANDROID, AVD, SDK, SERIAL, WINDOWS, check_device, check_stop, run
from .domain import Stop, require

AVDS = ANDROID / "avd"
EMU = SDK / "emulator" / ("emulator.exe" if WINDOWS else "emulator")
ARM = platform.machine().lower() in ("arm64", "aarch64")
ABI = "arm64-v8a" if ARM else "x86_64"
IMAGE = f"system-images/android-33/default/{ABI}/"
PID = ANDROID / "emulator.pid"


def configure():
    require(not (WINDOWS and ARM), "Windows 目前仅支持 x64")
    require(EMU.is_file() and os.path.isfile(ADB[0]) and (SDK / IMAGE / "system.img").exists(),
            f"请安装 Android 13 {ABI} 模拟器、系统镜像和 platform-tools，详见 README")
    path = AVDS / (AVD + ".avd")
    path.mkdir(parents=True, exist_ok=True)
    (AVDS / (AVD + ".ini")).write_text(f"avd.ini.encoding=UTF-8\npath={path}\ntarget=android-33\n", encoding="utf-8")
    config = path / "config.ini"
    if not config.exists():
        config.write_text(f"""AvdId={AVD}
avd.ini.displayname={AVD}
image.sysdir.1={IMAGE}
abi.type={ABI}
hw.cpu.arch={"arm64" if ARM else "x86_64"}
hw.cpu.ncore=4
hw.ramSize=3072
hw.lcd.width=720
hw.lcd.height=1280
hw.lcd.density=320
hw.keyboard=no
hw.gpu.enabled=yes
hw.gpu.mode=auto
hw.audioInput=no
hw.camera.back=none
hw.camera.front=none
disk.dataPartition.size=6G
tag.id=default
tag.display=Default
PlayStore.enabled=false
showDeviceFrame=no
""", encoding="utf-8")
    if not WINDOWS:
        ANDROID.chmod(0o700)


def running():
    if not PID.exists():
        return False
    if WINDOWS:
        # Windows 上模拟器启动器可能会将虚拟设备交给独立的 QEMU 子进程。
        try:
            run("connect", SERIAL)
            check_device()
            return True
        except (Stop, OSError, subprocess.SubprocessError):
            return False
    pid = int(PID.read_text())
    ps = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return str(SDK / "emulator") in ps.stdout and "-avd " + AVD in ps.stdout


def start():
    check_stop()
    if running():
        return
    configure()
    for port in (5572, 5573, 15573):
        with closing(socket.socket()) as sock:
            require(sock.connect_ex(("127.0.0.1", port)) != 0, f"模拟器端口 {port} 已被占用")
    subprocess.run([*ADB, "start-server"], check=True,
                   stdout=subprocess.DEVNULL, timeout=15, env=without_accounts())
    env = dict(without_accounts(), ANDROID_SDK_ROOT=str(SDK), ANDROID_HOME=str(SDK),
               ANDROID_AVD_HOME=str(AVDS), ANDROID_USER_HOME=str(ANDROID / "user"),
               ANDROID_EMULATOR_HOME=str(ANDROID / "user"), ANDROID_ADB_SERVER_PORT="15038",
               ANDROID_EMULATOR_USE_SYSTEM_LIBS="1")
    (ANDROID / "user").mkdir(exist_ok=True)
    with (ANDROID / "boot.log").open("wb") as log:
        # 无窗口的自动模式在 Apple Silicon 上会选用 CPU 软件渲染。命令行也覆盖已有 AVD。
        proc = subprocess.Popen([EMU, "-avd", AVD, "-port", "5572", "-no-window", "-gpu", "host", "-no-audio",
                                 "-no-boot-anim", "-no-snapshot", "-grpc", "15573", "-grpc-use-token",
                                 "-no-metrics"],
                                env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                start_new_session=not WINDOWS,
                                creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
    PID.write_text(str(proc.pid))
    time.sleep(0.6)
    if proc.poll() is not None:
        raise Stop("Android 启动失败，请检查 state/android/boot.log")


if __name__ == "__main__":
    start()
    print("Android", PID.read_text())

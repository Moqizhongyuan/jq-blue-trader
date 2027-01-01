"""启动 Electron 工作台，旧版 Mac BlueStacks 保留原生并排窗口。"""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import without_accounts
from .device import ROOT, EMBEDDED, SDK
from .domain import require


def make_icon(source, destination):
    with TemporaryDirectory() as tmp:
        icons = Path(tmp) / "Blue.iconset"
        icons.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = "@2x" if scale == 2 else ""
                path = icons / f"icon_{size}x{size}{suffix}.png"
                subprocess.run(["sips", "-s", "format", "png", "-Z", str(size * scale), source,
                                "--out", path], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["iconutil", "-c", "icns", icons, "-o", destination], check=True)


def build():
    require(sys.platform in ("darwin", "win32"), "工作台支持 macOS 和 Windows")
    ui = ROOT / "ui"
    bundle = ui / "dist" / "index.html"
    files = [*ui.glob("src/*"), ui / "package.json", ui / "package-lock.json", ui / "build.cjs"]
    if not shutil.which("node") and sys.platform == "darwin":
        for folder in [Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
                       *sorted((Path.home() / ".nvm/versions/node").glob("*/bin"), reverse=True)]:
            if (folder / "node").is_file():
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
                break
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if sys.platform == "win32" else "npm")
    require(node and npm, "请安装 Node.js 22.12 或更高版本及 npm")
    modules = ui / "node_modules"
    if not all((modules / p / "package.json").exists() for p in ("esbuild", "electron", "@grpc/grpc-js")):
        subprocess.run([npm, "ci", "--include=dev", "--no-audit", "--no-fund"], cwd=ui,
                       env=without_accounts(), check=True)
    built = all((ui / "dist" / f).exists() for f in ("index.html", "panel.js", "panel.css"))
    if not built or any(f.stat().st_mtime_ns > bundle.stat().st_mtime_ns for f in files):
        subprocess.run([node, "build.cjs"], cwd=ui, env=without_accounts(), check=True)
    if EMBEDDED:
        subprocess.run([node, "-e", "require('electron')"], cwd=ui, env=without_accounts(), check=True)
        relative = (modules / "electron/path.txt").read_text(encoding="utf-8").strip()
        return modules / "electron/dist" / relative
    return build_legacy(ui)


def build_legacy(ui):
    source = ROOT / "trader" / "Panel.swift"
    app = ROOT / "Blue Trader.app"
    contents = app / "Contents"
    binary = contents / "MacOS" / "BlueTrader"
    icon = contents / "Resources" / "Blue.icns"
    binary.parent.mkdir(parents=True, exist_ok=True)
    icon.parent.mkdir(exist_ok=True)
    if not icon.exists() or (ui / "icon.svg").stat().st_mtime_ns > icon.stat().st_mtime_ns:
        make_icon(ui / "icon.svg", icon)
    if not binary.exists() or any(p.stat().st_mtime_ns > binary.stat().st_mtime_ns
                                  for p in (source, Path(__file__), icon)):
        info = dict(CFBundleName="Blue Trader", CFBundleIdentifier="local.jq.blue-trader",
                    CFBundleExecutable=binary.name, CFBundlePackageType="APPL", CFBundleVersion="1",
                    CFBundleIconFile=icon.name, NSHighResolutionCapable=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["swiftc", "-parse-as-library", source, "-o", binary], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", app], check=True)
    return app


def launch():
    executable = build()
    if not EMBEDDED:
        subprocess.run(["open", executable], check=True)
        return
    env = dict(os.environ, BLUE_TRADER_PYTHON=sys.executable, BLUE_TRADER_NODE=shutil.which("node"),
               BLUE_TRADER_SDK=str(SDK), PYTHONIOENCODING="utf-8")
    env.pop("ELECTRON_RUN_AS_NODE", None)
    subprocess.run([executable, ROOT / "ui"], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    print(build())

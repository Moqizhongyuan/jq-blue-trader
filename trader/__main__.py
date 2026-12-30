"""运行 python3 -m trader --help 查看命令。"""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from xml.etree.ElementTree import ParseError

from .device import Device, STATE, check_stop
from .execution import Executor, send_simulated
from .journal import exclusive, journal, resolve, available
from .screen import Screen
from .signal import Signal, Stop, today


def arguments():
    parser = argparse.ArgumentParser(description="聚宽 → BlueStacks 同花顺模拟练习区")
    commands = parser.add_subparsers(dest="cmd", required=True)
    example = commands.add_parser("example", help="输出今天的样例 JSON，不连接设备")
    example.add_argument("side", choices=["buy", "sell"])
    commands.add_parser("inspect", help="只读检查当前页面")
    commands.add_parser("history", help="查看本地模拟提交记录")
    confirm = commands.add_parser("resolve", help="人工核对后登记结果，不操作手机")
    confirm.add_argument("id")
    confirm.add_argument("status", choices=["RECORDED", "NOT_FOUND"])
    for name, help_text in (("check", "离线校验信号"), ("fill", "只填模拟表单并回读"),
                            ("send", "自动填单并点击一次模拟委托，可能需在 App 中二次确认")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("file")
        if name == "send":
            cmd.add_argument("--confirm-sim", required=True, metavar="ID")
    return parser.parse_args()


def main():
    args = arguments()
    if args.cmd == "example":
        template = Path(__file__).resolve().parents[1] / "examples" / (args.side + ".json")
        data = json.loads(template.read_text(encoding="utf-8"))
        data["date"] = today()
        data["id"] = f"demo-{args.side}-{today()}"
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if args.cmd in ("check", "fill", "send"):
        order = Signal.load(args.file)
        print(order.summary(), flush=True)
        if args.cmd == "check":
            return
    if args.cmd == "inspect":
        screen = Screen(Device().read())
        print("已连接同花顺 ·", "模拟练习区" if screen.home else "模拟炒股 · " + screen.side)
        return
    with exclusive(STATE), journal(STATE) as db:
        if args.cmd == "history":
            print("编号 日期 方向 代码 限价 股数 状态")
            for row in db.execute("SELECT id,day,side,code,price,shares,status FROM orders ORDER BY rowid DESC"):
                print(*row)
        elif args.cmd == "resolve":
            resolve(db, args.id, args.status)
            print("已记录人工核对结果。原信号仍禁止重发。")
        else:
            check_stop()
            available(db, order)
            executor = Executor(Device())
            if args.cmd == "fill":
                executor.fill(order)
                print("模拟表单回读一致。未点击提交。")
            else:
                send_simulated(executor, order, db, args.confirm_sim)
                print("已发送一次模拟按钮点击。请核对弹窗和委托列表，不代表已受理或成交。")


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, ParseError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"已停止：{exc}", file=sys.stderr)
        sys.exit(2)

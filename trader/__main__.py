"""运行 python3 -m trader --help 查看命令。"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from xml.etree.ElementTree import ParseError

from .config import trading_mode, trading_target
from .device import Device, STATE
from .domain import Order, Stop, require, today
from .journal import exclusive, journal, resolve
from .screen import Screen
from .session import ledger_dir, trading
from .signal import Signal


def arguments():
    parser = argparse.ArgumentParser(description="交易环境由 trading.json 指定，命令行填单和提交仅限模拟交易")
    commands = parser.add_subparsers(dest="cmd", required=True)
    example = commands.add_parser("example", help="输出今天的样例 JSON，不连接设备")
    example.add_argument("side", choices=["buy", "sell"])
    commands.add_parser("inspect", help="只读检查当前页面")
    commands.add_parser("gui", help="打开 Blue Trader 桌面工作台")
    balance = commands.add_parser("balance", help="读取当前交易环境的资金快照")
    balance.add_argument("--json", action="store_true")
    for name, side in (("buy", "买入"), ("sell", "卖出")):
        cmd = commands.add_parser(name, help=f"模拟{side}草稿，回读后停止")
        cmd.add_argument("--id", required=True, help="当日唯一信号编号")
        cmd.add_argument("--code", required=True)
        cmd.add_argument("--name", required=True)
        cmd.add_argument("--limit", required=True, help="每股限价，保留两位小数")
        cmd.add_argument("--shares", type=int, required=True)
        cmd.add_argument("--json", action="store_true")
    commands.add_parser("history", help="查看当前环境的本地提交记录")
    confirm = commands.add_parser("resolve", help="人工核对后登记结果，不操作手机")
    confirm.add_argument("id")
    confirm.add_argument("status", choices=["RECORDED", "NOT_FOUND"])
    for name, help_text in (("check", "离线校验信号"), ("fill", "只填模拟表单并回读"),
                            ("send", "单独点击一次模拟委托，可能需在 App 中二次确认")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("file")
        if name == "send":
            cmd.add_argument("--confirm-sim", required=True, metavar="ID")
    return parser.parse_args()


def show_balance(snapshot, as_json, mode):
    data = asdict(snapshot)
    data.pop("account_tail")
    stamp = snapshot.observed_at.isoformat(timespec="seconds")
    if as_json:
        print(json.dumps({**data, "observed_at": stamp, "currency": "CNY", "mode": mode}, default=str))
    else:
        print(f"{'实盘' if mode == 'live' else '模拟'}账户 · 人民币 · 读取于 {stamp}")
        print(f"可用 {snapshot.available_cash:,.2f} 元    可取 {snapshot.withdrawable_cash:,.2f} 元")
        print(f"总资产 {snapshot.total_assets:,.2f} 元    总市值 {snapshot.market_value:,.2f} 元"
              f"    浮动盈亏 {snapshot.floating_pnl:,.2f} 元")


def main():
    args = arguments()
    if args.cmd == "gui":
        from .desktop import launch
        launch()
        return
    if args.cmd == "example":
        template = Path(__file__).resolve().parents[1] / "examples" / (args.side + ".json")
        data = json.loads(template.read_text(encoding="utf-8"))
        data["date"] = today()
        data["id"] = f"demo-{args.side}-{data['date']}"
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if args.cmd in ("fill", "buy", "sell", "send"):
        require(trading_mode() == "simulation", "mode=live，禁止使用同花顺模拟交易命令")
    if args.cmd == "inspect":
        mode, tail = trading_target()
        screen = Screen(Device(mode=mode).read(), mode=mode)
        require(tail is None or screen.account == tail, "同花顺账户与所选尾号不符")
        print(f"已连接同花顺 · {mode} ·", "模拟练习区" if screen.home else screen.title + " · " + screen.side)
        return
    if args.cmd in ("history", "resolve"):
        mode = trading_mode()
        with exclusive(STATE), journal(ledger_dir(mode)) as db:
            print(f"交易环境：{mode}")
            if args.cmd == "history":
                print("编号 日期 方向 代码 限价 股数 状态 委托编号")
                for row in db.execute("""SELECT id,day,side,code,price,shares,status,COALESCE(entrust_id,'-')
                                         FROM orders ORDER BY rowid DESC"""):
                    print(*row)
            else:
                resolve(db, args.id, args.status)
                print("已记录人工核对结果。原信号仍禁止重发。")
        return
    if args.cmd == "balance":
        with trading() as service:
            show_balance(service.balance(), args.json, service.mode)
        return
    if args.cmd in ("buy", "sell"):
        order = Order(args.id, today(), args.code, args.name, args.cmd.upper(), args.limit, args.shares)
        order.validate()
    else:
        order = Signal.load(args.file)
    if not getattr(args, "json", False):
        print(order.summary(), flush=True)
    if args.cmd == "check":
        return
    with trading() as service:
        require(service.mode == "simulation", "禁止在实盘模式执行模拟命令")
        if args.cmd == "send":
            service.send(order, args.confirm_sim)
            print("已发送一次模拟按钮点击。请核对弹窗和委托列表，不代表已受理或成交。")
            return
        draft = service.fill(order)
        if getattr(args, "json", False):
            print(json.dumps({"status": "DRAFT", "order": asdict(draft.order),
                              "available_shares": draft.available_shares}, ensure_ascii=False))
        else:
            print(f"模拟表单回读一致。未点击提交。当前可用数量 {draft.available_shares} 股。")


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, ParseError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"已停止：{exc}", file=sys.stderr)
        sys.exit(2)

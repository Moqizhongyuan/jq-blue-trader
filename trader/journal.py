"""在点击前写入 SQLite。程序崩溃时宁可留下待核对记录，也不补点。"""
import os
import sqlite3
from contextlib import contextmanager, closing
from .domain import CancelTarget, Stop, require, today

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def exclusive(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "device.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            raise Stop("已有任务正在使用模拟器") from None
        yield


@contextmanager
def journal(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "orders.sqlite3")) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY, day TEXT, code TEXT, side TEXT, price TEXT,
            shares INTEGER, account_tail TEXT, status TEXT, created_utc TEXT DEFAULT CURRENT_TIMESTAMP,
            resolved_utc TEXT, entrust_id TEXT, UNIQUE(day,code,side,price,shares))""")
        if "entrust_id" not in {row[1] for row in db.execute("PRAGMA table_info(orders)")}:
            db.execute("ALTER TABLE orders ADD COLUMN entrust_id TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS cancellations(
            order_id TEXT PRIMARY KEY, status TEXT NOT NULL,
            created_utc TEXT DEFAULT CURRENT_TIMESTAMP, resolved_utc TEXT)""")
        yield db


def available(db, order):
    require(not db.execute("SELECT 1 FROM orders WHERE status='UNKNOWN'").fetchone(),
            "有待核对的委托，请先看 history，核对后执行 resolve")
    require(not db.execute("""SELECT 1 FROM orders
            WHERE id=? OR (day=? AND code=? AND side=? AND price=? AND shares=?)""",
            (order.id, order.date, order.code, order.side, order.limit, order.shares)).fetchone(),
            "已尝试过该编号或当日同内容委托，不重复发送")


def reserve(db, order, account):
    with db:
        db.execute("BEGIN IMMEDIATE")
        available(db, order)
        db.execute("""INSERT INTO orders(id,day,code,side,price,shares,account_tail,status)
            VALUES(?,?,?,?,?,?,?,'UNKNOWN')""",
            (order.id, order.date, order.code, order.side, order.limit, order.shares, account))


def resolve(db, signal_id, status):
    require(status in ("RECORDED", "NOT_FOUND"), "仅可记录人工核对结果")
    with db:
        changed = db.execute("""UPDATE orders SET status=?,resolved_utc=CURRENT_TIMESTAMP
            WHERE id=? AND status='UNKNOWN'""", (status, signal_id))
        require(changed.rowcount == 1, "没有对应的待核对委托")


class SQLiteJournal:
    def __init__(self, db):
        self.db = db

    def check(self, order):
        available(self.db, order)

    def reserve(self, order, account):
        reserve(self.db, order, account)

    def cancel_target(self, entrust_id):
        rows = self.db.execute("""SELECT id,day,account_tail,code,side,price,shares,
            datetime(created_utc,'+8 hours'), datetime(resolved_utc,'+8 hours')
            FROM orders WHERE day=? AND entrust_id=? AND status='SUBMITTED'""",
            (today(), entrust_id)).fetchall()
        require(len(rows) == 1, "找不到唯一的当日已提交合同号")
        key, day, account, code, side, limit, shares, start, end = rows[0]
        require(side in ("BUY", "SELL") and start and end and start[:10] == end[:10] == day,
                "原委托方向或时间无效")
        require(not self.db.execute("SELECT 1 FROM cancellations WHERE order_id=?", (key,)).fetchone(),
                "已尝试撤单，请核对当日委托，禁止重发")
        return CancelTarget(entrust_id, key, day, account, code, "买入" if side == "BUY" else "卖出",
                            limit, shares, start[11:], end[11:])

    def reserve_cancel(self, target):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(self.cancel_target(target.entrust_id) == target, "原委托已变化")
            self.db.execute("INSERT INTO cancellations(order_id,status) VALUES(?,'UNKNOWN')",
                            (target.order_id,))

    def finish_cancel(self, target, result):
        require(result.entrust_id == target.entrust_id and result.status in ("CANCELLED", "REJECTED"),
                "撤单回执与原委托不符")
        with self.db:
            changed = self.db.execute("""UPDATE cancellations SET status=?,resolved_utc=CURRENT_TIMESTAMP
                WHERE order_id=? AND status='UNKNOWN'""", (result.status, target.order_id))
            require(changed.rowcount == 1, "没有对应的撤单记录")

    def finish(self, result):
        require(result.status in ("SUBMITTED", "REJECTED"), "只能登记明确的委托回执")
        with self.db:
            changed = self.db.execute("""UPDATE orders SET status=?,entrust_id=?,resolved_utc=CURRENT_TIMESTAMP
                WHERE id=? AND status='UNKNOWN'""", (result.status, result.entrust_id, result.order.id))
            require(changed.rowcount == 1, "没有对应的待核对委托")

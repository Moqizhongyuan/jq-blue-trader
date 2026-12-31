"""在点击前写入 SQLite。程序崩溃时宁可留下待核对记录，也不补点。"""
import fcntl
import sqlite3
from contextlib import contextmanager, closing
from .domain import Stop, require


@contextmanager
def exclusive(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "device.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("已有任务正在使用模拟器") from None
        yield


@contextmanager
def journal(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "orders.sqlite3")) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY, day TEXT, code TEXT, side TEXT, price TEXT,
            shares INTEGER, account_tail TEXT, status TEXT, created_utc TEXT DEFAULT CURRENT_TIMESTAMP,
            resolved_utc TEXT, UNIQUE(day,code,side,price,shares))""")
        yield db


def available(db, order):
    require(not db.execute("SELECT 1 FROM orders WHERE status='UNKNOWN'").fetchone(),
            "有待核对的模拟委托，请先看 history，核对后执行 resolve")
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

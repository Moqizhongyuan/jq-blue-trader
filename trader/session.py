"""按 trading.json 选择交易通道，两个环境共用互斥锁，分别保存委托记录。"""
from contextlib import contextmanager

from .application import TradingService
from .config import trading_target
from .device import Device, STATE, check_stop
from .execution import Executor
from .journal import SQLiteJournal, exclusive, journal


def ledger_dir(mode):
    return STATE / "live" if mode == "live" else STATE


@contextmanager
def trading():
    with exclusive(STATE):
        mode, tail = trading_target()
        check_stop()
        device = Device(mode=mode)
        device.expected_tail = tail
        port = Executor(device, mode=mode, expected_tail=tail)
        if mode == "live":
            port.bind_live_account()
        with journal(ledger_dir(mode)) as db:
            yield TradingService(port, SQLiteJournal(db))

"""组装应用服务并确保同一时间只有一个任务驱动模拟器。"""
from contextlib import contextmanager

from .application import TradingService
from .device import Device, STATE, check_stop
from .execution import Executor
from .journal import SQLiteJournal, exclusive, journal


@contextmanager
def trading():
    with exclusive(STATE), journal(STATE) as db:
        check_stop()
        yield TradingService(Executor(Device()), SQLiteJournal(db))

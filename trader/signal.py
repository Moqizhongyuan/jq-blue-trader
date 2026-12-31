"""把上游 JSON 翻译为交易域的限价委托。"""
import json
from dataclasses import fields
from pathlib import Path

from .domain import Order, Stop, require, today

__all__ = ["Signal", "Stop", "require", "today"]


def unique_keys(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 有重复字段")
    return dict(pairs)


class Signal(Order):
    """兼容原有的 Signal.load 接口。"""

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        require(type(data) is dict and set(data) == {f.name for f in fields(Order)},
                "每个文件只放一条信号，字段请对照 examples/buy.json")
        order = cls(**data)
        order.validate()
        return order

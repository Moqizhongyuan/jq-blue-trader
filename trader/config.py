"""在开启交易会话前读取仓库根目录的交易环境配置。"""
import json
import re
from pathlib import Path

from .domain import Stop, require
from .signal import unique_keys


CONFIG = Path(__file__).resolve().parents[1] / "trading.json"
LIVE_BROKER = "平安证券"
MODES = ("simulation", "live")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except (OSError, ValueError, Stop) as exc:
        raise Stop(f"无法读取 {path.name}：{exc}") from exc


def settings():
    data = read_json(CONFIG)
    require(isinstance(data, dict) and "mode" in data and set(data) <= {"mode", "broker", "account_ids"},
            "请检查 trading.json 的 mode、broker 和 account_ids 字段")
    require(data["mode"] in MODES, "trading.json 的 mode 只能是 simulation 或 live")
    # 兼容只设置 mode 的旧配置，实盘也必须核对同一家券商。
    require(data.get("broker", LIVE_BROKER) == LIVE_BROKER,
            f"trading.json 的 broker 目前仅支持{LIVE_BROKER}")
    selected = data.get("account_ids", {})
    require(isinstance(selected, dict) and all(m in MODES and isinstance(i, str)
            and re.fullmatch(r"[0-9a-f]{32}", i) for m, i in selected.items()),
            "trading.json 中的账户选择无效")
    return {"mode": data["mode"], "broker": LIVE_BROKER, "account_ids": selected}


def trading_mode() -> str:
    return settings()["mode"]


def profiles_path():
    return CONFIG.parent / "state" / "accounts.json"


def profiles():
    path = profiles_path()
    accounts = read_json(path) if path.exists() else []
    require(isinstance(accounts, list), "accounts.json 格式无效")
    seen, tails = set(), set()
    for row in accounts:
        require(isinstance(row, dict) and set(row) == {"id", "mode", "name", "tail"}
                and all(isinstance(v, str) for v in row.values())
                and re.fullmatch(r"[0-9a-f]{32}", row["id"]) and row["mode"] in MODES
                and row["name"].isprintable() and 1 <= len(row["name"].strip()) <= 24
                and re.fullmatch(r"[0-9]{4}", row["tail"]), "accounts.json 中的账户资料无效")
        key = row["mode"], row["tail"]
        require(row["id"] not in seen and key not in tails, "账户编号或同一环境下的尾号重复")
        seen.add(row["id"])
        tails.add(key)
    return accounts


def trading_target():
    data = settings()
    mode = data["mode"]
    selected = data["account_ids"].get(mode)
    if not selected:  # 兼容未通过图形界面指定账户的旧配置。
        return mode, None
    for row in profiles():
        if row["mode"] == mode and row["id"] == selected:
            return mode, row["tail"]
    raise Stop("找不到已选账户，请在交易设置中重新选择")

"""工作台和交易会话共用的运行时配置。"""
import json
import os
import re
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from .domain import Stop, require
from .signal import unique_keys


CONFIG = Path(__file__).resolve().parents[1] / "trading.json"
LIVE_BROKER = "平安证券"
MODES = ("simulation", "live")
ACCOUNTS_ENV = "BLUE_TRADER_ACCOUNTS"


def without_accounts():
    return {key: value for key, value in os.environ.items() if key != ACCOUNTS_ENV}


def local_settings_path():
    return CONFIG.parent / "state" / "trading.json"


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except (OSError, ValueError, Stop) as exc:
        raise Stop(f"无法读取 {path.name}：{exc}") from exc


def settings():
    local = local_settings_path()
    data = read_json(local if local.exists() else CONFIG)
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


def account_variable():
    # 只解析这一项，不执行 shell 或展开其他变量。双击启动也能读取本机 .env。
    if ACCOUNTS_ENV in os.environ:
        return os.environ[ACCOUNTS_ENV]
    try:
        lines = (CONFIG.parent / ".env").read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise Stop("无法读取 .env，请检查文件权限和 UTF-8 编码") from None
    value = None
    for line in lines:
        if not re.match(rf"^\s*(?:export\s+)?{ACCOUNTS_ENV}\b", line):
            continue
        require(value is None, f".env 中的 {ACCOUNTS_ENV} 重复")
        value = line.partition("=")[2].strip()
        if len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
    return value


def account_list():
    raw = account_variable()
    if raw is None:
        path = profiles_path()
        accounts = read_json(path) if path.exists() else []
    else:
        try:
            accounts = json.loads(raw, object_pairs_hook=unique_keys)
        except (ValueError, RecursionError, Stop):
            raise Stop(f"{ACCOUNTS_ENV} 应为有效的 JSON 数组，请检查格式和重复字段") from None
    source = ACCOUNTS_ENV if raw is not None else "accounts.json"
    require(isinstance(accounts, list), f"{source} 必须是账户数组")
    seen, tails = set(), set()
    for row in accounts:
        if (raw is not None and isinstance(row, dict) and "id" not in row
                and row.get("mode") in MODES and isinstance(row.get("tail"), str)
                and re.fullmatch(r"[0-9]{4}", row["tail"])):
            # 数组重新排序或修改别名时，已选账户保持不变。
            identity = f"blue-trader/{row['mode']}/{row['tail']}"
            row["id"] = uuid5(NAMESPACE_URL, identity).hex
        require(isinstance(row, dict) and set(row) == {"id", "mode", "name", "tail"}
                and all(isinstance(v, str) for v in row.values())
                and re.fullmatch(r"[0-9a-f]{32}", row["id"]) and row["mode"] in MODES
                and row["name"].isprintable() and 1 <= len(row["name"].strip()) <= 24
                and not re.search(r"[0-9]{5,}", row["name"])
                and re.fullmatch(r"[0-9]{4}", row["tail"]), f"{source} 中的账户资料无效")
        key = row["mode"], row["tail"]
        require(row["id"] not in seen and key not in tails, "账户编号或同一环境下的尾号重复")
        seen.add(row["id"])
        tails.add(key)
    return accounts, raw is not None


def profiles():
    return account_list()[0]


def trading_target():
    data = settings()
    mode = data["mode"]
    selected = data["account_ids"].get(mode)
    if not selected:
        if mode == "live" and account_variable() is not None:
            raise Stop("请在工作台选择实盘账户并确认应用")
        return mode, None
    for row in profiles():
        if row["mode"] == mode and row["id"] == selected:
            return mode, row["tail"]
    raise Stop("找不到已选账户，请在交易设置中重新选择")

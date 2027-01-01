"""桌面设置窗口的本地接口。只提供配置管理与只读页面核对。"""
import json
import os
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from . import config
from .device import Device, STATE
from .domain import Stop, require
from .journal import exclusive
from .screen import Screen


def write_json(path, data):
    tmp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


def handle(request):
    with exclusive(STATE):
        settings = config.settings()
        accounts, managed = config.account_list()
        snapshot = {**settings, "accounts": accounts, "env_accounts": managed}
        action = request.get("action")
        if action == "load":
            return snapshot
        mode = request.get("mode")
        require(mode in config.MODES, "请选择交易环境")
        if action == "read":
            screen = Screen(Device(mode=mode).read(), mode=mode)
            if mode == "live":
                require(screen.side == "持仓", "请先打开平安证券的人民币 A 股持仓页")
            return {"tail": screen.account}

        require(request.get("before") == snapshot,
                "配置已在其他窗口更新，请刷新后再试")
        if action in ("add", "remove"):
            require(not managed, "请在 BLUE_TRADER_ACCOUNTS 中修改账户列表")
        selected = settings["account_ids"]
        key = request.get("id")
        account = next((a for a in accounts if a["mode"] == mode and a["id"] == key), None)
        if action == "add":
            name, tail = request.get("name"), request.get("tail")
            require(isinstance(name, str) and name.isprintable() and 1 <= len(name.strip()) <= 24
                    and not re.search(r"[0-9]{5,}", name), "请输入 1 至 24 个字的别名，请勿填写完整账号")
            require(isinstance(tail, str) and re.fullmatch(r"[0-9]{4}", tail), "请输入账户末四位数字")
            require(not any(a["mode"] == mode and a["tail"] == tail for a in accounts),
                    "该环境已有相同尾号，无法区分这两个账户")
            accounts.append(dict(id=uuid4().hex, mode=mode, name=name.strip(), tail=tail))
            write_json(config.profiles_path(), accounts)
        elif action == "remove":
            require(account and key not in selected.values(), "请先应用其他账户，再移除这个账户")
            accounts.remove(account)
            write_json(config.profiles_path(), accounts)
        elif action == "apply":
            if mode == "simulation" and key == "":
                selected.pop(mode, None)
            else:
                require(account, "请先添加并选择该环境的证券账户")
                if mode == "live":
                    require(request.get("confirm_live") is True, "启用实盘前请确认账户和资金风险")
                selected[mode] = key
            settings["mode"] = mode
            write_json(config.local_settings_path(), settings)
        else:
            raise Stop("不支持的设置操作")
        return {**settings, "accounts": accounts, "env_accounts": managed}


if __name__ == "__main__":
    try:
        response = handle(json.load(sys.stdin))
    except (Stop, OSError, ValueError, ParseError, subprocess.SubprocessError) as exc:
        response = {"error": str(exc)}
    print(json.dumps(response, ensure_ascii=False))

"""同花顺模拟撤单。列表不提供合同号，只处理有本机回执且唯一匹配的记录。"""
import re
from decimal import Decimal

from .domain import Cancellation, require, today
from .screen import Screen, by_id, matches, one, value


def cancel_row(screen, target, *, status="未成交"):
    screen.checked(target.account, "撤单")
    require(screen.mode == "simulation" and target.day == today(), "仅支持当日模拟委托")
    listing = by_id(screen.frame, "chedan_recycler_view")
    require(not any(n.get("scrollable") == "true" for n in screen.frame.iter("node")),
            "无法完整核对可撤列表，请手动核对")
    candidates = []
    for row in listing:
        if not matches(row, "result0"):
            continue
        def text(key):
            return value(by_id(row, key))
        if (text("result6") == target.action and text("first_tv") == str(target.shares)
                and text("result2") == format(Decimal(target.limit), ".3f")):
            candidates.append(row)
    row = one(candidates, "方向、价格、数量匹配的可撤委托")
    stamp = value(by_id(row, "result1"))
    require(re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", stamp)
            and target.reserved <= stamp <= target.received, "委托时间与本地记录不符")
    require(value(by_id(row, "result7")) == status and value(by_id(row, "second_tv")) == "0",
            "委托状态或成交数量不符")
    require(not any(matches(row, key) for key in ("quanche_tv", "che_buy_tv", "che_sell_tv")),
            "拒绝批量撤单")
    name = value(by_id(row, "result0"))
    require(name, "缺少股票名称")
    return row, name, stamp


def cancel_button(root, target, name):
    labels = {
        "title_view": "委托撤单确认", "option_textview": "操作 撤" + target.action + "单",
        "stockname_textview": "名称 " + name, "stockcode_textview": "代码 " + target.code,
        "ordernumber_textview": "数量 " + str(target.shares),
        "orderprice_textview": "价格 " + format(Decimal(target.limit), ".3f"),
        "tips_textview": "您是否确认以上撤单？", "option_chedan": "撤单", "option_cancel": "取消",
    }
    if matches(root, "option_chedan_and_buy"):
        labels["option_chedan_and_buy"] = "撤单后继续" + target.action
    fields = {key: by_id(root, key) for key in labels}
    for key, expected in labels.items():
        require(" ".join(value(fields[key]).split()) == expected, f"撤单确认字段不符：{key}")
    buttons = [fields[k] for k in fields if k.startswith("option_") and k != "option_textview"]
    require(all(not n.get("content-desc") and (not value(n) or n in fields.values())
                and (n.get("clickable") != "true" or n in buttons) for n in root.iter("node")),
            "撤单确认有额外内容")
    return fields["option_chedan"]


def prepare_cancel(device, target, expected_tail):
    def read():
        page = Screen(device.read(), allow_cancel=True).checked(target.account)
        require(expected_tail is None or page.account == expected_tail, "所选账户不符")
        return page

    windows = device.windows()
    require(len(windows) == 1, "撤单前存在其他窗口")
    screen = read()
    if screen.home or screen.side != "撤单":
        if not screen.home and screen.side != "持仓":
            require(value(screen.field("stockvolume")) in ("", "数量"), "请先核对并清空草稿")
        device.tap(screen.navigation("撤单"), expected_windows=windows)
        screen = read()
    row, name, stamp = cancel_row(screen, target)
    device.tap(row, expected_windows=windows)
    dialog = device.windows()
    require(len(dialog) == 2 and dialog[-1] == windows[0], "未进入单笔撤单确认")
    cancel_button(device.read(), target, name)
    return dialog, name, stamp


def confirm_cancel(device, target, dialog):
    windows, name, stamp = dialog
    require(device.windows() == windows, "撤单确认窗口已变化")
    button = cancel_button(device.read(), target, name)
    require(target.day == today(), "委托日期已变化")
    device.tap(button, expected_windows=windows)
    return read_cancel_result(device, target, windows[-1], name, stamp)


def read_cancel_result(device, target, base, name, stamp):
    screen = Screen(device.read(), allow_cancel=True)
    require(device.windows() == (base,), "撤单后窗口已变化")
    _, current_name, current_time = cancel_row(screen, target, status="全部撤单")
    require((name, stamp) == (current_name, current_time), "撤单回读与原委托不符")
    return Cancellation(target.entrust_id, "CANCELLED", "全部撤单，成交 0 股")

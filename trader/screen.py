"""同花顺 11.69.03 的控件约定。页面改版时优先检查这个文件。"""
import re
from decimal import Decimal
from datetime import datetime, timezone, timedelta

from .config import LIVE_BROKER
from .domain import Balance, Submission, require


def one(nodes, label):
    nodes = list(nodes)
    require(len(nodes) == 1, f"找不到唯一的「{label}」，请检查页面或关闭弹窗")
    return nodes[0]


def matches(root, key):
    return [n for n in root.iter("node") if n.get("resource-id", "").endswith("/" + key)]


def by_id(root, key):
    return one(matches(root, key), key)


def value(node):
    return node.get("text", "").strip()


def edit(root):
    return one((n for n in root.iter("node") if n.get("class") == "android.widget.EditText"),
               "输入框")


def price(text):
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", text), "页面价格无效或行情未就绪")
    return Decimal(text)


def confirmation_button(root, order):
    """仅在已验证的交易表单弹出的独立确认窗口中，逐项核对后返回按钮。"""
    order.validate()
    box = by_id(root, "dialog_layout")
    labels = {
        "dialog_title": "委托" + order.action + "确认",
        "stock_name": "名称", "stock_name_value": order.name,
        "stock_code": "代码", "stock_code_value": order.code,
        "number": "数量", "number_value": str(order.shares),
        "price": "价格", "price_value": order.limit,
        "confirm_tips": "您是否确认以上委托？",
        "cancel_btn": "取消", "ok_btn": "确认" + order.action,
    }
    fields = {key: by_id(box, key) for key in labels}
    for key, expected in labels.items():
        require(value(fields[key]) == expected, f"二次确认字段不符：{key}")
    allowed = set(fields.values())
    for n in root.iter("node"):
        require(not n.get("content-desc") and (not value(n) or n in allowed)
                and (n.get("clickable") != "true" or n in (fields["cancel_btn"], fields["ok_btn"])),
                "二次确认有额外内容")
    return fields["ok_btn"]


def submission_result(root, order):
    title, content, ok = (by_id(root, key) for key in ("dialog_title", "prompt_content", "ok_btn"))
    require(value(title) == "系统信息" and value(ok) == "确定", "无法识别委托反馈")
    require(all(not n.get("content-desc") and (not value(n) or n in (title, content, ok))
                and (n.get("clickable") != "true" or n is ok) for n in root.iter("node")),
            "委托反馈有额外内容")
    message = value(content)
    success = re.fullmatch(r"委托已提交，合同号为：([0-9]+)", message)
    if success:
        return Submission(order, "SUBMITTED", message, success[1])
    if message in ("委托失败：资金不足", "委托失败：可卖数量不足", "委托被拒绝"):
        return Submission(order, "REJECTED", message)
    return Submission(order, "UNKNOWN", "未识别到明确委托结果，请人工核对")


class Screen:
    def __init__(self, root, search=False, *, mode="simulation", allow_cancel=False):
        require(mode in ("simulation", "live"), "交易环境无效")
        self.mode = mode
        self.root = root
        self.frame = by_id(root, "frame_layout")
        # 同花顺会把弹层和底下的表单同时放进控件树，不能仅凭底层标题继续。
        outside = set(root.iter("node")) - set(self.frame.iter("node"))
        if search:
            dialog = by_id(root, "dialogplus_view_container")
            require(dialog in outside and matches(dialog, "ll_search_out"), "未进入代码搜索框")
            self.search_box = edit(by_id(dialog, "content_stock"))
            outside -= set(by_id(root, "dialogplus_content_container").iter("node"))
        require(not any(n.get("clickable") == "true" or value(n) or n.get("content-desc")
                        for n in outside), "检测到上层窗口，请先关闭弹窗")
        require(not any(value(n) in ("pop页面属性", "隐私政策与用户协议", "不再展示", "验证码")
                        for n in root.iter("node")), "请先处理弹窗或登录提醒")
        self.home = bool(matches(self.frame, "division_name_text"))
        if mode == "live":
            require(not self.home and not matches(self.frame, "moni_rank_text")
                    and not any("模拟" in value(n) for n in self.frame.iter("node")),
                    "mode=live，当前为模拟页面，请手动进入实盘 A 股持仓页")
        if self.home:
            require(not search and self.text("division_name_text") == "模拟练习区"
                    and self.text("tab_mn") == "模拟", "请进入交易 → 模拟 → 模拟练习区")
            self.account = self.account_tail("moni_rank_text")
        else:
            self.title = self.text("page_title_view")
            if mode == "simulation":
                require(self.title == "模拟炒股", "仅支持模拟炒股页面")
            else:
                require(self.title == LIVE_BROKER,
                        f"实盘券商不符，请进入{LIVE_BROKER}的 A 股持仓页")
                require(re.fullmatch(r"\*+[0-9]{4}", self.text("account_info_view")),
                        "实盘账户标识不明确")
            self.account = self.account_tail("account_info_view")
            self.side = value(one((n for n in matches(self.frame, "btn")
                                   if n.get("selected") == "true"), "选中方向"))
            if allow_cancel and not search and self.side == "撤单":
                if mode == "live":
                    view = by_id(self.frame, "withdraw_view")
                    by_id(view, "withdraw_table_view")
                    by_id(view, "recyclerview_id")
                    empty = by_id(view, "withdraw_empty_layout")
                    require(value(by_id(empty, "empty_tips")) == "当前无可撤委托单",
                            "暂不支持识别实盘撤单明细")
                else:
                    by_id(self.frame, "chedan_recycler_view")
                return
            if self.side == "持仓":
                if mode == "live" and not matches(self.frame, "currency_text"):
                    asset = by_id(by_id(self.frame, "assetCardTopParentView"), "llAGu")
                    labels = [value(n) for n in asset.iter("node") if value(n)]
                    require(not search and labels == ["人民币账户A股"], "请切换到人民币 A 股账户")
                else:
                    require(not search and self.text("currency_text") == "人民币账户 A股",
                            "请切换到人民币 A 股账户")
                return
            require(self.side in ("买入", "卖出"), "请回到买入或卖出表单")
            self.button = by_id(self.frame, "btn_transaction")
            labels = ["".join(value(n).split()) for n in self.button.iter("node") if value(n)]
            if mode == "live" and labels == [self.side]:
                # 平安证券 11.69.03 在页头显示券商，按钮内只有方向。
                container = by_id(self.button, "button_container")
                label = one((n for n in container.iter("node") if value(n)), "实盘交易按钮")
                require(label.get("class") == "android.widget.TextView"
                        and label.get("clickable") == "true"
                        and self.button.get("clickable") == "true", "实盘交易按钮结构不符")
            else:
                require(labels == [f"{self.side}({self.title})"], "交易按钮与方向或交易环境不符，停止操作")

    def account_tail(self, key):
        match = re.search(r"\*+([0-9]{4})$", self.text(key))
        require(match, "未识别到交易账号")
        return match.group(1)

    def text(self, key):
        return value(by_id(self.frame, key))

    def checked(self, account, action=None):
        require(self.account == account, "交易账户发生变化")
        if action:
            require(not self.home and self.side == action, "交易方向改变")
        return self

    def navigation(self, action):
        if self.home:
            return by_id(self.frame, {"买入": "menu_buy", "卖出": "menu_sale", "持仓": "menu_holdings",
                                      "撤单": "menu_withdrawal"}[action])
        return one((n for n in matches(self.frame, "btn") if value(n) == action), action)

    def field(self, key):
        return edit(by_id(self.frame, key))

    def check_stock(self, order):
        require(value(self.field("auto_stockcode")) == order.code and
                self.text("stockname") == order.name, "代码或名称不符，请检查选股结果")
        low, high = price(self.text("dietingprice")), price(self.text("zhangtingprice"))
        order.check_price_range(low, high)

    def check_available(self, order):
        pattern = ("可买" if order.side == "BUY" else "可卖") + r"([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)股"
        match = re.fullmatch(pattern, self.text("couldbuy"))
        require(match, "没有识别到可买或可卖数量")
        available = int(match.group(1).replace(",", ""))
        order.check_quantity(available)
        return available

    def verify(self, order):
        order.validate()
        require(not self.home and self.side == order.action, "方向错误")
        self.check_stock(order)
        available = self.check_available(order)
        require(price(value(self.field("stockprice"))) == order.price, "限价回读不符")
        require(value(self.field("stockvolume")) == str(order.shares), "数量回读不符")
        return available

    def balance(self):
        require(not self.home and self.side == "持仓", "仅从持仓页读取资金")

        def amount(key, title, signed=False):
            cell = by_id(self.frame, key + "_cell_item")
            require(value(by_id(cell, "capital_cell_title")) == title, f"{title}标签异常")
            raw = value(by_id(cell, "capital_cell_value"))
            pattern = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\.[0-9]{2}"
            require(re.fullmatch((r"[+-]?" if signed else "") + pattern, raw),
                    f"{title}金额隐藏、缺失或格式错误，请检查持仓页")
            return Decimal(raw.replace(",", ""))

        return Balance(
            account_tail=self.account,
            total_assets=amount("zzc", "总资产"),
            market_value=amount("zsz", "总市值"),
            available_cash=amount("keyong", "可用"),
            withdrawable_cash=amount("kequ", "可取"),
            floating_pnl=amount("fdyk", "浮动盈亏", signed=True),
            observed_at=datetime.now(timezone(timedelta(hours=8))),
        )

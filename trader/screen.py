"""同花顺 11.69.03 的控件约定。页面改版时优先检查这个文件。"""
import re
from decimal import Decimal
from datetime import datetime, timezone, timedelta

from .domain import Balance, require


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


class Screen:
    def __init__(self, root, search=False):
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
        if self.home:
            require(not search and self.text("division_name_text") == "模拟练习区"
                    and self.text("tab_mn") == "模拟", "请进入交易 → 模拟 → 模拟练习区")
            self.account = self.account_tail("moni_rank_text")
        else:
            require(self.text("page_title_view") == "模拟炒股", "仅支持模拟炒股页面")
            self.account = self.account_tail("account_info_view")
            self.side = value(one((n for n in matches(self.frame, "btn")
                                   if n.get("selected") == "true"), "选中方向"))
            if self.side == "持仓":
                require(not search and self.text("currency_text") == "人民币账户 A股",
                        "请切换到模拟人民币 A 股账户")
                return
            require(self.side in ("买入", "卖出"), "请回到模拟买入或卖出表单")
            self.button = by_id(self.frame, "btn_transaction")
            labels = ["".join(value(n).split()) for n in self.button.iter("node") if value(n)]
            require(labels == [self.side + "(模拟炒股)"], "模拟按钮与方向不符，停止操作")

    def account_tail(self, key):
        match = re.search(r"\*+([0-9]{4})$", self.text(key))
        require(match, "未识别到模拟账号")
        return match.group(1)

    def text(self, key):
        return value(by_id(self.frame, key))

    def checked(self, account, action=None):
        require(self.account == account, "模拟账户发生变化")
        if action:
            require(not self.home and self.side == action, "模拟交易方向改变")
        return self

    def navigation(self, action):
        if self.home:
            return by_id(self.frame, {"买入": "menu_buy", "卖出": "menu_sale", "持仓": "menu_holdings"}[action])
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
        require(not self.home and self.side == "持仓", "仅从模拟持仓页读取资金")

        def amount(key, title, signed=False):
            cell = by_id(self.frame, key + "_cell_item")
            require(value(by_id(cell, "capital_cell_title")) == title, f"{title}标签异常")
            raw = value(by_id(cell, "capital_cell_value"))
            pattern = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\.[0-9]{2}"
            require(re.fullmatch((r"[+-]?" if signed else "") + pattern, raw),
                    f"{title}金额隐藏、缺失或格式错误，请检查模拟持仓页")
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

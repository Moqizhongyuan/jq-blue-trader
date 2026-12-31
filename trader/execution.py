"""每一步操作后重新读取控件。填单流程不触碰提交按钮。"""
from .application import TradingService
from .journal import SQLiteJournal
from .screen import Screen, value, price
from .domain import Draft, require


class Executor:
    def __init__(self, device):
        self.device = device

    def read(self, search=False):
        return Screen(self.device.read(), search).checked(self.account, self.order.action)

    def choose_stock(self, screen):
        code = value(screen.field("auto_stockcode"))
        if code != self.order.code:
            require(code in ("", "股票代码/简拼"), "已有其他股票，请先返回模拟练习区再开始")
            self.device.tap(screen.field("auto_stockcode"))
            search = self.read(search=True)
            require(search.search_box.get("focused") == "true"
                    and value(search.search_box) in ("", "股票代码/简拼"), "搜索框未就绪")
            self.device.type_number(self.order.code)
            screen = self.read()
        screen.check_stock(self.order)
        return screen

    def replace(self, screen, key, placeholder, target):
        field = screen.field(key)
        if value(field) == target:
            return screen
        self.device.tap(field)
        screen = self.read()
        screen.check_stock(self.order)
        field = screen.field(key)
        require(field.get("focused") == "true", f"{placeholder}框未获得焦点")
        if value(field) not in ("", placeholder):
            self.device.clear()
            screen = self.read()
            screen.check_stock(self.order)
            field = screen.field(key)
        require(field.get("focused") == "true" and value(field) in ("", placeholder),
                f"{placeholder}框未清空")
        self.device.type_number(target)
        screen = self.read()
        screen.check_stock(self.order)
        return screen

    def balance(self):
        screen = Screen(self.device.read())
        if screen.home or screen.side != "持仓":
            if not screen.home:
                require(value(screen.field("stockvolume")) in ("", "数量"),
                        "有未完成的草稿，请先核对并清空股数，再查询余额或填单")
            self.device.tap(screen.navigation("持仓"))
            screen = Screen(self.device.read()).checked(screen.account, "持仓")
        return screen.balance()

    def prepare(self, order, account):
        screen = self.fill(order, account)
        return Draft(order, screen.account, screen.verify(order))

    def review(self, order, account):
        screen = Screen(self.device.read()).checked(account, order.action)
        return Draft(order, screen.account, screen.verify(order))

    def click_once(self, order, account):
        screen = Screen(self.device.read()).checked(account, order.action)
        screen.verify(order)
        self.device.tap(screen.button)

    def fill(self, order, account=None):
        order.validate()
        self.order = order
        screen = Screen(self.device.read())
        if account is not None:
            screen.checked(account, "持仓")
        self.account = screen.account
        if screen.home or screen.side != order.action:
            self.device.tap(screen.navigation(order.action))
            screen = self.read()
        # 不覆盖用户在同一表单上已经输入的其他数量。
        require(value(screen.field("stockvolume")) in ("", "数量", str(order.shares)),
                "有其他未完成的委托草稿，请先检查")
        screen = self.choose_stock(screen)
        if order.side == "SELL":
            screen.check_available(order)
        screen = self.replace(screen, "stockprice", "价格", order.limit)
        require(price(value(screen.field("stockprice"))) == order.price, "价格输入失败")
        screen.check_available(order)
        screen = self.replace(screen, "stockvolume", "数量", str(order.shares))
        screen.verify(order)
        return screen


def send_simulated(executor, order, db, confirmation):
    """兼容旧入口，和命令行共用同一个应用服务。"""
    TradingService(executor, SQLiteJournal(db)).send(order, confirmation)

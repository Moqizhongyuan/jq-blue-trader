"""每一步操作后重新读取控件。填单流程不触碰提交按钮。"""
from dataclasses import replace
from subprocess import SubprocessError

from .application import TradingService
from . import cancellation
from .journal import SQLiteJournal
from .screen import Screen, by_id, value, price, matches, confirmation_button, submission_result
from .domain import Draft, Stop, Submission, require


class Executor:
    def __init__(self, device, *, mode="simulation", expected_tail=None):
        require(mode in ("simulation", "live"), "交易环境无效")
        self.device = device
        self.mode = mode
        self.expected_tail = expected_tail
        self._live_identity = None

    def bind_live_account(self):
        require(self.mode == "live" and self._live_identity is None, "不能切换已绑定的交易环境")
        screen = Screen(self.device.read(), mode="live")
        require(screen.side == "持仓", "启动实盘会话前请手动进入目标券商的 A 股持仓页")
        self._check_target(screen)
        self._live_identity = (screen.title, screen.account)

    def _check_target(self, screen):
        if self.expected_tail is not None:
            require(screen.account == self.expected_tail, "同花顺账户与所选尾号不符，请先切换账户")

    def _screen(self, root, search=False, *, allow_cancel=False):
        screen = Screen(root, search, mode=self.mode, allow_cancel=allow_cancel)
        self._check_target(screen)
        if self.mode == "live":
            require((screen.title, screen.account) == self._live_identity, "实盘券商或账户发生变化")
        return screen

    def read(self, search=False):
        return self._screen(self.device.read(), search).checked(self.account, self.order.action)

    def choose_stock(self, screen):
        code = value(screen.field("auto_stockcode"))
        if code != self.order.code:
            require(code in ("", "股票代码/简拼"), "已有其他股票，请先核对并清空表单")
            self.device.tap(screen.field("auto_stockcode"))
            search = self.read(search=True)
            require(search.search_box.get("focused") == "true"
                    and value(search.search_box) in ("", "股票代码/简拼"), "搜索框未就绪")
            self.device.type_number(self.order.code)
            root = self.device.read()
            # 搜索框可能比自动选股多停留一帧。只等待本次代码，不点候选项。
            if matches(root, "dialogplus_view_container"):
                pending = self._screen(root, search=True).checked(self.account, self.order.action)
                require(value(pending.search_box) == self.order.code, "搜索代码与委托不一致")
                root = self.device.read()
            screen = self._screen(root).checked(self.account, self.order.action)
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
        screen = self._screen(self.device.read(), allow_cancel=self.mode == "simulation")
        if screen.home or screen.side != "持仓":
            if not screen.home and screen.side != "撤单":
                require(value(screen.field("stockvolume")) in ("", "数量"),
                        "有未完成的草稿，请先核对并清空股数，再查询余额或填单")
            self.device.tap(screen.navigation("持仓"))
            screen = self._screen(self.device.read()).checked(screen.account, "持仓")
        return screen.balance()

    def prepare(self, order, account):
        screen = self.fill(order, account)
        return Draft(order, screen.account, screen.verify(order))

    def review(self, order, account):
        screen = self._screen(self.device.read()).checked(account, order.action)
        return Draft(order, screen.account, screen.verify(order))

    def prepare_cancel(self, target):
        require(self.mode == "simulation", "仅支持模拟撤单")
        return cancellation.prepare_cancel(self.device, target, self.expected_tail)

    def confirm_cancel(self, target, dialog):
        require(self.mode == "simulation", "仅支持模拟撤单")
        return cancellation.confirm_cancel(self.device, target, dialog)

    def click_once(self, order, account):
        require(self.mode == "simulation", "单次点击入口仅用于模拟交易")
        self._click_submit(order, account)

    def _click_submit(self, order, account):
        windows = self.device.windows()
        require(len(windows) == 1, "提交前存在其他窗口")
        screen = self._screen(self.device.read()).checked(account, order.action)
        screen.verify(order)
        self.device.tap(screen.button, expected_windows=windows)
        return windows[0]

    def submit(self, order, account):
        base = self._click_submit(order, account)
        confirmed = False
        # 最多点一次二次确认。等待期间只读页面，不重新提交。
        for _ in range(4):
            windows = self.device.windows()
            require(windows[-1] == base, "交易主窗口发生变化")
            root = self.device.read()
            if self.device.windows() != windows:
                continue
            if len(windows) == 1:
                self._screen(root).checked(account, order.action)
                continue
            if not matches(root, "confirm_tips"):
                result = submission_result(root, order)
                if result.status != "UNKNOWN":
                    try:
                        self.device.tap(by_id(root, "ok_btn"), expected_windows=windows)
                    except (Stop, OSError, SubprocessError):
                        # 关闭提示失败不改变已经读取的合同号。
                        return replace(result, message=result.message + "。请手动关闭回执")
                return result
            require(not confirmed, "二次确认重复出现")
            button = confirmation_button(root, order)
            self.device.tap(button, expected_windows=windows)
            confirmed = True
        return Submission(order, "UNKNOWN", "未收到委托回执，请人工核对")

    def fill(self, order, account=None):
        order.validate()
        self.order = order
        screen = self._screen(self.device.read())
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
        if (self.mode == "simulation" and screen.field("stockvolume").get("focused") == "true"
                and self.device.dismiss_volume_keypad()):
            screen = self.read()
            screen.verify(order)
        return screen


def send_simulated(executor, order, db, confirmation):
    """兼容旧入口，和命令行共用同一个应用服务。"""
    TradingService(executor, SQLiteJournal(db)).send(order, confirmation)

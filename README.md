# Blue Trader 使用指南

Blue Trader 是一个本地运行的量化交易工作台。你可以在桌面端配置证券账户和交易环境，通过命令行预览模拟委托，也可以用 Python 策略调用交易服务，操作 Android 模拟器中的同花顺。

> **先看右侧同花顺当前登录的账户，再进行手动操作。** 左侧选择「模拟交易」只约束策略。右侧如果打开的是实盘账户，手动买卖或按回车确认仍可能产生真实委托。

[首次使用](#首次使用) · [系统架构](#系统架构) · [配置实盘账户](#添加平安证券账户) · [配置账户数组](#用环境变量配置证券账户) · [核对与切换](#核对账户与切换环境) · [常见问题](#常见问题) · [开发者说明](#开发者说明)

## 系统架构

[![Blue Trader 目标架构。应用层提供桌面工作台和命令行工具，领域层划分为六个领域，基建层连接模拟器、同花顺和本地数据库。](docs/system-architecture.png)](docs/system-architecture.png)

图中橙色的**策略研究域**和**交易域**正在建设中。数据域、回测域、决策域和风控域仍在规划中。

- **[策略研究域](#策略研究域)** 支持整理和检索本地候选策略。你可以记录来源、版本、研究假设和风险。系统尚未接入自动挖掘与分析，也不会根据这些记录自动下单。
- **[交易域](trader/application.py)** 接收调用方构造的委托对象 `Order`。Python 策略调用 `buy(order)` 或 `sell(order)` 时，交易服务会校验委托、填单并回读，在点击提交前将委托写入本地 SQLite 数据库。提交回执不代表成交。`cancel(entrust_id)` 只支持撤销本机有记录的当日单笔模拟委托。

图中标注的 macOS 工作台后来改用 Electron 和 React 实现，现已提供 [Windows x64 启动方式](#运行环境)，尚待真机验证。工作台通过模拟器的 [gRPC 接口](ui/display.cjs)获取画面，交易服务通过 [Android 调试桥（ADB）](trader/device.py)读取同花顺页面控件并执行操作。

## 首次使用

工作台左侧配置策略使用的交易环境和证券账户，右侧显示同花顺。只想登记账户时，完成[添加平安证券账户](#添加平安证券账户)即可，无需启用实盘。

1. 首次安装请先看[运行环境](#运行环境)。在项目根目录双击 **交易设置.command**（Mac）或 **交易设置.cmd**（Windows）。以前生成的 Blue Trader.app 仍是旧窗口。
2. 等待右上角显示「模拟器已连接」。右侧应出现同花顺普通版。首次使用时请自行阅读应用协议并决定是否接受。连接成功仅表示能读取画面，登录状态以同花顺为准。
3. 查看左上角「当前生效」。如果显示实盘，先暂停正在运行的策略，按下文[切回模拟交易](#切回模拟交易)。
4. 开启右下角「手动操作」，在同花顺底部点「交易」，选择「模拟」，进入「模拟练习区」。如需登录，请在同花顺内完成。
5. 在左侧选择「模拟交易」，证券账户选「跟随同花顺」或已配置的模拟账户，点「核对尾号」。设置有变化时点「应用设置」。

当左上角显示「模拟交易」，右侧也在「模拟练习区」或「模拟炒股」页面时，就可以手动练习。仅打开工作台或保存设置不会启动策略或下单。

## 用环境变量配置证券账户

工作台与 Python 策略在运行时读取 `BLUE_TRADER_ACCOUNTS`。双击启动时，建议在项目根目录创建本机专用的 `.env`，参照 [.env.example](.env.example) 写入一行。已有文件请修改对应项，避免覆盖其他配置。

```dotenv
BLUE_TRADER_ACCOUNTS='[{"mode":"simulation","name":"模拟练习","tail":"0123"},{"mode":"live","name":"平安主账户","tail":"4567"}]'
```

- `mode` 决定账户出现在哪个下拉列表。每个环境可配置多条记录，同一环境内的尾号不能重复。
- `name` 是显示别名，`tail` 是四位字符串。示例均为虚构信息。环境变量和 `.env` 都是明文，请勿填写完整账号、密码或验证码。
- `id` 可省略。程序按环境和尾号生成稳定编号。调整顺序或修改别名不影响选择，更换尾号后需重新选择。手动指定编号时请勿复用。

进程环境变量优先于 `.env`。直接设置进程变量时，值是 JSON 数组本身。改变系统环境变量后，请从新环境重启工作台和策略进程。修改 `.env` 后点「刷新配置」即可。配置为 `[]` 表示空列表，格式错误会报错，不会改用旧账户。

使用环境变量时，账户栏显示「环境变量配置」，只允许选择。切换环境后选中对应账户，核对尾号再点「应用设置」。实盘需再次确认。选择账户不会自动登录同花顺或改变右侧账户。

## 添加平安证券账户

目前实盘仅支持**平安证券人民币 A 股账户**。已配置环境变量时，在同花顺登录后直接[核对](#核对账户与切换环境)。仅当进程和 `.env` 都未设置账户变量时，才使用旧的 `state/accounts.json` 和以下添加方式。

1. 在右侧同花顺点「交易」，选择「A 股」，登录平安证券。若有多个账户，先在同花顺里切到要使用的账户。
2. 打开「持仓」，确认页头为「平安证券」，账户为人民币 A 股。记下页头掩码后面的**资金账户末四位**。请勿使用手机号或银行卡尾号。
3. 左侧选择「实盘交易」，点击「添加账户」。填写便于自己辨认的别名，例如「平安主账户」，再填四位尾号。也可以点击「从同花顺读取」。
4. 点击「添加并选中」。账户资料已经保存在本机。若只想登记，点「还原」回到原来的策略设置即可，已添加的账户会保留。

**实盘验证范围**　平安证券持仓页的账户和资金、买入和卖出输入框、撤单空列表已在本机只读核对。实盘下单、二次确认和回执流程只做过离线测试。实盘自动撤单未开放。请保持模拟模式进行策略联调。

### 直接编辑账户文件

在项目根目录找到 `state/accounts.json`。如果还没有这个文件，可以创建 `state` 目录和该文件。已有其他账户时，请在原数组中追加对象，保留原有记录。下面的尾号是虚构的，更多示例见 [accounts.example.json](accounts.example.json)。

```json
[
  {
    "id": "00000000000000000000000000000002",
    "mode": "live",
    "name": "平安证券主账户",
    "tail": "4567"
  }
]
```

| 字段 | 填写方法 |
|---|---|
| `id` | 本地唯一编号，由 32 个小写十六进制字符组成。新增时可在终端执行 `python3 -c "import uuid; print(uuid.uuid4().hex)"` 生成。已有编号请保留，不要分配给其他账户。 |
| `mode` | `live` 表示实盘，`simulation` 表示模拟。这里仅决定账户出现在哪个列表。 |
| `name` | 工作台显示的别名，1 至 24 个字符。请勿填写完整账号。 |
| `tail` | 资金账户末四位，用双引号保留前导零，如 `"0123"`。同一环境下不能添加尾号相同的两个账户。 |

保存文件后，点击工作台右上角的圆形箭头「刷新配置」，再选择「实盘交易」，展开「证券账户」查看。刷新会重新载入已生效的设置。

`state/` 已由 Git 忽略。别名和尾号只填在本机账户文件中，不要写进示例文件。任何配置文件都不需要完整账号、交易密码或验证码。

## 核对账户与切换环境

1. 保持右侧同花顺处于目标账户的持仓页。左侧选择对应环境和账户，点「核对尾号」。逐项核对券商、账户和尾号，尾号相同也不能单独证明账户身份。
2. 看到「已核对」后，若确实要让策略使用真实资金，才点「应用设置」。在弹窗中再次核对券商、别名和尾号，然后点「确认启用实盘」。有疑问请点「取消」。
3. 检查左上角「当前生效」。策略会在下一次开启交易会话时读取设置。应用设置不会替你登录或切换同花顺里的账户，也不会提交委托。

### 切回模拟交易

先停止实盘策略。左侧选择「模拟交易」，选「跟随同花顺」或已登记的模拟账户，点击「应用设置」。确认左上角显示「模拟交易」。再到右侧同花顺的「交易」中选择「模拟」，确认进入「模拟练习区」后再手动操作。

## 常见问题

| 遇到的情况 | 处理方法 |
|---|---|
| 账户列表为空 | 检查 `BLUE_TRADER_ACCOUNTS` 和账户的 `mode`，点击「刷新配置」。进程环境变量会覆盖 `.env`。 |
| 读不到尾号或显示「与选择不符」 | 检查右侧的券商、登录状态和当前账户，关闭遮挡页面的弹窗后重新核对。仍失败时停止操作，不要删除已选编号来绕过核对。 |
| 新增后仍显示模拟交易 | 「添加并选中」只保存本机资料。左上角显示已应用的策略设置。 |
| 无法输入或画面暂停 | 恢复投屏并开启「手动操作」，重新点击右侧输入框。密码和验证码请使用屏幕键盘。 |
| 想移除账户 | 先应用同一环境下的其他账户，再从数组中移除旧项。旧版文件模式可用垃圾桶按钮。 |
| 不确定委托是否提交 | 先停止策略，到同花顺查看当日委托和成交记录，再对照本地 `history`。不要重复提交。详见[核对流程](docs/operations.md)。 |

关闭工作台后 Android 仍在后台运行。**暂停投屏、关闭手动操作或退出窗口都不会停止独立运行的策略。** 要阻止本项目继续向设备发送输入，可在项目根目录执行 `touch STOP`。这不会撤销已经发出的委托。

## 运行环境

内嵌模拟器使用 Electron 窗口和本地 Python 服务。请安装 Python 3.9 以上版本、Node.js 22.12 以上版本和 npm。首次启动会联网安装前端依赖并下载 Electron。保留项目目录，换系统时重新安装依赖，不要跨系统复制 `ui/node_modules`、虚拟设备或账户文件。当前交付为源码启动版。Mac 已验证窗口，Windows x64 尚待真机验证。

| 系统 | 在项目根目录启动 | Android 13 系统镜像 |
|---|---|---|
| Apple 芯片 Mac | `python3 -m trader gui` | `system-images;android-33;default;arm64-v8a` |
| Windows x64 | `py -3 -m trader gui` | `system-images;android-33;default;x86_64` |

### 新设备配置

1. 已有专属模拟器的 Mac 可以直接沿用。新设备请开启硬件虚拟化，Windows 建议启用 [Windows 虚拟机监控程序平台](https://developer.android.com/studio/run/emulator-acceleration)。在 Android Studio 的 SDK Manager 或 [sdkmanager](https://developer.android.com/tools/sdkmanager) 中安装 `platform-tools`、`emulator` 和上表对应镜像，并按提示阅读许可。仓库不分发这些组件。
2. 默认工具目录为项目内的 `state/android/sdk`。使用已安装的 SDK 时，将环境变量 `BLUE_TRADER_SDK` 指向包含 `platform-tools` 和 `emulator` 的绝对目录。例如 Windows PowerShell 可先执行 `$env:BLUE_TRADER_SDK = "$env:LOCALAPPDATA\Android\Sdk"` 再在同一窗口启动。双击启动需将变量保存在用户环境里。
3. 启动工作台，等待创建专属设备。首次出现 Android 桌面但提示无法启动同花顺时，先检查下文的设备名。确认是 `BlueTrader` 后安装来自可信来源、支持该设备架构的同花顺普通版 11.69.03。Windows 在上述 PowerShell 窗口执行下列命令，将最后的路径改为实际安装包路径。

```powershell
& "$env:BLUE_TRADER_SDK\platform-tools\adb.exe" -P 15038 -s 127.0.0.1:5573 shell getprop ro.boot.qemu.avd_name
& "$env:BLUE_TRADER_SDK\platform-tools\adb.exe" -P 15038 -s 127.0.0.1:5573 install "C:\Downloads\ths.apk"
```

4. 在工作台点击「打开同花顺」。若安装提示 `INSTALL_FAILED_NO_MATCHING_ABIS`，说明安装包与当前 Android 镜像不兼容。请先解决架构兼容问题。Windows 上用 `New-Item STOP -ItemType File` 可在项目根目录创建紧急停止文件。

只构建不打开窗口可执行 `python3 -m trader.desktop`，Windows 将 `python3` 换成 `py -3`。运行桌面自测前先构建，Mac 执行 `ui/node_modules/.bin/electron tests/desktop-smoke.cjs`，Windows 执行 `.\ui\node_modules\.bin\electron.cmd tests/desktop-smoke.cjs`。自测使用临时配置和停用的设备连接。

<details>
<summary>模拟器、键盘与性能设置</summary>

Windows 默认使用专属模拟器。Mac 安装了 BlueStacks 且没有配置 `BLUE_TRADER_SDK` 或 `state/android/enabled` 时保留旧版 Swift 并排窗口。模拟器通过带令牌的本机 gRPC 接口传输画面，ADB（Android 调试桥）负责输入。显示接口暂不可用时，Electron 尝试通过 ADB 从同一设备取帧，刷新可能变慢，中文粘贴仍依赖 gRPC。手动操作在本次工作台会话中保持开启，直到你主动关闭。暂停或断连时不能操作，画面恢复后沿用开关状态。失焦、窗口变化或画面超过两秒时会取消本次手势，不自动重发。重新启动工作台默认只观看。

内嵌模拟器支持中英文、数字、常用符号、退格、删除、方向键、Home、End、回车和 `⌘V`。每次最多发送 1024 个可打印的单行字符。中文等非 ASCII 文本会临时写入 Android 剪贴板，粘贴后尝试恢复原文本。禁用粘贴的控件可能无法接收中文。系统标记的密码框会拒绝转发。回车会触发当前输入框的操作，可能提交表单。按 `Esc`、点击画面外部或切换应用会停止转发，再次点击输入框即可恢复。

内嵌模拟器启动时使用 `-gpu host`，可在 `state/android/boot.log` 的 `Graphics Adapter` 行核对显卡。工作台按需取帧，静置时每秒约 3 帧，点击、滑动或输入后的 2 秒内最多每秒 30 帧。暂停投屏或最小化窗口时停止取帧，Android 和 ADB 保持运行。恢复窗口后会重新读取画面。

本机开发环境在 `state/android/`，不随 Git 分发。模拟器版本为 37.3.10，系统镜像为 Android 33 default arm64-v8a 第 2 版，Platform Tools 为 37.0.3。请保留本地 SDK、虚拟设备目录和 Node.js。项目中的应用包依赖这些开发环境文件，不能单独复制到其他机器运行。

专属设备名为 `BlueTrader`。ADB 服务使用端口 15038，操作设备固定为 `127.0.0.1:5573`。开发调试时先使用以下只读命令核对设备名。请勿向未指定设备的 ADB 会话发送点击。

```sh
state/android/sdk/platform-tools/adb -P 15038 -s 127.0.0.1:5573 shell getprop ro.boot.qemu.avd_name
```

</details>

## 策略研究域

策略研究域（`research`）用于整理和检索候选策略。当前由你手动记录研究内容，尚未接入自动挖掘、分析或回测。下列命令只读本地文件，不会运行策略或连接交易账户。

在项目根目录执行以下命令，省略关键词可列出所有记录。

```sh
python3 -m research examples/research.json 小市值
```

参照[候选策略示例](examples/research.json)维护自己的 JSON 数组。每条记录填写策略编号 `id`、正整数版本号 `version`、名称 `name` 和来源 `source`。可选填待验证的假设 `hypothesis` 和风险 `risks`。保留旧记录并增加版本号即可追踪同一策略的不同版本。

## 开发者说明

策略在每次进入 `with trading() as service` 时优先读取 `state/trading.json`。仅当本机设置不存在时才读取根目录的 [trading.json](trading.json)。**在工作台应用设置后，修改根目录配置不能切换已生效的交易环境。** 模拟和实盘都通过 Android 调试桥（ADB）操作同花顺。Python 的 `service.buy(order)` 和 `service.sell(order)` 会尝试提交委托，实盘可能动用真实资金。只填单并回读请用 `service.fill(order)`。聚宽抓取尚未接入。

| 配置字段 | 作用 |
|---|---|
| `mode` | `simulation` 为模拟交易，`live` 为实盘交易。建议通过工作台切换，手改文件不会弹出实盘确认框。 |
| `broker` | 实盘券商目前仅支持 `平安证券`。模拟模式下也可保留该值。 |
| `account_ids` | 按环境保存已选账户的编号。工作台只写入本机 `state/trading.json`。 |

引用的账户资料丢失时，交易会话会停止。使用环境变量配置实盘账户时必须先在工作台选择并确认。旧配置未指定账户编号时不会核对预设尾号。委托记录按环境分开，同一环境的不同账户共用账本。`.env` 和 `state/` 已被 Git 忽略。不要把个人信息写进示例文件或根目录的交易配置。

在项目根目录执行 `python3 -m trader inspect` 可只读检查当前已生效环境的页面。实盘请停在平安证券人民币 A 股持仓页。检查通过也不能证明后续下单可用。命令行 `buy`、`sell`、`fill` 和 `send --confirm-sim` 仅在模拟模式开放。下图和图文指南以模拟交易为例。

![交易域分层](docs/trading-domain.svg)

[交易域图文指南](docs/交易域架构与模拟交易指南.docx) · [聚宽数据约定](docs/signals.md) · [执行原理与故障处理](docs/operations.md)

## Python 策略提交一笔模拟委托

打开同花顺普通版的「交易 → 模拟 → 模拟练习区」，关闭活动弹窗。示例中的 `order` 是策略生成的当日 `Order`，编号必须稳定。按方向只调用一次，无需再调用 `send` 或手动确认。

```python
from trader.domain import Order
from trader.session import trading

def execute(order: Order):
    with trading() as service:
        if service.mode != "simulation":
            raise RuntimeError("本示例仅用于模拟交易")
        return service.buy(order) if order.side == "BUY" else service.sell(order)
```

调用前的方向、资金、可卖股数或表单校验失败会抛出 `Stop`。开始提交后，查看返回值 `Submission` 的 `status`、`entrust_id`（合同号）和 `message`。遇到异常先查看 `history`，不要自动重发。

| 状态 | 含义 |
|---|---|
| `SUBMITTED` | 同花顺已返回合同号。成交数量仍需查看当日委托或成交记录 |
| `REJECTED` | 识别到明确拒绝回执。原信号保留防重记录 |
| `UNKNOWN` | 未取得可靠结果。暂停后续填单与提交，按[核对流程](docs/operations.md)处理 |

## 撤销单笔模拟委托

在同花顺中打开原模拟账户的「持仓」或「撤单」页。使用 `buy` 或 `sell` 返回的 `Submission.entrust_id` 字符串，保留前导零。调用会尝试实际撤销一笔模拟委托。

```python
from trader.session import trading

def cancel_simulated(entrust_id: str):
    with trading() as service:
        return service.cancel(entrust_id)
```

仅支持本地有明确提交回执的当日未成交模拟委托。页面未展示合同号，程序先按合同号查本地记录，再核对账户、时间、方向、价格、数量和确认框中的名称及代码。列表需要滚动、候选不唯一或无法核实时会中止。禁止批量撤单，不支持部分成交或实盘撤单。

回读到「全部撤单」且成交零股才返回 `CANCELLED`。遇到 `Stop` 或 `UNKNOWN` 时请查看同花顺的当日委托，不要自动重试。撤单记录单独保存在本机账本的 `cancellations` 表，原始提交回执保持不变。

## 查询和预览草稿

先打开模拟练习区的人民币 A 股账户，关闭弹窗。一次执行一笔，检查完草稿后手动清空股数。查询余额会在需要时切换到持仓页，有未清空的股数时会停下。

```bash
python3 -m trader balance --json
python3 -m trader buy --id demo-b1 --code 600000 --name 浦发银行 --limit 11.00 --shares 100
# 核对并清空前一笔的股数后再试卖出
python3 -m trader sell --id demo-s1 --code 600000 --name 浦发银行 --limit 11.00 --shares 100
```

买卖命令支持 `--json`。返回 DRAFT 仅表示已填单并回读。余额中的 available_cash 表示可用资金，withdrawable_cash 表示可取金额，observed_at 表示读取页面的时间。所有金额使用人民币元。

```python
from trader.domain import Order, today
from trader.session import trading

with trading() as service:
    if service.mode != "simulation":
        raise RuntimeError("本示例仅用于模拟交易")
    print(service.balance().available_cash)
    order = Order("demo-b2", today(), "600000", "浦发银行", "BUY", "11.00", 100)
    draft = service.fill(order)
    print(draft.available_shares)
```

## 从 JSON 文件生成草稿

1. 在工作台右侧打开同花顺普通版，依次选择「交易」和「模拟」。看见「模拟练习区」后关掉活动弹窗。也可以从该账户的模拟买入或卖出表单开始。
2. 确认工作台显示「模拟交易」。在 Mac 终端进入项目根目录，依次执行下面的命令。若已有同名文件，请使用新文件名。

```bash
python3 -m trader inspect
mkdir -p inbox
python3 -m trader example buy > inbox/buy.json
cat inbox/buy.json
python3 -m trader check inbox/buy.json
python3 -m trader fill inbox/buy.json
```

3. 等待终端显示“模拟表单回读一致。未点击提交。”期间不要切换 App、点击屏幕或同时运行其他自动化工具。每次读取控件树需要几秒，完整流程可能要半分钟。
4. 在屏幕上对照文件检查方向、股票、价格和数量。可以手动清空数量或返回。**不要在手动提交后再执行 send**，程序无法检测你在 App 中的手工操作。

示例取自调试数据，600000、11.00 元、100 股只用于验证输入。日期由 example 按北京时间生成，价格不会自动刷新。若价格已经越过页面显示的涨跌停范围，脚本会停，请先核查模拟报价。调试卖出时将 example buy 改成 example sell 并另存为 sell.json，没有可卖股数会被拦截。

## 选择执行深度

| 命令 | 做什么 | 是否可能产生模拟委托 |
|---|---|---|
| `example buy` / `example sell` | 打印当天的示例 JSON | 否 |
| `check 文件` | 离线检查字段和金额 | 否 |
| `inspect` | 只读检查模拟器和页面 | 否 |
| `buy` / `sell` | 命令行买卖预览，等同于 Python 的 `fill` | 否 |
| `fill 文件` | 打开对应方向、填单、回读，不触碰提交按钮 | 否 |
| `send 文件 --confirm-sim 编号` | 重新校验、填单、记账，点击一次标有「模拟炒股」的按钮 | **是** |
| `history` / `resolve` | 查询和登记本地核对结果 | 否 |

所有命令都以 `python3 -m trader` 开头。项目没有定时任务，不会监视目录自动下单。fill、check 和 send 每次调用只处理一个文件。

**实测范围**　同花顺模拟练习区已验证 `buy(order)` 自动收起数量键盘并取得合同号，随后调用 `cancel(entrust_id)` 回读到「全部撤单」。两笔模拟买单均未成交。撤单后可直接发起下一次资金查询或填单。卖出已在模拟器验证可卖 0 股时中止，有持仓时的卖出确认和回执仅通过离线测试。命令行 `send` 仍需人工处理二次确认。当前没有自动成交对账功能。详见[核对流程](docs/operations.md)。

## 从哪里读代码

| 文件 | 先看这里 |
|---|---|
| [trader/__main__.py](trader/__main__.py) | `main` 根据命令选择执行深度 |
| [trader/signal.py](trader/signal.py) | `Signal.load` 解析上游 JSON |
| [trader/domain.py](trader/domain.py) | Order、Balance 和 Draft 的业务规则 |
| [trader/application.py](trader/application.py) | TradingService 编排查询、填单和提交 |
| [trader/session.py](trader/session.py) | trading() 读取交易环境，选择账本并管理设备锁 |
| [trader/execution.py](trader/execution.py) | `Executor.fill` 依次完成选股、填价、填量和回读 |
| [trader/screen.py](trader/screen.py) | `Screen` 把同花顺界面的控件翻译为股票、方向和数量 |
| [trader/device.py](trader/device.py) | `Device` 连接内嵌模拟器（127.0.0.1:5573）或旧版 BlueStacks（127.0.0.1:5555），读取页面并点击控件中心 |
| [trader/journal.py](trader/journal.py) | `reserve` 在点击前保存一条待核对记录 |
| [tests/test_trader.py](tests/test_trader.py) | 构造页面，离线演练成功和失败路径 |

要暂停后续操作，在项目目录运行 `touch STOP`。恢复前核对当前表单与委托，确认安全后把 STOP 改名移走。已经送达模拟器的点击不会被撤销。

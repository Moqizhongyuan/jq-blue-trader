import AppKit
import WebKit

private final class AndroidDisplay {
    private let queue = DispatchQueue(label: "BlueTrader.display")
    private var child: Process?
    private var input: FileHandle?
    private var output: FileHandle?

    func request(_ callback: @escaping ([String: Any]) -> Void) {
        queue.async { [self] in
            do {
                if child?.isRunning != true {
                    let root = Bundle.main.bundleURL.deletingLastPathComponent()
                    let process = Process(), stdin = Pipe(), stdout = Pipe()
                    process.executableURL = root.appendingPathComponent("state/android/node")
                    process.currentDirectoryURL = root
                    process.arguments = ["ui/display.cjs"]
                    process.standardInput = stdin
                    process.standardOutput = stdout
                    try process.run()
                    child = process
                    input = stdin.fileHandleForWriting
                    output = stdout.fileHandleForReading
                }
                try input?.write(contentsOf: Data([10]))
                var data = Data()
                while data.last != 10 {
                    guard let part = output?.availableData, !part.isEmpty,
                          data.count < 8_000_000 else { throw CocoaError(.fileReadCorruptFile) }
                    data.append(part)
                }
                let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
                DispatchQueue.main.async { callback(result) }
            } catch {
                if child?.isRunning == true { child?.terminate() }
                child = nil
                DispatchQueue.main.async { callback(["error":"模拟器显示服务未就绪"]) }
            }
        }
    }
}

// 仅加载本项目构建的界面。原生窗口负责隔离网页存储和调用本地 Python 模块。
@main
@MainActor
final class Panel: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    private let page = Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("ui/dist/index.html")
    private var window: NSWindow!
    private var view: WKWebView!
    private var normalFrame: NSRect?
    private let display = AndroidDisplay()
    private let embedded = FileManager.default.fileExists(atPath: Bundle.main.bundleURL
        .deletingLastPathComponent().appendingPathComponent("state/android/enabled").path)

    static func main() {
        let app = NSApplication.shared
        let delegate = Panel()
        app.setActivationPolicy(.regular)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "trader")
        view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = self
        let screen = NSScreen.main?.visibleFrame.size ?? CGSize(width: 1120, height: 820)
        let rect = NSRect(x: 0, y: 0, width: min(screen.width - 32, 1120), height: min(screen.height - 52, 820))
        window = NSWindow(contentRect: rect, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Blue Trader"
        window.contentMinSize = NSSize(width: 880, height: 608)
        window.contentView = view
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApplication.shared.activate(ignoringOtherApps: true)
        let menu = NSMenu()
        for (title, commands) in [("Blue Trader", [("退出 Blue Trader", "terminate:", "q")]),
                                  ("编辑", [("剪切", "cut:", "x"), ("复制", "copy:", "c"),
                                            ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")])] {
            let sub = NSMenu(title: title)
            for (name, action, key) in commands {
                sub.addItem(withTitle: name, action: NSSelectorFromString(action), keyEquivalent: key)
            }
            let item = NSMenuItem()
            item.submenu = sub
            menu.addItem(item)
        }
        NSApp.mainMenu = menu
        view.loadFileURL(page, allowingReadAccessTo: page.deletingLastPathComponent())
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    // 只读取 BlueStacks 窗口的位置。整个过程只移动工作台，不修改模拟器窗口。
    private func playerFrame(pid: pid_t) -> NSRect? {
        guard let top = NSScreen.screens.first?.frame.maxY,
              let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                   kCGNullWindowID) as? [[String: Any]] else { return nil }
        return list.compactMap { entry -> NSRect? in
            guard entry[kCGWindowOwnerPID as String] as? Int == Int(pid),
                  entry[kCGWindowLayer as String] as? Int == 0,
                  let bounds = entry[kCGWindowBounds as String] as? [String: CGFloat],
                  let x = bounds["X"], let y = bounds["Y"],
                  let w = bounds["Width"], let h = bounds["Height"], w > 240, h > 350 else { return nil }
            return NSRect(x: x, y: top - y - h, width: w, height: h)
        }.max { $0.width * $0.height < $1.width * $1.height }
    }

    private func besidePlayer(_ player: NSRect) -> NSRect? {
        guard let screen = NSScreen.screens.first(where: {
            $0.frame.contains(NSPoint(x: player.midX, y: player.midY))
        }) else { return nil }
        let area = screen.visibleFrame
        let left = player.minX - area.minX
        let right = area.maxX - player.maxX
        let width = min(520, max(left, right) - 18)
        guard width >= 410 else { return nil }
        let height = min(area.height, max(650, player.height))
        let x = left >= right ? player.minX - width - 10 : player.maxX + 10
        let y = max(area.minY, min(player.maxY, area.maxY) - height)
        return NSRect(x: x, y: y, width: width, height: height)
    }

    private func layout(_ dock: Bool) async -> String? {
        guard !window.styleMask.contains(.fullScreen) else { return "请先退出 macOS 全屏模式" }
        if !dock {
            if let original = normalFrame {
                window.contentMinSize = NSSize(width: 880, height: 608)
                window.setFrame(original, display: true)
                normalFrame = nil
            }
            return nil
        }
        guard normalFrame == nil else { return nil }
        guard let player = NSRunningApplication.runningApplications(
            withBundleIdentifier: "com.now.gg.BlueStacks").first else { return "请先启动 BlueStacks 并打开同花顺" }
        player.unhide()
        player.activate(options: [])
        for _ in 0..<12 {
            try? await Task.sleep(nanoseconds: 100_000_000)
            guard let rect = playerFrame(pid: player.processIdentifier) else { continue }
            guard let target = besidePlayer(rect) else {
                return "请将 BlueStacks 窗口移到屏幕一侧，留出工作台的位置"
            }
            normalFrame = window.frame
            window.contentMinSize = NSSize(width: 410, height: 608)
            window.setFrame(target, display: true)
            window.orderFrontRegardless()
            return nil
        }
        return "请将 BlueStacks 从最小化状态恢复，并放到当前桌面"
    }

    func applicationDidResignActive(_ notification: Notification) {
        view?.evaluateJavaScript("window.dispatchEvent(new Event('blur'))")
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url == page && action.targetFrame?.isMainFrame == true ? .allow : .cancel)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler reply: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, view.url == page,
              let request = message.body as? [String: Any], let action = request["action"] as? String,
              let json = try? JSONSerialization.data(withJSONObject: request) else {
            reply(nil, "无效的窗口请求")
            return
        }
        if action == "runtime" {
            reply(["embedded":embedded], nil)
            return
        }
        if embedded && action == "frame" {
            display.request { response in reply(response, nil) }
            return
        }
        if action == "open" {
            NSWorkspace.shared.open(URL(fileURLWithPath: "/Applications/BlueStacks.app"))
            reply([:], nil)
            return
        }
        if action == "dock" || action == "undock" {
            Task {
                if let reason = await layout(action == "dock") {
                    reply(["error": reason], nil)
                } else {
                    reply([:], nil)
                }
            }
            return
        }
        let isInput = ["gesture", "key", "keyboard"].contains(action)
        if isInput && (!window.isKeyWindow || !NSApp.isActive) {
            reply(nil, "请先激活交易窗口")
            return
        }
        let mirror = isInput || ["startup", "connect", "frame"].contains(action)
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let process = Process(), input = Pipe(), output = Pipe()
                process.currentDirectoryURL = Bundle.main.bundleURL.deletingLastPathComponent()
                process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                process.arguments = ["-B", "-m", mirror ? "trader.mirror" : "trader.panel"]
                process.standardInput = input
                process.standardOutput = output
                try process.run()
                try input.fileHandleForWriting.write(contentsOf: json)
                try input.fileHandleForWriting.close()
                let data = output.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                let line = data.prefix(while: { $0 != 10 })
                var result = try JSONSerialization.jsonObject(with: line) as? [String: Any] ?? [:]
                if action == "frame", result["error"] == nil {
                    result["png"] = data.dropFirst(line.count + 1).base64EncodedString()
                }
                let response = result
                DispatchQueue.main.async { reply(response, nil) }
            } catch {
                DispatchQueue.main.async { reply(nil, "本地服务未响应，请重新打开窗口") }
            }
        }
    }
}

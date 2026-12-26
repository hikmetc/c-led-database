// A small native window for the database manager. It starts the local back end
// (manager/server.py) and shows its interface; closing the window stops the back end.
import Cocoa
import UserNotifications
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, UNUserNotificationCenterDelegate, NSWindowDelegate {
    private var window: NSWindow!
    private var web: WKWebView!
    private var server: Process?
    private var quitting = false
    private var selftestStarted = false
    private var restartTested = false
    private var restarts: [Date] = []
    private var backend: URL?                    // address and token of the back end that runs now
    private var lastEvent = -1                   // the last event of that back end that was told
    private var canNotify = false
    private var watch: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1320, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "EFLM Laboratory Error Database · Manager"
        window.minSize = NSSize(width: 980, height: 620)
        window.center()
        window.setFrameAutosaveName("ManagerWindow")
        web = WKWebView(frame: window.contentView!.bounds, configuration: WKWebViewConfiguration())
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.uiDelegate = self
        window.contentView = web
        window.delegate = self
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        web.loadHTMLString("<body style='font:15px -apple-system;color:#6e6e73;display:grid;place-items:center;height:100vh;margin:0'>Starting…</body>", baseURL: nil)
        startServer()
        startWatching()
    }

    // ---- telling the user that a search has ended or waits for them, also when the window is not in front

    private func startWatching() {
        if CommandLine.arguments.contains(where: { $0.hasPrefix("--selftest") }) { return }
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
            DispatchQueue.main.async { self.canNotify = granted }
        }
        watch = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { [weak self] _ in self?.askForEvents() }
    }

    private func askForEvents() {
        guard let base = backend, let token = base.fragment?.replacingOccurrences(of: "t=", with: ""),
              let url = URL(string: "/api/events?after=\(max(lastEvent, 0))", relativeTo: base) else { return }
        var request = URLRequest(url: url, timeoutInterval: 10)
        request.setValue(token, forHTTPHeaderField: "X-Token")
        URLSession.shared.dataTask(with: request) { data, _, _ in
            guard let data = data, let answer = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            DispatchQueue.main.async {
                guard base == self.backend else { return }           // the back end was started again meanwhile
                for e in answer["events"] as? [[String: Any]] ?? [] { self.tell(e) }
                self.lastEvent = answer["last"] as? Int ?? self.lastEvent
                let waiting = answer["needs_you"] as? Int ?? 0
                NSApp.dockTile.badgeLabel = waiting > 0 ? String(waiting) : nil
            }
        }.resume()
    }

    private func tell(_ event: [String: Any]) {
        let needs = event["needs"] as? Bool ?? false
        if !NSApp.isActive { NSApp.requestUserAttention(needs ? .criticalRequest : .informationalRequest) }
        guard canNotify else { return }
        let content = UNMutableNotificationContent()
        content.title = event["title"] as? String ?? "EFLM Database Manager"
        content.body = event["text"] as? String ?? ""
        content.userInfo = ["section": event["section"] as? String ?? "overview"]
        if needs { content.sound = .default }
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list, .sound])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        let section = response.notification.request.content.userInfo["section"] as? String ?? "overview"
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        web.callAsyncJavaScript("if (!document.querySelector('#sheet').open && !(window.__unsaved && window.__unsaved())) document.querySelector(`#nav [data-view=\"${section}\"]`)?.click()",
                                arguments: ["section": section], in: nil, in: .page, completionHandler: nil)
        completionHandler()
    }

    // ---- changes in a table that are not saved: they are kept, but ask before the app closes

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)                         // closing the window ends the app, after the question below
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting || web?.url?.host != "127.0.0.1" { return .terminateNow }
        var answered = false
        let decide: (Int) -> Void = { unsaved in
            if answered { return }
            answered = true
            if unsaved == 0 { return NSApp.reply(toApplicationShouldTerminate: true) }
            let alert = NSAlert()
            alert.messageText = unsaved == 1 ? "One change in the open table is not saved yet." : "\(unsaved) changes in the open table are not saved yet."
            alert.informativeText = "They are kept on this Mac and shown again when you open the table, but they are not in the database."
            alert.addButton(withTitle: "Go Back")
            alert.addButton(withTitle: "Quit")
            NSApp.reply(toApplicationShouldTerminate: alert.runModal() == .alertSecondButtonReturn)
        }
        web.callAsyncJavaScript("return window.__flush && window.__unsaved() ? await window.__flush() : 0", arguments: [:], in: nil, in: .page) { result in
            if case .success(let value) = result { decide((value as? NSNumber)?.intValue ?? 0) } else { decide(0) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { decide(0) }            // a page that does not answer must not keep the app open
        return .terminateLater
    }

    private func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Manager", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(NSMenuItem.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)
        NSApp.mainMenu = main
    }

    private func fail(_ message: String) {
        DispatchQueue.main.async {
            let alert = NSAlert()
            alert.messageText = "The manager could not start"
            alert.informativeText = message
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    private func startServer() {
        guard let cfgURL = Bundle.main.url(forResource: "config", withExtension: "json"),
              let data = try? Data(contentsOf: cfgURL),
              let cfg = try? JSONSerialization.jsonObject(with: data) as? [String: String],
              let repo = cfg["repo"], let python = cfg["python"] else {
            return fail("The app has no configuration. Build it again with manager/build_app.sh.")
        }
        let script = repo + "/manager/server.py"
        guard FileManager.default.isExecutableFile(atPath: python), FileManager.default.fileExists(atPath: script) else {
            return fail("The database folder or its Python environment was not found:\n\(repo)\n\nIf the folder was moved, build the app again with manager/build_app.sh.")
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-u", script]
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        var env = ProcessInfo.processInfo.environment
        // apps started from the Finder get a minimal PATH; git and gh live in these places
        env["PATH"] = [cfg["path"] ?? "", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", env["PATH"] ?? ""].joined(separator: ":")
        p.environment = env
        let out = Pipe()
        p.standardOutput = out
        p.standardError = out
        // If the back end stops for any reason while the app is open, start it again and reload.
        p.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self = self, !self.quitting else { return }
                self.restarts = self.restarts.filter { $0.timeIntervalSinceNow > -60 } + [Date()]
                if self.restarts.count > 3 { return self.fail("The back end keeps stopping. Start it by hand to see why:\n\(python) \(script)") }
                self.startServer()
            }
        }
        do { try p.run() } catch { return fail("Python could not be started: \(error.localizedDescription)") }
        server = p
        DispatchQueue.global().async {
            var buffer = ""
            while p.isRunning || true {
                let chunk = out.fileHandleForReading.availableData
                if chunk.isEmpty { break }
                buffer += String(decoding: chunk, as: UTF8.self)
                if let line = buffer.split(separator: "\n").first(where: { $0.hasPrefix("URL ") }),
                   let url = URL(string: String(line.dropFirst(4))) {
                    DispatchQueue.main.async {
                        self.backend = url
                        self.lastEvent = -1
                        self.web.load(URLRequest(url: url))
                    }
                    // go on reading: a pipe nobody empties would stop the back end when it is full
                    while !out.fileHandleForReading.availableData.isEmpty {}
                    return
                }
            }
            if !buffer.contains("URL ") && !buffer.isEmpty { NSLog("manager back end: %@", String(buffer.suffix(600))) }
        }
    }

    // `Manager --selftest` loads the interface, reports what it shows, and quits (used after a build)
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard CommandLine.arguments.contains(where: { $0.hasPrefix("--selftest") }), webView.url?.host == "127.0.0.1" else { return }
        guard !selftestStarted else { return }
        selftestStarted = true
        if CommandLine.arguments.contains("--selftest-restart") && !restartTested {
            // stop the back end on purpose: the app must bring it back and reload by itself
            DispatchQueue.main.asyncAfter(deadline: .now() + 6) { self.selftestStarted = false; self.restartTested = true; self.server?.terminate() }
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            webView.callAsyncJavaScript("return await window.__selftest()", arguments: [:], in: nil, in: .page) { result in
                switch result {
                case .success(let value): print("SELFTEST", self.restartTested ? "(after a forced back-end restart)" : "", value)
                case .failure(let error): print("SELFTEST FAILED", error.localizedDescription)
                }
                self.quitting = true
                NSApp.terminate(nil)
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) { quitting = true; server?.terminate() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    // links to GitHub and the website open in the default browser, not inside the app
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = action.request.url, let host = url.host, host != "127.0.0.1", url.scheme?.hasPrefix("http") == true {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert(); alert.messageText = message; alert.runModal(); completionHandler()
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert(); alert.messageText = message
        alert.addButton(withTitle: "OK"); alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()

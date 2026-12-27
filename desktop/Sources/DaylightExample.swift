import AppKit
import SwiftUI
import WebKit
import UniformTypeIdentifiers

/// Open a self-contained example without creating or modifying a user project.
@MainActor final class DaylightExample: NSObject, WKScriptMessageHandler {
    private static var window: NSWindow?
    private let archive: URL

    private init(archive: URL) { self.archive = archive }

    static func show() {
        if let window { window.makeKeyAndOrderFront(nil); return }
        guard let html = Bundle.main.url(forResource:"Daylight",withExtension:"html"),
              let zip = Bundle.main.url(forResource:"Daylight-KiCad",withExtension:"zip") else {
            NSAlert(error: CocoaError(.fileNoSuchFile)).runModal()
            return
        }
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width:1110,height:805)
        let frame = NSRect(x:0,y:0,width:min(screen.width,1110),height:min(screen.height-36,780))
        let panel = NSWindow(contentRect:frame,styleMask:[.titled,.closable,.miniaturizable,.resizable],
                             backing:.buffered,defer:false)
        panel.title = "Daylight · Auto-dimming lamp"
        panel.isReleasedWhenClosed = false
        panel.minSize = NSSize(width:840,height:640)
        let view = makeView(html:html,archive:zip,frame:frame)
        panel.contentView = NSHostingView(rootView:VStack(spacing:0) {
            LampWebView(view:view).frame(minWidth:800,minHeight:550)
            Divider()
            LampTools(archive:zip)
        }.preferredColorScheme(.dark))
        panel.setContentSize(frame.size)
        panel.center()
        window = panel
        panel.makeKeyAndOrderFront(nil)
    }

    static func makeView(html: URL, archive: URL, frame: NSRect) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(DaylightExample(archive:archive),name:"saveDaylight")
        let view = WKWebView(frame:frame,configuration:config)
        view.loadFileURL(html,allowingReadAccessTo:html)
        return view
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.webView?.url?.isFileURL == true,
              let parent = message.webView?.window, let action = message.body as? String else { return }
        let file: URL
        if action == "save" { file = archive }
        else if action == "kit" { file = archive.deletingLastPathComponent().appendingPathComponent("Daylight-kit.zip") }
        else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.zip]
        panel.nameFieldStringValue = file.lastPathComponent
        panel.beginSheetModal(for:parent) { result in
            guard result == .OK, let url = panel.url else { return }
            do { try Data(contentsOf:file).write(to:url,options:.atomic) }
            catch { NSAlert(error:error).runModal() }
        }
    }
}

private struct LampWebView: NSViewRepresentable {
    let view: WKWebView
    func makeNSView(context: Context) -> WKWebView { view }
    func updateNSView(_ nsView: WKWebView, context: Context) {}
}

@MainActor final class LampSetup: ObservableObject {
    let installer: KiCadInstall
    @Published private(set) var cli: URL?
    @Published var note = ""
    @Published private(set) var running = false
    private var work: Task<Void,Never>?

    init(installer: KiCadInstall = KiCadInstall()) {
        self.installer = installer
        refresh()
    }

    func refresh() {
        guard !running else { return }
        cli = installer.detect()
        note = cli == nil ? "Optional · KiCad 10.0.9 · 1.41 GB download to ~/Applications" : "KiCad detected"
    }

    func check(_ archive: URL) {
        guard !running else { return }
        let allowInstall = cli == nil
        running = true
        note = "Checking for KiCad…"
        work = Task { [installer] in
            defer { running = false; work = nil; cli = installer.detect() }
            do {
                let path: URL
                if let existing = installer.detect() {
                    path = existing
                } else if allowInstall {
                    path = try await installer.install { [weak self] status in
                        Task { @MainActor in
                            guard self?.running == true else { return }
                            self?.note = status
                        }
                    }
                } else {
                    throw KiCadInstall.Failure("KiCad moved. Detect again or choose Download & Install KiCad.")
                }
                try Task.checkCancellation()
                note = "Checking the lamp schematic and PCB…"
                let result = try await Task.detached { try KiCadInstall.checkLamp(archive,cli:path) }.value
                try Task.checkCancellation()
                note = result
            } catch {
                note = Task.isCancelled ? "Cancelled" : error.localizedDescription
            }
        }
    }
    func cancel() { work?.cancel() }
}

struct LampTools: View {
    let archive: URL
    @StateObject private var setup: LampSetup
    init(archive: URL, installer: KiCadInstall = KiCadInstall()) {
        self.archive = archive
        _setup = StateObject(wrappedValue: LampSetup(installer: installer))
    }
    var body: some View {
        HStack {
            if setup.running { ProgressView().controlSize(.small) }
            Text(setup.note).font(.callout).lineLimit(2).help(setup.note + "\n" + (setup.cli?.path ?? ""))
            Spacer()
            if setup.running {
                Button("Cancel") { setup.cancel() }
            } else {
                Button("Detect again") { setup.refresh() }
                Button(setup.cli == nil ? "Download & Install KiCad" : "Check lamp in KiCad") {
                    setup.check(archive)
                }.buttonStyle(.borderedProminent).accessibilityIdentifier("daylight-kicad")
            }
        }.padding(.horizontal,18).padding(.vertical,9)
    }
}

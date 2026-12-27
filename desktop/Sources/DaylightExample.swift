import AppKit
import SwiftUI
import WebKit
import UniformTypeIdentifiers

/// Open a self-contained example without creating or modifying a user project.
@MainActor final class DaylightExample: NSObject, WKScriptMessageHandler {
    private static var window: NSWindow?
    private static var activeRun: String?
    private let archive: URL
    private let kit: Data?

    private init(archive: URL, kit: Data?) { self.archive = archive; self.kit = kit }

    static func show(checkpoint: String? = nil, ceiling: Int = 90, mesh: Data? = nil, kit: Data? = nil) {
        if let window, checkpoint == activeRun { window.makeKeyAndOrderFront(nil); return }
        guard let html = Bundle.main.url(forResource:"Daylight",withExtension:"html"),
              let zip = Bundle.main.url(forResource:"Daylight-KiCad",withExtension:"zip") else {
            NSAlert(error: CocoaError(.fileNoSuchFile)).runModal()
            return
        }
        window?.orderOut(nil)
        activeRun = checkpoint
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width:1110,height:805)
        let frame = NSRect(x:0,y:0,width:min(screen.width,1110),height:min(screen.height-36,780))
        let panel = NSWindow(contentRect:frame,styleMask:[.titled,.closable,.miniaturizable,.resizable],
                             backing:.buffered,defer:false)
        panel.title = "Daylight · Auto-dimming lamp"
        panel.isReleasedWhenClosed = false
        panel.minSize = NSSize(width:840,height:640)
        let view = makeView(html:html,archive:zip,frame:frame,mesh:mesh,kit:kit,ceiling:ceiling)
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

    static func makeView(html: URL, archive: URL, frame: NSRect,
                         mesh: Data? = nil, kit: Data? = nil, ceiling: Int = 90) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        if let mesh {
            let start = "window.daylightMesh='\(mesh.base64EncodedString())';window.daylightLimit=\(ceiling);"
            config.userContentController.addUserScript(WKUserScript(source:start,injectionTime:.atDocumentStart,forMainFrameOnly:true))
        }
        config.userContentController.add(DaylightExample(archive:archive,kit:kit),name:"saveDaylight")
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
            do {
                let data = try (action == "kit" ? self.kit : nil) ?? Data(contentsOf:file)
                try data.write(to:url,options:.atomic)
            }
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

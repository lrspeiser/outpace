import AppKit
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
        panel.contentView = makeView(html:html,archive:zip,frame:frame)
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
        guard message.frameInfo.isMainFrame, message.body as? String == "save",
              let parent = message.webView?.window else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.zip]
        panel.nameFieldStringValue = archive.lastPathComponent
        panel.beginSheetModal(for:parent) { [archive] result in
            guard result == .OK, let url = panel.url else { return }
            do { try Data(contentsOf:archive).write(to:url,options:.atomic) }
            catch { NSAlert(error:error).runModal() }
        }
    }
}

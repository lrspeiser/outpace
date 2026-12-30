import SwiftUI
import WebKit

/// A study has no access to local files, a script message handler or the network.
struct InteractiveStudy: NSViewRepresentable {
    var model: String?

    static func makeView(html: URL, model: String?) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let view = WKWebView(frame:.zero, configuration:configuration)
        guard var page = try? String(contentsOf:html,encoding:.utf8) else {
            view.loadHTMLString("Simulation resources unavailable.",baseURL:nil)
            return view
        }
        if let model {
            page = page.replacingOccurrences(of:"__STUDY_BASE64__",with:Data(model.utf8).base64EncodedString())
        }
        view.loadHTMLString(page,baseURL:nil)
        return view
    }

    func makeNSView(context: Context) -> WKWebView {
        Self.makeView(html:Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/Simulation.html"), model:model)
    }

    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct StudySheet: View {
    var model:String?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing:0) {
            HStack {
                Text("Simulation").font(.headline)
                Spacer()
                Text("Changes here are temporary.").foregroundStyle(.secondary)
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }.padding()
            InteractiveStudy(model:model)
        }.frame(width:760,height:620)
    }
}

struct StudyLibraryButton: View {
    @State private var showing = false
    var body: some View {
        Button("Explore simulations",systemImage:"slider.horizontal.3") { showing = true }
            .accessibilityIdentifier("simulation-library")
            .sheet(isPresented:$showing) { StudySheet() }
    }
}

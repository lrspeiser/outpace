// Build alongside the desktop sources with Main's @main attribute removed.
// Only this harness reads a prompt. Worker processes use the normal packaged entry point.
import AppKit

@main enum UnattendedChat {
    @MainActor static func main() async throws {
        guard CommandLine.arguments.dropFirst().first == "--unattended" else {
            Main.main()
            return
        }
        guard CommandLine.arguments.count == 3,
              ProcessInfo.processInfo.environment["MCCAD_OUT"] != nil else {
            throw ReviewError.invalid("Set a test workspace and provide a single prompt.")
        }
        try AppPaths.ensureWorkspace()
        let chat = CADChatState()
        chat.newChat()
        guard chat.history.messages.isEmpty, chat.history.revision == nil else {
            throw ReviewError.invalid("A new project is required.")
        }
        let start = Date()
        func report(_ text: String) {
            print(Int(Date().timeIntervalSince(start)), text)
            fflush(stdout)
        }
        chat.draft = CommandLine.arguments[2]
        report(chat.history.project)
        chat.send(provider:.codex,model:"",viewing:nil)
        var loaded = Set<String>()
        var count = 0
        var last = ""
        repeat {
            try await Task.sleep(nanoseconds: 300_000_000)
            if let status = chat.status, status != last {
                report(status)
                last = status
            }
            if let id = chat.presentation?.id, !loaded.contains(id),
               let item = ReviewItem.load(folder:AppPaths.workspace.appendingPathComponent("v2/" + id),sample:false) {
                loaded.insert(id)
                do {
                    let scene = try ReviewScene(data:item.checkedViewer())
                    chat.rememberView(item)
                    report("Viewer opened \(id) · \(scene.names.count) bodies")
                } catch { report("Viewer failed \(error.localizedDescription)") }
            }
            for message in chat.history.messages.dropFirst(count) {
                report(message.role + " " + String(message.text.prefix(260)))
            }
            count = chat.history.messages.count
        } while chat.running
        report("Finished · \(chat.history.options.count) options · \(chat.history.messages.filter{$0.role=="user"}.count) user messages")
        if let error = chat.error {report(error);exit(1)}
        guard chat.history.messages.filter({$0.role=="user"}).count==1 else {exit(2)}
    }
}

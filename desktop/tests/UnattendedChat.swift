// Build alongside the desktop sources with Main's @main attribute removed.
// Only this harness reads a prompt. Worker processes use the normal packaged entry point.
import AppKit
import simd

@main enum UnattendedChat {
    @MainActor static func main() async throws {
        if CommandLine.arguments.dropFirst().first == "--check-poses", CommandLine.arguments.count == 3 {
            _ = NSApplication.shared
            NSApp.setActivationPolicy(.prohibited)
            let study = try AuditPoses.load(CommandLine.arguments[2])
            guard study.endpoints.count >= 2 else { throw ReviewError.invalid("No reached endpoints") }
            let before = study.scene.modelBounds
            for index in study.endpoints.indices { study.show(index) }
            study.show(0)
            guard simd_length(study.scene.modelBounds.lo - before.lo) < 0.00001,
                  simd_length(study.scene.modelBounds.hi - before.hi) < 0.00001
            else { throw ReviewError.invalid("Returning to the initial pose changed the bounds") }
            print("Checked saved pose playback",study.endpoints.map{$0.name})
            return
        }
        if CommandLine.arguments.dropFirst().first == "--check-linked-view" {
            guard CommandLine.arguments.count == 3,
                  ProcessInfo.processInfo.environment["MCCAD_OUT"] != nil else {
                throw ReviewError.invalid("Provide a test workspace and one linked run.")
            }
            _ = NSApplication.shared
            NSApp.setActivationPolicy(.prohibited)
            let folder = AppPaths.workspace.appendingPathComponent("v2/" + CommandLine.arguments[2])
            let state = ReviewState()
            guard let item = ReviewItem.load(folder:folder,sample:false),
                  state.choose(item), state.hasDetail, state.canArrange,
                  let key = state.contents.supplierNames.keys.sorted().first,
                  let name = state.contents.supplierNames[key],
                  let group = state.contents.groups.first(where:{ $0.members.contains(key) }) else {
                throw ReviewError.invalid(state.problem ?? "Missing supplier scene or label")
            }
            let names = state.model?.names ?? []
            guard Set(names).count == names.count else {
                throw ReviewError.invalid("Duplicate detailed body")
            }
            state.focusProduct(group)
            state.select(key)
            guard state.part == key, !state.hidden.contains(key) else {
                throw ReviewError.invalid("Cannot select a supplier body")
            }
            for _ in 0..<2 {
                state.showReviewScene("assembly.glb")
                guard state.canArrange, state.alternateScene == "assembly.glb",
                      state.contents.supplierNames.isEmpty, state.part == nil else {
                    throw ReviewError.invalid(state.problem ?? "Lost simplified controls")
                }
                state.showReviewScene("robot.glb")
                guard state.canArrange, state.alternateScene == nil, state.model?.names == names,
                      state.contents.supplierNames[key] == name else {
                    throw ReviewError.invalid(state.problem ?? "Lost detailed scene identity")
                }
            }
            print("Checked two scene switches. Selected", name, key, "among", names.count, "bodies.")
            return
        }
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

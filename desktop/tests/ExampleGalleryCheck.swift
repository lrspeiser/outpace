import AppKit
import SwiftUI

/// Run in an isolated app so --workflow uses the bundled interpreter.
@main @MainActor enum ExampleGalleryCheck {
    static func main() {
        guard CommandLine.arguments.dropFirst().first == "--verify-examples" else {
            Main.main()
            return
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        Task {
            do {
                try await verify()
                print("PASS")
                exit(0)
            } catch {
                print("FAIL \(error)")
                exit(1)
            }
        }
        NSApp.run()
    }

    static func checkComposer(_ chat:CADChatState, model:ReviewItem? = nil) async throws {
        let window = NSWindow(contentRect:NSRect(x:0,y:0,width:800,height:620),
                              styleMask:[.titled],backing:.buffered,defer:false)
        let pane = CADChatPane(chat:chat,active:model,part:nil,edge:nil,visibleRun:model?.id,
            select:{ _,_ in },engineering:EngineeringState(),openProjectSection:{ _ in },
            activity:[],workflow:WorkflowState(),reviewingHistory:false,firstMessage:model == nil)
        window.contentView = NSHostingView(rootView:pane)
        window.orderBack(nil)
        defer { window.orderOut(nil) }
        let count = chat.history.messages.count
        if model == nil { chat.draft = "Show me an example of a project" }
        try await Task.sleep(nanoseconds:350_000_000)
        func editor(_ view:NSView) -> CADPromptTextView? {
            if let field = view as? CADPromptTextView { return field }
            for child in view.subviews {
                if let field = editor(child) { return field }
            }
            return nil
        }
        guard let field = editor(window.contentView!), field.string == chat.draft,
              let enter = NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:[],timestamp:0,
                windowNumber:window.windowNumber,context:nil,characters:"\r",
                charactersIgnoringModifiers:"\r",isARepeat:false,keyCode:36)
        else { throw ReviewError.invalid("Composer unavailable") }
        if model == nil {
            field.keyDown(with:enter)
            guard chat.exampleQuery?.draft == chat.draft, !chat.running else {
                throw ReviewError.invalid("Example request did not route locally")
            }
            chat.exampleQuery = nil
            chat.draft = ""
            print("Return in the native composer routed to examples without a model turn")
            return
        }
        guard EngineeringPrompt.matches("/") == EngineeringPrompt.allCases,
              EngineeringPrompt.matches("/cam") == [.machining],
              EngineeringPrompt.matches("/Users/me/test.step").isEmpty,
              EngineeringPrompt.matches("This is a /drawing").isEmpty,
              EngineeringPrompt.suggestion(for:.make,wired:false,previous:[EngineeringPrompt.drawing.request]) == .machining,
              EngineeringPrompt.suggestion(for:.electrical,wired:false,previous:[]) == .wiring,
              EngineeringPrompt.suggestion(for:.electrical,wired:true,previous:[]) == .power
        else { throw ReviewError.invalid("Engineering suggestion or search mismatch") }
        for prompt in EngineeringPrompt.allCases {
            let command = "/" + prompt.rawValue
            chat.draft = command
            try await Task.sleep(nanoseconds:150_000_000)
            guard EngineeringPrompt.matches(command) == [prompt],
                  let input = editor(window.contentView!), input.string == command
            else { throw ReviewError.invalid("No unique match for " + command) }
            input.keyDown(with:enter)
            try await Task.sleep(nanoseconds:150_000_000)
            guard chat.draft == prompt.request, !chat.running, chat.history.messages.count == count else {
                throw ReviewError.invalid("Return did not insert an editable request for " + command)
            }
        }
        chat.draft = ""
        print("All eight engineering requests inserted without a model turn")
    }

    static func verify() async throws {
        for bounds in [CGSize(width:1000,height:690),CGSize(width:390,height:310)] {
            let panel = MovablePartPanel<EmptyView>.floating(CGPoint(x:900,y:-500),in:bounds)
            precondition(CGRect(origin:.zero,size:bounds).insetBy(dx:8,dy:8).contains(panel))
        }
        let request = ExampleQuery.request("Show me an example of a project")!
        for message in ["Build an example project", "Edit my example project", "Show me this project",
                        "Show me an example of how to wire this motor", "Show me an example and delete my project",
                        "Use the Daylight lamp template. Build the base with the board, dial and display.",
                        "Show me an example on https://example.org"] {
            precondition(ExampleQuery.request(message) == nil, message)
        }
        let bytes = try await DesktopWorkflowCommand.run(["action":"examples","operation":"list"])
        let catalog = try JSONDecoder().decode(ExampleIndex.self, from:bytes)
        print("Catalog", catalog.source, catalog.projects.count)
        for (input,expected) in [("Show me a wiring example", "daylight"),
                                 ("Can I see a sample robot project?", "cargo-robot"),
                                 ("Show me an example of a project about stiffness", "stiffer-platform")] {
            let query = ExampleQuery.request(input)!
            precondition(catalog.ranked(for:query).first?.id == expected, input)
        }
        let chat = CADChatState()
        try await checkComposer(chat)
        let state = ReviewState()
        let library = CADChatLibrary(workspace:AppPaths.workspace)
        chat.draft = "Preserve this unfinished request"
        let original = chat.history.key
        var keys = Set<CADProjectKey>()
        for item in catalog.projects.filter({["daylight","cargo-robot","stiffer-platform"].contains($0.id)}) {
            let requestData: JSONObject = ["action":"examples","operation":"open","id":item.id,"sha256":item.sha256]
            let result = try await DesktopWorkflowCommand.run(requestData)
            let copy = try JSONDecoder().decode(ExampleCopy.self,from:result)
            try chat.openExample(item,copy:copy,request:request)
            let key = chat.history.key
            precondition(key != original && keys.insert(key).inserted)
            precondition(chat.history.messages.first?.text.contains(item.prompt) == true)
            precondition(chat.history.messages.first?.isDialogue == false)
            precondition(library.active?.key == key)
            let connection = try await ProjectConnections.run("list",for:key)
            precondition(connection.sources.count == 1)
            state.refresh(followResults:false)
            guard let model = state.options.first(where:{$0.id == copy.run && $0.projectID == key.project}) else {
                throw ReviewError.invalid("Missing example model")
            }
            state.showProject(key,item:model)
            precondition(state.active?.id == copy.run && state.model?.names.isEmpty == false, state.problem ?? "Missing scene")
            precondition(model.step != nil && model.editableProject == nil)
            precondition(library.history(key)?.messages.first?.cadRun == copy.run)
            let data = try await DesktopWorkflowCommand.run(["action":"parts","run":model.id,"refresh":false])
            let estimate = try JSONDecoder().decode(ProjectEstimate.self,from:data)
            let lines = PartsLine.join(estimate,plan:estimate.production)
            let keys = Set(lines.flatMap(\.occurrences))
            precondition(keys.count == state.model!.names.count)
            precondition(lines.contains { $0.supplierURL != nil })
            guard let printable = lines.first(where:{$0.part?.has_stl == true})?.occurrences.first,
                  state.model!.miniature([printable],accent:[],wide:false) != nil else {
                throw ReviewError.invalid("Missing printable part preview")
            }
            try await checkComposer(chat,model:model)
            print(item.id, copy.source, state.model!.names.count, "model parts, connected copy, saved history")
        }
        precondition(keys.count==3)
        chat.openProject(original)
        precondition(chat.draft == "Preserve this unfinished request")
        let sample = catalog.projects.first { $0.id == "daylight" }!
        let body = try await DesktopWorkflowCommand.run(["action":"examples","operation":"download","id":sample.id,"sha256":sample.sha256])
        let download = try JSONDecoder().decode(ExampleCopy.self,from:body)
        precondition(download.project == nil && download.run == nil)
        let scene = try ReviewScene(data:Data(contentsOf:URL(fileURLWithPath:download.scene)))
        precondition(!scene.names.isEmpty)
        precondition(library.active?.key == original)
        print("First-run preview, copy isolation and prior draft verified")
    }
}

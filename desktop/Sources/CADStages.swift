import SwiftUI

// The conversation gives us the order even after restoring a project on another Mac.
// Never infer order from a downloaded file's modification date.
struct CADStage: Identifiable {
    let item: ReviewItem
    let checkpoint: CADIteration?
    var entryID: String? = nil
    var id: String { item.id }
    var name: String { checkpoint?.label ?? item.versionLabel ?? item.title }
    var kind: String {
        if let checkpoint {
            if checkpoint.mesh_summary != nil { return "Mesh preview" }
            if checkpoint.interference_count > 0 { return "Check fit" }
            return checkpoint.phase == "wireframe" ? "Outline" : "Working CAD"
        }
        return item.editableProject == nil ? "Preview" : "Saved CAD"
    }

    static func timeline(_ history: CADChatHistory, items: [ReviewItem]) -> [Self] {
        var local = [String:ReviewItem]()
        for item in items where !item.sample && item.projectID == history.project &&
            item.branch == history.key.branch && !item.isFlowLayout &&
            (item.iteration || item.versionLabel != nil) {
            local[item.id] = item
        }
        var entries = [Self]()
        var seen = Set<String>()
        for message in history.messages where message.role == "assistant" {
            if let step = message.iteration, let item = local[step.id], item.iteration,
               message.cadRun == step.id, seen.insert(item.id).inserted {
                entries.append(Self(item:item,checkpoint:step,entryID:ChatEntry.local(message).id))
            } else if message.isDialogue, message.visual == nil, message.research == nil,
                      message.resultTitle == nil, message.postTurn == nil,
                      message.suggestedMachines == nil, message.decision == nil,
                      message.guidePosition == nil, message.guideReady != true,
                      message.makePlan == nil, message.materialReview != true,
                      message.comparison == nil, message.diagram == nil, message.quickModel == nil,
                      let run = message.cadRun, let item = local[run], !item.iteration,
                      seen.insert(run).inserted {
                entries.append(Self(item:item,checkpoint:nil,entryID:ChatEntry.local(message).id))
            }
        }
        // An option can land before the agent writes its final message.
        if let option = history.pendingOption(viewing:nil), let item = local[option.id],
           !item.iteration, item.revision == option.revision, seen.insert(item.id).inserted {
            entries.append(Self(item:item,checkpoint:nil))
        }
        return entries.contains(where: { $0.checkpoint != nil }) ? entries : []
    }
}

struct CADStageBar: View {
    let stages: [CADStage]
    let current: Int
    let building: Bool
    let liveReply: Bool
    let paused: Bool
    let select: (CADStage, Bool) -> Void

    @State private var openingPrinter = false
    @State private var printerSetup = false
    @AppStorage(PrinterApp.preference) private var preferredPrinter = ""
    @MainActor private func handoff(_ item:ReviewItem,to app:PrinterApp) {
        openingPrinter=true
        Task {
            defer { openingPrinter=false }
            do {
                let copy=try await Task.detached { try app.stageModel(item) }.value
                try await app.open(copy)
            } catch { NSAlert(error:error).runModal() }
        }
    }

    @MainActor private func export(_ item: ReviewItem, file: String) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = file
        panel.begin { result in
            guard result == .OK, let url = panel.url else { return }
            do {
                let bytes = try item.checkedFile(item.folder.appendingPathComponent(file))
                try bytes.write(to:url, options:.atomic)
            } catch { NSAlert(error:error).runModal() }
        }
    }

    var body: some View {
        let stage = stages[current]
        HStack(spacing:10) {
            Button { select(stages[max(current-1,0)],false) } label: {
                Image(systemName:"chevron.left")
            }.disabled(current == 0).help("Previous CAD stage").accessibilityIdentifier("previous-cad-stage")
            VStack(alignment:.leading,spacing:3) {
                HStack(spacing:6) {
                    Text(stage.kind).fontWeight(.semibold).foregroundStyle(OutpacePalette.teal)
                    Text("\(current+1) of \(stages.count)").monospacedDigit()
                    if building && !paused {
                        Text(liveReply ? "·  Reply in chat to adjust" : "·  Building…")
                    }
                }.font(.caption).foregroundStyle(.secondary).lineLimit(1)
                Text(stage.name).font(.callout.weight(.medium)).lineLimit(1).help(stage.name)
            }
            Spacer(minLength:0)
            if stage.checkpoint?.mesh_summary != nil {
                let available = PrinterApp.allCases.filter { $0.url != nil }
                let first = PrinterApp.destination(preference:preferredPrinter,available:available,sliced:false)
                Menu(openingPrinter ? "Opening…" : "Print / Export") {
                    if let first {
                        Button("Open in "+first.name) { handoff(stage.item,to:first) }
                    }
                    ForEach(available.filter{$0 != first},id:\.rawValue) { app in
                        Button("Open in "+app.name) { handoff(stage.item,to:app) }
                    }
                    Button("Set up printer apps…") { printerSetup=true }
                    Divider()
                    Button("Save STL…") { export(stage.item, file:"model.stl") }
                    Button("Save 3MF…") { export(stage.item, file:"model.3mf") }
                    Button("Save sources and placements…") { export(stage.item, file:"source.json") }
                }.fixedSize().controlSize(.small)
                    .disabled(openingPrinter).accessibilityIdentifier("mesh-print-export")
                    .help("Review this model in a printer app or save its files")
                    .sheet(isPresented:$printerSetup) {
                        VStack(alignment:.trailing,spacing:16) {
                            PrinterSetup()
                            Button("Done") { printerSetup=false }.keyboardShortcut(.defaultAction)
                        }.padding(24).frame(width:540)
                    }
            }
            if paused || current+1 < stages.count {
                Button(building ? "Follow live" : "Latest") { select(stages[stages.count-1],true) }
                    .controlSize(.small).accessibilityIdentifier("latest-cad-stage")
            }
            Button { select(stages[min(current+1,stages.count-1)],current+2 == stages.count) } label: {
                Image(systemName:"chevron.right")
            }.disabled(current+1 == stages.count).help("Next CAD stage").accessibilityIdentifier("next-cad-stage")
        }.padding(.horizontal,12).padding(.vertical,8)
            .background(OutpacePalette.teal.opacity(0.08))
    }
}

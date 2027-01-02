import AppKit
import SwiftUI
import Metal
import SceneKit
import UniformTypeIdentifiers

struct CADChatPane: View {
    @ObservedObject var chat: CADChatState
    var cadWorkspace: OutpaceWorkspace? = nil
    let active: ReviewItem?
    let part: String?
    let edge: CADTopologyReference?
    let visibleRun: String?
    let select: (String, CADIteration?) -> Void
    @ObservedObject var engineering: EngineeringState
    let openProjectSection: (WorkflowTab) -> Void
    let activity: [WorkflowActivityRow]
    @ObservedObject var workflow: WorkflowState
    let reviewingHistory: Bool
    var arrivals=Set<String>()
    var reviewMotion:((String)->Void)?
    @State private var targetUpdate:String?
    @State private var stageEntry:String?
    @State private var targetTicket=UUID()
    var openCustom:((String)->Void)? = nil
    @State private var teamReview = false
    var placementMode = false
    var showResult: ((ResultLink) -> Void)? = nil
    var resumeWiring: ((ResultLink) -> Void)? = nil
    var pageFocus: ChatFocus?
    var fallbackFocus: ChatFocus?
    @State private var cableTrial: CableTrial?
    @State private var acceptedSuggestion: ComposerSuggestion?
    @State private var promptEditor = PromptEditor()
    var startMarkup:(()->Void)? = nil
    var openAssembly: (() -> Void)? = nil
    var environment: (() -> Void)? = nil
    var firstMessage=false
    var switchClient: (() -> Void)? = nil
    var wide=false
    var inspectSTEP:(()->Void)? = nil
    var tools: ChatWorkspace? = nil
    var threadMenu:AnyView? = nil
    var assemblyChat: AssemblyChatContext? = nil
    var sceneControls:SceneControls? = nil
    var planSubsystem: ((String) throws -> Void)? = nil
    var canvasHidden: Binding<Bool>? = nil
    var showVersions: (() -> Void)? = nil
    var checkCADSync: (() -> Void)? = nil
    @State private var settings = false
    @State private var sharingTask: ChatHandoffDraft?
    @ObservedObject private var runner = HandoffRunner.shared
    private var pendingTask: ChatHandoff? {
        guard let handoff = chat.history.handoff,
              !activity.contains(where: { $0.id == handoff.resultID }) else { return nil }
        return handoff
    }
    private func offerHandoff(_ item: ChatHandoff) {
        sharingTask = nil
        runner.launch(item,chat.history.key)
    }
    @ViewBuilder private var handoffControls: some View {
        if let item = chat.history.handoff, item.linkReview == true, item.topic == chat.topic,
           let reply = activity.first(where: { $0.id == item.resultID }),
           !chat.running, !reviewingHistory, chat.draft.isEmpty {
            HStack {
                Button("Continue design with findings",systemImage:"arrow.right.circle.fill") {
                    let text = item.continuation(reply.text)
                    guard chat.setHandoff(nil,for:chat.history.key,topic:chat.topic) else {return}
                    chat.draft=text
                    if canSend {sendInChat()}
                }.disabled(workflow.busy || !canStartTurn)
                Button("Edit request") { _ = chat.setHandoff(nil,for:chat.history.key,topic:chat.topic) }
                Button("Dismiss") {
                    if chat.setHandoff(nil,for:chat.history.key,topic:chat.topic) {chat.draft="";_ = chat.saveDraft()}
                }
            }.buttonStyle(.borderless).font(.callout).foregroundStyle(OutpacePalette.teal)
        }
        if let item = pendingTask {
            VStack(alignment:.leading,spacing:4) {
                HStack {
                    if runner.running(item.id) { ProgressView().controlSize(.small) }
                    Text(item.expired ? "Handoff expired" : item.client + " · " + chat.history.titleForChat(item.topic)).bold()
                }
                Text(item.task).lineLimit(2).textSelection(.enabled)
                if !item.expired {
                    Text(runner.status[item.id] ?? "No answer yet. Check the session before restarting.")
                        .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                }
                HStack {
                    if !item.expired && !runner.running(item.id) {
                        Button("Restart session") { offerHandoff(item) }
                        Button("Account settings…") { switchClient?() }.disabled(chat.running)
                    }
                    Button(item.expired ? "Dismiss" : "Cancel handoff") {
                        if chat.setHandoff(nil,for:chat.history.key,topic:chat.topic) {
                            runner.stop(item.id)
                        }
                    }.disabled(chat.running).help("Stops new requests for this task. Work already started in another app must be stopped there.")
                }.controlSize(.small)
            }.font(.caption).padding(8).background(OutpacePalette.teal.opacity(0.10),in:RoundedRectangle(cornerRadius:8))
        }
    }
    private var handoffButton: some View {
        Button("Hand off to Codex or Claude…",systemImage:"arrow.up.forward.app") {
            settings = false
            sharingTask = ChatHandoffDraft(key:chat.history.key,topic:chat.topic,text:chat.draft)
        }.disabled(pendingTask != nil || reviewingHistory || chat.running || chat.noSelection)
    }
    @State private var equipmentReview: CADChatMessage?
    @State private var attachment: CADChatMessage?
    @State private var copied = false
    @State private var expandedReplies = Set<String>()
    private var filesOnly: Bool { tools?.filesOnly == true }
    private var here: Bool { chat.turnTopic == chat.topic }
    private var showDecision: Bool { !reviewingHistory && chat.intakeTask == nil && here }

    private var scope: String? {
        guard let tools, tools.versions.count > 1, let visibleRun,
              tools.versions.contains(where:{$0.id == visibleRun}) else {return nil}
        return visibleRun
    }

    private var currentComparison: String? {
        guard tools != nil, !placementMode, !filesOnly, !reviewingHistory,
              workflow.key == chat.history.key, workflow.document.review != nil,
              !workflow.document.reviewNeedsUpdate else { return nil }
        return chat.history.messages.last(where:\.isComparison)?.id
    }

    private var thread: [ChatEntry] {
        if filesOnly {
            return ChatEntry.thread(chat.history.messages.filter { $0.manufacturing != nil },
                                    activity.filter { $0.manufacturing != nil })
        }
        // One work result is shared by the original topic, Make and the file library.
        let messages = chat.history.messages
        let version = tools?.versionOnly == true ? scope : nil
        let comparison = chat.currentTopic == .options ? currentComparison : nil
        return ChatEntry.thread(messages.filter {
            ($0.topicID == chat.topic || $0.id == comparison || ((tools != nil || placementMode) && $0.postedFrom == chat.topic)
             || (chat.currentTopic == .make && $0.manufacturing != nil)) &&
                (version == nil || $0.cadRun == version)
        }, activity.filter { row in
            (row.topic.id == chat.topic || (row.origin == chat.topic && !["Engineering checks","Parts & costs","Sourcing"].contains(row.work?.title ?? ""))) && (version == nil || row.run == version)
        })
    }

    private func versionTag(_ run:String?) -> String? {
        guard let run,let i = tools?.versions.firstIndex(where:{$0.id == run}) else {return nil}
        return "V\(i+1)"
    }
    @State private var goalArea:GoalArea?
    @State private var cadExchange: CADExchangeRequest?
    @State private var projectSources = false
    @State private var sourceSheet: SourceReview?
    @State private var alternateReview: SourceReview?
    @State private var checkingSources = false
    @AppStorage(ChatDestination.providerKey) private var storedProvider: CADChatProvider = .codex
    private var provider: CADChatProvider {
        CADChatProvider.available.contains(storedProvider) ? storedProvider : .codex
    }

    private var providerSelection: Binding<CADChatProvider> {
        Binding(get: { provider }, set: { storedProvider = $0 })
    }
    @State private var pickingReference = false
    private let docx = UTType(filenameExtension: "docx") ?? .data

    private func reviewGroups(_ entries:[ChatEntry])->[ReviewBatch] {
        guard !filesOnly else {return []}
        return ReviewBatch.grouped(entries.compactMap { entry in
            guard case .local(let message)=entry, message.topicID==chat.topic,
                  message.work?.interactiveStudy == nil, message.work?.simulationRun == nil else {return nil}
            return message
        })
    }
    private var transcript: [TranscriptEntry] {
        let replies = filesOnly ? [:] : chat.history.postedReplies
        let comparison = currentComparison
        // Existing transcripts did not retain the scene. Match the saved text
        // before using the current workflow, never substitute a newer design.
        let latest = chat.history.messages.last(where:\.isComparison)?.id
        let document = workflow.key == chat.history.key ? workflow.document : nil
        let entries=thread
        let batches=reviewGroups(entries)
        let grouped=Dictionary(uniqueKeysWithValues:batches.map{ ($0.id,$0) })
        let earlier=Set(batches.flatMap{$0.messages.dropLast().map(\.id)})
        var result = entries.compactMap { entry -> TranscriptEntry? in
            switch entry {
            case .local(let message):
                if message.exampleFolder != nil {
                    return TranscriptEntry(id:entry.id,author:"Outpace · Example project",text:message.text,
                        literal:true,button:"Show example files",buttonID:"show-example-files")
                }
                let label = filesOnly ? chat.history.titleForChat(message.topicID) + "  ·  " : ""
                let version = versionTag(message.cadRun).map { "  ·  " + $0 } ?? ""
                // Project a post into its originating conversation at the same timestamp.
                // The project transcript still contains just the original.
                if earlier.contains(message.id) {return nil}
                if let batch=grouped[message.id],let work=message.work {
                    if work.isSweep && chat.topic=="simulate" {
                        let hit=batch.results.compactMap(TravelFinding.init).last
                        let action=hit.map{"Inspect " + $0.pair} ?? "View motion checks"
                        let scoped=message.cadRun==nil || message.cadRun==visibleRun
                        return TranscriptEntry(id:entry.id,author:"Outpace · Motion review"+version,text:batch.summary,literal:true,
                            button:reviewMotion != nil && scoped ? action:nil,buttonID:"chat-motion-session")
                    }
                    if batch.messages.count>1 {
                        return TranscriptEntry(id:entry.id,author:"Outpace · " + work.title + version,text:batch.summary,literal:true,
                            button:"Compare \(batch.messages.count) checks",buttonID:"chat-return-result")
                    }
                }
                if let work = message.work, work.simulationRun != nil || work.interactiveStudy != nil {
                    let action = work.simulationAction ?? "Open simulation"
                    return TranscriptEntry(id:entry.id,author:"Outpace · " + work.title,text:work.summary,literal:true,
                        button:action,buttonID:"chat-simulation")
                }
                if let work = message.work {
                    if work.noCandidate {
                        return TranscriptEntry(id:entry.id,author:"Outpace · Assembly"+version,text:work.takeaway,literal:true)
                    }
                    let link = ResultLink(message)
                    let stamp = message.recorded_at.map { "  ·  " + ManufacturingReceipt.timeLabel($0) } ?? ""
                    return TranscriptEntry(id:entry.id,author:"Outpace · " + work.title + version + stamp,text:work.takeaway,
                                           literal:true,button:link.button(versionTag(link.run)),buttonID:"chat-return-result")
                }
                if let receipt = message.manufacturing {
                    let stamp = message.recorded_at.map { "  ·  " + ManufacturingReceipt.timeLabel($0) } ?? ""
                    var row = TranscriptEntry(id:entry.id,author:"Outpace · Make" + version + stamp,
                                              text:filesOnly ? receipt.chatLabel : receipt.summary)
                    row.export = receipt
                    row.returnToMake = tools?.openExport != nil
                    row.fileLibrary = filesOnly
                    return row
                }
                if message.equipmentSaved == true {
                    return TranscriptEntry(id:entry.id,author:"Outpace · My equipment",text:message.text,
                        button:"My equipment",buttonID:"open-equipment")
                }
                if message.suggestedMachines != nil {
                    return TranscriptEntry(id:entry.id,author:"Outpace · My equipment",text:message.text,literal:true,
                        button:"Review equipment",buttonID:"review-equipment")
                }
                if message.materialReview == true {
                    return TranscriptEntry(id:entry.id,author:"Outpace · Make" + version,text:message.text,
                        button:"View materials",buttonID:"review-materials")
                }
                if let plan = message.makePlan, let tools {
                    var row = TranscriptEntry(id:entry.id,author:"Outpace · Make" + version,text:plan.summary)
                    if plan.run == visibleRun, let model = tools.makeModel, active?.revision == plan.revision {
                        row.makePlan = plan
                        row.modelID = ObjectIdentifier(model)
                    } else {
                        row.button = "View parts" + version
                        row.buttonID = "show-making-version"
                    }
                    return row
                }
                if message.guideReady == true {
                    let step = message.guidePosition
                    let text = step.map { message.text + "\nStep \($0.step + 1) · " + $0.title } ?? message.text
                    return TranscriptEntry(id:entry.id,author:"Outpace · Assembly" + version,text:text,
                        button:step.map { "Resume step \($0.step+1)" } ?? "Open assembly steps",buttonID:"open-assembly-steps")
                }
                if showResult != nil, message.postTurn != nil {
                    if message.topicID == chat.topic && !filesOnly {
                        var post=TranscriptEntry(id:entry.id,author:"Outpace" + version,text:message.text)
                        if message.text.count > 520 {
                            let lead=message.text.components(separatedBy:"\n\n").first ?? ""
                            post.summary=lead.count >= 45 && lead.count <= 320 ? lead : message.excerpt
                            post.foldable=true
                            post.expanded=expandedReplies.contains(entry.id)
                        }
                        return post
                    }
                    return TranscriptEntry(id:entry.id,author:"Outpace · " + chat.history.titleForChat(message.topicID) + version,
                                           text:message.text,summary:message.excerpt,
                                           button:"Open " + chat.history.titleForChat(message.topicID), buttonID:"open-thread-" + message.topicID)
                }
                var text = message.text == CADChatHistory.previousGoalCommand && chat.history.goalBrief != nil
                    ? "Compare design options using the saved goals." : message.text
                if message.role == "assistant", text.localizedCaseInsensitiveContains(".3mf"),
                        chat.history.messages.contains(where:{ $0.cadRun == message.cadRun && $0.manufacturing?.printFile != nil }) {
                    // A legacy download hint links to the slicer source code. Keep the
                    // wording but leave the local file controls as the actionable target.
                    text = text.replacingOccurrences(of:#"(?i)\[Bambu Studio\]\(https?://github\.com/bambulab/BambuStudio/?\)"#,
                        with:"Bambu Studio",options:.regularExpression)
                }
                var row = TranscriptEntry(id:entry.id,author:label + message.author + version,text:text,
                                          mine:message.role == "user" && message.sharedAuthor == nil,
                                          update:message.isUpdate && message.quickModel == nil && message.resultTitle == nil)
                row.itemized = message.isComparison || message.resultTitle == "Checks to run"
                if message.turnReplay != nil {
                    row.button = "Replay turn"
                    row.buttonID = "chat-replay-turn"
                }
                else if let card = message.research {
                    row.research = card
                    row.canReply = !filesOnly && !reviewingHistory && !workflow.busy && (canStartTurn || chat.running)
                }
                else if let html = message.visual, tools?.expand != nil {
                    row.visual = .drawing(html)
                }
                else if message.visual != nil {
                    row.button = "Open illustration"
                    row.buttonID = "chat-open-illustration"
                }
                else if message.isComparison, tools?.expand != nil,
                        let items = message.comparison ?? (message.id == latest ?
                            ChatConcept.snapshot(document,version:document?.review_version,
                                                 lines:text.components(separatedBy:"\n")) : nil),
                        (1...6).contains(items.count) {
                    row.visual = .comparison(items)
                    row.current = message.id == comparison
                }
                else if message.id == comparison, chat.currentTopic != .options {
                    row.button = "Compare options"
                    row.buttonID = "chat-compare-options"
                }
                else if message.resultTitle != nil, text.count > 280 {
                    row.summary = message.excerpt
                    row.expanded = expandedReplies.contains(entry.id)
                }
                else if message.sketch != nil { row.action = "Open sketch"; row.symbol = "pencil.tip" }
                else if message.iteration?.daylight_limit != nil {
                    row.button = "Open wiring & build kit"
                    row.buttonID = "daylight-chat-preview"
                }
                else if message.iteration != nil { row.action = "View checkpoint"; row.symbol = "cube" }
                else if let targets = replies[message.id] {
                    row.expanded = expandedReplies.contains(entry.id)
                    let names = targets.map { chat.history.threadName($0) }.formatted(.list(type:.and))
                    let first = text.components(separatedBy:"\n\n").first ?? ""
                    let lead = first.count < 160 && !first.contains("\n") && first.last == "." ? first + "\n\n" : ""
                    row.summary = lead + "Details in " + names + "."
                }
                if showResult != nil, message.resultTitle != nil, row.visual == nil, row.button == nil,
                   !message.isComparison {
                    row.button = "Open in " + chat.history.titleForChat(message.topicID)
                    row.buttonID = "chat-return-answer"
                }
                if message.role == "assistant", message.isDialogue, message.cadRun != nil,
                   row.summary == nil, row.visual == nil, row.button == nil, row.action == nil,
                   message.research == nil, showResult != nil {
                    row.action = message.cadRun == waitingRun ? nil : "Return to this CAD version"
                    row.symbol = "cube"
                }
                if message.role == "assistant", message.isDialogue, text.count > 640,
                   row.visual == nil, row.summary == nil, row.button == nil, row.research == nil,
                   row.action == nil || row.action == "Return to this CAD version" {
                    let first = text.split(whereSeparator:\.isNewline).first.map(String.init) ?? ""
                    row.summary = first.count >= 90 && first.count <= 340 ? first : message.excerpt
                    row.expanded = expandedReplies.contains(entry.id)
                    row.foldable = true
                }
                return row
            case .activity(let event):
                let update = event.kind == "update"
                let owner = event.client ?? (update ? "Outpace · Update" : event.kind == "request" ? "External request" : "Outpace agent")
                let label = filesOnly ? chat.history.threadName(event.topic) + "  ·  " : ""
                if let receipt = event.manufacturing {
                    let version = versionTag(event.run).map { "  ·  " + $0 } ?? ""
                    let stamp = event.recorded_at.map { "  ·  " + ManufacturingReceipt.timeLabel($0) } ?? ""
                    var row = TranscriptEntry(id:entry.id,author:"Outpace · Make" + version + stamp,
                                              text:filesOnly ? receipt.chatLabel : receipt.summary)
                    row.export = receipt
                    row.returnToMake = tools?.openExport != nil
                    row.fileLibrary = filesOnly
                    return row
                }
                if event.client != nil {
                    return TranscriptEntry(id:entry.id,author:label + owner,text:event.text,update:false,literal:true)
                }
                if showResult != nil, event.kind != "request", event.id != "panel-checks/previous" {
                    let link = ResultLink(event)
                    let version = versionTag(event.run).map { "  ·  " + $0 } ?? ""
                    return TranscriptEntry(id:entry.id,author:label + (event.work?.title ?? owner) + version,text:event.text,update:update,literal:true,
                                           button:link.button(versionTag(link.run)),buttonID:"chat-return-activity")
                }
                let available = !update || tools?.versions.contains(where:{ $0.id == event.run }) == true
                let version = update ? versionTag(event.run).map { "  ·  " + $0 } ?? "" : ""
                return TranscriptEntry(id:entry.id,author:label + owner + version,text:event.text,update:update,literal:update,
                                       action:event.run == nil || !available ? nil : "Open result")
            }
        }
        if !filesOnly, showDecision, let question = chat.history.questionText {
            let access = !placementMode && SourceReview.isAccessQuestion(chat.history.questions?.first)
            let display=access ? (chat.history.questions?.first?.prompt ?? question) : question
            result.append(TranscriptEntry(id:"decision",author:"Outpace",text:display))
        }
        if !filesOnly, here, let error = chat.error {
            result.append(TranscriptEntry(id:"error",author:"Error",text:error))
        }
        if !arrivals.isEmpty && !filesOnly {
            for i in result.indices {
                result[i].isArrival=arrivals.contains(result[i].id)
                if result[i].isArrival,let event=activity.first(where:{"activity-" + $0.id==result[i].id}),event.kind=="update" {
                    result[i].arrivalNote=ResultLink(event).attention
                }
            }
        }
        return result
    }

    private func expandReply(_ id:String) {
        if !expandedReplies.insert(id).inserted { expandedReplies.remove(id) }
    }

    private func openAttachment(_ id:String) {
        guard let entry = thread.first(where: { $0.id == id }) else { return }
        switch entry {
        case .local(let message):
            if let path = message.exampleFolder {
                let root = AppPaths.workspace.deletingLastPathComponent().appendingPathComponent("Outpace Examples")
                let folder = root.appendingPathComponent(path).resolvingSymlinksInPath()
                var directory: ObjCBool = false
                if folder.path.hasPrefix(root.resolvingSymlinksInPath().path + "/"),
                   FileManager.default.fileExists(atPath:folder.path,isDirectory:&directory),directory.boolValue {
                    NSWorkspace.shared.activateFileViewerSelecting([folder])
                }
                return
            }
            if message.topicID != chat.topic, chat.history.customName(message.topicID) != nil {
                openCustom?(message.topicID)
                return
            }
            if !filesOnly, message.postTurn != nil, message.topicID != chat.topic, let tools {
                tools.openTopic(.topic(message.topicID))
                return
            }
            if chat.topic=="simulate",!filesOnly,message.work?.isSweep==true, let turn=message.workTurn,
               let reviewMotion,message.cadRun==nil || message.cadRun==visibleRun {
                reviewMotion(turn)
                return
            }
            if let replay=message.turnReplay,replay.valid {
                canvasHidden?.wrappedValue=false
                chat.replayRequests.send((replay,true))
                return
            }
            if message.work?.simulationRun != nil || message.work?.interactiveStudy != nil { simulationReview=message; return }
            if let showResult, message.work != nil || message.postTurn != nil ||
                (message.resultTitle != nil && !message.isComparison) {
                canvasHidden?.wrappedValue = false
                let batch=reviewGroups(thread).first{$0.id==message.id}
                showResult(ResultLink(message,batch:batch))
                return
            }
            if let receipt = message.manufacturing {
                if tools?.openExport?(receipt) != true { attachment = message }
                return
            }
            if message.suggestedMachines != nil || message.equipmentSaved == true { equipmentReview = message; return }
            if message.makePlan != nil || message.guideReady == true || message.materialReview == true {
                guard let tools, let run = message.cadRun else { return }
                if run != visibleRun {
                    guard tools.canSwitch, let item = tools.versions.first(where:{$0.id == run}) else { return }
                    tools.switchTo(item)
                }
                canvasHidden?.wrappedValue = false
                if let plan = message.makePlan { tools.openMake?(plan) }
                else if message.materialReview == true { tools.viewMaterials?() }
                else { tools.openTopic(.assembly) }
            } else if !filesOnly, !placementMode, let tools, message.postedFrom == chat.topic {
                tools.openTopic(.topic(message.topicID))
            } else if message.id == currentComparison, chat.currentTopic != .options {
                tools?.openTopic(.options)
            } else if message.resultTitle != nil || chat.history.postedReplies[message.id] != nil {
                if !expandedReplies.insert(id).inserted { expandedReplies.remove(id) }
            } else if let html = message.visual {
                DrawingWindow.open(id:message.id,title:message.text,html:html)
            } else if let iteration = message.iteration {
                canvasHidden?.wrappedValue = false
                chat.viewChatPreview(iteration.id)
                if let ceiling = iteration.daylight_limit {
                    DaylightExample.openCheckpoint(iteration.id, ceiling:ceiling)
                }
            } else if let showResult, message.role == "assistant",message.isDialogue,
                      message.cadRun != nil, message.sketch == nil {
                var link = ResultLink(message)
                link.result.tool = "cad"
                showResult(link)
            } else { attachment = message }
        case .activity(let event):
            if let receipt = event.manufacturing {
                if tools?.openExport?(receipt) != true { attachment = .export(receipt,from:chat.topic) }
            } else if let showResult, event.kind != "request" {
                canvasHidden?.wrappedValue = false
                showResult(ResultLink(event))
            }
            else if let run = event.run { select(run,nil) }
        }
    }

    @AppStorage("codexModelChoice") private var codexModel = ""
    @AppStorage(ChatQuality.key) private var quality: ChatQuality = .auto
    private var selectedModel: String { provider == .codex ? codexModel : (provider == .chatgpt ? chat.planModel : "") }
    private var queueing: Bool { chat.running || !chat.history.queue.isEmpty }

    private var canStartTurn: Bool {
        !chat.running && (provider != .chatgpt ||
            (chat.planAccount?.connected == true &&
             chat.planAccount?.models.contains(where: { $0.id == selectedModel }) == true))
    }

    private var sendControlID: String {
        if queueing { return "cad-chat-queue" }
        let design = chat.history.key
        return ["cad-chat-send",design.project,design.branch,chat.topic,visibleRun ?? "-"].joined(separator:"/")
    }

    private var exampleRequest: ExampleQuery? {
        guard !placementMode, !queueing, pendingTask == nil else { return nil }
        return ExampleQuery.request(chat.draft)
    }

    private var canSend: Bool {
        !reviewingHistory && (!placementMode || chat.placement != nil) && (canStartTurn || chat.running || exampleRequest != nil) && !workflow.busy && chat.draft.utf8.count <= ChatComposer.maxBytes && !chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    @ViewBuilder private var cadActions:some View {
        Group {
            Button("Import STEP from CAD…"){cadExchange = .init(kind:.receive)}
            Button("Export STEP to CAD…"){cadExchange = .init(kind:.give)}
        }.disabled(reviewingHistory || chat.running || workflow.busy || pendingTask != nil)
    }

    private var cadSource:CADExportSource? {
        if placementMode,let workspace=cadWorkspace,
           let board=chat.placement?["thread"] as? String,
           let revision=chat.placement?["revision"] as? Int, let sha=chat.placement?["sha"] as? String {
            return CADExportSource(label:"\(workspace.assemblyName) · Revision \(revision)") {
                guard !workspace.busy, !workspace.preview,workspace.assemblyID==board else {
                    throw ReviewError.invalid("Finish or discard the preview before exporting.")
                }
                return try CADTransfer.savedSTEP(DesignStudio.Bridge.storageLocation,board:board,revision:revision,sha:sha)
            }
        }
        guard sameProjectSelection,let active else {return nil}
        return CADExportSource(label:chat.history.projectName+" · "+active.folder.lastPathComponent.prefix(10)) {
            let file=active.folder.appendingPathComponent("assembly.step")
            _ = try active.checkedFile(file)
            return file
        }
    }

    private func exchangeView(_ request:CADExchangeRequest)->some View {
        let key=chat.history.key, thread=chat.topic
        var view=CADExchangeView(request:request,source:cadSource)
        if let workspace=cadWorkspace {
            view.separate={workspace.request("import",file:$0)}
        }
        if !placementMode && !reviewingHistory && !chat.noSelection {
            view.project=chat.history.projectName+" · "+key.branch
            view.add={file,site,ask in
                guard chat.history.key==key, thread==chat.topic,!chat.running,!workflow.busy,
                      request.draft==nil || request.draft==chat.draft else {
                    throw ReviewError.invalid("Return to the original chat and try again.")
                }
                let result=try await ProjectConnections.run("cad_snapshot",for:key,
                    args:["provider":site.rawValue,"expected_sha256":file.digest],file:file.url)
                guard let item=result.connected else {throw ReviewError.invalid("Check Connections for this STEP.")}
                try chat.recordCADTransfer("Added \(item.label) · \(file.details). Ask me to inspect the parts or check the fit.",
                    key:key,in:thread,consuming:ask ? nil:request.draft)
                if ask,let draft=request.draft {
                    let review=SourceReview(key:key,topic:thread,prompt:request.question,draft:draft,link:"",question:nil,fromComposer:true)
                    chat.resumeSourceReview(review,provider:provider,model:selectedModel,viewing:sameProjectSelection ? visibleRun:nil,cadSource:item.source)
                }
            }
        }
        view.receipt={text in
            try chat.recordCADTransfer(text,key:key,in:thread,consuming:request.draft)
        }
        return view
    }

    private func send() {
        guard canSend else { return }
        if let exchange=CADExchangeRequest.route(chat.draft) {
            guard !queueing,pendingTask==nil else {return}
            cadExchange=exchange
            return
        }
        if let query = exampleRequest {
            chat.exampleQuery = query
            return
        }
        if !placementMode, !queueing, pendingTask == nil,
           let link=ProjectConnections.directGitHubSource(chat.draft) {
            reviewFiles(fromComposer:true,link:link)
            return
        }
        if !ChatHandoff.webHosts(chat.draft).isEmpty {
            guard pendingTask == nil && !chat.running else {return}
            sharingTask = ChatHandoffDraft(key:chat.history.key,topic:chat.topic,text:chat.draft,web:true)
            return
        }
        if !placementMode && !queueing && SourceReview.requestsFiles(chat.draft) &&
            (sourceHelp || !SourceReview.previousLink(chat.history.messages).isEmpty ||
             SourceReview.isAccessQuestion(chat.history.questions?.first)) {
            reviewFiles(fromComposer:true)
            return
        }
        sendInChat()
    }

    private var sourceHelp:Bool { !filesOnly && SourceReview.blocked(chat.history,in:chat.topic) }

    private func reviewFiles(fromComposer:Bool,link:String?=nil) {
        guard !checkingSources, !queueing, !reviewingHistory, !workflow.busy, canStartTurn else {return}
        let question=chat.history.questions?.first
        let request=SourceReview(key:chat.history.key,topic:chat.topic,
            prompt:fromComposer ? chat.draft : "Read the connected project files now. Check the current design against the source and explain any differences before changing anything.",
            draft:chat.draft,link:link ?? SourceReview.previousLink(chat.history.messages),
            question:SourceReview.isAccessQuestion(question) && here ? question : nil,fromComposer:fromComposer)
        checkingSources=true
        Task { @MainActor in
            defer {checkingSources=false}
            let list=try? await ProjectConnections.run("list",for:request.key)
            guard request.current(chat.history,topic:chat.topic,draft:chat.draft),
                  !queueing, !workflow.busy, !reviewingHistory, canStartTurn else {return}
            if let list, request.matches(list.sources) { resumeFiles(request) }
            else {sourceSheet=request}
        }
    }

    private func sourceOptions(_ request:SourceReview) -> some View {
        let alternative: (() -> Void)? = request.fromComposer && !ChatHandoff.webHosts(request.draft).isEmpty
            ? {alternateReview=request;sourceSheet=nil} : nil
        return ProjectSourcesView(key:request.key,name:chat.history.projectName,
            close:{sourceSheet=nil},useInChat:{resumeFiles(request)},resumeAfterGrant:true,
            handoff:alternative,url:request.link)
    }

    private func openAlternateReview() {
        defer {alternateReview=nil}
        guard let review=alternateReview, review.current(chat.history,topic:chat.topic,draft:chat.draft),
              !queueing, !reviewingHistory, pendingTask == nil else {return}
        sharingTask=ChatHandoffDraft(key:review.key,topic:review.topic,text:review.draft,web:true)
    }

    private func resumeFiles(_ request:SourceReview) {
        sourceSheet=nil
        guard canStartTurn, !reviewingHistory, !workflow.busy else {return}
        chat.resumeSourceReview(request,provider:provider,model:selectedModel,viewing:sameProjectSelection ? visibleRun : nil)
    }

    private var reviewFilesButton:some View {
        Button(checkingSources ? "Checking access…" : "Get project files",systemImage:"folder.badge.plus") {
            reviewFiles(fromComposer:false)
        }.buttonStyle(.borderedProminent).tint(OutpacePalette.teal)
         .disabled(checkingSources || !canStartTurn || queueing || workflow.busy || reviewingHistory)
         .accessibilityIdentifier("chat-connect-and-resume")
    }

    private func sendInChat() {
        guard canSend else {return}
        chat.send(provider: provider, model: selectedModel, viewing: sameProjectSelection ? visibleRun : nil,
                  selected: sameProjectSelection ? part : nil,
                  edge: sameProjectSelection ? edge : nil)
    }

    @State private var simulationReview: CADChatMessage?
    var body: some View {
        Group {
            if firstMessage && !filesOnly {
                opening.id(chat.history.key)
            } else {
                // Keep the same transcript (and live pages) when the canvas opens.
                conversation.frame(maxWidth:wide ? 740 : .infinity).frame(maxWidth:.infinity)
            }
        }
        .sheet(item:$cadExchange) { exchangeView($0) }
        .sheet(isPresented:$projectSources) {
            ConnectionSettings(chat:chat,close:{projectSources=false})
        }
        .sheet(item:$sourceSheet,onDismiss:openAlternateReview) { request in
            sourceOptions(request)
        }
        .sheet(item:$sharingTask) { draft in
            ChatHandoffSheet(chat:chat,key:draft.key,topic:draft.topic,start:offerHandoff,
                             connect:{ sharingTask = nil; switchClient?() },
                             sendText:draft.web ? { sharingTask = nil; sendInChat() } : nil,task:draft.text,
                             client:provider == .claude ? "Claude Code" : "Codex")
        }
        .sheet(item:$simulationReview) { message in
            if let model=message.work?.interactiveStudy {StudySheet(model:model)}
            else if let work=message.work {SimulationReview(work:work,placement:chat.placement)}
        }
        .sheet(item:$goalArea) { area in
            ChatToolSheet(chat:chat,workflow:workflow,provider:provider,model:selectedModel,
                visible:sameProjectSelection ? visibleRun : nil,current:sameProjectSelection ? active : nil,area:area,
                section:openProjectSection,sketch:startMarkup,environment:environment)
        }
        .task(id: chat.history.traceID) { await chat.restoreActivity() }
        .sheet(item:$equipmentReview) { message in
            EquipmentReview(suggestions:message.suggestedMachines ?? [],saved:chat.savedEquipment)
        }
        .sheet(item:$attachment) { message in
            VStack(alignment:.leading) {
                if let receipt = message.manufacturing {
                    Text("The original CAD version can’t open right now. You can still access its files here.")
                        .foregroundStyle(.secondary)
                    ScrollView { ManufacturingFiles(receipt:receipt) }
                } else if let handle = message.sketch, let url = chat.sketchImage(handle),
                          let image = NSImage(contentsOf:url) {
                    Image(nsImage:image).resizable().scaledToFit()
                    if chat.canPinSketch(message) {
                        let pinned = chat.pinnedSketch == handle
                        Button(pinned ? "Unpin from this chat" : "Pin to this chat",
                               systemImage:pinned ? "pin.slash" : "pin") {
                            chat.changeSketchPin(pinned ? nil : message)
                            attachment = nil
                        }.disabled(!chat.history.queue.isEmpty)
                    }
                } else { Text("The attachment is unavailable.") }
                Button("Done") { attachment = nil }.keyboardShortcut(.cancelAction)
            }.padding(20).frame(width:540,height:410)
        }
        .fileImporter(isPresented: $pickingReference, allowedContentTypes: [.plainText, .pdf, .png, .jpeg, docx]) {
            switch $0 {
            case .success(let file): workflow.attach(file)
            case .failure(let error): workflow.error = error.localizedDescription
            }
        }
        .onReceive(chat.stageJump) { entry in
            stageEntry = entry ?? thread.last?.id
            targetTicket = UUID()
        }
        .onChange(of: visibleRun) { _,_ in
            if let stageEntry, !thread.contains(where: { $0.id == stageEntry }) { self.stageEntry = nil }
        }
        .onReceive(chat.previewRequests) { item in select(item.id,item.iteration) }
        .onAppear { if provider == .chatgpt { chat.checkChatGPT() } }
        .onChange(of: provider) { _, value in if value == .chatgpt { chat.checkChatGPT() } }
    }

    private var opening:some View {
        VStack(spacing:18) {
            Spacer(minLength:8)
            Button { switchClient?() } label: {
                Label(provider == .codex && ChatDestination.apiModel != nil ? "OpenAI API · Metered" : provider.title,systemImage:"person.crop.circle")
                    .font(.callout.weight(.medium)).foregroundStyle(OutpacePalette.teal)
            }.buttonStyle(.plain).help("Change provider or connect another app").accessibilityIdentifier("connected-client")
            Text("What do you want to build?").font(.system(size:29,weight:.semibold))
            Text("Describe your idea or ask “Show me an example of a project.”")
                .foregroundStyle(.secondary).multilineTextAlignment(.center)
            VStack(spacing:0) {
                if let error=chat.error {
                    Text(error).foregroundStyle(.orange).textSelection(.enabled).padding(8)
                    Button("Change connection…") { switchClient?() }
                }
                composer()
            }.background(Color.white.opacity(0.045),in:RoundedRectangle(cornerRadius:16))
                .overlay(RoundedRectangle(cornerRadius:16).stroke(OutpacePalette.teal.opacity(0.32)))
            HStack(spacing:18) {
                if let openAssembly { Button("Open CAD",systemImage:"folder",action:openAssembly) }
                if let startMarkup { Button("Sketch",systemImage:"pencil",action:startMarkup) }
                Link(destination:URL(string:"https://github.com/lrspeiser/outpace#watch-the-tutorial")!) {
                    Label("Watch tutorial",systemImage:"play.circle")
                }
            }.buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
            Spacer(minLength:16)
        }.frame(maxWidth:630).padding(28)
            .frame(maxWidth:.infinity,maxHeight:.infinity)
            .background(OutpacePalette.surface).accessibilityIdentifier("new-design-chat")
    }

    private var designHint: String {
        if chat.customID != nil {return "This chat shares the project’s CAD and saved conversations."}
        guard let link = chat.history.designLink else { return chat.currentTopic.conversationHint }
        let parent = link.parentTitle ?? chat.projects.first(where:{ $0.id == link.parent })?.title ?? "the parent design"
        if link.kind == .final { return "Final candidate from " + parent + ". Check this version before making it." }
        if link.kind == .subsystem, link.run == nil {
            let job = link.purpose.map { $0 + "\n\n" } ?? ""
            return job + "This chat starts with the main design brief. What would you like to try?"
        }
        if link.run == nil { return "New " + link.kind.rawValue + " for " + parent + ". What should it do?" }
        return "Editable copy of " + parent + ". Changes stay here. What would you like to try?"
    }

    private func recommendation(_ entry: ChatEntry?, rows:[TranscriptEntry]) -> ChatFocus? {
        guard !reviewingHistory, !filesOnly, !chat.running, !workflow.busy, chat.error == nil,
              chat.history.questions?.isEmpty != false, chat.history.queue.isEmpty,
              chat.draft.isEmpty || acceptedSuggestion != nil, pendingTask == nil,
              chat.intakeTask == nil else { return nil }
        if chat.customID == nil, let pageFocus { return pageFocus }
        if !placementMode, chat.topic == "design" {
            if chat.history.assemblyRecord?.review != nil { return nil }
            if let option=chat.history.options.first(where:{$0.id == visibleRun}), chat.history.applied == nil {
                if option.canApply { return nil } // approval already has its own explicit action
                return ChatFocus("This preview has open checks. Review them before applying it.", "Review checks",
                                 prompt: "Show me the open checks before I apply this preview.") {
                    tools?.openTopic(.checks)
                }
            }
        }
        guard let entry, let row = rows.first(where:{$0.id == entry.id}), let label = row.destination else {
            return chat.customID == nil ? fallbackFocus : nil
        }
        let go = { openAttachment(entry.id) }
        switch entry {
        case .local(let message):
            if let work = message.work, let resumeWiring, let run = work.wiringRun {
                let link = ResultLink(message)
                guard let trial = cableTrial, trial.run == run, trial.source == work.wiringSource else {
                    return ChatFocus("Check the proposed paths and unresolved connections.", "Review electrical findings",perform:go)
                }
                return ChatFocus(trial.reason, trial.title) { resumeWiring(link) }
            }
            if message.guideReady == true {
                return ChatFocus(message.guidePosition?.title ?? "Check the parts and order of assembly before starting.",label,perform:go)
            }
            if message.manufacturing != nil || message.materialReview == true || message.makePlan != nil {
                return ChatFocus(WorkspacePanel.make.attention,label,perform:go)
            }
            if message.work != nil {
                return ChatFocus(ResultLink(message).attention, label,perform:go)
            }
            return ChatFocus(WorkspacePanel.topic(message.topicID).attention,label,perform:go)
        case .activity(let event):
            return ChatFocus(ResultLink(event).attention,label,perform:go)
        }
    }

    @ViewBuilder private var canvasToggle: some View {
        if let canvasHidden {
            let hidden = canvasHidden.wrappedValue
            let title = hidden ? "Show view" : "Hide view"
            Button {
                canvasHidden.wrappedValue.toggle()
            } label: {
                Label(title,systemImage:hidden ? "sidebar.right" : "rectangle.righthalf.inset.filled")
                    .font(.callout.weight(.medium)).fixedSize()
                    .foregroundStyle(hidden ? OutpacePalette.teal : Color.primary)
            }
            .buttonStyle(.borderless)
            .keyboardShortcut("0",modifiers:[.command,.option])
            .accessibilityIdentifier("toggle-design-view")
            .accessibilityLabel(title)
            .help(hidden ? "Restore the right pane (⌥⌘0)" : "Use the full width for chat (⌥⌘0)")
        }
    }

    private var waitingRun: String? {
        guard let id = chat.history.awaitingSharedCAD(in: chat.topic),
              visibleRun != id, tools?.versions.contains(where: { $0.id == id }) != true else { return nil }
        return id
    }

    @ViewBuilder private var modelNotice: some View {
        if waitingRun != nil, let checkCADSync {
            HStack {
                Image(systemName:"icloud.and.arrow.down")
                Text("Chat arrived before the CAD." + (active.map { " Still showing " + $0.title + "." } ?? ""))
                    .fixedSize(horizontal:false,vertical:true)
                Spacer()
                Button("Check sync", action:checkCADSync).accessibilityIdentifier("chat-check-cad-sync")
            }.font(.callout).padding(10).background(OutpacePalette.teal.opacity(0.1))
        } else if !chat.running, chat.topic == "design", tools?.versionOnly != true,
                  let option = chat.history.pendingOption(viewing:nil),
                  visibleRun != option.id || canvasHidden?.wrappedValue == true || cadWorkspace?.visibleIllustration == true {
            Button {
                canvasHidden?.wrappedValue = false
                select(option.id,nil)
            } label: {
                Label("Show CAD · " + option.label,systemImage:"cube")
            }.disabled(cadWorkspace?.drawingMode == true)
                .accessibilityIdentifier("chat-show-latest-cad").padding(.vertical,5)
        }
    }

    private var conversation: some View {
        let rows = transcript
        let fresh=rows.filter(\.isArrival).map(\.id)
        let saved = rows.filter { $0.destination != nil }
        let eligible = saved.filter { $0.action != "Return to this CAD version" && $0.buttonID != "chat-motion-session" }
        let next = ChatEntry.latestDestination(in:thread,available:Set(eligible.map(\.id)),run:visibleRun)
        let focus = recommendation(next,rows:rows)
        let title = filesOnly ? "Generated files" : chat.history.titleForChat(chat.topic)
        let scopeID = filesOnly ? "generated-files" : chat.topic + (tools?.versionOnly == true ? (scope ?? "") : "")
        let identity = chat.history.project + "/" + chat.history.key.branch + "/" + scopeID
        return VStack(alignment:.leading,spacing:0) {
            HStack(spacing:8) {
                Image(systemName:filesOnly ? "arrow.down.doc" : chat.customID != nil ? "bubble.left" : chat.currentTopic.icon)
                    .foregroundStyle(OutpacePalette.teal)
                Text(title).font(.headline).lineLimit(1).help(title)
                Text("\(rows.count)").foregroundStyle(.secondary).font(.callout.monospacedDigit())
                Spacer()
                if let showVersions {
                    let versionName = chat.history.variation != nil ? chat.history.projectName :
                        (chat.history.key.branch == "main" ? "Main" : chat.history.key.branch)
                    Button(action:showVersions) {
                        Label("Versions · " + versionName, systemImage:"point.3.connected.trianglepath.dotted")
                            .lineLimit(1).truncationMode(.middle)
                    }
                        .buttonStyle(.borderless).foregroundStyle(OutpacePalette.teal)
                        .accessibilityIdentifier("chat-versions")
                        .help("You’re in " + versionName + ". Compare or switch versions without merging them.")
                }
                Button {
                    putOnClipboard(rows.map(\.source).joined(separator:"\n\n"))
                    copied = true
                    DispatchQueue.main.asyncAfter(deadline:.now()+1.4) { copied = false }
                } label: {
                    Label(copied ? "Copied" : filesOnly ? "Copy all" : "Copy thread",
                          systemImage:copied ? "checkmark" : "doc.on.doc")
                        .labelStyle(.iconOnly).foregroundStyle(OutpacePalette.teal)
                }.buttonStyle(.plain).font(.callout).disabled(rows.isEmpty)
                    .help("Copy every message in this view, including the full text of long replies")
                    .accessibilityIdentifier("copy-thread")
                    .contextMenu {
                        Button("Copy entire project chat") {
                            putOnClipboard(chat.history.projectTranscript(activity:activity))
                        }
                    }
                if !saved.isEmpty {
                    Menu {
                        ForEach(saved.reversed()) { row in
                            Button(row.menuTitle + " · " + String(row.text.prefix(54)).replacingOccurrences(of:"\n",with:" ")) { openAttachment(row.id) }
                        }
                    } label: { Text("Results") }
                        .fixedSize().help("Open an earlier result from this conversation")
                        .accessibilityIdentifier("chat-results")
                }
                canvasToggle
            }.padding(.horizontal,12).frame(height:52)
            Divider()
            if let first=fresh.first {
                let index=fresh.firstIndex(of:targetUpdate ?? first) ?? 0
                HStack {
                    Button {
                        stageEntry=nil;targetUpdate=fresh[index];targetTicket=UUID()
                    } label: {
                        Label(fresh.count==1 ? "Go to new update" : "New update \(index+1) of \(fresh.count)",systemImage:"arrow.down.to.line")
                    }.buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
                    Spacer()
                    if fresh.count>1 {
                        Button("Next new") {stageEntry=nil;targetUpdate=fresh[(index+1)%fresh.count];targetTicket=UUID()}
                    }
                }.padding(.horizontal,16).padding(.vertical,6).controlSize(.small)
                 .accessibilityIdentifier("unread-updates")
            }
            if filesOnly {
                ReviewHint("Open a file in Make to check its parts and equipment, or save a copy for your workshop.").padding(12)
            }
            if !filesOnly, let purpose=chat.history.purposeForThread(chat.topic) {
                VStack(alignment:.leading,spacing:4) {
                    Text("Why this matters").font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
                    Text(purpose).font(.callout).fixedSize(horizontal:false,vertical:true)
                }.frame(maxWidth:.infinity,alignment:.leading)
                    .padding(.horizontal,16).padding(.vertical,9).background(OutpacePalette.teal.opacity(0.06)).textSelection(.enabled)
                    .accessibilityIdentifier("chat-thread-purpose")
            }
            if !filesOnly, let sceneControls { sceneControls.id(visibleRun) }
            if rows.isEmpty {
                Text(filesOnly ? "No files have been generated for this project yet." :
                     placementMode ? "What should change? Describe the result or select a part and drag an arrow." :
                     tools?.versionOnly == true ? "No messages for this version." :
                     (chat.customID != nil || chat.topic == "design" && chat.history.designLink != nil) ?
                        designHint : chat.currentTopic.conversationHint)
                    .padding(16).foregroundStyle(.secondary).textSelection(.enabled)
                Spacer()
            } else {
                ChatTranscript(identity:identity, entries:rows,
                    jump:stageEntry ?? (fresh.contains(targetUpdate ?? "") ? targetUpdate:fresh.first),ticket:targetTicket,references:workflow.key == chat.history.key ? workflow.document.attachments : [], action:openAttachment, toggleReply:expandReply, makeModel:tools?.makeModel, expand:tools?.expand,
                    reuse:chat.draft.isEmpty && !filesOnly ? { chat.draft = $0 } : nil,
                    choose:{ key, label in
                        chat.prefer(key,label:label,provider:provider,model:selectedModel,
                                    viewing:sameProjectSelection ? visibleRun : nil)
                    })
                    .frame(maxWidth:.infinity,maxHeight:.infinity)
            }
            if filesOnly {
                Text("Select a thread on the left to reply.").font(.callout).foregroundStyle(.secondary).padding(14)
            } else {
                if showDecision, !chat.running, let question = chat.history.questions?.first {
                    ScrollView { questionCard(question) }.frame(maxHeight:190)
                        .fixedSize(horizontal:false,vertical:true)
                }
                else if !placementMode, !chat.running, !reviewingHistory, sourceHelp {
                    reviewFilesButton.padding(.horizontal,12).padding(.vertical,6)
                }
                if !chat.history.queue.isEmpty { ChatQueueBar(chat:chat) }
                if here && chat.running {
                    if let run=chat.progress.activity {
                        ChatActivityView(activity:run,live:true,stopping:chat.status == "Stopping").id(run.started)
                    } else { ChatProgress(status:chat.status ?? "Working",progress:chat.progress) }
                }
                if !placementMode, !reviewingHistory { modelNotice }
                if !reviewingHistory && waitingRun == nil && (placementMode || chat.topic == "checks" || chat.topic == "design"),
                   chat.history.assemblyRecord?.review?.run != visibleRun || visibleRun == nil,
                   let option = chat.history.options.first(where: { $0.id == visibleRun }),
                   (chat.topic == "checks" || option.canApply && chat.history.applied == nil || chat.history.needsExport == true) {
                    optionApproval(option)
                }
                if !chat.running, chat.topic == "design", !sourceHelp,
                   chat.history.questions?.isEmpty != false, chat.history.queue.isEmpty {
                    if let review = chat.history.assemblyRecord?.review {
                        CandidateCard(chat:chat,original:review,visibleRun:visibleRun,select:select).id(review.candidate)
                    } else if let assemblyChat {
                        AssemblyChat(context:assemblyChat,provider:provider,model:selectedModel,connected:canStartTurn && !workflow.busy,chat:chat).id(assemblyChat.item.id)
                    } else if let planSubsystem {
                        SubsystemPlanningChat(chat:chat,create:planSubsystem).id(chat.history.key)
                    }
                }
                if !chat.running, !reviewingHistory, !filesOnly, chat.topic == "design",
                   (placementMode && chat.placement != nil || assemblyChat != nil),
                   chat.history.queue.isEmpty, chat.history.questions?.isEmpty != false {
                    Button { teamReview=true } label: {
                        Label("Check subsystems together…",systemImage:"rectangle.3.group")
                    }.buttonStyle(.link).disabled(!canStartTurn || workflow.busy || !chat.draft.isEmpty)
                    .sheet(isPresented:$teamReview) {
                        TeamReview(telemetry:placementMode) { text in
                            guard !chat.running, chat.draft.isEmpty else {return}
                            chat.draft=text
                            chat.send(provider:provider,model:selectedModel,viewing:visibleRun)
                        }
                    }
                }
                composer(!sourceHelp || placementMode ? focus : nil, destination: next?.id)
            }
        }.task(id:next?.id) {
            cableTrial = nil
            if case .local(let message) = next, resumeWiring != nil, let work = message.work {
                cableTrial = CableTrial.load(work)
            }
        }.onChange(of:identity) { _,_ in copied = false }
    }

    private var sameProjectSelection: Bool {
        !reviewingHistory && active?.projectID == chat.history.project && active?.branch == chat.history.key.branch
    }

    private var modelPicker: some View {
        Group {
            if provider == .codex, let model = ChatDestination.apiModel {
                Button("API · " + model.capitalized + " High") { switchClient?() }
                    .controlSize(.small).disabled(chat.running)
                    .help("Metered OpenAI API billing. Change model or remove key.")
            } else if provider == .chatgpt {
                Text(provider.title).font(.caption)
            } else {
                Menu {
                    if let quota = chat.allowance[provider.rawValue] {
                        Text("Remaining · " + quota.summary)
                        Text(quota.detail)
                        Divider()
                    }
                    Picker("Quality",selection:$quality) {
                        ForEach(ChatQuality.allCases,id:\.rawValue) { value in
                            Text(value.title).tag(value)
                        }
                    }.pickerStyle(.inline)
                    Divider()
                    Text(quality.detail(provider))
                } label: {
                    Text(quality.title)
                }
                .fixedSize().controlSize(.small)
                .help(provider.title + " · " + quality.detail(provider))
                .disabled(chat.running)
                .accessibilityIdentifier("outpace-chat-quality")
                .accessibilityLabel("Quality · " + quality.title)
            }
        }
    }

    private var manualModelPicker: some View {
        Group {
            if provider == .codex {
                Picker("ChatGPT via Codex", selection: $codexModel) {
                    Text("Astra 6.3 · extra high").tag("")
                    Text("Terra · low").tag("gpt-6.1-terra")
                    Text("Luna · low").tag("gpt-6-luna")
                    Text("Sol · low").tag("gpt-6.2-sol")
                }.labelsHidden().fixedSize().controlSize(.small)
            } else { Text(provider.title).font(.caption) }
        }
    }

    private var chatSettings: some View {
        VStack(alignment:.leading,spacing:12) {
            if CADChatProvider.available.count > 1 {
                Picker("Engine", selection: providerSelection) {
                    ForEach(CADChatProvider.available) { option in Text(option.title).tag(option) }
                }.disabled(chat.running)
            }
            if provider == .codex, let model = ChatDestination.apiModel {
                Text("OpenAI API · " + model.capitalized + " High · Metered").font(.callout.weight(.medium))
                Link("Check API spending ↗",destination:URL(string:"https://platform.openai.com/usage")!)
            } else if provider != .chatgpt {
                if let quota = chat.allowance[provider.rawValue] {
                    VStack(alignment:.leading,spacing:3) {
                        Text("Remaining · " + quota.summary).font(.callout.weight(.medium))
                        Text(quota.detail).font(.caption).fixedSize(horizontal:false,vertical:true)
                        Text("Last checked " + quota.when.formatted(date:.abbreviated,time:.shortened) + " · This account only").font(.caption2).foregroundStyle(.secondary)
                    }
                }
                Text(quality.detail(provider)).font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal:false,vertical:true)
                if provider == .codex && quality == .client { manualModelPicker }
            }
            if !placementMode {
                if provider != .chatgpt { AgentControls(chat:chat,provider:provider) }
            }
            if provider == .chatgpt { planSettings }
            if chat.history.traceID != nil { Button("Show trace") { chat.showTrace() } }
            if let run = chat.progress.activity, here && !chat.running {
                ChatActivityView(activity:run,live:false,stopping:false)
            }
            handoffButton
            Button("Copy project for another chat") {
                let project = chat.history.project
                let branch = chat.history.branch ?? "main"
                putOnClipboard("Use Outpace MCP for project " + project + ", branch " + branch + ". Read project_chat_read with include_activity=true and project_timeline before continuing. Use workflow_activity_append to share my design request and your result with this project. Show CAD in Outpace with desktop_present. Keep unrelated conversations private.")
                settings = false
            }
            Button("Connect or change account…") { settings = false; switchClient?() }.disabled(chat.running)
            Text("Sending shares relevant chat, references and CAD context with " + provider.title + ".")
                .font(.caption).foregroundStyle(.secondary)
        }.padding(15).frame(width:310)
    }

    private var planSettings: some View {
        VStack(alignment: .leading, spacing: 6) {
            if chat.planAccount?.connected == true {
                Label(chat.planAccount?.email ?? "ChatGPT plan connected", systemImage: "person.crop.circle")
                    .lineLimit(1)
                if let models = chat.planAccount?.models, !models.isEmpty {
                    Picker("Plan model", selection: $chat.planModel) {
                        ForEach(models) { model in Text(model.title).tag(model.id) }
                    }.controlSize(.small).disabled(chat.running)
                } else if !chat.running {
                    Text("No plan models available.").foregroundStyle(.secondary)
                }
            }
            HStack {
                if chat.planAccount?.connected != true {
                    Button("Continue with ChatGPT") { chat.connectChatGPT() }
                } else {
                    Button("Refresh models") { chat.checkChatGPT() }
                }
                if chat.planAccount?.has_session == true {
                    Button("Sign out") { chat.disconnectChatGPT() }
                }
            }.controlSize(.small).disabled(chat.running)
            if let usage = URL(string: "https://chatgpt.com/settings/usage") {
                Link("ChatGPT plan usage", destination: usage)
            }
        }.font(.caption)
    }

    private func questionCard(_ question: CADDesignQuestion) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            let connect = !placementMode && SourceReview.isAccessQuestion(question)
            if connect { reviewFilesButton }
            else { Text("Choose an answer").font(.caption.weight(.medium)).foregroundStyle(.secondary) }
            DesignQuestionCard(question: question, hideSuggestion:connect, answer: Binding(
                get: { chat.history.questionAnswers?[0] ?? CADQuestionAnswer() },
                set: { chat.setQuestionAnswer($0, at: 0) }
            ), choose: {
                if canStartTurn { chat.submitDesignAnswers(provider: provider, model: selectedModel) }
            })
            if chat.history.questionAnswers?[0]?.choice == .custom {
                Button("Send answer", systemImage: "arrow.up") {
                    chat.submitDesignAnswers(provider: provider, model: selectedModel)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!canStartTurn || chat.history.designAnswers == nil)
            }
        }
        .controlSize(.small)
        .disabled(chat.running)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
    }
    private func optionApproval(_ option: CADChatOption) -> some View {
        let restoring = option.kind == "restore"
        let stale = !restoring && (option.ranked_goals != chat.history.goalBrief || option.brief_version.map { $0 != workflow.document.brief_version } == true)
        return VStack(alignment: .leading, spacing: 6) {
            Text(option.label).font(.callout.weight(.semibold))
            if let fit = option.assembly_check, option.id == visibleRun {
                Label(fit.headline, systemImage: fit.status == "screened" ? "ruler" : "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(fit.status == "screened" ? Color.secondary : Color.orange)
                    .textSelection(.enabled)
                if fit.status != "screened", !stale, !restoring, chat.history.applied != option.id {
                    Button("Check and preview a fix", systemImage: "wrench.and.screwdriver") {
                        _ = chat.goalTurn(.revise, text: "Check how the parts fit in this preview against the drawings and design goals. Explain any mismatch. If there’s evidence for a fix, show me a separate corrected preview and recheck it. Keep my current version.",
                                          provider: provider, model: selectedModel, viewing: option.id)
                    }.controlSize(.small)
                     .accessibilityIdentifier("outpace-assembly-recheck")
                     .disabled(!canStartTurn || queueing || workflow.busy || reviewingHistory || chat.placement != nil)
                }
            }
            if chat.topic == "checks", option.id == visibleRun, let review=option.geometry_review,!review.flags.isEmpty {
                Button("Review "+String(review.flags.count)+" flagged openings or walls",systemImage:"exclamationmark.triangle"){goalArea = .inspection}
                    .buttonStyle(.link).foregroundStyle(.orange)
            }
            if chat.topic == "checks", let review = engineering.review, review.run == option.id, review.baseline != nil {
                Button("Compare before and after", systemImage: "rectangle.split.2x1") {
                    Task { await engineering.load(review.run, compare: true) }
                }.controlSize(.small)
            }
            if chat.history.applied == option.id {
                if chat.history.needsExport == true {
                    Button("Retry export") { chat.apply(option) }.disabled(chat.running)
                } else {
                    Label("Applied", systemImage: "checkmark.circle").font(.caption)
                }
            } else {
                if stale {
                    Text("This option uses an earlier brief.").font(.caption).foregroundStyle(.orange)
                    Button("Recheck option",systemImage:"arrow.clockwise") {
                        _ = chat.goalTurn(.revise,text:"Recheck option " + option.label + " against the current brief. Stage a fresh preview for review.",
                                          provider:provider,model:selectedModel,viewing:option.id)
                    }.disabled(!canStartTurn || queueing || workflow.busy || reviewingHistory)
                } else if restoring {
                    Text("Create a new CAD revision from this earlier design.").font(.caption)
                        .foregroundStyle(.secondary)
                }
                if !option.canApply {
                    Text("Resolve the open checks before applying.").font(.caption).foregroundStyle(.orange)
                } else if !restoring && chat.history.questions?.isEmpty == false {
                    Text("Answer the open question to apply this option.").font(.caption)
                } else {
                    Button(restoring ? "Apply restore" : chat.history.designLink != nil ? "Apply to this design only" : "Apply this option") { chat.apply(option) }
                        .disabled(chat.running || stale || chat.history.applied != nil)
                }
            }
        }.padding(9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
    }

    private func composer(_ focus: ChatFocus? = nil, destination: String? = nil) -> some View {
        let suggestion = ComposerSuggestion(focus: focus, project: chat.history.key, topic: chat.topic,
                                            run: visibleRun, destination: destination)
        let hint = chat.draft.isEmpty ? suggestion : nil
        let shortcut = suggestion?.matches(acceptedSuggestion, draft: chat.draft) == true ? suggestion?.title : nil
        let examples = exampleRequest != nil
        let query = chat.draft
        let matches = !placementMode && !reviewingHistory && !queueing && pendingTask == nil &&
            !filesOnly && !workflow.busy ? EngineeringPrompt.matches(query) : []
        let insert: (EngineeringPrompt) -> Void = { prompt in
            guard chat.draft == query, let field = promptEditor.field,
                  field.string == query, field.isEditable, !field.hasMarkedText() else { return }
            acceptedSuggestion = nil
            field.window?.makeFirstResponder(field)
            field.insertText(prompt.request, replacementRange:NSRange(location:0,length:query.utf16.count))
        }
        let submit: () -> Void = {
            if let prompt = matches.first { insert(prompt); return }
            guard shortcut != nil, let perform = focus?.perform else { send(); return }
            guard !chat.running, let suggestion, suggestion.matches(acceptedSuggestion, draft: chat.draft),
                  chat.history.key == suggestion.project, chat.topic == suggestion.topic else { return }
            acceptedSuggestion = nil
            chat.draft = ""
            guard chat.saveDraft() else { chat.draft = suggestion.text; return }
            perform()
        }
        return VStack(alignment: .leading, spacing: 8) {
            if let handle = chat.pinnedSketch {
                HStack {
                    Button("Pinned markup", systemImage:"pin.fill") {
                        attachment = chat.history.messages.last { $0.topicID == chat.topic && $0.sketch == handle }
                    }.buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
                    Spacer()
                    Button("Unpin") { chat.changeSketchPin(nil) }
                        .disabled(!chat.history.queue.isEmpty)
                        .accessibilityIdentifier("unpin-markup")
                }.font(.caption).controlSize(.small)
            }
            if reviewingHistory {
                HStack {
                    Label("View only", systemImage:"clock").font(.caption).foregroundStyle(.secondary)
                    if let tools {
                        Button("Return to current",action:tools.returnToCurrent)
                            .controlSize(.small).disabled(!tools.canSwitch)
                    }
                }
            }
            if let error = workflow.error {
                Text(error).font(.caption).foregroundStyle(.red)
            }
            if workflow.busy {
                if let p = workflow.uploadProgress, p < 1 {
                    HStack {
                        ProgressView("Uploading reference",value:p)
                        Button("Pause") { workflow.cancelReference() }
                    }.controlSize(.small)
                } else {
                    ProgressView("Indexing reference…").controlSize(.small)
                }
            }
            handoffControls
            if !reviewingHistory, (queueing || pendingTask != nil), CADExchangeRequest.route(chat.draft) != nil {
                Text("Wait for the current task to finish before starting a CAD transfer.").font(.callout)
            } else if !reviewingHistory, !ChatHandoff.webHosts(chat.draft).isEmpty {
                if pendingTask != nil || chat.running {
                    HStack {
                        Text("Wait for the current task to finish before opening a link.")
                        Button("Send as text", action: sendInChat).disabled(!canSend)
                    }.font(.callout)
                } else {
                    Label(CADExchangeRequest.route(chat.draft) != nil ? "Send to choose a STEP copy. Your AI won’t receive this link." : !placementMode && ProjectConnections.directGitHubSource(chat.draft) != nil ? "Send to check project access to GitHub" : "Send to review the links in Codex or Claude Code",systemImage:"link")
                        .font(.callout).foregroundStyle(OutpacePalette.teal)
                }
            }
            if chat.draft.utf8.count > ChatComposer.maxBytes {
                Text("Over 16,000 UTF-8 bytes. Attach a text file or shorten the message.").font(.caption).foregroundStyle(.orange)
            }
            if !matches.isEmpty { EngineeringMatches(prompts:matches,insert:insert) }
            CADPromptInput(text: $chat.draft, submit: submit, focusOnOpen:firstMessage || wide,
                           editor: promptEditor, hint: hint, accept: { acceptedSuggestion = $0 })
                .id([chat.history.project, chat.history.key.branch, chat.topic])
                .frame(height: ChatComposer.height(chat.draft, first:firstMessage))
                .background(.background, in: RoundedRectangle(cornerRadius: 6))
                .overlay(alignment: .topLeading) {
                    if let hint {
                        HStack(alignment:.top,spacing:6) {
                            Text(hint.text).font(.system(size:NSFont.systemFontSize))
                                .foregroundStyle(.secondary).lineLimit(3)
                                .frame(maxWidth:.infinity,alignment:.leading)
                                .allowsHitTesting(false)
                            Button { promptEditor.field?.acceptHint(hint) } label: {
                                Image(systemName:"arrow.right").font(.body.weight(.semibold))
                                    .frame(width:26,height:24)
                                    .background(.quaternary,in:RoundedRectangle(cornerRadius:6))
                                    .contentShape(Rectangle())
                            }.buttonStyle(.plain).foregroundStyle(.secondary)
                                .accessibilityIdentifier("accept-chat-suggestion")
                                .accessibilityLabel("Use suggestion")
                                .accessibilityHint("Insert editable text without sending. " + hint.text)
                                .help("Use suggestion (→). Edit before sending.\n" + hint.text)
                        }.padding(.horizontal,7).padding(.top,5)
                    } else if chat.draft.isEmpty {
                        Text(firstMessage ? "Describe your idea, attach a reference or type / for requests…" : chat.canSteer ? "Reply while Outpace works…" : queueing ? "Add a follow-up…" : placementMode ? "What should be easier to use or fix?" : "Message " + chat.history.titleForChat(chat.topic) + " or type / for requests…")
                            .foregroundStyle(.tertiary).padding(.horizontal, 7).padding(.top, 5)
                            .allowsHitTesting(false)
                    }
                }
                .overlay { RoundedRectangle(cornerRadius: 6).strokeBorder(.quaternary) }
            HStack {
                if placementMode {
                    Menu {
                        cadActions
                        handoffButton
                    } label: {
                        Label("Chat tools", systemImage:"plus.circle").labelStyle(.iconOnly)
                    }.fixedSize().help("Chat tools").disabled(chat.running)
                } else {
                    Menu {
                        cadActions
                        handoffButton
                        Button("Connect project files…") { projectSources=true }
                        Button("Attach document or image…") { pickingReference = true }
                        if let openAssembly {
                            Button("Open CAD as separate file…", action: openAssembly)
                        }
                        Button("Paste picture") { workflow.pastePicture() }
                        if let startMarkup { Button("Sketch…",action:startMarkup) }
                        if let inspectSTEP { Button("Inspect STEP openings…",action:inspectSTEP) }
                        if !firstMessage, let threadMenu { threadMenu }
                        else if firstMessage, chat.history.goalsForReview != nil {
                            Button(GoalArea.goals.rawValue) { goalArea = .goals }
                        }
                    } label: {
                        Label("Attachments and chat tools", systemImage: "plus.circle").labelStyle(.iconOnly)
                    }.fixedSize().help("Attachments and chat tools").disabled(chat.running || workflow.busy)
                }
                modelPicker
                Button { settings.toggle() } label: {
                    HStack(spacing:5) {
                        Image(systemName:"slider.horizontal.3")
                        if let reading = chat.allowance[provider.rawValue] {
                            ViewThatFits(in: .horizontal) {
                                Text(reading.shortLabel).fixedSize()
                                Text("Plan").fixedSize()
                                Color.clear.frame(width:0,height:0)
                            }.font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                }
                .help(chat.allowance[provider.rawValue]?.detail ?? "Chat settings")
                .accessibilityLabel("Chat settings")
                .accessibilityValue(chat.allowance[provider.rawValue]?.shortLabel ?? "")
                .buttonStyle(.plain)
                .popover(isPresented:$settings) { chatSettings }
                Spacer(minLength:0)
                if chat.canStop {
                    Button("Stop", systemImage: "stop.fill") { chat.stop() }
                }
                Button(!matches.isEmpty ? "Insert" : shortcut ?? (examples ? "Show examples" : chat.canSteer ? "Reply now" : queueing ? "Queue" : "Send"),
                       systemImage: !matches.isEmpty || shortcut != nil ? "return" : (queueing && !chat.canSteer ? "text.badge.plus" : "arrow.up"),
                       action: submit)
                    .accessibilityIdentifier(sendControlID)
                    .keyboardShortcut(.return, modifiers: .command)
                    .buttonStyle(.borderedProminent)
                    .disabled(matches.isEmpty && shortcut == nil && (!canSend || ((pendingTask != nil || chat.running) && !ChatHandoff.webHosts(chat.draft).isEmpty)))
                    .help(matches.first?.request ?? shortcut.map { $0 + ". Edit the draft to send a different request." } ??
                          (examples ? "Browse public projects. Your question stays on this Mac." :
                           "Send shares relevant chat, references and CAD context with " + provider.title + "."))
            }.controlSize(.small)
        }.padding(12)
            .onChange(of:chat.draft) { _,value in
                if acceptedSuggestion?.text != value { acceptedSuggestion = nil }
            }
            .onChange(of:suggestion) { _,value in
                if acceptedSuggestion != value { acceptedSuggestion = nil }
            }
    }
}


private struct DesignQuestionCard: View {
    let question: CADDesignQuestion
    var hideSuggestion=false
    @Binding var answer: CADQuestionAnswer
    let choose: () -> Void
    @FocusState private var customFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !hideSuggestion {choice(.suggested, question.suggestion, recommended: true)}
            if let alternative = question.alternative { choice(.alternative, alternative) }
            HStack(alignment: .top, spacing: 7) {
                selectionIcon(answer.choice == .custom).padding(.top, 3)
                TextField("Type your own answer", text: Binding(
                    get: { answer.custom },
                    set: { answer = CADQuestionAnswer(choice: .custom, custom: $0) }
                ), axis: .vertical)
                .lineLimit(2...6)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("Your answer for " + question.prompt)
                .focused($customFocused)
            }
            .padding(7)
            .background(answer.choice == .custom ? Color.accentColor.opacity(0.15) : .clear,
                        in: RoundedRectangle(cornerRadius: 5))
        }
        .onChange(of: customFocused) { _, focused in
            if focused { answer.choice = .custom }
        }
    }

    private func selectionIcon(_ selected: Bool) -> some View {
        Image(systemName: selected ? "largecircle.fill.circle" : "circle")
            .foregroundStyle(selected ? Color.accentColor : Color.secondary)
            .accessibilityHidden(true)
    }

    private func choice(_ value: CADQuestionAnswer.Choice, _ text: String, recommended: Bool = false) -> some View {
        let selected = answer.choice == value
        return Button {
            customFocused = false
            answer.choice = value
            choose()
        } label: {
            HStack(alignment: .top, spacing: 7) {
                selectionIcon(selected)
                VStack(alignment: .leading, spacing: 2) {
                    if recommended {
                        Text("Recommended").font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                    }
                    Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .padding(7)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(selected ? Color.accentColor.opacity(0.15) : .clear,
                        in: RoundedRectangle(cornerRadius: 5))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct OptionThumbnail: View {
    let item: ReviewItem
    @State private var image: NSImage?

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 6).fill(Color(red: 0.092, green: 0.136, blue: 0.17))
            if let image { Image(nsImage: image).resizable().scaledToFit() }
            else { Image(systemName: "cube").foregroundStyle(.secondary) }
        }.frame(height: 106).clipShape(RoundedRectangle(cornerRadius: 6))
        .task(id: item.id) {
            let imageData = await Task.detached(priority: .utility) { () -> Data? in
                guard let data = try? item.checkedViewer(),
                      let model = try? ReviewScene(data: data) else { return nil }
                model.setAssemblyColors(nil, muted:!item.isDaylight)
                let renderer = SCNRenderer(device: MTLCreateSystemDefaultDevice(), options: nil)
                renderer.scene = model.scene
                renderer.pointOfView = model.camera
                model.scene.background.contents = NSColor(srgbRed: 0.092, green: 0.136, blue: 0.17, alpha: 1)
                return renderer.snapshot(atTime: 0, with: CGSize(width: 436, height: 212),
                                         antialiasingMode: .multisampling2X).tiffRepresentation
            }.value
            if let imageData, !Task.isCancelled { image = NSImage(data: imageData) }
        }
    }
}


@MainActor private final class PromptEditor {
    weak var field: CADPromptTextView?
}

final class CADPromptTextView: NSTextView {
    var submit: (() -> Void)?
    var hint: ComposerSuggestion?
    var accept: ((ComposerSuggestion) -> Void)?

    func acceptHint(_ suggestion: ComposerSuggestion) {
        guard hint == suggestion, string.isEmpty, !hasMarkedText(), isEditable,
              let window, window.makeFirstResponder(self) else { return }
        insertText(suggestion.text, replacementRange: NSRange(location:0, length:0))
        if string == suggestion.text { accept?(suggestion) }
    }

    override func didChangeText() {
        super.didChangeText()
        revealCaret()
    }

    func revealCaret() {
        if let textContainer { layoutManager?.ensureLayout(for: textContainer) }
        scrollRangeToVisible(selectedRange())
    }

    override func keyDown(with event: NSEvent) {
        if event.keyCode == 124, !event.isARepeat, let hint, string.isEmpty, !hasMarkedText(),
           event.modifierFlags.intersection([.command,.control,.option,.shift]).isEmpty {
            acceptHint(hint)
            return
        }
        guard (event.keyCode == 36 || event.keyCode == 76), !hasMarkedText() else {
            super.keyDown(with: event)
            return
        }
        if event.modifierFlags.contains(.shift) {
            insertNewline(nil)
        } else {
            submit?()
        }
    }
}

private struct CADPromptInput: NSViewRepresentable {
    @Binding var text: String
    let submit: () -> Void
    var focusOnOpen=false
    let editor: PromptEditor
    let hint: ComposerSuggestion?
    let accept: (ComposerSuggestion) -> Void

    final class Coordinator: NSObject, NSTextViewDelegate {
        var text: Binding<String>

        init(text: Binding<String>) { self.text = text }

        func textDidChange(_ notification: Notification) {
            if let view = notification.object as? NSTextView { text.wrappedValue = view.string }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(text: $text) }

    func makeNSView(context: Context) -> NSScrollView {
        let unbounded = CGFloat.greatestFiniteMagnitude
        let container = NSTextContainer(size: NSSize(width: 1, height: unbounded))
        container.widthTracksTextView = true
        container.heightTracksTextView = false
        let layout = NSLayoutManager()
        layout.addTextContainer(container)
        let store = NSTextStorage()
        store.addLayoutManager(layout)
        let field = CADPromptTextView(frame: NSRect(x: 0, y: 0, width: 1, height: 60), textContainer: container)
        field.delegate = context.coordinator
        field.isRichText = false
        // Keep links and literal paths stable while the access check is pending.
        field.isAutomaticQuoteSubstitutionEnabled = false
        field.isAutomaticDashSubstitutionEnabled = false
        field.isAutomaticTextReplacementEnabled = false
        field.allowsUndo = true
        field.drawsBackground = false
        field.font = .systemFont(ofSize: NSFont.systemFontSize)
        field.textContainerInset = NSSize(width: 2, height: 5)
        field.minSize = .zero
        field.maxSize = NSSize(width: unbounded, height: unbounded)
        field.isVerticallyResizable = true
        field.isHorizontallyResizable = false
        field.autoresizingMask = [.width]
        field.setAccessibilityLabel("Describe a part or a change")
        field.setAccessibilityIdentifier("cad-chat-input")
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.drawsBackground = false
        scroll.documentView = field
        if focusOnOpen {
            DispatchQueue.main.async { [weak field] in
                guard let field,let window=field.window,!field.isHiddenOrHasHiddenAncestor else {return}
                window.makeFirstResponder(field)
            }
        }
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.text = $text
        guard let field = scroll.documentView as? CADPromptTextView else { return }
        editor.field = field
        field.hint = hint
        field.accept = accept
        field.setAccessibilityPlaceholderValue(hint?.text)
        field.submit = submit
        if field.string != text {
            field.string = text
            field.setSelectedRange(NSRange(location: (text as NSString).length, length: 0))
            field.revealCaret()
        }
    }
}

private extension DaylightExample {
    static func openCheckpoint(_ checkpoint:String, ceiling:Int) {
        let folder = AppPaths.workspace.appendingPathComponent("v2").appendingPathComponent(checkpoint)
        do {
            guard checkpoint.range(of:"^[0-9a-f]{32}$",options:.regularExpression) != nil,
                  let item = ReviewItem.load(folder:folder,sample:false),
                  (0...100).contains(ceiling) else { throw CocoaError(.fileReadCorruptFile) }
            let mesh = try item.checkedViewer()
            let kit = try item.checkedFile(folder.appendingPathComponent("daylight-kit.zip"))
            show(checkpoint:checkpoint, ceiling:ceiling, mesh:mesh, kit:kit)
        } catch {
            NSAlert(error:error).runModal()
            return
        }
    }
}

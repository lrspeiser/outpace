import SwiftUI

/// Read-only evidence. No generated URL, command or workspace path participates in routing.
struct WorkResult: Codable, Equatable {
    struct Field: Codable, Equatable {
        let label, value: String
        init(_ label:String, _ value:String) { self.label = label; self.value = value }
    }
    var tool = "workspace"
    var topic = "inline"
    let title, summary: String
    var fields: [Field] = []
    var limited = false
    var component = false
    var bed: BedResult?
    var occurrence: String?
    var quantity: Int?
    var bedMode: String?
    var inspector: String?
    var comparison: ViewerComparisonReport?
    var reviewRun:String?
    var auditRun:String?
    var motionRun:String?
    var simulationRun:String?
    var simulationAction:String?
    var interactiveStudy:String?
    var wiringRun: String?
    var wiringSource: String?
    var placementRevision: Int?
    struct PlacementMove: Codable, Equatable {
        let thread, sha, target: String
        let revision: Int
        let delta: [Double]
    }
    var placementMove: PlacementMove?
    struct PlacementPair: Codable, Equatable {
        let thread, sha, moving, fixed: String
        let revision: Int
    }
    var placementPair: PlacementPair?
    struct Conductor: Codable, Equatable {
        let name, start, end, status: String
        let flagged: Bool
    }
    var schematic: [Conductor]?
    var routes: [SensorDiagram.Link]?

    static func receive(_ event: JSONObject, history: CADChatHistory, origin: String,
                        run: String?) -> CADChatMessage? {
        guard let turn = history.turn, event["turn"] as? String == turn,
              event["project"] as? String == history.project, event["branch"] as? String == history.key.branch,
              let payload = event["result"] as? JSONObject,
              let data = try? JSONSerialization.data(withJSONObject:payload), data.count <= 256_000,
              let work = try? JSONDecoder().decode(Self.self,from:data),
              !work.title.isEmpty, work.title.count <= 80, work.summary.count <= 220,
              (1...100).contains(work.fields.count), work.fields.allSatisfy({$0.label.count <= 140 && $0.value.count <= 480}),
              work.topic == "inline" || WorkspacePanel.threads.contains(where:{$0.id == work.topic}),
              !history.messages.contains(where:{$0.workTurn == turn && $0.work == work && $0.cadRun == run})
        else { return nil }
        let topic = work.topic == "inline" ? origin : work.topic
        return CADChatMessage(role:"assistant",text:work.title + "\n" + work.summary,
                              cadRun:run,topic:topic,postedFrom:origin == topic ? nil : origin,work:work,workTurn:turn)
    }

    static func posted(_ message:CADChatMessage) -> Self {
        Self(title:message.resultTitle ?? WorkspacePanel.topic(message.topicID).threadTitle,summary:message.text)
    }

    var copyText:String {
        let schedule = (schematic ?? []).map { "\($0.start) → \($0.end) · \($0.name) · \($0.status)" }
        return ([title,summary] + schedule + fields.map { $0.label + "\n" + $0.value } + (limited ? ["Excerpt"] : []))
            .joined(separator:"\n\n")
    }
}

/// A saved view is scoped to one file. Opening it never reruns or applies work.
struct ResultLink: Identifiable {
    let id: String
    let panel: WorkspacePanel
    let run: String?
    var result: WorkResult
    var revision: String? = nil
    var layout: PlateLayout? = nil

    var checks=[WorkResult]()
    init(_ message:CADChatMessage,batch:ReviewBatch?=nil) {
        if let batch,batch.id==message.id,batch.messages.count>1 {checks=batch.results}
        id = "chat-" + message.id
        panel = .topic(message.topicID)
        run = message.cadRun
        result = message.work ?? .posted(message)
    }
    init(_ event:WorkflowActivityRow) {
        id = event.id
        panel = event.topic
        run = event.run
        result = event.work ?? WorkResult(title:panel.threadTitle,summary:event.text)
        revision = event.revision
        layout = event.layout
    }

    var cad:Bool { result.tool == "cad" }
    func button(_ version:String?) -> String {
        let tag = version.map { $0 + " " } ?? ""
        if result.schematic != nil { return "View schematic and motion" }
        if result.wiringRun != nil { return "Review cable paths & mounts" }
        if result.tool == "placement_wiring" { return "Review electrical findings" }
        if cad { return "View " + tag + "CAD" }
        if result.comparison != nil { return "Compare CAD" }
        if let inspector = result.inspector { return "Show " + tag + inspector }
        if result.bed != nil { return "View sliced bed" }
        if let quantity = result.quantity { return "View costs · " + quantity.formatted() + " ×" }
        if result.tool == "exports" { return "View " + tag + "exports" }
        if result.tool=="assembly_verify" {return "Review assembly fit"}
        if result.tool=="check_environment" {return "Review contacts"}
        if result.tool=="drawing_inspect" {return "Review dimensions"}
        if result.tool=="feature_plan" {return "Inspect modeling steps"}
        if result.tool=="inspect_design_goals" {return "Inspect test evidence"}
        if !result.fields.isEmpty {return "Review " + result.title.lowercased()}
        return "Open in " + panel.threadTitle
    }
}

struct ResultPage: View {
    let link: ResultLink
    let version: String?
    let unavailable: Bool
    let visit: () -> Void
    let close: () -> Void
    @State private var check:Int?
    @State private var query=""
    @State private var expanded=false
    private var data:WorkResult {
        if let check, link.checks.indices.contains(check) {return link.checks[check]}
        return link.result
    }
    private var compare:some View {
        VStack(alignment:.leading,spacing:8) {
            ReviewHint("Select a check to inspect its evidence below. The newest is first. Each check can cover a different part or position.")
            ScrollView {
                LazyVStack(alignment:.leading,spacing:4) {
                    ForEach(link.checks.indices.reversed(),id:\.self) { i in
                        let result=link.checks[i]
                        let active=(check ?? link.checks.count-1)==i
                        Button {
                            check=i;query="";expanded=false
                        } label: {
                            HStack(alignment:.top) {
                                Image(systemName:active ? "checkmark.circle.fill":"circle")
                                Text("\(i+1) · " + result.takeaway).fixedSize(horizontal:false,vertical:true)
                                Spacer()
                            }.padding(7).contentShape(Rectangle())
                                .foregroundStyle(active ? OutpacePalette.teal:Color.primary)
                                .background(Color.teal.opacity(active ? 0.15:0),in:RoundedRectangle(cornerRadius:6))
                        }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected:[])
                    }
                }
            }.frame(maxHeight:170)
        }
    }

    private func resultFields(_ fields:[WorkResult.Field]) -> some View {
        ForEach(fields.indices,id:\.self) { i in
            let field=fields[i]
            Divider()
            VStack(alignment:.leading,spacing:4) {
                Text(field.label).font(.callout.weight(.semibold)).foregroundStyle(OutpacePalette.teal)
                Text(field.value).fixedSize(horizontal:false,vertical:true)
            }
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:0) {
            HStack {
                Label(link.panel.threadTitle,systemImage:link.panel.icon).font(.headline).foregroundStyle(OutpacePalette.teal)
                if let version { Text(version).foregroundStyle(.secondary) }
                Spacer()
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(data.copyText,forType:.string)
                } label: { Image(systemName:"doc.on.doc") }.help("Copy full result")
                Button(action:close) { Image(systemName:"xmark") }.help("Close result")
            }.padding()
            Divider()
            ScrollView {
                LazyVStack(alignment:.leading,spacing:14) {
                    if data.title != link.panel.threadTitle {
                        Text(data.title).font(.title2.bold())
                    }
                    if !link.checks.isEmpty {compare}
                    if data.tool == "workspace" {
                        ResultText(text:data.summary).font(.system(size:14))
                    } else {
                        Text(data.takeaway).font(.body).fixedSize(horizontal:false,vertical:true)
                    }
                    ReviewHint(data.guidance(link.panel))
                    if let id = data.auditRun {
                        AuditPoseView(audit:id).id(id)
                    }
                    if let run = data.reviewRun, run.range(of:"^[0-9a-f]{32}$",options:.regularExpression) != nil {
                        Button("Show review ZIP in Finder") {
                            let file = AppPaths.workspace.appendingPathComponent("v2/"+run+"/review.zip")
                            NSWorkspace.shared.activateFileViewerSelecting([file])
                        }
                    }
                    if let wires = data.schematic, !wires.isEmpty {
                        WiringDiagram(wires:wires)
                    }
                    if let layout = link.layout,
                       layout.paths.values.allSatisfy({ $0.allSatisfy { $0.allSatisfy { $0.count == 2 } } }) {
                        PlateDrawing(parts:layout.parts,paths:layout.paths,area:layout.area,proposed:true)
                    }
                    if let bed = data.bed {
                        PlateDrawing(parts:bed.parts,paths:bed.paths,area:bed.area)
                    }
                    if unavailable {
                        Label("Saved result only. The original view is unavailable.",systemImage:"clock")
                            .foregroundStyle(.secondary)
                    }
                    if data.limited { ReviewHint("Only part of the result was saved here. Ask in chat for any missing measurement.") }
                    let fields=data.fields.filter { $0.value != data.takeaway && !$0.value.isEmpty }
                    if fields.count>4 {
                        let priority=fields.filter { ["Scope","Access · Scope","Contact count","Overlap count","Issues","Flags","Warnings","Access · Status","Assembly check · Status","Partial","Usage · Occurrences","Usage · Features"].contains($0.label) && $0.value != "None" }
                        if !expanded {resultFields(Array(priority.prefix(4)))}
                        DisclosureGroup(data.evidenceTitle,isExpanded:$expanded) {
                            VStack(alignment:.leading,spacing:9) {
                                if fields.count>8 {
                                    TextField("Find a part, measurement or value",text:$query)
                                        .textFieldStyle(.roundedBorder).accessibilityIdentifier("search-evidence")
                                }
                                let matches=fields.filter{query.isEmpty || $0.label.localizedCaseInsensitiveContains(query) || $0.value.localizedCaseInsensitiveContains(query)}
                                if !query.isEmpty {
                                    Text("\(matches.count) matches in this result").font(.caption)
                                    Button("Clear search"){query=""}
                                }
                                resultFields(matches)
                            }.padding(.top,6)
                        }
                    } else { resultFields(fields) }
                }.frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled).padding(22)
            }
            Divider()
            HStack {
                if data.wiringRun != nil {
                    Button("Open routed CAD", action:visit)
                        .buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("open-routed-cad")
                } else if !unavailable && data.tool != "placement_wiring" {
                    Button(link.panel.toolTitle,action:visit)
                        .accessibilityIdentifier("result-tools")
                }
                Spacer()
                Button("Close result",action:close)
            }.padding()
        }.frame(minWidth:320,maxWidth:.infinity,maxHeight:.infinity)
            .background(OutpacePalette.surface).accessibilityIdentifier("saved-work-result")
    }
}

/// Format only presentation markup. Tool values remain literal and reports
/// cannot launch apps or dispatch commands into the viewer.
struct ResultText: View {
    let text:String
    private var blocks:[String] { text.components(separatedBy:"\n\n").filter { !$0.isEmpty } }
    private func line(_ value:String) -> Text {
        let plain = value.replacingOccurrences(of:#"(?m)^#{1,5}\s+"#,with:"",options:.regularExpression)
        guard var formatted = try? AttributedString(markdown:plain,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))
        else { return Text(verbatim:plain) }
        formatted.link = nil
        return Text(formatted)
    }
    private func table(_ value:String) -> [[String]]? {
        let lines = value.split(separator:"\n")
        guard lines.count > 2, lines.count <= 80, lines[1].contains("---"),
              lines[1].allSatisfy({"|:- ".contains($0)}) else { return nil }
        let rows = lines.map { row in
            row.trimmingCharacters(in:CharacterSet(charactersIn:"| "))
                .components(separatedBy:"|").map{$0.trimmingCharacters(in:.whitespaces)}
        }
        guard let first = rows.first, (2...5).contains(first.count),
              rows.allSatisfy({ $0.count == first.count }) else { return nil }
        return [first] + Array(rows.dropFirst(2))
    }
    var body: some View {
        let items = blocks
        ForEach(items.indices,id:\.self) { index in
            if let rows = table(items[index]) {
                Grid(alignment:.leading,horizontalSpacing:16,verticalSpacing:10) {
                    ForEach(rows.indices,id:\.self) { row in
                        GridRow {
                            ForEach(rows[row].indices,id:\.self) { column in
                                line(rows[row][column]).fontWeight(row == 0 ? .semibold : .regular)
                                    .monospacedDigit().fixedSize(horizontal:false,vertical:true)
                            }
                        }
                        Divider()
                    }
                }.padding(12).background(Color.teal.opacity(0.08),in:RoundedRectangle(cornerRadius:9))
            } else {
                line(items[index]).lineSpacing(4).fixedSize(horizontal:false,vertical:true)
            }
        }
    }
}

/// Read-only, terminal-to-terminal view. No renderer content comes from chat HTML.
struct WiringDiagram: View {
    let wires: [WorkResult.Conductor]
    @State private var flagged = false
    @State private var filter = ""
    private var rows: [WorkResult.Conductor] {
        wires.filter { wire in
            (!flagged || wire.flagged) && (filter.isEmpty ||
                [wire.name,wire.start,wire.end,wire.status].contains { $0.localizedCaseInsensitiveContains(filter) })
        }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Pin schematic · review only").font(.headline)
            Text("A line shows intended connectivity. A ? marks an inferred terminal. Verify the mapping before assembly.")
                .foregroundStyle(.secondary).font(.callout)
            TextField("Find a pin, wire or device", text:$filter)
            Toggle("Only flagged wires",isOn:$flagged)
            let shown = rows
            Text("\(shown.count) of \(wires.count) conductors").font(.caption)
            ForEach(shown.indices,id:\.self) { i in
                let wire = shown[i]
                VStack(spacing:5) {
                    Text(wire.name).font(.caption.bold())
                    HStack(spacing:3) {
                        Text(wire.start).frame(maxWidth:.infinity,alignment:.trailing)
                        Image(systemName:"circle.fill")
                        Rectangle().frame(minWidth:12,maxWidth:52,maxHeight:2)
                        Image(systemName:"circle.fill")
                        Text(wire.end).frame(maxWidth:.infinity,alignment:.leading)
                    }.font(.system(size:11,design:.monospaced))
                        .foregroundStyle(OutpacePalette.teal)
                    Text(wire.status).font(.caption)
                        .foregroundStyle(wire.flagged ? Color.orange : Color.secondary)
                }.fixedSize(horizontal:false,vertical:true)
                Divider()
            }
        }.padding(12).background(.primary.opacity(0.04),in:RoundedRectangle(cornerRadius:12))
            .accessibilityIdentifier("pin-schematic")
    }
}

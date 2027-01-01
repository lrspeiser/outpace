import SwiftUI

/// Only conversations with actual work belong in Projects. Visiting a tool or
/// reading a badge does not create or delete a conversation.
struct ProjectThreads: Equatable {
    var topics: [WorkspacePanel] = []
    var labels: [WorkspacePanel:String] = [:]
    var hasFiles = false
    var custom:[ProjectConversation]=[]

    init() {}
    init(_ history:CADChatHistory) {
        custom = history.conversations
        let messages = history.messages.filter { !["revision_read","manufacturing_parts"].contains($0.work?.tool ?? "") }
        topics = WorkspacePanel.recent(messages:messages,activity:[])
        hasFiles = history.messages.contains { $0.manufacturing != nil }
        for message in history.messages {
            let topic = WorkspacePanel.topic(message.topicID)
            if let name = Self.title(message.threadTitle, for:topic), labels[topic] == nil,
               !custom.contains(where:{$0.name.caseInsensitiveCompare(name) == .orderedSame}) { labels[topic] = name }
        }
        for topic in WorkspacePanel.threads.dropFirst() where !history.draft(in:topic.id).isEmpty { include(topic) }
        if history.operatingReview != nil { include(.environment) }
        if history.messages.contains(where:\.isComparison) || history.flowStudies?.isEmpty == false { include(.options) }
    }

    mutating func include(_ topic:WorkspacePanel) {
        if topic != .design && topic != .files && !topics.contains(topic) { topics.append(topic) }
    }

    mutating func include(_ activity:[WorkflowActivityRow]) {
        hasFiles = hasFiles || activity.contains { $0.manufacturing != nil }
        // The activity feed also tracks every autosave, STEP export and
        // background check. Keep these in Results.
        let authored=activity.filter { $0.kind == "agent" || $0.manufacturing != nil }
        for topic in WorkspacePanel.recent(messages:[],activity:authored) { include(topic) }
    }

    static func title(_ raw:String?, for topic:WorkspacePanel) -> String? {
        guard let raw, ![.design,.files,.environment,.purchasing,.electrical,.parts].contains(topic) else {return nil}
        let name=raw.split(whereSeparator:\.isWhitespace).joined(separator:" ")
        guard (2...40).contains(name.count), !name.contains("://"),
              name.unicodeScalars.allSatisfy({!CharacterSet.controlCharacters.contains($0)}),
              !WorkspacePanel.allCases.contains(where:{$0 != topic && $0.threadTitle.caseInsensitiveCompare(name) == .orderedSame}),
              !["Projects","All messages","Generated files","Trash"].contains(where:{$0.caseInsensitiveCompare(name) == .orderedSame}) else {return nil}
        return name
    }
}

extension CADChatHistory {
    func threadName(_ panel:WorkspacePanel) -> String {
        guard let title=ProjectThreads.title(messages.first { $0.topicID == panel.id && $0.threadTitle != nil }?.threadTitle, for:panel),
              !conversations.contains(where:{$0.name.caseInsensitiveCompare(title) == .orderedSame}) else {return panel.threadTitle}
        return title
    }

    // A chat should have a recognizable name before the first CAD version exists.
    var projectName:String {
        if let title, !title.isEmpty {return title}
        guard draftProject != nil, let first=messages.first(where:{$0.role == "user"}) else {
            return draftProject == nil ? displayName : "New Project"
        }
        let text=first.text.trimmingCharacters(in:.whitespacesAndNewlines)
            .replacingOccurrences(of:#"(?i)^(?:(?:i (?:want|need|would like) to|let['’]s|please|help me|can (?:you|we))\s+)?(?:design|make|build|create|model)\s+(?:(?:a|an|the)\s+)?"#,with:"",options:.regularExpression)
        let start=text.prefix { !".!?\n".contains($0) }.prefix(58)
        guard !start.isEmpty else {return "New Project"}
        return start.prefix(1).uppercased()+start.dropFirst()+(start.count == 58 ? "…" : "")
    }
}

/// The existing project ID (including branch) owns each chat. A missing parent,
/// including one in Trash, must never hide a surviving prototype.
struct ProjectNode: Identifiable {
    let entry:LibraryEntry
    var ancestors:[String]
    let kind:DesignLink.Kind?
    var id:String { entry.id }
    var updated: TimeInterval = 0
    var dateLabel: String { label(at: Date()) }

    func label(at now:Date) -> String {
        guard updated > 0, updated.isFinite else { return "Date unavailable" }
        let date = Date(timeIntervalSince1970:updated)
        let calendar = Calendar.current
        let day:String
        if calendar.isDate(date,inSameDayAs:now) { day = "Today" }
        else if let yesterday = calendar.date(byAdding:.day,value:-1,to:now),
                calendar.isDate(date,inSameDayAs:yesterday) { day = "Yesterday" }
        else if calendar.isDate(date,equalTo:now,toGranularity:.year) {
            day = date.formatted(.dateTime.month(.abbreviated).day())
        } else { day = date.formatted(date:.abbreviated,time:.omitted) }
        return day + " · " + date.formatted(date:.omitted,time:.shortened)
    }

    struct Groups {
        let visible:[ProjectNode]
        let copies:[String:[ProjectNode]]
        init(_ nodes:[ProjectNode]) {
            let ids = Set(nodes.map(\.id))
            var main = [ProjectNode](), saved = [String:[ProjectNode]]()
            for node in nodes {
                if let copy = node.entry.savedCopy, ids.contains(copy.owner) {
                    saved[copy.owner,default:[]].append(node)
                } else { main.append(node) }
            }
            visible = main
            copies = saved
        }
    }

    static func tree(_ entries:[LibraryEntry], projects:[CADChatProject], activity:[String:TimeInterval] = [:],
                     order:[String:Int] = [:]) -> [Self] {
        let visible=Set(entries.map(\.id))
        var parent=[String:String](), kinds=[String:DesignLink.Kind]()
        for project in projects {
            guard let link=project.link else {continue}
            let id=LibraryEntry.design(project.id), owner=LibraryEntry.design(link.parent)
            kinds[id]=link.kind
            if visible.contains(owner) && owner != id { parent[id]=owner }
        }
        // Rank whole families by their latest work, retaining parents above children.
        var dates = activity
        for project in projects {
            let id = LibraryEntry.design(project.id)
            // Installing a preview on a second Mac gives its manifest a new file date.
            // A received conversation carries the actual send times across devices.
            if project.received && project.updated > 0 { dates[id] = project.updated }
            else { dates[id] = max(dates[id] ?? 0, project.updated) }
        }
        for entry in entries {
            var id = entry.id, visited = Set<String>()
            let date = dates[id] ?? 0
            while let next = parent[id], visited.insert(next).inserted {
                dates[next] = max(dates[next] ?? 0, date)
                id = next
            }
        }
        let ordered = entries.sorted {
            // Keep click targets steady as simultaneous replies update the dates.
            // A newly created project can still enter at the top.
            let left = order[$0.id] ?? -1, right = order[$1.id] ?? -1
            if left != right { return left < right }
            let a = dates[$0.id] ?? 0, b = dates[$1.id] ?? 0
            return a == b ? $0.id < $1.id : a > b
        }
        let children=Dictionary(grouping:ordered,by:{parent[$0.id]})
        var rows=[Self](), seen=Set<String>()
        for root in (children[nil] ?? [])+ordered where !seen.contains(root.id) {
            var stack=[(root,[String]())]
            while let (row,prior)=stack.popLast() {
                guard seen.insert(row.id).inserted else {continue}
                rows.append(Self(entry:row,ancestors:prior,kind:kinds[row.id], updated:dates[row.id] ?? 0))
                for child in (children[row.id] ?? []).reversed() {stack.append((child,prior+[row.id]))}
            }
        }
        return rows
    }
}

struct WorkspaceRail: View {
    static let chatBackground = Color(red:0.067,green:0.134,blue:0.153)
    @ObservedObject var workspace:OutpaceWorkspace
    @ObservedObject var chat:CADChatState
    @ObservedObject var stepChat:CADChatState
    let snapshot:FileSnapshot
    let conflicts:[String:String]
    let reviewConflict:(LibraryEntry)->Void
    @State private var expandedCopies = Set<String>()
    let activity:[WorkflowActivityRow]
    var cadDates: [String:TimeInterval] = [:]
    var previews: [String:ProjectPreview] = [:]
    let environment:Bool
    let hasComponents:Bool
    let hasOptions:Bool
    let canChange:Bool
    let canBrowse:Bool
    let open:(LibraryEntry,WorkspacePanel,Bool,String?)->Void
    let remove:(LibraryEntry)->Void
    let add:()->Void
    @Binding var expanded:Bool
    @State private var naming:String?
    @State private var newTitle=""
    @FocusState private var nameFocused:Bool

    private var nameEditor:some View {
        let valid=current.history.canNameChat(newTitle)
        func create() {
            guard naming == snapshot.active, valid, let id=current.addConversation(newTitle) else {return}
            naming=nil
            workspace.navigate(.design,customID:id)
        }
        return VStack(alignment:.leading,spacing:5) {
            HStack(spacing:4) {
                TextField("Chat name",text:$newTitle).focused($nameFocused)
                    .textFieldStyle(.roundedBorder).onSubmit(create)
                    .onExitCommand {naming=nil}
                    .accessibilityIdentifier("chat-name")
                Button(action:create) { Image(systemName:"checkmark.circle.fill").font(.title3) }
                    .buttonStyle(.plain).foregroundStyle(OutpacePalette.teal).disabled(!valid)
                    .accessibilityLabel("Create chat")
                Button {naming=nil} label:{Image(systemName:"xmark")}.buttonStyle(.plain)
                    .accessibilityLabel("Cancel")
            }
            if !newTitle.isEmpty && !valid {
                Text("Choose a unique name up to 64 characters.").font(.caption)
            }
        }.padding(.leading,23).padding(.trailing,9).padding(.vertical,4)
            .onAppear { DispatchQueue.main.async {nameFocused=true} }
    }
    @State private var revealed=Set<String>()
    @State private var jobOrder=[String:Int]()

    private var current:CADChatState { workspace.page == .assembly ? stepChat : chat }

    private func sections(_ row:LibraryEntry, saved:ProjectThreads?) -> ProjectThreads {
        guard row.id == snapshot.active else {return saved ?? ProjectThreads()}
        var threads=ProjectThreads(current.history)
        threads.include(activity)
        if environment {threads.include(.environment)}
        if hasComponents {threads.include(.parts)}
        if hasOptions {threads.include(.options)}
        for section in WorkspacePanel.threads.dropFirst() where current.hasDraft(in:section) ||
            (current.running && current.turnTopic == section.id) {threads.include(section)}
        return threads
    }

    private func thread(_ row:LibraryEntry, _ topic:WorkspacePanel, _ title:String, files:Bool=false, customID:String?=nil) -> some View {
        let id=customID ?? topic.id
        let here=row.id == snapshot.active
        let selected=here && (workspace.partsList ? topic == .parts : files ? workspace.chatView == .files :
            workspace.chatView == .topic && current.topic == id && (workspace.panel == topic || workspace.panel == nil && topic == .design))
        let count=here && !files ? workspace.unread[id] ?? 0 : 0
        return Button { open(row,topic,files,customID) } label: {
            HStack(spacing:8) {
                Image(systemName:files ? "arrow.down.doc" : topic == .design ? "bubble.left" : topic.icon)
                    .foregroundStyle(selected ? OutpacePalette.teal : Color.secondary).frame(width:15)
                Text(title).font(.system(size:13,weight:selected ? .semibold : .regular))
                    .multilineTextAlignment(.leading).lineLimit(2)
                Spacer(minLength:0)
                if here && !files && current.running && current.turnTopic == id {
                    ProgressView().controlSize(.mini)
                } else if here && !files && !selected && !current.history.draft(in:id).isEmpty {
                    Image(systemName:"pencil").help("Unsent draft")
                } else if count > 0 {
                    Text((count > 99 ? "99+" : count.formatted()) + " new").font(.caption.bold())
                        .foregroundStyle(OutpacePalette.teal).fixedSize()
                        .accessibilityLabel("\(count) unread updates")
                }
            }.padding(.leading,11).padding(.trailing,9).frame(maxWidth:.infinity,minHeight:33,alignment:.leading)
                .foregroundStyle(selected ? OutpacePalette.teal : Color.primary)
                .background {
                    if selected {
                        UnevenRoundedRectangle(topLeadingRadius:8,bottomLeadingRadius:8).fill(Self.chatBackground)
                            .overlay(alignment:.leading) { Capsule().fill(OutpacePalette.teal).frame(width:3,height:19) }
                    }
                }.contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(!here && !canBrowse)
            .accessibilityIdentifier((here ? "" : row.id+"/") + (files ? "generated-files" : "panel-"+id))
            .accessibilityAddTraits(selected ? .isSelected : [])
            .help(count>0 ? "Go to the highlighted updates in " + title : title+" · "+row.title)
    }

    private func job(_ row:LibraryEntry) -> CADChatState.ProjectUpdate? {
        switch row.kind {
        case .design: return chat.projectUpdate(row.id, identify:LibraryEntry.design)
        case .step: return stepChat.projectUpdate(row.id, identify:LibraryEntry.board)
        case .review: return nil
        }
    }

    private func project(_ node:ProjectNode, saved:ProjectThreads?, duplicate:Bool, copyTitle:String? = nil) -> some View {
        let row=node.entry
        let active=row.id == snapshot.active
        let shown = revealed.contains(row.id)
        let topics=sections(row,saved:saved)
        let update=job(row)
        let status=update?.status
        return VStack(alignment:.leading,spacing:1) {
            HStack(spacing:7) {
                let name=copyTitle ?? row.title
                let icon=row.savedCopy != nil ? "doc.on.doc" :
                    node.kind?.icon ?? (row.kind == .step ? "cube" : row.kind == .review ? "eye" : "folder")
                let picture=ProjectPicture(input:previews[row.id],icon:icon,active:active)
                if row.kind == .review {
                    Button { open(row,.design,false,nil) } label: { picture }
                        .buttonStyle(.plain).disabled(!active && !canChange).accessibilityLabel("Open "+name)
                } else {
                    Button {
                        withAnimation(.easeInOut(duration:0.16)) {
                            if shown {
                                revealed.remove(row.id)
                                if naming == row.id {naming=nil}
                            } else {revealed.insert(row.id)}
                        }
                    } label:{
                        HStack(spacing:3) {
                            Image(systemName:"chevron.right").font(.caption.bold()).rotationEffect(.degrees(shown ? 90 : 0))
                                .foregroundStyle(.secondary).frame(width:12)
                            picture
                        }.contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityLabel((shown ? "Collapse " : "Expand ")+name)
                        .accessibilityValue(shown ? "Expanded":"Collapsed")
                        .accessibilityIdentifier("expand/"+row.id)
                        .help((shown ? "Hide chats in " : "Show chats in ")+name)
                }
                Button {
                    let topic=update?.topic
                    let custom=topic.flatMap { ProjectConversation.validID($0) ? $0 : nil }
                    open(row, .topic(topic), false, custom)
                } label:{
                    HStack(spacing:4) {
                        VStack(alignment:.leading,spacing:2) {
                            Text(name).font(.system(size:13,weight:.semibold)).foregroundStyle(active ? OutpacePalette.teal : Color.primary).lineLimit(2)
                                .truncationMode(.middle).multilineTextAlignment(.leading)
                            if let status {
                                Text(status.rawValue).font(.caption.bold())
                                    .foregroundStyle(status == .attention ? Color.orange : OutpacePalette.teal)
                            } else {
                                Text(node.dateLabel).font(.caption).foregroundStyle(.secondary)
                                    .lineLimit(2).multilineTextAlignment(.leading).fixedSize(horizontal:false,vertical:true)
                                    .accessibilityLabel("Last updated " + node.dateLabel)
                            }
                            if conflicts.values.contains(row.id) {
                                Text("For review").font(.caption.bold()).foregroundStyle(.orange)
                            } else if duplicate && copyTitle == nil {
                                Text(row.detail).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                            }
                        }
                    }.frame(maxWidth:.infinity,minHeight:32,alignment:.leading).contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityIdentifier("file/"+row.id)
                    .help(row.title+"\n"+row.detail+(node.updated > 0 ? "\nUpdated " + Date(timeIntervalSince1970:node.updated).formatted() : "")).disabled(!active && !(row.kind == .review ? canChange : canBrowse))
                if status == .working && (!active || !shown) {
                    ProgressView().controlSize(.mini).accessibilityLabel("Working")
                } else if active && !shown && workspace.unread.values.contains(where:{$0>0}) {
                    Circle().fill(OutpacePalette.teal).frame(width:7,height:7)
                        .accessibilityLabel("Unread updates").help("Expand to see updated chats")
                } else if active && shown && row.kind != .review {
                    Button {
                        newTitle=""
                        naming=row.id
                    } label:{
                        Image(systemName:"plus.bubble").frame(width:26,height:28).contentShape(Rectangle())
                    }.buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
                        .accessibilityLabel("New chat in "+row.title).help("New chat in this project")
                        .accessibilityIdentifier("add-project-chat")
                }
            }.padding(.horizontal,6).padding(.vertical,4)
                .background(RoundedRectangle(cornerRadius:10).fill(active ? Self.chatBackground : Color.clear))
                .contentShape(Rectangle())
                .contextMenu {
                    if active && row.kind == .design {
                        Button("Add subsystem or version…",action:add).disabled(!canChange)
                        Divider()
                    }
                    Button("Move to Trash…",role:.destructive) { remove(row) }.disabled(!snapshot.ready)
                        .accessibilityIdentifier("delete/"+row.id)
                }
            if active && naming == row.id && shown { nameEditor }
            if shown && row.kind != .review {
                VStack(alignment:.leading,spacing:1) {
                    thread(row,.design,"Design")
                    let partsLink = active ? hasComponents : row.kind == .step || cadDates[row.id] != nil
                    if partsLink { thread(row,.parts,"Parts & cost") }
                    ForEach(topics.custom) { item in
                        thread(row,.design,item.name,customID:item.id)
                    }
                    ForEach(topics.topics.filter{!partsLink || $0 != .parts}) { panel in
                        thread(row,panel,topics.labels[panel] ?? panel.threadTitle)
                    }
                    if topics.hasFiles && row.kind == .design { thread(row,.make,"Generated files",files:true) }
                }.padding(.leading,26)
                    .overlay(alignment:.leading) { Rectangle().fill(.white.opacity(0.1)).frame(width:1).padding(.leading,14) }
            }
        }.padding(.leading,4+CGFloat(min(3,node.ancestors.count))*10).padding(.trailing,4).padding(.bottom,3)
    }

    @ViewBuilder private func recovery(_ owner:ProjectNode, copies:[ProjectNode], saved:[String:ProjectThreads]) -> some View {
        let shown = expandedCopies.contains(owner.id)
        if conflicts[owner.id] != nil {
            Button { reviewConflict(owner.entry) } label: {
                Label("Review changes",systemImage:"exclamationmark.triangle")
                    .font(.callout.bold()).foregroundStyle(.orange)
            }.buttonStyle(.plain).disabled(!canChange)
                .help("Both copies changed. Review the differences before deciding which to keep.")
                .padding(.leading,32).accessibilityIdentifier("review-sync/"+owner.id)
        }
        if !copies.isEmpty {
            Button {
                if shown { expandedCopies.remove(owner.id) } else { expandedCopies.insert(owner.id) }
            } label: {
                HStack(spacing:6) {
                    Image(systemName:shown ? "chevron.down" : "chevron.right")
                    Text("Saved copies (\(copies.count))")
                }.font(.caption).foregroundStyle(.secondary).frame(minHeight:24)
            }.buttonStyle(.plain).padding(.leading,32)
                .help("Outpace kept these copies when edits overlapped. Opening one leaves your current work intact.")
                .accessibilityIdentifier("saved-copies/"+owner.id)
            if shown {
                Text("Saved when edits overlapped. Open a copy to read its chat without replacing your work.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                    .padding(.leading,32).padding(.trailing,10)
                ForEach(Array(copies.enumerated()), id:\.element.id) { index,copy in
                    let label = copy.entry.savedCopy?.label ?? "Saved copy"
                    project(copy,saved:saved[copy.id],duplicate:false,
                            copyTitle:copies.count == 1 ? label : label + " " + String(copies.count-index))
                        .padding(.leading,14).id(copy.id)
                }
            }
        }
    }

    var body: some View {
        let working=chat.hasWork || stepChat.hasWork
        let nodes=ProjectNode.tree(snapshot.files,projects:chat.projects,activity:cadDates,order:jobOrder)
        let groups=ProjectNode.Groups(nodes)
        let saved=Dictionary(chat.projects.map {(LibraryEntry.design($0.id),$0.threads)} +
            stepChat.projects.map {(LibraryEntry.board($0.id),$0.threads)},uniquingKeysWith:{a,_ in a})
        let names=Dictionary(grouping:groups.visible,by:{$0.entry.title})
        return ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment:.leading,spacing:2) {
                    if expanded {
                        if nodes.isEmpty { Text("No projects yet").foregroundStyle(.secondary).padding(.horizontal,18) }
                        ForEach(groups.visible) { node in
                            if revealed.isSuperset(of:node.ancestors) {
                                project(node,saved:saved[node.id],duplicate:(names[node.entry.title]?.count ?? 0)>1)
                                    .id(node.id)
                                if revealed.contains(node.id) {
                                    recovery(node,copies:groups.copies[node.id] ?? [],saved:saved)
                                } else if conflicts[node.id] != nil {
                                    recovery(node,copies:[],saved:saved)
                                }
                            }
                        }
                    }
                }.padding(.vertical,5)
            }
            .onChange(of:working ? nodes.map(\.id) : [],initial:true) { _,ids in
                jobOrder=Dictionary(uniqueKeysWithValues:ids.enumerated().map { ($1,$0) })
            }
            .onChange(of:chat.subsystemWork[chat.history.key]?.id) { _,batch in
                if batch != nil {
                    expanded=true
                    revealed.insert(LibraryEntry.design(chat.history.key))
                }
            }
            .onChange(of:snapshot.active,initial:true) { _,id in
                guard let item=nodes.first(where:{$0.id == id}) else {return}
                naming=nil
                expanded=true
                // Reveal only the path to a selected child. Chat rows open on explicit disclosure.
                revealed.formUnion(item.ancestors)
                if let parent = item.entry.savedCopy?.owner,
                   let owner = groups.visible.first(where:{$0.id == parent}) {
                    expandedCopies.insert(parent)
                    revealed.formUnion(owner.ancestors+[parent])
                }
                DispatchQueue.main.async {proxy.scrollTo(id,anchor:.top)}
            }
        }
    }
}

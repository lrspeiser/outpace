import SwiftUI

struct SubsystemRequest: Equatable {
    var name = ""
    var task = ""

    var trimmed: Self {
        Self(name:name.trimmingCharacters(in:.whitespacesAndNewlines),
             task:task.trimmingCharacters(in:.whitespacesAndNewlines))
    }

    static func valid(_ jobs:[Self], existing:Set<String>) -> Bool {
        (2...4).contains(jobs.count) && jobs.allSatisfy { !$0.trimmed.name.isEmpty && !$0.trimmed.task.isEmpty }
            && warning(jobs, existing:existing) == nil
    }

    static func warning(_ jobs:[Self], existing:Set<String>) -> String? {
        var names = Set(existing.map { $0.lowercased() })
        for job in jobs.map(\.trimmed) {
            if job.name.count > 60 || job.name.contains(where: { $0.isNewline }) {
                return "Keep each name to one line and 60 characters."
            }
            if !job.name.isEmpty && !names.insert(job.name.lowercased()).inserted {
                return "That name is already in use. Give each new subsystem a different name."
            }
            if job.task.count > 1000 { return "Keep each request to 1,000 characters." }
        }
        return nil
    }
}

// A batch snapshots a single assembly. Only the requested first turns can supply
// versions to its check. Further edits use the normal submission and review path.
struct SubsystemWork: Identifiable {
    struct Job: Identifiable {
        let id: CADProjectKey
        let request: SubsystemRequest
        let seed: CADChatOption
        var version: AssemblyVersion?
        var issue: String?
    }
    let id = UUID()
    let owner: CADProjectKey
    let item: ReviewItem
    let revision: String
    let title: String
    var jobs: [Job]
    var report: AssemblyReport?
    var notice: String?
    var finished: Bool { jobs.allSatisfy { $0.version != nil || $0.issue != nil } }
    var busy: Bool { !finished || (plan != nil && report == nil && notice == nil) }
    var plan: AssemblyPlan? {
        guard jobs.count > 1, jobs.allSatisfy({ $0.version != nil && $0.issue == nil }) else { return nil }
        let groups=jobs.compactMap { job -> AssemblyGroup? in
            guard let version=job.version else {return nil}
            return AssemblyGroup(id:job.id,title:job.request.name,versions:[version])
        }
        return AssemblyPlan(item:item,revision:revision,parent:owner,title:title,groups:groups,
                            picks:Dictionary(uniqueKeysWithValues:jobs.compactMap { job in
                                job.version.map { (job.id,$0) }
                            }))
    }

    func matches(_ projects:[CADChatProject]) -> Bool {
        jobs.allSatisfy { job in
            guard let version=job.version, let project=projects.first(where:{$0.id == job.id}),
                  let link=project.link else { return false }
            return link.parent == owner && link.run == item.id && link.submittedRuns == [version.run] &&
                project.previewRun == version.run
        }
    }

    static func changed(_ history:CADChatHistory, seed:CADChatOption) -> CADChatOption? {
        guard history.turn != nil, history.turn == history.optionsTurn,
              let result=history.options.last,
              // A single request can rebuild the same named preview several times.
              // Distinct alternatives still require a choice in the subsystem.
              history.options.allSatisfy({ $0.label == result.label }),
              history.viewedRun == nil || history.viewedRun == result.id,
              result.id != seed.id, result.revision != seed.revision,
              history.queue.isEmpty, history.questions?.isEmpty != false else { return nil }
        return result
    }
}

struct SubsystemWorkSheet: View {
    let context: AssemblyChatContext
    @ObservedObject var chat: CADChatState
    let provider: CADChatProvider
    let model: String
    @Environment(\.dismiss) private var dismiss
    @State private var jobs = [SubsystemRequest(),SubsystemRequest()]
    @State private var problem: String?
    @State private var copying = false

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("Work on subsystems in parallel").font(.title2.bold())
            Text("Give each chat one change to make. They start from the same assembly and keep the main design intact.")
                .fixedSize(horizontal:false,vertical:true)
            if !context.suggestions.isEmpty {
                HStack {
                    ForEach(context.suggestions.prefix(4),id:\.self) { name in
                        Button(name) {
                            if let i=jobs.firstIndex(where:{$0.trimmed.name.isEmpty}) { jobs[i].name=name }
                        }.disabled(jobs.contains(where:{$0.trimmed.name.lowercased()==name.lowercased()}) ||
                                   !jobs.contains(where:{$0.trimmed.name.isEmpty}))
                    }
                }.lineLimit(1)
            }
            ForEach(jobs.indices,id:\.self) { i in
                VStack(alignment:.leading,spacing:6) {
                    HStack {
                        TextField("Subsystem \(i+1)",text:$jobs[i].name)
                            .textFieldStyle(.roundedBorder).accessibilityIdentifier("subsystem-name-\(i)")
                        if jobs.count > 2 {
                            Button("Remove",systemImage:"minus.circle") { jobs.remove(at:i) }.labelStyle(.iconOnly)
                        }
                    }
                    TextField("What should this chat change?",text:$jobs[i].task,axis:.vertical)
                        .lineLimit(2...3).textFieldStyle(.roundedBorder).accessibilityIdentifier("subsystem-task-\(i)")
                }
            }
            if jobs.count < 4 {
                Button("Another subsystem",systemImage:"plus") { jobs.append(SubsystemRequest()) }
                    .buttonStyle(.borderless).foregroundStyle(OutpacePalette.teal)
            }
            Text("Uses \(jobs.count) requests with \(provider.title). Each chat submits its latest revision of a single design for a local fit and motion check. Review the result before combining anything.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if let problem = SubsystemRequest.warning(jobs,existing:context.existingTitles) ?? problem { Text(problem).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true) }
            HStack {
                if copying { ProgressView().controlSize(.small); Text("Preparing editable copies…") }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Start chats & check fit") { Task { await start() } }
                    .buttonStyle(.borderedProminent).accessibilityIdentifier("start-subsystems")
                    .disabled(!SubsystemRequest.valid(jobs,existing:context.existingTitles))
            }
        }.padding(22).frame(width:508).disabled(copying).interactiveDismissDisabled(copying)
            .preferredColorScheme(.dark)
    }

    @MainActor private func start() async {
        guard !copying else { return }
        copying=true
        problem=nil
        defer { copying=false }
        do {
            let requests = jobs.map(\.trimmed)
            var seeds=[DesignSeed]()
            // Prepare at most two independent CAD copies at once. Keep their
            // order stable even if the second copy finishes first.
            let item=context.item, revision=context.revision, owner=context.owner
            for i in stride(from:0,to:requests.count,by:2) {
                async let first = DesignSeed.copy(item:item,revision:revision,parent:owner,title:requests[i].name)
                if i+1 < requests.count {
                    async let next = DesignSeed.copy(item:item,revision:revision,parent:owner,title:requests[i+1].name)
                    seeds += try await [first,next]
                } else {
                    seeds.append(try await first)
                }
            }
            try chat.startSubsystems(context,requests:requests,seeds:seeds,provider:provider,model:model)
            dismiss()
        } catch { problem=error.localizedDescription }
    }
}

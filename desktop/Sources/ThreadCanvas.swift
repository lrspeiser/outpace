import SwiftUI

extension CADChatHistory {
    /// Old conversations have no authored introduction. Describe the aim of
    /// the work without implying that a check ran or a model was changed.
    func purposeForThread(_ id: String) -> String? {
        if let text = messages.last(where: {$0.topicID == id && $0.purpose?.isEmpty == false})?.purpose {
            if id=="electrical" && !messages.contains(where:{$0.topicID==id && ($0.work?.wiringRun != nil || $0.work?.schematic != nil)}) {
                return "This is a plan for what the product needs to sense or control. " + text
            }
            return text
        }
        if let name = customName(id) {
            return "Explore \(name) as part of \(displayName). This conversation shares the project’s design and files."
        }
        switch WorkspacePanel.topic(id) {
        case .checks:
            if titleForChat(id).lowercased().split(separator:" ").contains("coupon") {
                return "A coupon is a small test piece. We try faults on it to see what could jam or slip before building the full assembly."
            }
            return "Find out what could go wrong before building, what the model can rule out and what still needs a physical test."
        case .simulate where messages.contains(where:{$0.topicID==id && $0.work?.isSweep==true}):
            return "Check what moves in \(projectName) and what could get in its way. Each check uses a saved test position."
        case .simulate: return "Try the design under different conditions to see where it might fail and which changes are worth making."
        case .electrical: return "Follow the power and signals through the design and check where a connection could fail."
        case .assembly: return "Plan how the parts go together, which tools you need and what to check before moving on."
        case .environment: return "Check where the design will be used, what it has to fit and which limits matter."
        case .options: return "Compare approaches to the same goal and see what you gain or give up with each one."
        case .parts: return "See what each part does and decide how to make or buy it."
        case .purchasing: return "Identify what to order and check quantities, cost and fit before committing."
        case .history: return "Trace what changed between versions and decide which version to keep developing."
        case .make: return "Prepare files for your equipment and check what is ready to build."
        case .design: return designLink?.purpose
        case .files: return nil
        }
    }
}

enum CanvasPage: String { case model, topic, detail }

struct CanvasTabs: View {
    let model: String?
    let topic: String?
    let detail: String?
    let current: CanvasPage
    let choose: (CanvasPage) -> Void

    private func tab(_ page:CanvasPage, _ label:String, _ icon:String) -> some View {
        let active = current == page
        return Button { choose(page) } label: {
            Label(label,systemImage:icon).lineLimit(1).fixedSize()
                .font(.callout.weight(active ? .semibold : .regular))
                .foregroundStyle(active ? OutpacePalette.teal : Color.secondary)
                .padding(.horizontal,12).frame(height:38)
                .background(active ? OutpacePalette.teal.opacity(0.09) : Color.clear)
                .overlay(alignment:.bottom) { if active { Rectangle().fill(OutpacePalette.teal).frame(height:2) } }
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityIdentifier("canvas-tab-" + page.rawValue)
            .accessibilityAddTraits(active ? .isSelected : [])
    }
    var body:some View {
        VStack(spacing:0) {
            ScrollView(.horizontal,showsIndicators:false) {
                HStack(spacing:0) {
                    if let model { tab(.model,model,"cube") }
                    if let topic { tab(.topic,topic,"rectangle.split.2x1") }
                    if let detail { tab(.detail,detail,"doc.text.magnifyingglass") }
                }
            }.frame(height:38)
            Divider()
        }.background(OutpacePalette.surface)
    }
}

/// One recorded motion, never a reconstruction of an unobserved pose.
struct TravelFinding {
    let names: [String]
    let at: Double
    let low: Double
    let high: Double
    let unit: String
    let volume:Double
    var overlap:Bool { volume > 0 }
    let motionID:String?
    let setup:String?
    var pair:String { names.map { SceneContents.label($0) }.joined(separator:" and ") }
    init?(_ work:WorkResult) {
        guard ["preview_sweep","project_chat_motion"].contains(work.tool) else {return nil}
        func field(_ key:String) -> String? { work.fields.first { $0.label == key }?.value }
        guard let a=field("Witness · Pair · 1"), let b=field("Witness · Pair · 2"),
              let stop=field("Witness · At").flatMap(Double.init), stop.isFinite, stop > 0,
              let unit=field("Unit"), ["mm","deg","rad"].contains(unit),
              let pair=field("Witness · Pair first gap loss") else {return nil}
        let range=pair.split(separator:",").compactMap {Double($0.trimmingCharacters(in:.whitespaces))}
        guard range.count == 2, range[0] >= 0, range[1] > range[0], range[1] <= stop else {return nil}
        motionID=work.motionRun
        setup=field("Test setup")
        volume=field("Witness · Overlap mm3").flatMap(Double.init) ?? 0
        guard volume.isFinite,volume>=0,a != b else {return nil}
        names=[a,b];at=stop;low=range[0];high=range[1];self.unit=unit
    }
    func value(_ n:Double) -> String { n.formatted(.number.precision(.fractionLength(0...5))) }
}

/// A session can contain several experiments, some on interim geometry.
/// Never promote those results to a verdict on the visible model.
struct CheckSession {
    let report: CADChatMessage?
    let cases: [CADChatMessage]
    let travel: TravelFinding?
    let topic: String
    var sweeps:[CADChatMessage] {cases.filter{$0.work?.isSweep==true}}
    let purpose:String?
    let key:CADProjectKey
    let design:String
    let run:String?
    let previews:Set<String>
    init?(_ history:CADChatHistory, topic:String, run:String?) {
        guard topic=="checks" || topic=="simulate" else {return nil}
        let matching=history.messages.filter { $0.topicID==topic && ($0.cadRun == nil || $0.cadRun==run) }
        guard let last=matching.last(where: { $0.work != nil || $0.postTurn != nil }) else {return nil}
        let turn=last.postTurn ?? last.workTurn
        guard let turn else {return nil}
        self.topic=topic
        design=history.projectName
        key=history.key
        self.run=run
        previews=Set(history.messages.compactMap { $0.iteration?.id } + history.options.map(\.id) + [run].compactMap{$0})
        purpose=history.purposeForThread(topic)
        report=matching.last { $0.postTurn==turn }
        cases=history.messages.filter {
            $0.workTurn==turn && $0.work != nil && ($0.cadRun == nil || $0.cadRun==run) &&
            ($0.topicID==topic || (topic=="checks" && $0.work?.tool=="preview_sweep"))
        }
        guard !cases.isEmpty else {return nil}
        travel=cases.reversed().compactMap { $0.work.flatMap(TravelFinding.init) }.first
    }
}

struct CheckSessionView: View {
    let session:CheckSession
    let title:String
    var model:ReviewScene?=nil
    let open:(ResultLink)->Void

    var body:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:16) {
                VStack(alignment:.leading,spacing:5) {
                    Text(session.design).font(.callout.bold()).foregroundStyle(OutpacePalette.teal)
                    Text(title).font(.title2.bold())
                }
                if session.topic=="simulate" && !session.sweeps.isEmpty {
                    MotionPlayerView(session:session,model:model).id(session.sweeps.map(\.id))
                } else if let travel=session.travel {
                    MotionWalkthrough(session:session,finding:travel,model:model)
                        .id(session.cases.map { $0.id } + [session.run ?? ""])
                }
                if let report=session.report,let first=report.text.components(separatedBy:"\n\n").first {
                    Text(String(first).replacingOccurrences(of:"**",with:"")).fixedSize(horizontal:false,vertical:true)
                }
                if session.travel==nil && session.sweeps.isEmpty,let purpose=session.purpose { Text(purpose) }
                ForEach(session.cases.filter{$0.work?.isSweep != true}.reversed()) { row in
                    if let result=row.work {
                        VStack(alignment:.leading,spacing:6) {
                            Text(result.title).font(.headline)
                            Text(result.summary).fixedSize(horizontal:false,vertical:true)
                            if result.fields.contains(where:{$0.value != result.summary}) {
                                Button("View \(result.title.lowercased()) evidence"){open(ResultLink(row))}
                            }
                        }
                    }
                }
                if !session.sweeps.isEmpty {
                    Button {
                        OutpaceClipboard.board.clearContents()
                        OutpaceClipboard.board.setString(session.sweeps.compactMap{$0.work?.copyText}.joined(separator:"\n\n"),forType:.string)
                    } label:{Label("Copy technical results (\(session.sweeps.count) checks)",systemImage:"doc.on.doc")}
                        .buttonStyle(.plain).foregroundStyle(.secondary).font(.caption)
                }
            }.textSelection(.enabled).padding(22).frame(maxWidth:740,alignment:.leading)
        }.frame(maxWidth:.infinity,maxHeight:.infinity).background(OutpacePalette.surface)
    }
}

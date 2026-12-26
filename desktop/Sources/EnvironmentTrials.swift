import SwiftUI
import SceneKit

struct EnvironmentResult:Decodable {
    struct Collision:Decodable {let pair:[String];let volume_mm3:Double}
    let run,status:String
    let pairs,contact_count,overlap_count:Int
    let nearest:[String]
    let contacts:[[String]]
    let overlaps:[Collision]
    let surface_distance_mm:Double

    var pair:[String] {overlaps.first?.pair ?? contacts.first ?? nearest}
    func verdict(_ units:DisplayUnits) -> String {
        if let hit=overlaps.first {return "\(overlap_count) overlapping pairs · First overlap \(units.volume(hit.volume_mm3))"}
        if contact_count>0 {return "\(contact_count) touching pairs · No solid overlap"}
        return "Closest gap \(units.length(surface_distance_mm)) · No solid overlap"
    }
}

struct EnvironmentPose:Identifiable {
    let id,label:String
    var title:String {
        let terms=label.components(separatedBy:" · ")
        return terms.count>2 ? terms.dropFirst().joined(separator:" · "):label
    }
    static func available(history:CADChatHistory,run:String,root:URL) -> [Self] {
        guard let home=ComponentGraph.load(run,root:root), !home.outside.isEmpty, !home.product.isEmpty else {return []}
        var items=[Self(id:run,label:"Current position")]
        var seen:Set<String>=[run]
        let candidates=history.messages.compactMap(\.iteration)
        // Checkpoints from other branches, earlier projects, reduced test rigs
        // and incomplete poses must never double as actions on this design.
        let byID=Dictionary(candidates.map{($0.id,$0)},uniquingKeysWith:{first,_ in first})
        var cursor=run
        while items.count<=20,seen.count<100 {
            let m=json(root.appendingPathComponent(cursor+"/manifest.json"))
            guard m["project"] as? String==history.project,(m["branch"] as? String ?? "main")==history.key.branch,
                  let prior=m["previous_checkpoint"] as? String,seen.insert(prior).inserted,
                  let checkpoint=byID[prior],prior.wholeMatch(of:#/[a-f0-9]{32}/#) != nil else {break}
            cursor=prior
            guard checkpoint.solids==home.occurrences.count,let graph=ComponentGraph.load(prior,root:root),
                  graph.product==home.product, graph.outside==home.outside,
                  Set(graph.occurrences.keys)==Set(home.occurrences.keys) else {continue}
            let saved=json(root.appendingPathComponent(prior+"/manifest.json"))
            guard saved["project"] as? String==history.project,(saved["branch"] as? String ?? "main")==history.key.branch else {break}
            items.insert(.init(id:prior,label:checkpoint.label),at:1)
        }
        return items
    }

    static func makeScene(_ source:ReviewScene,_ contents:SceneContents) -> ReviewScene? {
        let references=Set(contents.references.filter{$0.role != "keep_out"}.flatMap(\.members))
        guard !references.isEmpty,!contents.product.isEmpty,
              let scene=ReviewScene(guide:source,parts:contents.product.union(references),separated:false) else {return nil}
        scene.setAssemblyColors(nil,muted:true,references:references)
        scene.frameIllustration(focus:[],aspect:1.35,eye:simd_normalize(SIMD3<Float>(0.45,0.12,1)))
        return scene
    }
}

struct EnvironmentTrials:View {
    let model:ReviewScene
    let contents:SceneContents
    let history:CADChatHistory
    let run:String
    @State private var poses=[EnvironmentPose]()
    @State private var scene:ReviewScene?
    @State private var position:EnvironmentPose?
    @State private var busy=false
    @State private var failure:String?
    @State private var result:EnvironmentResult?
    @State private var task:Task<Void,Never>?
    @State private var reset=0
    @State private var closeUp=false
    @Environment(\.accessibilityReduceMotion) private var reduce
    @AppStorage(DisplayUnits.key) private var units=DisplayUnits.metric

    private func play(_ pose:EnvironmentPose,check:Bool) {
        task?.cancel()
        result=nil;failure=nil;busy=check;closeUp=false
        let key=history.key
        task=Task { @MainActor in
            defer {if !Task.isCancelled {busy=false}}
            do {
                let source:ReviewScene
                if pose.id==run {source=model}
                else {
                    let bytes=try await Task.detached {
                        let root=AppPaths.workspace.appendingPathComponent("v2/"+pose.id)
                        guard let item=ReviewItem.load(folder:root,sample:false),item.projectID==key.project,
                              item.id==pose.id,item.branch==key.branch else {throw CocoaError(.fileReadCorruptFile)}
                        return try item.checkedViewer()
                    }.value
                    try Task.checkCancellation()
                    source=try ReviewScene(data:bytes)
                }
                guard let next=EnvironmentPose.makeScene(source,contents) else {throw CocoaError(.fileReadCorruptFile)}
                let previous=scene
                scene=next;reset+=1;position=pose
                if !reduce,let previous {
                    next.playArrival(from:previous,duration:1.3)
                }
                if check {
                    let outcome=try await GoalMCP().environment(key,run:pose.id)
                    try Task.checkCancellation()
                    guard outcome.run==pose.id else {throw CocoaError(.fileReadCorruptFile)}
                    result=outcome
                    focus(outcome,zoom:true)
                }
            } catch {
                if !Task.isCancelled {failure="Couldn’t verify this saved position. Open Shared CAD to check the model and environment, then retry."}
            }
        }
    }
    private func focus(_ outcome:EnvironmentResult,zoom:Bool) {
        guard let scene else {return}
        closeUp=zoom
        let targets=outcome.status=="contact" ? outcome.contacts : [outcome.pair]
        let keys=Set(targets.flatMap{$0})
        let product=keys.intersection(contents.product)
        let focus=outcome.status=="contact" ? product:keys
        _=scene.update(active:nil,cadOffset:.zero,highlighted:zoom ? []:product,
                       hidden:zoom ? Set(scene.names).subtracting(keys):[])
        let eye=SIMD3<Float>(0.45,zoom ? 0.24:0.12,1)
        scene.frameIllustration(focus:zoom ? focus:[],aspect:1.35,eye:simd_normalize(eye),margin:zoom ? 1.45:1)
        reset+=1
    }

    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Try a position").font(.title2.bold())
            Text("Select a position to check how the product fits against its surroundings. Only the final position is measured.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ScrollView {
                LazyVGrid(columns:[GridItem(.adaptive(minimum:180),alignment:.leading)],alignment:.leading,spacing:6) {
                    ForEach(poses) {pose in
                        Button {play(pose,check:true)} label:{
                            HStack {
                                Image(systemName:"play.fill").foregroundStyle(OutpacePalette.teal)
                                Text(pose.title).multilineTextAlignment(.leading).fixedSize(horizontal:false,vertical:true)
                            }.padding(8).frame(maxWidth:.infinity,alignment:.leading)
                             .background(position?.id==pose.id ? OutpacePalette.teal.opacity(0.19):.white.opacity(0.07),in:RoundedRectangle(cornerRadius:8))
                        }.buttonStyle(.plain).accessibilityIdentifier("test-position-"+pose.id).disabled(busy)
                    }
                }
            }.frame(maxHeight:poses.count<2 ? 54:148)
            if let scene {
                CanvasView(model:scene,reset:reset,select:{_,_ in})
                    .accessibilityLabel("Environment preview").frame(minHeight:155,maxHeight:.infinity)
                    .clipShape(RoundedRectangle(cornerRadius:10))
            } else if failure==nil {ProgressView().frame(maxWidth:.infinity,maxHeight:.infinity)}
            if let position {Text(position.label).font(.headline)}
            if busy {
                HStack {ProgressView().controlSize(.small);Text("Checking the saved STEP against external objects…")}
            } else if let failure {Text(failure).foregroundStyle(.orange)}
            else if let result {
                Text(result.verdict(units)).bold().foregroundStyle(result.overlap_count>0 ? Color.orange:OutpacePalette.teal)
                HStack {
                    Text(result.status=="contact" && result.contact_count>1 ?
                         "First pair · " + result.pair.map(SceneContents.label).joined(separator:" and "):
                         result.pair.map(SceneContents.label).joined(separator:" and "))
                    Spacer()
                    Button(closeUp ? "Whole assembly":"Show detail"){focus(result,zoom:!closeUp)}
                }
                Text("\(result.pairs) pairs checked. The transition is illustrative. Forces and motion between positions remain untested.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            } else {
                Text("Use Shared CAD to position objects manually. Saved design files stay unchanged.")
                    .font(.callout).foregroundStyle(.secondary)
            }
        }.padding(16).background(OutpacePalette.surface)
         .task(id:run) {
            let root=AppPaths.workspace.appendingPathComponent("v2")
            let options=await Task.detached { [history,run] in
                EnvironmentPose.available(history:history,run:run,root:root)
            }.value
            guard !Task.isCancelled else {return}
            poses=options
            if let first=options.first { play(first,check:false) }
            else {failure="This CAD needs a saved position with separate environment objects."}
         }.onDisappear {task?.cancel()}
    }
}

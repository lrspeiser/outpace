import SwiftUI
import simd

/// Snapshot of the checked cable derivative. All references are occurrence IDs from that run.
struct CableStudy: Decodable {
    struct Path: Decodable, Identifiable {
        let cable, group, status, action, detail: String
        let pads: [String]
        let before_mm, span_mm: Double?
        let accessible: Int
        var id:String { cable }
        var label:String { cable.replacingOccurrences(of:"_",with:" ").capitalized(with:nil).replacingOccurrences(of:"Can ",with:"CAN ") }
    }
    struct Service: Decodable {
        let paths:[Path]
        let basis:String
    }
    struct Pad: Decodable, Identifiable {
        let name, cable, host:String
        private let surfaceValue:String?
        private let obstacleList:[String]?
        var surface:String {surfaceValue ?? host}
        var obstacles:[String] {obstacleList ?? ["Rerun to check the slot"]}
        enum CodingKeys:String,CodingKey {
            case name,cable,host,normal,direction,center_mm,along_mm
            case surfaceValue="surface", obstacleList="obstacles"
        }
        let normal,direction:[Float]
        let center_mm:[Double]?
        let along_mm:Double?
        var camera:SIMD3<Float>? {
            guard normal.count == 3,direction.count == 3 else {return nil}
            let n=SIMD3<Float>(normal),d=SIMD3<Float>(direction)
            let v=n*0.7 + simd_cross(d,n) + d*0.4
            let up=SIMD3<Float>(v.x,v.z,-v.y)
            guard simd_length(up) > 0.1, hypot(up.x,up.z) > 0.05 else {return nil}
            return simd_normalize(up)
        }
        var id:String {name}
    }
    struct Device: Decodable { let id:String; let members:[String] }
    struct Route: Decodable { let name, source, target:String }
    struct Fit: Decodable { let unresolved:[[String]] }
    struct Tree: Decodable {
        struct Member: Decodable { let id:String; let names:[String] }
        let instances:[Member]
    }
    let fit:Fit
    let service:Service
    let mounts:[Pad]
    let devices:[Device]
    let routes:[Route]
    let additions:[String:String]
    let source:String

    func endpoints(_ name:String) -> Set<String> {
        guard let r=routes.first(where:{$0.name == name}) else {return []}
        return Set(devices.filter { $0.id == r.source || $0.id == r.target }.flatMap(\.members))
    }
    var trial: Path? {
        func gain(_ p:Path) -> Double {
            guard let span=p.span_mm,let length=p.before_mm,length>0 else {return 0}
            return 1-span/length
        }
        return service.paths.filter { $0.status == "Try the fit" && $0.accessible > 0 }
            .max { gain($0) < gain($1) }
    }
}

struct CableTrial {
    let run, source, title, reason:String

    static func load(_ result:WorkResult) -> Self? {
        guard ["placement_wiring","wire_assembly"].contains(result.tool),
              let run=result.wiringRun, run.count == 32,
              run.allSatisfy({ "0123456789abcdef".contains($0) }),
              let source=result.wiringSource,
              let item=ReviewItem.load(folder:AppPaths.workspace.appendingPathComponent("v2/"+run),sample:false),
              item.revision == source,
              let bytes=try? item.checkedFile(item.folder.appendingPathComponent("wire-review.json")),
              let data=try? JSONDecoder().decode(CableStudy.self,from:bytes), data.source == source else {return nil}
        guard let path=data.trial else {
            return Self(run:run,source:source,title:"Review cable paths",reason:"Check unresolved clearances before choosing a mount.")
        }
        var reason="Test whether you can release this cable without disturbing its neighbors."
        if let before=path.before_mm,let after=path.span_mm,before > after,after >= 0 {
            let change=Int((100*(1-after/before)).rounded())
            if change > 0 {
                let pads=path.accessible == 1 ? "One proposed mount shortens" : "\(path.accessible) proposed mounts shorten"
                reason="\(pads) the longest unsupported span by about \(change)%. Check access before printing."
            }
        }
        return Self(run:run,source:source,title:"Inspect \(path.label) mounts",reason:reason)
    }
}

/// A harness may have measured wire paths without a tie-mount access study.
private struct WireSchedule: Decodable {
    struct Section: Decodable {
        let name: String
        let net: String?
        let start_pin, end_pin, mapping: String?
        let blocked: String?
    }
    struct Fit: Decodable {
        struct Overlap: Decodable { let ids: [String] }
        let overlaps: [Overlap]
        let unresolved: [[String]]
    }
    let source, summary: String
    let routes: [Section]
    let additions: [String:String]
    let fit: Fit
}

struct CableServiceRail: View {
    let focusTrial:Bool
    let item:ReviewItem
    @ObservedObject var review:ReviewState
    let back:(()->Void)?
    @State private var study:CableStudy?
    @State private var schedule: WireSchedule?
    @State private var conductors:ConductorPlan?
    @State private var names:[String:String]=[:]
    @State private var loaded=false
    @State private var chosen:String?
    @State private var mountID:String?
    @State private var stage:Int?
    @State private var mode="Together"

    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            if let back { Button("STEP chat",systemImage:"chevron.left",action:back).buttonStyle(.plain) }
            Text(schedule == nil && conductors == nil ? "Cable access" : "Routed wiring").font(.title2.bold())
            if let conductors {
                ConductorReview(plan:conductors,run:item.id,review:review)
            } else if let study {
                Text("Proposed paths • No verified pins").font(.callout).foregroundStyle(.orange)
                HStack(spacing:5) {
                    ForEach(["Before","Together","Paths"],id:\.self) { name in
                        Button(name) { overview(study,name) }
                            .tint(mode == name ? OutpacePalette.teal : .secondary)
                            .buttonStyle(.bordered)
                    }
                }
                Divider()
                if let key=chosen, let path=study.service.paths.first(where:{$0.id == key}) {
                    detail(study,path)
                } else { list(study) }
            } else if let schedule {
                wireList(schedule)
            } else if loaded {
                Text("The route report is unavailable. Reopen the source and check the cable layout.")
                Spacer()
            } else {ProgressView();Spacer()}
        }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .padding(14).task(id:item.id) {
                study=nil
                schedule=nil
                conductors=nil
                loaded=false
                mode="Together"
                guard let bytes=try? item.checkedFile(item.folder.appendingPathComponent("wire-review.json"))
                else {loaded=true;return}
                if let plan=try? JSONDecoder().decode(ConductorPlan.self,from:bytes),plan.source==item.revision,!plan.routes.isEmpty {
                    conductors=plan
                    loaded=true
                    return
                }
                guard let data=try? JSONDecoder().decode(CableStudy.self,from:bytes), data.source == item.revision else {
                    if let wires=try? JSONDecoder().decode(WireSchedule.self,from:bytes),
                       wires.source == item.revision, !wires.routes.isEmpty {
                        schedule=wires
                    }
                    loaded=true
                    return
                }
                if let file=try? item.checkedFile(item.folder.appendingPathComponent("edit-tree.json")),
                   let tree=try? JSONDecoder().decode(CableStudy.Tree.self,from:file) {
                    var labels=[String:String]()
                    for row in tree.instances {
                        labels[row.id]=row.names.last { !["COMPOUND","SOLID",""].contains($0.uppercased()) }
                    }
                    names=labels
                }
                study=data
                loaded=true
                if review.model != nil { start(data) }
            }
            .onChange(of:review.model != nil) { _,ready in
                if ready, let study { start(study) }
            }
    }

    @ViewBuilder private func wireList(_ data: WireSchedule) -> some View {
        let nets = Dictionary(grouping:data.routes) { $0.net ?? $0.name }
        let wires = Set(data.routes.compactMap { data.additions[$0.name] })
        Text(data.summary).fixedSize(horizontal:false,vertical:true)
        if data.routes.contains(where:{$0.mapping != "declared"}) {
            Text("Proposed connections. Confirm pins, polarity and strain relief.")
                .foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true)
        }
        HStack(spacing:5) {
            ForEach(["Before","Together","Paths"],id:\.self) { name in
                Button(name) {
                    mode=name
                    let original=Set(review.model?.names ?? []).subtracting(data.additions.values)
                    review.cableView(item.id,only:name == "Before" ? original : name == "Paths" ? wires : nil,
                                     focus:name == "Paths" ? wires : [])
                }.tint(mode == name ? OutpacePalette.teal : .secondary).buttonStyle(.bordered)
            }
        }.disabled(wires.isEmpty || review.model == nil)
        Text("\(data.fit.overlaps.count) static overlaps · \(data.fit.unresolved.count) unresolved pairs")
            .font(.callout.bold()).fixedSize(horizontal:false,vertical:true)
        ScrollView {
            VStack(alignment:.leading,spacing:9) {
                ForEach(nets.keys.sorted(),id:\.self) { net in
                    let rows = nets[net] ?? []
                    let members = Set(rows.compactMap { data.additions[$0.name] })
                    Button("Isolate " + net) {
                        mode=net
                        review.cableView(item.id,only:members,focus:members)
                    }.disabled(members.isEmpty || review.model == nil)
                    ForEach(rows.indices,id:\.self) { i in
                        let wire = rows[i]
                        Text(wire.name).font(.caption.bold()).foregroundStyle(OutpacePalette.teal)
                        Text((wire.start_pin ?? "?") + " → " + (wire.end_pin ?? "?"))
                            .font(.callout).textSelection(.enabled)
                        if let issue=wire.blocked {Text(issue).foregroundStyle(.orange)}
                        let hits=data.fit.overlaps.filter { $0.ids.contains(wire.name) }
                        ForEach(hits.indices,id:\.self) { j in
                            Text("Overlap · " + hits[j].ids.joined(separator:" × "))
                                .font(.caption).foregroundStyle(.orange)
                        }
                    }
                    Divider()
                }
            }.frame(maxWidth:.infinity,alignment:.leading)
        }
    }

    private func start(_ data:CableStudy) {
        if focusTrial, let trial=data.trial { select(data,trial) }
        else { overview(data,"Together") }
    }

    private func overview(_ study:CableStudy,_ name:String) {
        chosen=nil;stage=nil;mountID=nil;mode=name
        let new=Set(study.additions.values)
        var visible:Set<String>?
        if name == "Before" {visible=Set(review.model?.names ?? []).subtracting(new)}
        if name == "Paths" {visible=new}
        review.cableView(item.id,only:visible,focus:name == "Paths" ? new : [])
    }

    @ViewBuilder private func list(_ data:CableStudy) -> some View {
        let paths=data.service.paths
        let open=paths.filter{$0.pads.isEmpty}.count
        let passing=data.mounts.filter{$0.obstacles.isEmpty}.count
        Text("\(paths.count) routes • \(open) without pads").font(.headline)
        Text("\(passing) of \(data.mounts.count) slots have room to thread a test strip. Check hand access separately.")
            .fixedSize(horizontal:false,vertical:true)
        if let candidate=data.trial {
            Button("Try a mount · " + candidate.label,systemImage:"cube.transparent") {
                select(data,candidate)
            }.buttonStyle(.borderedProminent)
        }
        Text("Inspect first").font(.headline)
        ScrollView {
            LazyVStack(alignment:.leading,spacing:6) {
                ForEach(paths) { path in
                    Button {
                        select(data,path)
                    } label:{
                        VStack(alignment:.leading,spacing:5) {
                            HStack {
                                Text(path.label).bold()
                                Spacer()
                                Text(path.status).foregroundStyle(path.status == "Try the fit" ? OutpacePalette.teal : .orange)
                                Image(systemName:"chevron.right")
                            }
                            Text(path.group).lineLimit(1).foregroundStyle(.secondary)
                        }.padding(9).background(.white.opacity(0.06),in:RoundedRectangle(cornerRadius:8))
                    }.buttonStyle(.plain).help(path.group)
                }
                Text(data.service.basis).font(.callout).foregroundStyle(.secondary)
            }
        }
    }

    private func select(_ data:CableStudy,_ path:CableStudy.Path) {
        chosen=path.id;mode="Route";stage=nil
        let pads=data.mounts.filter{$0.cable == path.id}
        mountID=(pads.first(where:{$0.obstacles.isEmpty}) ?? pads.first)?.name
        let unknown=unresolved(data,path)
        var group=unknown.isEmpty ? data.endpoints(path.id) : Set(unknown)
        group.formUnion(([path.id]+path.pads).compactMap{data.additions[$0]})
        if !group.isEmpty {review.cableView(item.id,only:group,focus:group)}
        if !unknown.isEmpty {review.highlight(unknown)}
    }

    private func unresolved(_ data:CableStudy,_ path:CableStudy.Path) -> [String] {
        data.fit.unresolved.compactMap { $0.count == 2 && $0.first == path.id ? $0[1] : nil }
    }

    @ViewBuilder private func detail(_ data:CableStudy,_ path:CableStudy.Path) -> some View {
        let pads=data.mounts.filter{$0.cable == path.id}
        let pad=pads.first(where:{$0.name == mountID})
        ScrollView {
            VStack(alignment:.leading,spacing:11) {
                Text(path.label).font(.title.bold())
                Text(path.group).foregroundStyle(.secondary).lineLimit(3)
                let unknown=unresolved(data,path)
                if !unknown.isEmpty {
                    Text("Clearance is unknown. Check the highlighted geometry before moving the cable.")
                    ForEach(unknown,id:\.self) { id in
                        Button("Inspect " + (names[id] ?? id)) {
                            guard let wire=data.additions[path.id] else {return}
                            review.cableView(item.id,only:[wire,id],focus:[wire,id])
                            review.highlight([id])
                        }
                    }
                    Text("Repair the source solid and recheck the gap. Reroute if the part obstructs removal.").foregroundStyle(.secondary)
                } else if let pad, pad.obstacles.isEmpty {
                    ChatFocusCard(focus:nextStep(data,path,pad),reserveSpace:true)
                } else {
                    ChatFocusCard(focus:ChatFocus(path.action))
                }
                if !path.detail.isEmpty {Text(path.detail).foregroundStyle(.orange).textSelection(.enabled)}
                if let old=path.before_mm, let gap=path.span_mm {
                    Text("Longest free span").font(.callout.bold())
                    Text("\(Int(old.rounded())) → \(Int(gap.rounded())) mm").font(.title2.monospacedDigit())
                    Text("Estimated between ends and clear slots. No spacing limit assumed.").foregroundStyle(.secondary)
                }
                if let id=data.additions[path.id] {
                    Button("Locate in assembly") {
                        stage=nil;review.cableView(item.id,only:nil,focus:[id]);review.highlight([id])
                    }
                }
                if let pad {
                    Divider()
                    if pads.count > 1 {
                        HStack {
                            ForEach(pads) { p in
                                Button(p.name.replacingOccurrences(of:"pad_",with:"Pad ")) {
                                    mountID=p.name;stage=nil;selectMount(data,p)
                                }.tint(p.name == mountID ? OutpacePalette.teal : .secondary)
                            }
                        }
                    }
                    Text(names[pad.host] ?? pad.surface).lineLimit(2).foregroundStyle(.secondary)
                    if !pad.obstacles.isEmpty {
                        Text("Hold this pad. Check the slot near " + pad.obstacles.joined(separator:", ")).foregroundStyle(.orange)
                        Button("Inspect obstruction") {selectMount(data,pad)}
                    } else { guide(data,pad) }
                } else {
                    Text("No print file for this path. Resolve the route or find a reachable surface first.")
                        .foregroundStyle(.secondary)
                }
            }.frame(maxWidth:.infinity,alignment:.leading).fixedSize(horizontal:false,vertical:true)
        }
    }

    private func selectMount(_ data:CableStudy,_ p:CableStudy.Pad) {
        guard let id=data.additions[p.name] else {return}
        var ids:Set<String>=[p.host,id]
        ids.formUnion(p.obstacles.compactMap {data.additions[$0] ?? (review.model?.names.contains($0) == true ? $0 : nil)})
        review.cableView(item.id,only:ids,focus:[id],eye:p.camera,margin:1.7)
    }

    private var hints:[String] {
        [
            "Print only the slotted pad, flat base down. Buy the tie and cable. Test the slot before mounting.",
            "With power isolated, dry-fit the base on the shown face. Keep the slot clear. Attachment and strength need review.",
            "Try a reusable tie through the slot. Keep the latch reachable and the connector free. The tie is not modeled.",
            "Release this run without disturbing its neighbors. Check unplugging, slack, chafe and full travel before approval."
        ]
    }

    // Keep each check in the same place as the camera and guidance change.
    private func nextStep(_ data:CableStudy,_ path:CableStudy.Path,_ pad:CableStudy.Pad) -> ChatFocus {
        let name=pad.name.replacingOccurrences(of:"pad_",with:"pad ")
        let why=stage.map { hints[$0] } ?? "Can you reach the tie release and unplug this cable? Look at the mounting face first."
        switch stage {
        case 1: return ChatFocus(why,"Check tie access") { showStep(data,pad,2) }
        case 2: return ChatFocus(why,"Rehearse a repair") { showStep(data,pad,3) }
        case 3:
            if let i=data.mounts.firstIndex(where:{$0.name == pad.name}),
               let other=data.mounts.dropFirst(i+1).first(where:{$0.cable == path.id && $0.obstacles.isEmpty}) {
                let title=other.name.replacingOccurrences(of:"pad_",with:"pad ")
                return ChatFocus(why,"Inspect \(title) in place") {
                    mountID=other.name
                    showStep(data,other,1)
                }
            }
            return ChatFocus(why,"Return to route") { select(data,path) }
        default: return ChatFocus(why,"Inspect \(name) in place") { showStep(data,pad,1) }
        }
    }

    private func showStep(_ data:CableStudy,_ pad:CableStudy.Pad,_ i:Int) {
        stage=i
        guard let id=data.additions[pad.name], let wire=data.additions[pad.cable] else {return}
        switch i {
        case 0:review.cableView(item.id,only:[id],focus:[id],eye:pad.camera)
        case 1:selectMount(data,pad)
        case 2:review.cableView(item.id,only:[id,wire,pad.host],focus:[id],eye:pad.camera,margin:2.2)
        default:review.cableView(item.id,only:nil,focus:[wire]);review.highlight([wire])
        }
    }

    @ViewBuilder private func guide(_ data:CableStudy,_ pad:CableStudy.Pad) -> some View {
        let titles=["Print a fit sample","Seat the pad","Thread a removable tie","Rehearse a repair"]
        Text("Dry assembly • Fit trial").font(.headline)
        ForEach(titles.indices,id:\.self) { i in
            Button {
                showStep(data,pad,i)
            } label:{
                Label(titles[i],systemImage:"\(i+1).circle.fill")
                    .frame(maxWidth:.infinity,alignment:.leading).padding(7)
                    .background(OutpacePalette.teal.opacity(stage == i ? 0.32 : 0.08),in:RoundedRectangle(cornerRadius:7))
            }.buttonStyle(.plain)
            if stage == i && i == 0 {
                Button("Show " + pad.name + ".stl in Finder",systemImage:"folder") {
                    review.revealTiePad(item.id,name:pad.name)
                }
            }
        }
    }
}

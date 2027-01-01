import SwiftUI
import simd

// This is a read-only view of the checked derivative. A straight shortcut is a
// comparison, never a machining instruction or an edit of the source part.
struct ConductorPlan: Decodable {
    struct Crossing: Decodable, Identifiable {
        let id, part:String
        let at_mm:[Double]
    }
    struct Straight: Decodable {
        let through:[Crossing]
        let incomplete:Bool
    }
    struct Reach: Decodable {
        struct Limit: Decodable {
            let study, start, end:String
            let at:Double
        }
        let poses:Int
        let moving:Bool
        let short_mm:Double
        let worst:Limit?
    }
    struct Run: Decodable, Identifiable {
        let name, net, start_pin, end_pin, mapping, source, target:String
        let from_part, to_part, blocked:String?
        let length_mm, loop_mm, extra_mm, bend_mm, bend_target_mm, clearance_target_mm:Double?
        let direct:Straight?
        let restraints:Reach?
        let review, motion_flags:[String]?
        let trace_mm, waypoints_mm:[[Double]]?
        var id:String {name}
        var title:String { label(net) }
        var needsBend:Bool {
            if let bend_mm,let bend_target_mm {return bend_mm + 0.001 < bend_target_mm}
            return review?.contains("Bend below requested radius") == true
        }
        var priority:Int {
            if blocked != nil {return 5}
            if (restraints?.short_mm ?? 0)>0 {return 4}
            if (review ?? []).contains(where:{$0.contains(" within ")}) {return 3}
            if needsBend {return 2}
            return (motion_flags ?? []).isEmpty ? 0 : 1
        }
    }
    struct Fit: Decodable {
        struct Clash:Decodable {let ids:[String]}
        let overlaps:[Clash]?
        let sampled:Bool?
        let unresolved:[Unresolved]?
        struct Unresolved:Decodable {
            let keys:[String]
            init(from decoder:Decoder) throws {
                let v=try decoder.singleValueContainer()
                if let list=try? v.decode([String].self) {keys=list}
                else {keys=[try v.decode(String.self)]}
            }
        }
    }
    struct Repair:Decodable {
        let wire,original:String
        let old_bend_mm,bend_mm,old_gap_mm,rechecked_gap_mm:Double?
        let length_mm,old_length_mm:Double
        let poses,remaining, tested:Int
        let clear:Bool
        let old_trace_mm:[[Double]]
    }
    let repair:Repair?
    let source:String
    let routes:[Run]
    let service:CableStudy.Service?
    let additions:[String:String]
    let mounts:[CableStudy.Pad]?
    let fit:Fit

    static func label(_ name:String)->String {
        let s=name.replacingOccurrences(of:"_",with:" ")
        return s.prefix(1).uppercased()+s.dropFirst()
    }
}

private func mm(_ x:Double)->String {
    x.formatted(.number.precision(.fractionLength(0...2)))+" mm"
}

struct ConductorReview:View {
    let plan:ConductorPlan
    let run:String
    @ObservedObject var review:ReviewState
    @State private var selected:String?
    @State private var padID:String?
    @State private var view="Together"
    private var teal:Color {OutpacePalette.teal}
    private var all:Set<String> {Set(review.model?.names ?? [])}
    private var stock:Set<String> {all.subtracting(plan.additions.values)}
    private var missing:Int {plan.routes.filter{$0.blocked != nil}.count}
    private var faults:Set<String> {
        Set((plan.fit.overlaps ?? []).flatMap(\.ids)+(plan.fit.unresolved ?? []).flatMap(\.keys))
    }
    private func name(_ id:String)->String {
        if let wire=plan.routes.first(where:{$0.id == id}) {return wire.title}
        return id
    }
    private func overview(_ mode:String) {
        selected=nil;padID=nil;view=mode
        let filter:Set<String>? = mode=="Before" ? stock : mode=="Additions" ? Set(plan.additions.values) : nil
        review.cableView(run,only:filter,focus:mode=="Additions" ? filter ?? [] : [])
    }
    private func pads(_ r:ConductorPlan.Run)->[CableStudy.Pad] {
        (plan.mounts ?? []).filter{$0.cable==r.id}.sorted{($0.along_mm ?? 0)<($1.along_mm ?? 0)}
    }
    private func focus(_ r:ConductorPlan.Run, _ mode:String) {
        selected=r.id;view=mode;padID=nil
        let wire=Set([plan.additions[r.id]].compactMap{$0})
        let bodies=Set([r.source,r.target])
        let local=pads(r)
        let supports=Set(local.compactMap{plan.additions[$0.id]})
        let blockers=Set(r.direct?.through.map(\.id) ?? [])
        var show=bodies.union(wire).union(supports).union(blockers).union(local.map(\.host))
        if mode=="In assembly" {show=stock.union(wire).union(supports)}
        if mode=="Ends" {show=bodies.union(wire)}
        if mode=="Tie points" {show=bodies.union(wire).union(supports).union(local.map(\.host))}
        let framing=mode=="In assembly" ? stock : bodies.union(wire).union(supports.intersection(show))
        review.cableView(run,only:show,focus:framing,margin:mode=="In assembly" ? 0.94 : 1.05)
        let trace=r.trace_mm ?? r.waypoints_mm ?? []
        var line=[[Double]]()
        if mode=="Obstacle",let first=trace.first,let last=trace.last {line=[first,last]}
        review.model?.inspectCable(wires:wire,pads:supports,obstacles:mode=="Obstacle" ? blockers : [],
                                   shortcut:line,crossings:r.direct?.through.map(\.at_mm) ?? [])
    }
    private func inspect(_ p:CableStudy.Pad,_ r:ConductorPlan.Run) {
        guard let id=plan.additions[p.id] else{return}
        padID=p.id;view="Inspect"
        var show:Set<String>=[id,p.host]
        if let cable=plan.additions[r.name] {show.insert(cable)}
        for other in p.obstacles {show.insert(plan.additions[other] ?? other)}
        var eye=p.camera
        if p.normal.count==3, p.direction.count==3 {
            let n=SIMD3<Float>(p.normal),d=SIMD3<Float>(p.direction)
            let v=simd_cross(d,n)+n*0.055+d*0.09
            if hypot(v.x,v.y)>0.01 {eye=simd_normalize(SIMD3<Float>(v.x,v.z,-v.y))}
        }
        review.cableView(run,only:show.intersection(all),focus:[id],eye:eye,margin:2.5)
        review.model?.inspectCable(wires:Set([plan.additions[r.name]].compactMap{$0}),pads:[id],obstacles:[])
    }
    var body:some View {
        Group {
        if let selected, let route=plan.routes.first(where:{$0.id==selected}) {
            Button("All connections",systemImage:"chevron.left") {overview("Together")}.buttonStyle(.plain)
            ScrollView {
                VStack(alignment:.leading,spacing:10) { detail(route) }
                    .textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
            }.id(selected)
        } else { connections }
        }.onAppear {
            if let proof=plan.repair, let route=plan.routes.first(where:{$0.id==proof.wire}) {focus(route,"Route")}
        }.disabled(review.wireMark?.run==run)
        .onDisappear {
            if review.wireMark?.run==run {review.wireMark=nil}
            if review.active?.id == run { review.model?.clearCableStyle() }
        }
    }
    private var connections:some View {
        let bends=plan.routes.filter(\.needsBend).count
        let rows=plan.routes.sorted { a,b in
            let pa=faults.contains(a.name) ? 6 : a.priority
            let pb=faults.contains(b.name) ? 6 : b.priority
            return pa==pb ? a.name<b.name : pa>pb
        }
        return VStack(alignment:.leading,spacing:10) {
            Text("Choose a connection to see where it runs, what holds it and what still needs space.").fixedSize(horizontal:false,vertical:true)
            HStack {
                ForEach(["Before","Together","Additions"],id:\.self) { key in
                    Button(key) {overview(key)}.tint(key==view ? teal : .secondary)
                }
            }.buttonStyle(.bordered)
            Text("\(rows.count-missing) of \(rows.count) routed · \(plan.mounts?.count ?? 0) proposed pads").font(.headline)
            if bends>0 {Text("\(bends) below the requested bend radius. Revise before fitting.").foregroundStyle(.orange)}
            if !(plan.fit.unresolved ?? []).isEmpty || !(plan.fit.overlaps ?? []).isEmpty {
                Text("\(plan.fit.overlaps?.count ?? 0) overlaps · \(plan.fit.unresolved?.count ?? 0) unresolved checks").foregroundStyle(.orange)
            }
            Text("Verify terminals and polarity. A route is a proposal.").font(.callout).foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(spacing:7) {
                    ForEach(rows) { r in
                        Button {focus(r,"Route")} label:{
                            VStack(alignment:.leading,spacing:5) {
                                HStack {
                                    Text(r.title).bold()
                                    Spacer()
                                    Image(systemName:"chevron.right")
                                }
                                Text("\(r.start_pin)  →  \(r.end_pin)").foregroundStyle(teal).lineLimit(3)
                                Text(r.blocked != nil ? "No path" : "\(r.length_mm.map(mm) ?? "Check length") · \(pads(r).count) tie points · \(r.mapping) pins")
                                    .font(.callout).foregroundStyle(.secondary)
                            }.padding(10).background(.white.opacity(0.055),in:RoundedRectangle(cornerRadius:8))
                        }.buttonStyle(.plain)
                    }
                }
            }
        }.disabled(review.model == nil)
    }
    @ViewBuilder private func detail(_ r:ConductorPlan.Run)->some View {
        let local=pads(r)
        let crossing=r.direct?.through ?? []
        Text(r.title).font(.title2.bold())
        Text("\(ConductorPlan.label(r.from_part ?? r.source))  →  \(ConductorPlan.label(r.to_part ?? r.target))").bold()
        Text("\(r.start_pin)  →  \(r.end_pin) · \(r.mapping) pins").foregroundStyle(teal)
        HStack(spacing:5) {
            ForEach(["In assembly","Route","Ends"],id:\.self) { key in
                Button(key) {focus(r,key)}.tint(view==key ? teal : .secondary)
            }
        }.buttonStyle(.bordered)
        if let proof=plan.repair,proof.wire==r.id {
            result(proof,r)
        }
        if let trace=r.trace_mm,trace.count>2, r.blocked==nil {
            Button("Circle a problem",systemImage:"lasso") {
                if view=="Inspect" {focus(r,"Route")}
                review.wireMark=WireMark(run:run,wire:r.id,trace:trace)
            }.buttonStyle(.borderedProminent).tint(teal)
        }
        if let blocked=r.blocked {Text("No route · "+blocked).foregroundStyle(.orange)}
        Text(view=="Obstacle" ? "X-ray · white shortcut · red obstruction · teal wire" : "X-ray · teal wire · gold tie pads").font(.caption)
        if let direct=r.direct {
            if !crossing.isEmpty {
                Text("A straight run crosses "+crossing.map{ConductorPlan.label($0.part)}.joined(separator:", ")+".").bold()
                Text("Try going around first. A new opening needs space for the connector, edge protection and a structural review. No cuts made.").font(.callout)
                Button("Show shortcut obstacles",systemImage:"scope") {focus(r,"Obstacle")}
            } else if !direct.incomplete {
                Text("No intervening solid found on a straight shortcut. Check the routed bends and connector access.")
            }
            if direct.incomplete {Text("Shortcut check incomplete.").foregroundStyle(.orange)}
        } else {
            Text("Run the harness again for support access, shortcut and motion checks.").foregroundStyle(.orange)
        }
        if let trace=r.trace_mm,trace.count>1 {
            RouteTrace(points:trace,crossings:crossing.map(\.at_mm),pads:local.compactMap(\.center_mm)).frame(height:92)
            Text("Teal route · dashed shortcut · red crossings · gold pads").font(.caption).foregroundStyle(.secondary)
        }
        if r.blocked==nil {
            limits(r)
            Divider()
            Text("Where to secure it").font(.headline)
            if local.isEmpty {Text("No tie point proposed. Look for fixed stock or a removable bridge.")}
            else {
                if let p=plan.service?.paths.first(where:{$0.cable==r.id}),let a=p.before_mm,let b=p.span_mm {
                    Text("Longest free span   \(mm(a)) → \(mm(b))").font(.callout.bold())
                    Text("Only slots with a clear strip test count. Check hand access and attachment separately.").font(.callout).foregroundStyle(.secondary)
                }
                Button("Show tie points",systemImage:"point.3.connected.trianglepath.dotted") {focus(r,"Tie points")}
                ForEach(local) { p in
                    Button {inspect(p,r)} label:{
                        HStack {
                            Image(systemName:"scope")
                            Text(p.name.replacingOccurrences(of:"pad_",with:"Pad ")).bold()
                            Text(ConductorPlan.label(p.surface))
                            Spacer()
                            if let distance=p.along_mm {Text(mm(distance)+" from start").font(.caption)}
                        }.padding(8).background(teal.opacity(padID==p.id ? 0.26 : 0.07),in:RoundedRectangle(cornerRadius:6))
                    }.buttonStyle(.plain)
                    if !p.obstacles.isEmpty {Text("Slot blocked or unverified · "+p.obstacles.map(name).joined(separator:", ")).foregroundStyle(.orange)}
                    if p.id==padID && p.obstacles.isEmpty {
                        Text("A removable tie goes through this slot. Dry-fit the base, check release access and leave room to unplug. Tie and fastening method still need testing.")
                        Button("Find the pad fit sample",systemImage:"folder") {review.revealTiePad(run,name:p.name)}
                    }
                }
            }
        }
    }
    private func result(_ proof:ConductorPlan.Repair,_ r:ConductorPlan.Run)->some View {
        VStack(alignment:.leading,spacing:6) {
            Text(proof.clear ? "This wire passed the geometry checks" : "This route still needs work")
                .font(.headline).foregroundStyle(proof.clear ? teal : .orange)
            if let old=proof.old_bend_mm,let new=proof.bend_mm {
                Text("Bend radius   "+mm(old)+" → "+mm(new))
            }
            if let old=proof.old_gap_mm,let new=proof.rechecked_gap_mm {
                Text("Gap to part   "+mm(old)+" → "+mm(new))
            }
            Text("Wire length   "+mm(proof.old_length_mm)+" → "+mm(proof.length_mm))
            Text("\(proof.tested) paths tried · \(proof.poses) poses checked · \(proof.remaining) other wires flagged").font(.callout)
            Text("Confirm the pins, tie access and unplugging slack on the bench.").font(.caption)
            Button(view=="Compare" ? "Hide previous path" : "Overlay previous path") {
                let show=view != "Compare"
                focus(r,"Route")
                if show {
                    view="Compare"
                    review.model?.previousWire(proof.old_trace_mm)
                }
            }.buttonStyle(.bordered)
            if view=="Compare" {Text("Orange dots · previous path     Teal · revision").font(.caption)}
        }.padding(10).frame(maxWidth:.infinity,alignment:.leading)
        .background(teal.opacity(0.09),in:RoundedRectangle(cornerRadius:8))
    }
    @ViewBuilder private func limits(_ r:ConductorPlan.Run)->some View {
        Text("Fit and slack").font(.headline)
        if let len=r.length_mm {
            Text("\(mm(len)) routed · "+(r.loop_mm.map{mm($0)+" loop included"} ?? "no service loop modeled")).bold()
        }
        if let extra=r.extra_mm,extra>0 { Text("\(mm(extra)) extra on the list only. Model where it will rest.").foregroundStyle(.orange) }
        if let s=r.restraints {
            if let w=s.worst {
                Text("Short by at least \(mm(s.short_mm)) between \(w.start) and \(w.end) in \(w.study). Move a tie or model a longer loop and retest.").foregroundStyle(.orange)
            } else if s.poses==0 {Text("Travel unknown. Test the moving end and unplugging clearance.")}
            else if !s.moving {Text("No relative motion at the supports in \(s.poses) poses. Unplugging slack is unverified.")}
            else {Text("No fixed span came up short in \(s.poses) poses. Verify flex and unplugging clearance.")}
        }
        if r.needsBend,let actual=r.bend_mm,let target=r.bend_target_mm {
            Text("Bend radius \(mm(actual)) · target \(mm(target)). Widen the turn and recheck.").foregroundStyle(.orange)
        }
        let hits=plan.fit.overlaps?.filter{$0.ids.contains(r.name)} ?? []
        if !hits.isEmpty {Text("Overlap · "+hits.flatMap(\.ids).map(name).joined(separator:", ")).foregroundStyle(.orange)}
        ForEach(Array((r.review ?? []).enumerated()),id:\.offset) { _,issue in
            if issue != "Bend below requested radius" || r.bend_target_mm == nil {
                let readable=(r.direct?.through ?? []).reduce(issue) { $0.replacingOccurrences(of:$1.id+" within ",with:ConductorPlan.label($1.part)+" gap ") }
                let note=plan.routes.reduce(readable) { $0.replacingOccurrences(of:$1.name+" within ",with:$1.title+" gap ") }
                Text(note + (issue.contains(" within ") ? (r.clearance_target_mm.map{" · target "+mm($0)} ?? "") : "")).foregroundStyle(.orange)
            }
        }
        if let flags=r.motion_flags,!flags.isEmpty {
            Text("Motion warnings · "+flags.joined(separator:", ")).foregroundStyle(.orange)
        }
    }
}

// Orthographic projection of the sampled sweep in assembly coordinates.
private struct RouteTrace:View {
    let points,crossings,pads:[[Double]]
    var body:some View {
        Canvas { context,size in
            let coords=points+crossings+pads
            guard coords.allSatisfy({$0.count==3}),let first=points.first,let last=points.last else{return}
            let lo=(0..<3).map{i in coords.map{$0[i]}.min() ?? 0}
            let span=(0..<3).map{i in (coords.map{$0[i]}.max() ?? 0)-lo[i]}
            let axes=(0..<3).sorted{span[$0]>span[$1]}
            let x=axes[0],y=axes[1]
            let scale=min((size.width-24)/max(1,span[x]),(size.height-19)/max(1,span[y]))
            func pt(_ a:[Double])->CGPoint {
                CGPoint(x:size.width/2+(a[x]-lo[x]-span[x]/2)*scale,
                        y:size.height/2-(a[y]-lo[y]-span[y]/2)*scale)
            }
            var wire=Path()
            wire.addLines(points.map(pt))
            context.stroke(wire,with:.color(OutpacePalette.teal),lineWidth:3)
            var line=Path()
            line.move(to:pt(first));line.addLine(to:pt(last))
            context.stroke(line,with:.color(.white.opacity(0.7)),style:StrokeStyle(lineWidth:1.5,dash:[4,4]))
            for (locations,ink) in [([first,last],Color.white),(pads,Color.yellow),(crossings,Color.red)] {
                for v in locations {
                    let p=pt(v)
                    context.fill(Path(ellipseIn:CGRect(x:p.x-4,y:p.y-4,width:8,height:8)),with:.color(ink))
                }
            }
        }.background(.black.opacity(0.22),in:RoundedRectangle(cornerRadius:7))
    }
}

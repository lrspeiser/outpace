import SwiftUI
import SceneKit

extension WorkResult {
    var isSweep:Bool {tool=="preview_sweep" || tool=="project_chat_motion"}

    static func sweepSummary(_ rows:[WorkResult]) -> String {
        let clear=rows.filter{$0.summary=="Nominal sweep clear"}.count
        let hits=rows.filter{($0.fields.first{$0.label=="Witness · Overlap mm3"}.flatMap{Double($0.value)} ?? 0)>0}
        let other=rows.count-clear-hits.count
        var lines=[String]()
        if let last=hits.last,let witness=TravelFinding(last) {
            lines.append("\(witness.pair) overlap in a tested position. That could stop the motion.")
        } else if !hits.isEmpty { lines.append("The check found solid overlap.") }
        if clear>0 {lines.append("\(clear) of \(rows.count) checks cleared the modeled motion.")}
        if other>0 {lines.append("\(other) checks could not confirm clearance. Contact alone doesn’t prove a jam.")}
        if !hits.isEmpty {lines.append("Compare the moving parts with the stopped position before changing the design.")}
        return lines.joined(separator:" ")
    }
}

/// Only replay supported single rigid joints, from the tested mesh and saved motion.
struct ReplayJoint {
    let axis:SIMD3<Float>
    let pivot:SIMD3<Float>?
    let travel:Float
    init?(_ data:Data,limit:Double?) {
        guard let value=try? JSONSerialization.jsonObject(with:data) as? JSONObject,
              value["secondary_frame"] as? String == nil,let joint=value["joint"] as? JSONObject else {return nil}
        func vector(_ name:String)->SIMD3<Float>? {
            guard let v=joint[name] as? [Double],v.count==3,v.allSatisfy({$0.isFinite && abs($0)<=5000}) else {return nil}
            return SIMD3(Float(v[0]),Float(v[2]),-Float(v[1]))
        }
        guard let direction=vector("axis"), abs(simd_length(direction)-1)<0.0001 else {return nil}
        axis=direction
        switch joint["kind"] as? String {
        case "slide":pivot=nil
        case "hinge":
            guard let p=vector("pivot_mm") else {return nil}
            pivot=p/1000
        default:return nil
        }
        guard let end=joint[pivot==nil ? "travel_mm":"travel_deg"] as? Double,
              end != 0,abs(end)<=(pivot==nil ? 3000:360),abs(limit ?? end)<=abs(end)+1e-6 else {return nil}
        travel=Float(limit ?? end)
    }
    func pose(_ home:simd_float4x4,_ fraction:Float) -> simd_float4x4 {
        var transform=home
        if let pivot {
            var rotation=simd_float4x4(simd_quatf(angle:travel*fraction*Float.pi/180,axis:axis))
            rotation.columns.3=SIMD4(pivot,1)-rotation*SIMD4(pivot,0)
            transform=rotation*home
        } else {transform.columns.3 += SIMD4(axis*(travel*fraction/1000),0)}
        return transform
    }
    func distance(_ fraction:Float)->String {
        (travel*fraction).formatted(.number.precision(.fractionLength(0...3)))+(pivot==nil ? " mm":"°")
    }
}

struct MotionPlayback:Identifiable {
    let id:String
    let record:MotionEvidence
    let joint:ReplayJoint
    let witness:TravelFinding?
    var title:String {
        if witness != nil {return "Overlap · " + (witness?.pair ?? "")}
        return (joint.pivot==nil ? "Slide ":"Rotate ") + joint.distance(1) + " · Clear"
    }
    static func choices(_ session:CheckSession,root:URL) -> [Self] {
        session.sweeps.reversed().compactMap { row in
            guard !Task.isCancelled, let work=row.work,
                  let record=MotionEvidence.load(session,root:root,work:work),let joint=record.joint else {return nil}
            return Self(id:row.id,record:record,joint:joint,witness:TravelFinding(work))
        }
    }
}

struct MotionPlayerView:View {
    let session:CheckSession
    let model:ReviewScene?
    @State private var choices=[MotionPlayback]()
    @State private var selected:String?
    @State private var display:ReviewScene?
    @State private var initial=[String:simd_float4x4]()
    @State private var isolate=false
    @State private var playing=false
    @State private var progress:Float=0
    @State private var loaded=false
    @State private var failed=false
    private var active:MotionPlayback? {choices.first{$0.id==selected}}
    private var pair:Set<String> {Set(active?.witness?.names ?? [])}
    private func position(_ fraction:Float) {
        guard let joint=active?.joint,let display else {return}
        progress=fraction
        SCNTransaction.begin()
        SCNTransaction.disableActions=true
        for node in display.scene.rootNode.childNodes {
            if let key=node.name,let home=initial[key] {node.simdTransform=joint.pose(home,fraction)}
        }
        SCNTransaction.commit()
    }

    private func frame() {
        guard let display else {return}
        let keys=isolate ? pair:Set(display.names)
        for node in display.scene.rootNode.childNodes where node.geometry != nil {
            if let name=node.name {node.isHidden = !keys.contains(name)}
        }
        display.frameIllustration(focus:isolate ? pair:[],aspect:1.4,margin:isolate ? 1.55:1.08)
    }
    private func prepare(_ choice:MotionPlayback) async {
        display=nil;playing=false;failed=false;progress=0;initial=[:];isolate=false
        do {
            let (bytes,graph)=try await Task.detached {
                let folder=AppPaths.workspace.appendingPathComponent("v2/"+choice.record.preview)
                guard let item=ReviewItem.load(folder:folder,sample:false),
                      item.id==choice.record.preview,item.projectID==session.key.project,item.branch==session.key.branch
                else {throw CocoaError(.fileReadCorruptFile)}
                return (try item.checkedViewer(),ComponentGraph.load(item.id))
            }.value
            try Task.checkCancellation()
            let source=try ReviewScene(data:bytes)
            let keys=Set(source.names)
            let visible=graph.map{$0.product.union($0.outside).union(pair)} ?? keys
            guard choice.record.moving.isSubset(of:keys),!choice.record.moving.isDisjoint(with:visible),
                  let copy=ReviewScene(guide:source,parts:visible,separated:false) else {throw CocoaError(.fileReadCorruptFile)}
            var poses=[String:simd_float4x4]()
            for node in copy.scene.rootNode.childNodes {
                guard let name=node.name,let material=node.geometry?.firstMaterial else {continue}
                if choice.record.moving.contains(name) {
                    poses[name]=node.simdTransform
                    material.diffuse.contents=ContactSection.colors[0]
                } else if pair.contains(name) {
                    material.diffuse.contents=ContactSection.colors[1]
                } else {material.diffuse.contents=NSColor(srgbRed:0.37,green:0.49,blue:0.55,alpha:1)}
            }
            initial=poses
            display=copy
            frame()
        } catch {if !Task.isCancelled {failed=true}}
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            if let active {
                Text("Will the moving parts clear each other?").font(.title3.bold())
                Picker("Replay",selection:$selected) {
                    ForEach(choices){choice in Text(choice.title).tag(Optional(choice.id))}
                }.accessibilityIdentifier("choose-motion")
                Text(active.record.label).font(.callout.bold())
                if let display {
                    CanvasView(model:display,reset:isolate ? 1:0,select:{_,_ in})
                        .frame(height:296).clipShape(RoundedRectangle(cornerRadius:10))
                    HStack {
                        Button(playing ? "Pause":progress>=1 ? "Replay":"Play") {
                            if progress>=1 {position(0)}
                            playing.toggle()
                        }.accessibilityIdentifier("play-motion")
                        Slider(value:Binding(get:{progress},set:{playing=false;position($0)}),in:0...1)
                            .accessibilityLabel("Motion position")
                        Text(active.joint.distance(progress)).monospacedDigit()
                    }
                    if !pair.isEmpty {
                        Button(isolate ? "Show test assembly":"Isolate "+(active.witness?.pair ?? "pair")) {isolate.toggle();frame()}
                            .accessibilityIdentifier("isolate-motion")
                    }
                    if let witness=active.witness {
                        Text(witness.pair + (witness.overlap ? " overlap at ":" lose clearance by ") + active.joint.distance(1) + " of travel.")
                            .font(.headline).foregroundStyle(.orange)
                        if let section=active.record.section {
                            Text("End of replay · Red shows the measured overlap").font(.caption)
                            SectionDrawing(section:section,cropped:true).frame(height:102)
                        }
                    } else {Label("This modeled motion cleared.",systemImage:"checkmark.circle").foregroundStyle(OutpacePalette.teal)}
                    Text("Teal parts move. Drag the slider to inspect the saved test. Playback is slowed for review and does not predict forces or speed.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                } else if failed { Text("The tested CAD isn’t available for playback.") }
                else {ProgressView()}
            } else if !loaded {ProgressView("Matching tests to saved CAD…")}
            else if let travel=session.travel {MotionWalkthrough(session:session,finding:travel,model:model)}
            else {Text(WorkResult.sweepSummary(session.sweeps.compactMap(\.work)))}
        }.task {
            let root=AppPaths.workspace.appendingPathComponent("v2")
            let options=await Task.detached { [session] in MotionPlayback.choices(session,root:root) }.value
            guard !Task.isCancelled else {return}
            choices=options;selected=options.first?.id;loaded=true
        }.task(id:selected) {if let active {await prepare(active)}}
         .task(id:playing) {
            guard playing else {return}
            while !Task.isCancelled,playing,progress<1 {
                try? await Task.sleep(for:.milliseconds(33))
                if !Task.isCancelled && playing {position(min(1,progress+1/90))}
            }
            if !Task.isCancelled {playing=false}
         }.onDisappear{playing=false}
    }
}

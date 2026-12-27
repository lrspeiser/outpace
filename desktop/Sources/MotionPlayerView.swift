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
        if let witness {return (witness.overlap ? "Overlap · " : "Gap lost · ") + witness.pair}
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

enum MotionVisibility:String,CaseIterable {
    case inside="See through", only="Isolate", solid="Test assembly"
}

extension MotionPlayback {
    var focus:Set<String> {witness.map {Set($0.names)} ?? record.moving}
    var watch:String {
        if let witness, let a=witness.names.first(where:record.moving.contains),
           let b=witness.names.first(where:{!record.moving.contains($0)}) {
            return "Watch the teal " + SceneContents.label(a) + " move relative to the blue " + SceneContents.label(b) + ". Pause to inspect the gap."
        }
        return "Follow the teal parts as they " + (joint.pivot == nil ? "slide " : "rotate ") + joint.distance(1) + ". Look for the closest approach."
    }

    /// Display-only layers on the replay copy. Keep one camera for the full
    /// stroke so fitting the moving parts cannot visually cancel the motion.
    func reveal(in scene:ReviewScene,mode:MotionVisibility,hidden:Set<String>,aspect:Float,reset:Bool) {
        let focus=focus.intersection(scene.names)
        SCNTransaction.begin()
        SCNTransaction.disableActions=true
        defer {SCNTransaction.commit()}
        for node in scene.scene.rootNode.childNodes {
            guard let name=node.name,let material=node.geometry?.firstMaterial else {continue}
            let context = !focus.contains(name)
            let ghost = context && mode == .inside
            node.isHidden = hidden.contains(name) || (context && mode == .only)
            node.renderingOrder = ghost ? 1:0
            material.transparency = ghost ? 0.075:1
            material.writesToDepthBuffer = !ghost
            material.isDoubleSided = !ghost
            material.diffuse.contents = !context && record.moving.contains(name) ? ContactSection.colors[0] :
                !context ? ContactSection.colors[1] : NSColor(srgbRed:0.37,green:0.49,blue:0.55,alpha:1)
        }
        guard reset else {return}
        let keys=mode == .solid ? Set(scene.names):focus
        var boxes=[Bounds]()
        if let fixed=scene.combinedBounds(keys.subtracting(record.moving)) {boxes.append(fixed)}
        if let moving=scene.combinedBounds(keys.intersection(record.moving)) {
            let steps=joint.pivot == nil ? 1:32
            var path=Bounds()
            for i in 0...steps {
                let transform=joint.pose(matrix_identity_float4x4,Float(i)/Float(steps))
                for point in moving.corners {
                    let p=transform*SIMD4(point,1)
                    path.include(SIMD3(p.x,p.y,p.z))
                }
            }
            boxes.append(path)
        }
        // Look across a slide, and down a hinge axis, leaving a small
        // oblique angle so even thin faces still have depth.
        let side=simd_normalize(simd_cross(joint.axis,abs(joint.axis.y)<0.85 ? SIMD3<Float>(0,1,0):SIMD3<Float>(1,0,1)))
        let eye=joint.pivot == nil ? simd_normalize(side+0.16*joint.axis):simd_normalize(joint.axis+0.28*side)
        scene.frameIllustration(focus:keys,aspect:aspect,eye:mode == .solid ? nil:eye,margin:1.10,sweep:boxes)
    }
}

struct MotionPlayerView:View {
    let session:CheckSession
    let model:ReviewScene?
    @State private var choices=[MotionPlayback]()
    @State private var selected:String?
    @State private var display:ReviewScene?
    @State private var initial=[String:simd_float4x4]()
    @State private var mode=MotionVisibility.inside
    @State private var hidden=Set<String>()
    @State private var picked:String?
    @State private var cameraReset=0
    @State private var aspect:Float=1.4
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

    private func frame(reset:Bool=true) {
        guard let display, let active else {return}
        active.reveal(in:display,mode:mode,hidden:hidden,aspect:aspect,reset:reset)
        if reset { cameraReset += 1 }
    }

    @ViewBuilder private var layers:some View {
        Picker("View",selection:$mode) {
            ForEach(MotionVisibility.allCases,id:\.self) { mode in Text(mode.rawValue).tag(mode) }
        }.labelsHidden().pickerStyle(.segmented).accessibilityLabel("Motion visibility")
         .accessibilityIdentifier("motion-layers")
         .onChange(of:mode) { _,_ in picked=nil;hidden=[];frame() }
        HStack {
            if let picked {
                Button("Hide " + SceneContents.label(picked)) {
                    hidden.insert(picked);self.picked=nil;frame(reset:false)
                }.lineLimit(1).help("Hide just this part in the replay")
                    .disabled(active?.focus.subtracting(hidden).subtracting([picked]).isEmpty == true)
            } else {
                Text("Select a part to hide it. Drag to rotate.").font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if !hidden.isEmpty {
                Button("Restore \(hidden.count)") {hidden=[];picked=nil;frame(reset:false)}
            }
            Button("Refit") {frame()}.help("Return the camera to the full path")
        }.controlSize(.small)
    }

    private func prepare(_ choice:MotionPlayback) async {
        display=nil;playing=false;failed=false;progress=0;initial=[:];mode = .inside;hidden=[];picked=nil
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
            let visible=(graph.map{$0.product.union($0.outside).union(pair)} ?? keys).intersection(keys)
            guard pair.isSubset(of:keys),choice.record.moving.isSubset(of:keys),!choice.record.moving.isDisjoint(with:visible),
                  let copy=ReviewScene(guide:source,parts:visible,separated:false) else {throw CocoaError(.fileReadCorruptFile)}
            var poses=[String:simd_float4x4]()
            for node in copy.scene.rootNode.childNodes {
                if let name=node.name,choice.record.moving.contains(name) {poses[name]=node.simdTransform}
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
                    Text(active.watch).font(.callout).fixedSize(horizontal:false,vertical:true)
                    GeometryReader { size in
                        CanvasView(model:display,reset:cameraReset,select:{key,_ in picked=key})
                            .onChange(of:size.size,initial:true) { _,v in
                                guard v.width>0,v.height>0 else {return}
                                aspect=Float(v.width/v.height);frame()
                            }
                    }.frame(height:298).clipShape(RoundedRectangle(cornerRadius:10))
                    HStack {
                        Button(playing ? "Pause":progress>=1 ? "Replay":"Play") {
                            if progress>=1 {position(0)}
                            playing.toggle()
                        }.accessibilityIdentifier("play-motion")
                        Slider(value:Binding(get:{progress},set:{playing=false;position($0)}),in:0...1)
                            .accessibilityLabel("Motion position")
                        Text(active.joint.distance(progress)).monospacedDigit()
                    }
                    layers
                    if let witness=active.witness {
                        Text(witness.pair + (witness.overlap ? " overlap at ":" lose clearance by ") + active.joint.distance(1) + " of travel.")
                            .font(.headline).foregroundStyle(.orange)
                        if let section=active.record.section {
                            Text("End of replay · Red shows the measured overlap").font(.caption)
                            SectionDrawing(section:section,cropped:true).frame(height:102)
                        }
                    } else {Label("This modeled motion cleared.",systemImage:"checkmark.circle").foregroundStyle(OutpacePalette.teal)}
                    Text("Drag the slider to inspect travel. This slowed replay uses the saved test geometry. Hiding parts leaves the original test unchanged.")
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

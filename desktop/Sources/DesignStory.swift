import SwiftUI
import SceneKit
import Combine

/// A result and its samples travel together in the originating chat.
struct TurnReplay: Codable {
    let run, engine, floor, direction, forward: String
    let loads: [String]
    let retained: Int
    let speed, radius, friction, turn_seconds: Double
    let first_exit_s, first_contact_s: [String:Double]
    let proxy_contacts: [String]
    let frames: [[Double]]

    var valid: Bool {
        guard (1...8).contains(loads.count), Set(loads).count == loads.count,
              (2...180).contains(frames.count), (0...loads.count).contains(retained),
              retained == loads.count-first_exit_s.count,
              Set(first_exit_s.keys).isSubset(of:Set(loads)),
              frames.allSatisfy({$0.count==loads.count*3+2 && $0.allSatisfy{$0.isFinite && abs($0)<1e7}}),
              frames[0][0]==0, (0.05...10).contains(frames.last![0]),
              zip(frames,frames.dropFirst()).allSatisfy({$0[0]<$1[0]}) else {return false}
        return true
    }
    var summary:String {
        let label=SceneContents.label(floor)
        let first = first_exit_s.values.min().map{String(format:" First exit at %.2f s.",$0)} ?? ""
        return "\(retained) of \(loads.count) stayed on \(label) in the simulated \(direction) turn." + first
    }
    func sample(_ t:Double) -> [Double] {
        guard let j=frames.firstIndex(where:{$0[0]>=t}) else {return frames.last!}
        if j==0 {return frames[0]}
        let a=frames[j-1], b=frames[j], w=(t-a[0])/(b[0]-a[0])
        return zip(a,b).map{$0+($1-$0)*w}
    }
}

struct CADChange {
    let earlier, result:ReviewItem
    let keys:Set<String>
    let subject:String
    let frame:Bounds
    let added,removed:Int

    init?(_ before:ReviewItem, _ after:ReviewItem, model:ReviewScene) {
        guard before.id != after.id, before.projectID==after.projectID, before.branch==after.branch,
              !before.iteration, let old=try? ReviewScene(data:before.checkedViewer()) else {return nil}
        let a=SceneContents.load(before,names:old.names)
        let b=SceneContents.load(after,names:model.names)
        let fresh=b.product.subtracting(a.product), lost=a.product.subtracting(b.product)
        let touched=model.changedParts(since:old).intersection(b.product).union(lost)
        guard !touched.isEmpty, touched.count<=32,
              !a.product.intersection(b.product).subtracting(touched).isEmpty else {return nil}
        var region=Bounds()
        for scene in [old,model] {
            if let box=scene.combinedBounds(touched.intersection(scene.names)) {
                region.include(box.lo); region.include(box.hi)
            }
        }
        guard region.lo.x.isFinite else {return nil}
        earlier=before;result=after;keys=touched;frame=region
        added=fresh.count;removed=lost.count
        let types=Set(touched.compactMap{b.partTypes[$0] ?? a.partTypes[$0]})
        if types.count==1,let key=types.first {
            subject=SceneContents.label(key)+(touched.count>1 ? " × \(touched.count)" : "")
        } else { subject="\(touched.count) parts" }
    }
}

private struct StoryScene:NSViewRepresentable {
    let model:ReviewScene
    let region:Bounds
    var full=false
    var trace:TurnReplay?=nil
    var time=0.0
    var accent=Set<String>()
    func makeNSView(context:Context) -> SCNView {
        let view=SCNView()
        view.antialiasingMode = .multisampling4X
        view.backgroundColor=NSColor(srgbRed:0.09,green:0.14,blue:0.17,alpha:1)
        view.allowsCameraControl=true
        return view
    }
    func updateNSView(_ view:SCNView,context:Context) {
        let first=view.scene !== model.scene
        if first {
            view.scene=model.scene; view.pointOfView=model.camera
            view.defaultCameraController.interactionMode = .orbitTurntable
        }
        let size=view.bounds.size
        let aspect=size.height>0 ? Float(size.width/size.height) : 1
        model.presentStory(region:region,full:full,accent:accent,trace:trace,time:time,
                           aspect:max(0.5,aspect),configure:first)
        if first {view.defaultCameraController.target=SCNVector3((region.lo+region.hi)/2)}
        view.needsDisplay=true
    }
}

struct ChangeView: View {
    let change:CADChange
    @State private var earlier:ReviewScene?
    @State private var result:ReviewScene?
    @State private var stage=1
    @State private var full=false
    @State private var failed=false
    var body:some View {
        VStack(spacing:12) {
            HStack {
                Text(change.subject).font(.headline)
                Spacer()
                Toggle("Whole model",isOn:$full).toggleStyle(.button)
            }
            Picker("View",selection:$stage) {
                Text("Before").tag(0)
                Text("Changes").tag(1)
                Text("After").tag(2)
            }.pickerStyle(.segmented).labelsHidden()
            if let model=stage==0 || (stage==1 && change.removed==change.keys.count) ? earlier : result {
                StoryScene(model:model,region:change.frame,full:full,accent:stage==1 ? change.keys : [])
                    .id("\(stage)-\(full)").clipShape(RoundedRectangle(cornerRadius:10))
            } else if failed {
                Text("This comparison needs both saved versions. Return to Shared CAD.").frame(maxHeight:.infinity)
            } else { ProgressView().frame(maxHeight:.infinity) }
            Text(stage==0 ? "Previous CAD" : stage==2 ? "Updated CAD preview" :
                 change.added==change.keys.count ? "New parts in teal" :
                 change.removed==change.keys.count ? "Removed parts in teal on the previous CAD" :
                 "\(change.added) added · \(change.removed) removed · Updated parts in teal")
                .foregroundStyle(.secondary)
        }.padding(14).task {
            do {
                earlier=try ReviewScene(data:change.earlier.checkedViewer())
                result=try ReviewScene(data:change.result.checkedViewer())
                earlier?.prepareStory(change.earlier)
                result?.prepareStory(change.result)
            } catch { failed=true }
        }
    }
}

struct TurnView:View {
    let test:TurnReplay
    let item:ReviewItem
    @State private var model:ReviewScene?
    @State private var region=Bounds()
    @State private var time=0.0
    @State private var playing=false
    @State private var full=false
    @State private var last=Date()
    @State private var failed=false
    @State private var details=false
    private let clock=Timer.publish(every:1/30.0,on:.main,in:.common).autoconnect()
    private var length:Double {test.frames.last?[0] ?? 1}
    private var exits:Int {test.first_exit_s.values.filter{$0<=time}.count}
    private var count:String { "\(test.loads.count-exits) of \(test.loads.count) stayed in" }
    var body:some View {
        VStack(alignment:.leading,spacing:10){
            HStack {
                Label("90° \(test.direction) turn",systemImage:test.direction=="left" ? "arrow.turn.up.left" : "arrow.turn.up.right").font(.headline)
                Spacer()
                Toggle("Whole model",isOn:$full).toggleStyle(.button)
            }
            Text(String(format:"%.2g m/s   ·   %.3g m radius   ·   ¼ speed playback",test.speed,test.radius)).foregroundStyle(.secondary)
            if let model {
                ZStack(alignment:.topLeading) {
                    StoryScene(model:model,region:region,full:full,trace:test,time:time)
                        .id(full).clipShape(RoundedRectangle(cornerRadius:10))
                    HStack {
                        Text(count).foregroundStyle(exits==0 ? OutpacePalette.teal : .orange)
                        Spacer()
                        Text("\(Int(abs(test.sample(time)[1]).rounded()))°").monospacedDigit()
                    }.font(.title3.bold()).padding(12).allowsHitTesting(false)
                }
            } else if failed {
                Text("Couldn’t match this replay to its saved CAD. Reopen the version and run the turn again.").frame(maxHeight:.infinity)
            } else { ProgressView().frame(maxHeight:.infinity) }
            HStack {
                Button {
                    if time >= length {time=0}
                    playing.toggle();last=Date()
                } label:{ Label(playing ? "Pause" : (time>=length ? "Replay":"Play"),
                                 systemImage:playing ? "pause.fill":"play.fill") }
                  .disabled(model==nil).accessibilityIdentifier("turn-play")
                Slider(value:$time,in:0...length,onEditingChanged:{_ in playing=false})
                Text(String(format:"%.2f s",time)).monospacedDigit()
            }
            Text(time>=length ? test.summary : "Gold marks the load. Red means it left the support at least once.")
                .fixedSize(horizontal:false,vertical:true)
            DisclosureGroup("Model and limits",isExpanded:$details) {
                VStack(alignment:.leading,spacing:4) {
                    Text("\(test.engine) · Rolling spheres · Friction \(test.friction, specifier:"%.2f")")
                    Text("The centre must stay above \(SceneContents.label(test.floor)) throughout the turn and 0.45 s of coasting. Crossing the edge counts even if another part catches it.")
                    Text("Assumes level travel, rigid parts and fixed grip. Check real deformation, bounce and drive slip separately.")
                    if !test.proxy_contacts.isEmpty {
                        Text("Approximate contact shapes: " + test.proxy_contacts.map(SceneContents.label).joined(separator:", ")).foregroundStyle(.orange)
                    }
                }.font(.callout).foregroundStyle(.secondary)
            }
        }.padding(14).task {
            guard test.valid, test.run==item.id else {failed=true;return}
            do {
                let scene=try ReviewScene(data:item.checkedViewer())
                guard let box=scene.combinedBounds(Set(test.loads+[test.floor])) else {failed=true;return}
                region=box
                scene.prepareStory(item)
                scene.markCarrier(item,test:test)
                model=scene
                time=0;last=Date();playing=true
            } catch {failed=true}
        }.onReceive(clock) { now in
            guard playing else {return}
            time=min(length,time+max(0,min(0.15,now.timeIntervalSince(last)))/4)
            last=now
            if time>=length {playing=false}
        }
    }
}

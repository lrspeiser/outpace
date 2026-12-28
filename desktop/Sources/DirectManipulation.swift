import SwiftUI
import SceneKit

/// A screen drag constrains one world CAD axis. Freeze the projection at mouse
/// down so moving the handle itself never feeds back into the distance.
struct DragAxis {
    let index:Int
    let unit:CGPoint
    let pointsPerMM, depthSlope:CGFloat
    init?(_ index:Int, vector:CGPoint, slope:CGFloat) {
        let magnitude=hypot(vector.x,vector.y)
        guard magnitude.isFinite, magnitude > 0.0001, slope.isFinite else { return nil }
        self.index=index
        unit=CGPoint(x:vector.x/magnitude,y:vector.y/magnitude)
        pointsPerMM=magnitude
        depthSlope=slope
    }
    func shift(_ drag:CGSize, snap:Double) -> Double? {
        let projected=drag.width*unit.x + drag.height*unit.y
        let denominator=pointsPerMM - projected*depthSlope
        guard denominator > 0 else { return nil }
        let mm=Double(projected/denominator)
        return snap > 0 ? (mm/snap).rounded()*snap : mm
    }
    static func message(_ key:String, _ delta:[Double]) -> String {
        let vector=delta.map { String($0) }.joined(separator:", ")
        return "I dragged \(key) to a new position. Adjust its mounts and check the fit. Keep the original and show me a preview.\n\nDrag from the displayed CAD · XYZ offset in mm [\(vector)]."
    }
}

private struct DragProjection {
    let origin:CGPoint
    let axes:[DragAxis]
    init?(_ model:ReviewScene, _ key:String, _ delta:[Double], _ size:CGSize) {
        guard let centre=model.centre(of:key),let view=model.drawingView,
              let camera=view.pointOfView else {return nil}
        let p=centre+SIMD3<Float>(Float(delta[0]),Float(delta[2]),-Float(delta[1]))/1000
        let depth = -camera.simdConvertPosition(p,from:nil).z
        let a=view.projectPoint(SCNVector3(p))
        guard depth>0,(0...1).contains(a.z),a.x.isFinite,a.y.isFinite else { return nil }
        origin=CGPoint(x:a.x,y:size.height-a.y)
        let directions:[SIMD3<Float>]=[.init(1,0,0),.init(0,0,-1),.init(0,1,0)]
        axes=directions.enumerated().compactMap { i,dir in
            let slope = camera.camera?.usesOrthographicProjection == true ? 0 :
                CGFloat(-camera.simdConvertVector(dir,from:nil).z/(1000*depth))
            let step=min(1,CGFloat(depth)*100)
            let b=view.projectPoint(SCNVector3(p+dir*Float(step/1000)))
            let factor=(1+slope*step)/step
            let vector=CGPoint(x:(b.x-a.x)*factor,y:(a.y-b.y)*factor)
            return DragAxis(i,vector:vector,slope:slope)
        }
    }
}

struct MovePalette:View {
    @ObservedObject var state:ReviewState
    let model:ReviewScene
    let key:String
    let measures:DisplayUnits
    let ready:Bool
    let expand:()->Void
    let submit:(String)->Bool
    @State private var moving=false
    @State private var focused=false
    @State private var snap=false
    @State private var gesture:(axis:DragAxis,start:[Double])?
    @State private var warning=""
    private var shifted:Bool { state.delta.contains(where:{$0 != 0}) }
    private let names=["X","Y","Z"]
    private let colors=[Color(red:1,green:0.55,blue:0.42),OutpacePalette.teal,Color.cyan]
    private var increment:Double { measures == .metric ? 0.5 : 0.025*25.4 }
    private func focus(_ on:Bool) {
        focused=on
        if on { expand() }
        state.focusForMove(on ? key:nil)
    }
    private func change(_ axis:DragAxis,_ translation:CGSize?) {
        guard let translation else { gesture=nil;return }
        guard state.part==key, state.model === model else {return}
        if gesture==nil { gesture=(axis,state.delta) }
        guard let g=gesture,g.axis.index==axis.index,
              let shift=g.axis.shift(translation,snap:snap ? increment:0) else {return}
        let value=((g.start[axis.index]+shift)*10000).rounded()/10000
        warning=abs(value)>1000 ? "Move up to 1,000 mm at a time." : ""
        if warning.isEmpty {state.dragOffset(axis.index,value,from:g.start)}
    }
    @ViewBuilder private func arrows(_ screen:DragProjection)->some View {
        let maxScale=screen.axes.map(\.pointsPerMM).max() ?? 0
        ForEach(screen.axes.filter{$0.pointsPerMM>maxScale*0.13},id:\.index) { axis in
            let p=screen.origin
            let end=CGPoint(x:p.x+axis.unit.x*76,y:p.y+axis.unit.y*76)
            let color=colors[axis.index]
            Path { path in path.move(to:p);path.addLine(to:end) }
                .stroke(color,style:StrokeStyle(lineWidth:3,lineCap:.round))
                .shadow(color:.black,radius:2).allowsHitTesting(false)
            Text(names[axis.index]).font(.headline.bold()).foregroundStyle(Color.black)
                .frame(width:32,height:32).background(color,in:Circle())
                .overlay(Circle().stroke(.white,lineWidth:1.5)).shadow(color:.black,radius:4)
                .frame(width:42,height:42).contentShape(Circle())
                .overlay(MoveHandle { change(axis,$0) }).position(end)
                .help("Drag along the "+names[axis.index]+" axis in either direction")
        }
        Circle().fill(.white).frame(width:8,height:8).position(screen.origin).allowsHitTesting(false)
    }
    private var readout:String {
        if !shifted { return "Drag a colored handle" }
        return names.indices.filter{state.delta[$0] != 0}.map{names[$0]+" "+measures.length(state.delta[$0])}.joined(separator:"  ")
    }
    private var controls:some View {
            VStack(spacing:6) {
                HStack(spacing:10) {
                    Text(SceneContents.label(key)).font(.headline).lineLimit(1).truncationMode(.middle)
                    Button { moving.toggle(); if moving {expand()} } label:{
                        Label(moving ? "Orbit" : "Move",systemImage:moving ? "rotate.3d":"arrow.up.and.down.and.arrow.left.and.right")
                    }.help(moving ? "Hide the drag handles" : "Drag the part along a colored axis")
                    Button { focus(!focused) } label:{ Label(focused ? "Show all":"X-ray",systemImage:"viewfinder") }
                        .help("Zoom in and see the selected part through its neighbors")
                    Button { state.select(nil) } label:{Image(systemName:"xmark")}.help("Discard the position and close")
                }.fixedSize(horizontal:false,vertical:true)
                if moving {
                    HStack {
                        Text(readout)
                            .monospacedDigit().foregroundStyle(.white)
                        Toggle("Snap "+measures.length(increment),isOn:$snap).toggleStyle(.checkbox)
                    }.font(.callout)
                }
                if shifted {
                    HStack {
                        Button("Undo") { _=state.undoOffset() }
                        Button("Adjust mounts & check fit") {
                            guard ready,state.part==key,state.model === model else{return}
                            if submit(DragAxis.message(key,state.delta)) {
                                state.select(nil)
                            } else {warning="Check the chat connection and try again."}
                        }.buttonStyle(.borderedProminent).disabled(!ready || gesture != nil)
                    }
                    Text(ready ? "Preview only · original stays saved" : "Finish the current chat or draft to send this move.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if !warning.isEmpty {Text(warning).font(.caption).foregroundStyle(.orange)}
            }.controlSize(.small).padding(.horizontal,12).padding(.vertical,9)
    }
    var body:some View {
        GeometryReader { geo in
            if moving {
                TimelineView(.animation(minimumInterval:1.0/30)) { _ in
                    if let screen=DragProjection(model,key,state.delta,geo.size) { ZStack { arrows(screen) } }
                }
            }
            controls
                .frame(maxWidth:min(390,max(260,geo.size.width-16)))
                .background(Color(white:0.09).opacity(0.97),in:RoundedRectangle(cornerRadius:14))
                .overlay(RoundedRectangle(cornerRadius:14).stroke(OutpacePalette.teal.opacity(0.7)))
                .shadow(radius:6).padding(.bottom,38)
                .frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.bottom)
        }
        .onDisappear {
            if focused {
                if state.model === model {state.focusForMove(nil)}
                else {model.revealForMove(nil)}
            }
        }
    }
}

/// Track pointer displacement in fixed window coordinates while SwiftUI
/// continually repositions the handle around the translated solid.
private struct MoveHandle:NSViewRepresentable {
    let move:(CGSize?)->Void
    final class Handle:NSView {
        var move:((CGSize?)->Void)?
        var origin:NSPoint?
        override func resetCursorRects() {addCursorRect(bounds,cursor:.openHand)}
        override func mouseDown(with event:NSEvent) {origin=event.locationInWindow}
        override func mouseDragged(with event:NSEvent) {
            guard let origin else {return}
            move?(CGSize(width:event.locationInWindow.x-origin.x,height:origin.y-event.locationInWindow.y))
        }
        override func mouseUp(with event:NSEvent) {origin=nil; move?(nil)}
    }
    func makeNSView(context:Context)->Handle {Handle()}
    func updateNSView(_ nsView:Handle,context:Context) {nsView.move=move}
}

struct MountReceipt:Equatable {
    let post:String
    let gaps:[String:Double]
    init?(_ manifest:JSONObject) {
        guard let report=manifest["assembly_check"] as? JSONObject,
              let name=report["post"] as? String,let values=report["gaps_mm"] as? [String:Double],
              !values.isEmpty,let digest=report["step_sha256"] as? String,
              (manifest["sha256"] as? [String:String])?["assembly.step"]==digest else {return nil}
        post=name;gaps=values
    }
}

/// Inspect the actual rebuilt mesh, isolated from the main viewer's hide list,
/// camera, scale comparison, selection and offset preview.
struct MountInspection:View {
    let receipt:MountReceipt
    let item:ReviewItem
    let measures:DisplayUnits
    @State private var detail:ReviewScene?
    @State private var selected:String?
    @State private var failed=false
    @State private var reset=0
    private func frame(_ name:String?) {
        selected=name
        detail?.showMount(receipt.post,plates:Set(receipt.gaps.keys),selected:name)
        reset += 1
    }
    var body:some View {
        if let detail {
            ZStack {
                OutpacePalette.surface
                CanvasView(model:detail,reset:reset,select:{ key,_ in
                    if let key,receipt.gaps[key] != nil {frame(key)}
                })
                VStack {
                    HStack {
                        Text(SceneContents.label(receipt.post)+" · STEP fit").font(.headline)
                        Spacer()
                        Button("Back to assembly") {self.detail=nil}
                    }.padding(10).background(.black.opacity(0.85))
                    Spacer()
                    VStack(alignment:.leading,spacing:6) {
                        HStack {
                            Button("All mounts") {frame(nil)}
                            Text("Select a plate to inspect its gap").foregroundStyle(.secondary)
                        }
                        ScrollView(.horizontal,showsIndicators:true) {
                            HStack {
                                ForEach(receipt.gaps.keys.sorted(),id:\.self) { part in
                                    Button {frame(part)} label:{
                                        VStack {
                                            Text(SceneContents.label(part))
                                            Text(measures.length(receipt.gaps[part] ?? 0)).bold()
                                        }.padding(4)
                                    }.tint(selected==part ? OutpacePalette.teal:Color.secondary)
                                }
                            }
                        }.fixedSize(horizontal:false,vertical:true)
                        Text("Static gaps only · strength and motion still need testing.").font(.caption)
                    }.padding(10).background(.black.opacity(0.9),in:RoundedRectangle(cornerRadius:10))
                }.padding(10)
            }
        } else {
            VStack {
                HStack {
                    Spacer()
                    Button {
                        do {
                            let scene=try ReviewScene(data:item.checkedViewer())
                            scene.setAssemblyColors(nil,muted:true)
                            detail=scene
                            frame(nil)
                        } catch {failed=true}
                    } label:{
                        Label(failed ? "Couldn’t open the mesh" : "Inspect \(receipt.gaps.count) mounts",systemImage:"scope")
                    }.buttonStyle(.borderedProminent)
                }
                Spacer()
            }.padding(.trailing,16).padding(.top,61)
        }
    }
}

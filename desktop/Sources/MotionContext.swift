import SwiftUI
import SceneKit

/// Draw only the closed polylines written by motion_section.py. No SVG document,
/// external links, text or scripts are loaded into a browser or image decoder.
struct ContactSection {
    let paths:[CGPath]
    static let colors = [NSColor(srgbRed:0.27,green:0.85,blue:0.77,alpha:1),
                         NSColor(srgbRed:0.62,green:0.72,blue:1,alpha:1),
                         NSColor(srgbRed:1,green:0.42,blue:0.30,alpha:1)]
    init?(_ data:Data) {
        guard data.count <= 2_000_000, let svg=String(data:data,encoding:.utf8) else {return nil}
        let shapes=svg.components(separatedBy:"<path d=\"").dropFirst()
        guard shapes.count == 3 else {return nil}
        var result=[CGPath]()
        for element in shapes {
            let path=CGMutablePath()
            guard let commands=element.split(separator:"\"",maxSplits:1).first else {return nil}
            var pending:CGFloat?
            var move=false
            for token in commands.split(separator:" ") {
                if token=="Z" { guard pending==nil else {return nil}; path.closeSubpath();continue }
                if let x=pending {
                    guard let y=Double(token), (-1...561).contains(y) else {return nil}
                    let point=CGPoint(x:x,y:y)
                    if move {path.move(to:point)} else {path.addLine(to:point)}
                    pending=nil
                } else {
                    guard let cmd=token.first, cmd=="M" || cmd=="L",
                          let x=Double(token.dropFirst()), (-1...1001).contains(x) else {return nil}
                    move=cmd=="M"; pending=x
                }
            }
            guard !path.isEmpty, pending==nil, !path.boundingBoxOfPath.isEmpty else {return nil}
            result.append(path)
        }
        paths=result
    }
}

struct SectionDrawing:View {
    let section:ContactSection
    let cropped:Bool
    var body:some View {
        Canvas { context,size in
            let area=section.paths[2].boundingBoxOfPath
            let box=cropped ? area.insetBy(dx:-max(24,area.width*0.35),dy:-max(24,area.height*0.55)) :
                section.paths.reduce(CGRect.null){$0.union($1.boundingBoxOfPath)}.insetBy(dx:-12,dy:-12)
            let scale=min(size.width/box.width,size.height/box.height)
            context.translateBy(x:size.width/2,y:size.height/2)
            context.scaleBy(x:scale,y:scale)
            context.translateBy(x:-box.midX,y:-box.midY)
            for (i,shape) in section.paths.enumerated() {
                let path=Path(shape),color=Color(nsColor:ContactSection.colors[i])
                context.fill(path,with:.color(color.opacity(i==2 ? 1:0.72)),style:.init(eoFill:true))
                context.stroke(path,with:.color(color),lineWidth:(i==2 ? 2:1)/scale)
            }
        }.background(MiniCanvas.paper).clipShape(RoundedRectangle(cornerRadius:10))
    }
}

/// Receipts before 0.19.104 lack a motion ID. Only accept a unique match
/// on a checkpoint in this conversation, for this project, branch and measurement.
struct MotionEvidence {
    let label:String
    let moving:Set<String>
    let section:ContactSection?
    let preview:String
    let canLocate:Bool

    let joint:ReplayJoint?
    static func load(_ session:CheckSession, root:URL, work:WorkResult?=nil) -> MotionEvidence? {
        let finding=work == nil ? session.travel:work.flatMap(TravelFinding.init)
        let pointer=work?.motionRun ?? finding?.motionID
        guard finding != nil || work?.summary=="Nominal sweep clear" else {return nil}
        func valid(_ id:String) -> Bool {id.wholeMatch(of:#/[a-f0-9]{32}/#) != nil}
        func manifest(_ id:String) -> JSONObject? {
            guard valid(id) else {return nil}
            let url=root.appendingPathComponent(id).appendingPathComponent("manifest.json")
            guard let len=try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize, len < 8_388_608 else {return nil}
            let m=json(url)
            guard m["run"] as? String == id, m["project"] as? String == session.key.project,
                  (m["branch"] as? String ?? "main")==session.key.branch else {return nil}
            return m
        }
        func read(_ id:String,_ file:String,_ m:JSONObject) -> Data? {
            let url=root.appendingPathComponent(id).appendingPathComponent(file)
            guard let len=try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize, len <= (file=="motion.json" ? 32_000_000:2_000_000) else {return nil}
            return try? ReviewItem.checkedFile(url,manifest:m)
        }
        func matches(_ report:JSONObject) -> Bool {
            guard let finding else {
                func field(_ name:String)->String? {work?.fields.first{$0.label==name}?.value}
                guard let count=field("Query count").flatMap(Int.init),let pairs=field("Total pairs").flatMap(Int.init) else {return false}
                return report["status"] as? String=="clear" && report["unit"] as? String==field("Unit") &&
                    report["query_count"] as? Int==count && report["total_pairs"] as? Int==pairs
            }
            guard report["status"] as? String=="blocked",report["unit"] as? String==finding.unit,
                  let w=report["witness"] as? JSONObject, w["pair"] as? [String]==finding.names,
                  let at=w["at"] as? Double, let v=w["overlap_mm3"] as? Double,
                  let range=w["pair_first_gap_loss"] as? [Double],range.count==2 else {return false}
            return zip([at,v]+range,[finding.at,finding.volume,finding.low,finding.high]).allSatisfy { abs($0-$1)<1e-10 }
        }
        let ids:[String]
        if let exact=pointer {ids=[exact]}
        else {ids=(try? FileManager.default.contentsOfDirectory(atPath:root.path)) ?? []}
        var result:MotionEvidence?
        for id in ids where valid(id) {
            if Task.isCancelled {return nil}
            if pointer==nil && !FileManager.default.fileExists(atPath:root.appendingPathComponent(id+"/motion.json").path) {continue}
            guard let m=manifest(id),m["status"] as? String=="preview_motion",
                  let target=m["selected"] as? String,session.previews.contains(target),
                  let preview=manifest(target),let revision=preview["revision"] as? String,
                  revision==m["revision"] as? String, let digest=m["step_sha256"] as? String,
                  (preview["sha256"] as? [String:String])?["assembly.step"]==digest,
                  let motion=m["motion"] as? JSONObject,matches(motion),
                  let bytes=read(id,"motion.json",m),
                  let report=try? JSONSerialization.jsonObject(with:bytes) as? JSONObject,matches(report),
                  let moving=report["moving"] as? [String],moving==motion["moving"] as? [String] else {continue}
            guard result==nil else {return nil}
            var ancestor=session.locationRun
            var seen=Set<String>()
            while let current=ancestor, seen.count<64, seen.insert(current).inserted {
                if current==target {break}
                ancestor=manifest(current)?["previous_checkpoint"] as? String
            }
            let section=finding?.overlap==true ? read(id,"witness.svg",m).flatMap(ContactSection.init) : nil
            let joint=read(id,"motion-case.json",m).flatMap {ReplayJoint($0,limit:finding?.at)}
            result=Self(label:preview["label"] as? String ?? "Saved test",moving:Set(moving),
                        section:section,preview:target,canLocate:seen.contains(target),joint:joint)
        }
        return result
    }
}

struct MotionLocation {
    let assembly:NSImage
    let detail:NSImage
    let path:String

    @MainActor static func render(_ model:ReviewScene, names:[String], graph:ComponentGraph?) -> Self? {
        let keys=Set(names)
        let all=Set(model.names)
        guard keys.count==2,keys.isSubset(of:all),let device=MTLCreateSystemDefaultDevice() else {return nil}
        let parts=graph.map{$0.product.union(keys)} ?? all
        let renderer=SCNRenderer(device:device,options:nil)
        func snapshot(_ showing:Set<String>,context:Bool) -> NSImage? {
            guard let copy=ReviewScene(guide:model,parts:showing,separated:false) else {return nil}
            for node in copy.scene.rootNode.childNodes {
                guard let name=node.name,let material=node.geometry?.firstMaterial else {continue}
                if let i=names.firstIndex(of:name) {
                    let color=ContactSection.colors[i]
                    material.diffuse.contents=color.blended(withFraction:0.18,of:.black)
                    material.specular.contents=NSColor.black
                    if context {
                        node.renderingOrder=10
                        material.readsFromDepthBuffer=false
                    }
                } else {
                    material.diffuse.contents=NSColor(srgbRed:0.38,green:0.47,blue:0.53,alpha:1)
                }
            }
            let size=CGSize(width:640,height:416)
            copy.frameIllustration(focus:[],aspect:Float(size.width/size.height),eye:simd_normalize(SIMD3<Float>(0.55,0.5,1)))
            renderer.scene=copy.scene
            renderer.pointOfView=copy.camera
            defer {renderer.scene=nil;renderer.pointOfView=nil}
            let snapshot=renderer.snapshot(atTime:0,with:size,antialiasingMode:.multisampling2X)
            guard context,let box=copy.combinedBounds(keys),let camera=copy.camera.camera else {return snapshot}
            let scale=size.height/(camera.orthographicScale*2)
            let projected=box.corners.map{copy.camera.simdConvertPosition($0,from:nil)}
            let rect=projected.reduce(CGRect.null){ result,point in
                result.union(CGRect(x:size.width/2+CGFloat(point.x)*scale,y:size.height/2+CGFloat(point.y)*scale,width:1,height:1))
            }.insetBy(dx:-11,dy:-11)
            guard rect.width < size.width*0.88,rect.height < size.height*0.88 else {return snapshot}
            return NSImage(size:size,flipped:false) { _ in
                snapshot.draw(in:CGRect(origin:.zero,size:size))
                let line=NSBezierPath(roundedRect:rect,xRadius:12,yRadius:12)
                NSColor.white.setStroke();line.lineWidth=3;line.stroke()
                return true
            }
        }
        guard let assembly=snapshot(parts,context:true),let detail=snapshot(keys,context:false) else {return nil}
        return Self(assembly:assembly,detail:detail,path:graph?.path(for:names) ?? "")
    }
}

struct MotionWalkthrough:View {
    let session:CheckSession
    let finding:TravelFinding
    let model:ReviewScene?
    @State private var evidence:MotionEvidence?
    @State private var location:MotionLocation?
    @State private var expanded:Int?
    @State private var cropped=true
    @State private var loaded=false

    private func picture(_ image:NSImage,_ title:String,index:Int) -> some View {
        Button {
            expanded=expanded==index ? nil:index
        } label:{
            VStack(alignment:.leading,spacing:5) {
                HStack {
                    Text(title).font(.callout.bold())
                    Spacer()
                    Image(systemName:expanded==index ? "arrow.down.right.and.arrow.up.left":"arrow.up.left.and.arrow.down.right")
                }
                Image(nsImage:image).resizable().scaledToFit().frame(maxWidth:.infinity)
                    .background(MiniCanvas.paper).clipShape(RoundedRectangle(cornerRadius:9))
            }
        }.buttonStyle(.plain).accessibilityIdentifier("motion-location-\(index)")
    }
    private var verdict:String {
        let a=SceneContents.label(finding.names[0]),b=SceneContents.label(finding.names[1])
        if let moving=evidence?.moving, moving.contains(finding.names[0]) != moving.contains(finding.names[1]) {
            let first=moving.contains(finding.names[0])
            return (first ? a:b) + (finding.overlap ? " runs into " : " gets too close to ") + (first ? b:a)
        }
        return finding.pair + (finding.overlap ? " overlap in this test" : " lose clearance in this test")
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            if let location {
                if !location.path.isEmpty {Text(location.path).font(.callout.weight(.semibold))}
                HStack(spacing:14) {
                    if expanded != 1 {picture(location.assembly,"1  ·  In the assembly",index:0)}
                    if expanded != 0 {picture(location.detail,"2  ·  Parts up close",index:1)}
                }
                Text(session.earlierLocation ? "The assembly saved with this test provides the location. Your current CAD stays unchanged." : "Shared CAD for location only. Highlighted parts show through other components.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if loaded && location==nil {
                ReviewHint("The matching assembly could not be located. Use the recorded test below to inspect the pair.")
            }
            if let setup=finding.setup {Text(setup).fixedSize(horizontal:false,vertical:true)}
            if let evidence {Text(evidence.label).foregroundStyle(.white.opacity(0.86)).font(.callout.bold())}
            Text(verdict).font(.title3.bold()).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true)
            if let section=evidence?.section {
                HStack {
                    Text("Test cross-section").font(.callout.bold())
                    Spacer()
                    Button(cropped ? "Full section":"Zoom to overlap"){cropped.toggle()}
                        .accessibilityIdentifier("motion-zoom")
                }
                SectionDrawing(section:section,cropped:cropped).frame(height:134)
                    .accessibilityLabel("Overlap in red at \(finding.value(finding.at)) \(finding.unit)")
                ViewThatFits(in:.horizontal) {
                    HStack(spacing:16){legend}
                    VStack(alignment:.leading,spacing:5){legend}
                }
            } else if loaded && finding.overlap {
                Text("No matching cross-section is available for this saved check.").font(.caption).foregroundStyle(.secondary)
            }
            Text("This pair lost its required gap between \(finding.value(finding.low)) and \(finding.value(finding.high)) \(finding.unit) of travel. " +
                 (finding.overlap ? "At \(finding.value(finding.at)) \(finding.unit), the parts would have to occupy the same space. That can block the motion." :
                    "At \(finding.value(finding.at)) \(finding.unit), the check found no solid overlap."))
                .font(.callout).fixedSize(horizontal:false,vertical:true)
        }.padding(14).background(.white.opacity(0.045),in:RoundedRectangle(cornerRadius:12))
         .task(id:model.map(ObjectIdentifier.init)) {
            loaded=false;location=nil;evidence=nil
            let root=AppPaths.workspace.appendingPathComponent("v2")
            let task=Task.detached(priority:.userInitiated) { [session] in
                let evidence=MotionEvidence.load(session,root:root)
                var archived:Data?
                if session.earlierLocation,evidence?.canLocate==true,let run=session.locationRun,
                   run.wholeMatch(of:#/[a-f0-9]{32}/#) != nil,
                   let item=ReviewItem.load(folder:root.appendingPathComponent(run),sample:false),
                   item.id==run,item.projectID==session.key.project,item.branch==session.key.branch {
                    archived=try? item.checkedViewer()
                }
                return (evidence,evidence?.canLocate==true ? ComponentGraph.load(session.locationRun,root:root):nil,archived)
            }
            let (record,graph,archived)=await withTaskCancellationHandler(operation:{await task.value},onCancel:{task.cancel()})
            guard !Task.isCancelled else {return}
            evidence=record
            let context=session.earlierLocation ? archived.flatMap{try? ReviewScene(data:$0)}:model
            if let context, record?.canLocate==true {
                location=MotionLocation.render(context,names:finding.names,graph:graph)
            }
            loaded=true
         }
    }
    @ViewBuilder var legend:some View {
        ForEach(0..<3,id:\.self) { i in
            HStack(spacing:5) {
                Circle().fill(Color(nsColor:ContactSection.colors[i])).frame(width:10,height:10)
                Text(i<2 ? SceneContents.label(finding.names[i]) : finding.volume.formatted(.number.precision(.significantDigits(1...4))) + " mm³ overlap")
                    .font(.caption.bold()).fixedSize(horizontal:true,vertical:true)
            }
        }
    }
}

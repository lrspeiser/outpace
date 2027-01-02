import SceneKit
import SwiftUI

struct WireMark {
    let run,wire:String
    let trace:[[Double]]
    var points:[CGPoint]=[]
    var index:Int?
    var notice=""
    var busy=false
}

/// The mark selects a point on the active conductor. Never supply a world-space
/// offset from a screen distance. The solver owns the geometry.
struct WireMarkup:View {
    @ObservedObject var state:ReviewState
    private func target(_ mark:WireMark)->Int? {
        guard let view=state.model?.drawingView, mark.points.count>5,
              let first=mark.points.first,let last=mark.points.last else {return nil}
        let box=mark.points.reduce(CGRect.null){$0.union(CGRect(origin:$1,size:.zero))}
        guard min(box.width,box.height)>15, hypot(first.x-last.x,first.y-last.y)<max(box.width,box.height)*0.55 else {return nil}
        var loop=Path()
        loop.addLines(mark.points)
        loop.closeSubpath()
        var best:CGFloat = .infinity
        var choice:Int?
        for (i,p) in mark.trace.enumerated() where p.count==3 {
            let q=view.projectPoint(SCNVector3(p[0]/1000,p[2]/1000,-p[1]/1000))
            let point=CGPoint(x:CGFloat(q.x), y:view.bounds.height-CGFloat(q.y))
            guard q.z>=0, q.z<=1, loop.contains(point) else {continue}
            let dist=hypot(point.x-box.midX,point.y-box.midY)
            if dist<best {choice=i;best=dist}
        }
        return choice
    }

    var body:some View {
        if let mark=state.wireMark, mark.run==state.active?.id {
            ZStack {
                Color.clear.contentShape(Rectangle())
                Path { $0.addLines(mark.points) }
                    .stroke(.orange,style:StrokeStyle(lineWidth:4,lineCap:.round,lineJoin:.round))
                    .shadow(color:.black,radius:2)
            }
            .gesture(DragGesture(minimumDistance:1).onChanged { value in
                guard var m=state.wireMark,!m.busy else {return}
                if m.points.first != value.startLocation || m.index != nil || !m.notice.isEmpty {
                    m.points=[value.startLocation];m.index=nil;m.notice=""
                }
                m.points.append(value.location)
                state.wireMark=m
            }.onEnded { _ in
                guard var m=state.wireMark,!m.busy else{return}
                m.index=target(m)
                if m.index==nil {m.notice="Circle a section of the teal wire and close the loop."}
                state.wireMark=m
            })
            .overlay(alignment:.top) {
                VStack(spacing:7) {
                    if mark.busy {
                        HStack {ProgressView().controlSize(.small);Text("Trying a detour and checking fit and motion…")}
                    } else {
                        Text(mark.notice.isEmpty ? (mark.index == nil ? "Circle the tight spot on the teal wire" : "Keep both ends and the original fit targets") : mark.notice)
                            .multilineTextAlignment(.center)
                        HStack {
                            Button("Cancel"){state.wireMark=nil}
                            if mark.index != nil {
                                Button("Fix and recheck"){repair(mark)}.buttonStyle(.borderedProminent).tint(OutpacePalette.teal)
                            }
                        }
                    }
                }.padding(12).frame(maxWidth:370).background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:12))
                .overlay(RoundedRectangle(cornerRadius:12).stroke(OutpacePalette.teal.opacity(0.65))).padding(.top,56)
            }
        }
    }

    private func repair(_ mark:WireMark) {
        guard let index=mark.index,let item=state.active, item.id==mark.run,
              let files=json(item.folder.appendingPathComponent("manifest.json"))["sha256"] as? [String:String],
              let digest=files["wire-review.json"] else {return}
        state.wireMark?.busy=true
        Task { @MainActor in
            do {
                let run=try await GoalMCP().repairWire(run:mark.run,wire:mark.wire,point:index,digest:digest)
                state.refresh(followResults:false)
                guard state.active?.id==mark.run, state.wireMark?.busy==true else{return}
                guard let next=state.options.first(where:{$0.id==run}) else {throw ReviewError.invalid("The revised STEP could not be opened.")}
                state.wireMark=nil
                state.showResult(next)
            } catch {
                guard state.wireMark?.run==mark.run else{return}
                state.wireMark?.busy=false
                state.wireMark?.notice=error.localizedDescription
            }
        }
    }
}

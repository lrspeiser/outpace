// Standalone macOS check. Compile with desktop/Sources/WorkspaceSplit.swift.
import SwiftUI
import AppKit
enum OutpacePalette { static let teal = Color.teal; static let surface = Color.black }
@MainActor final class Switcher:ObservableObject { @Published var hidden = false }
struct Proof:View {
    @ObservedObject var state: Switcher
    var body:some View {
        WorkspaceSplit(.projects) {
            Color.red
        } trailing: {
            WorkspaceSplit(.chat,hideRight:state.hidden) {
                Color.green
            } trailing: {
                Color.blue
            }
        }
    }
}
@main enum Trial {
    @MainActor static func main() {
        _ = NSApplication.shared
        let state = Switcher()
        let prefs = UserDefaults.standard
        let keys = ["Outpace.layout.projectsWidth","Outpace.layout.chatWidth"]
        let old = keys.map { prefs.object(forKey:$0) }
        for k in keys { prefs.removeObject(forKey:k) }
        defer { for (key,prior) in zip(keys,old) { prefs.set(prior,forKey:key) } }
        let host = NSHostingView(rootView:Proof(state:state))
        let window = NSWindow(contentRect:NSRect(x:100,y:100,width:1300,height:720),styleMask:[.borderless],backing:.buffered,defer:false)
        window.contentView = host
        func scan(_ v:NSView)->[WorkspaceGrip] {
            if let grip = v as? WorkspaceGrip {return [grip]}
            return v.subviews.flatMap(scan)
        }
        func grips()->[WorkspaceGrip] {
            RunLoop.main.run(until:Date().addingTimeInterval(0.09))
            host.layoutSubtreeIfNeeded()
            return scan(host).sorted { $0.convert($0.bounds,to:host).minX < $1.convert($1.bounds,to:host).minX }
        }
        func check(_ widths: [Int]) {
            let items=grips()
            let values=items.map {Int($0.value)}
            print("widths",values,"positions",items.map {Int($0.convert($0.bounds,to:host).minX)})
            precondition(values==widths)
        }
        func mouse(_ grip: WorkspaceGrip,delta: CGFloat, count:Int = 1) {
            func event(_ type:NSEvent.EventType,_ x:CGFloat) -> NSEvent {
                NSEvent.mouseEvent(with:type, location:.init(x:x,y:70),modifierFlags:[],timestamp:0,windowNumber:window.windowNumber,context:nil,eventNumber:0,clickCount:count,pressure:1)!
            }
            grip.mouseDown(with:event(.leftMouseDown,620))
            grip.mouseDragged(with:event(.leftMouseDragged,620+delta))
            grip.mouseUp(with:event(.leftMouseUp,620+delta))
        }
        check([232,440])
        mouse(grips()[0],delta:-31); check([201,440])
        mouse(grips()[1],delta:203); check([201,643])
        state.hidden=true; check([201])
        state.hidden=false; check([201,643])
        window.setContentSize(.init(width:1040,height:690));check([201,477])
        window.setContentSize(.init(width:1300,height:720));check([201,643])
        mouse(grips()[1],delta:0,count:2); check([201,440])
        mouse(grips()[0],delta:0,count:2); check([232,440])
        print("Two divider drags, hide/show, clamp, restore, double-click reset passed.")
    }
}

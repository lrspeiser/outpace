import AppKit
import SwiftUI

/// Each Mac keeps its own widths. Shrinking a window only clamps the displayed
/// width, so returning to a larger display restores the user's split.
enum WorkspaceColumn: String {
    case projects, chat, assemblyChat
    static let handle: CGFloat = 9

    var title: String { self == .projects ? "Projects" : "Chat" }
    var initial: CGFloat { self == .projects ? 232 : 440 }
    var identifier: String { "resize-" + rawValue }

    func width(_ requested: CGFloat, in total: CGFloat) -> CGFloat {
        let available = max(0, total - Self.handle)
        let proposed = requested.isFinite && requested > 0 ? requested : initial
        let minLeft: CGFloat = self == .projects ? 182 : 354
        let keepRight: CGFloat = self == .projects ? 744 : 344
        let lower = min(minLeft, floor(available * 0.52))
        let upper = max(lower, min(self == .projects ? 380 : .infinity, available - keepRight))
        return min(upper, max(lower, proposed.rounded()))
    }
}

/// Keep both panes mounted through a collapse. In particular, retaining the
/// scene avoids losing an orbit, an active web view, or a part selection.
struct WorkspaceSplit<Leading: View, Trailing: View>: View {
    let column: WorkspaceColumn
    let hideLeft: Bool
    let hideRight: Bool
    let leading: Leading
    let trailing: Trailing
    @AppStorage private var saved: Double
    @State private var dragging: CGFloat?

    init(_ column: WorkspaceColumn, hideLeft: Bool = false, hideRight: Bool = false,
         @ViewBuilder leading: () -> Leading, @ViewBuilder trailing: () -> Trailing) {
        self.column = column
        self.hideLeft = hideLeft
        self.hideRight = hideRight && !hideLeft
        self.leading = leading()
        self.trailing = trailing()
        _saved = AppStorage(wrappedValue:0, "Outpace.layout." + column.rawValue + "Width")
    }

    var body: some View {
        GeometryReader { bounds in
            let width = bounds.size.width
            let left = column.width(dragging ?? saved, in:width)
            let right = max(0,width-left-WorkspaceColumn.handle)
            HStack(spacing:0) {
                leading
                    .frame(width:hideRight ? width : left,height:bounds.size.height)
                    .frame(width:hideLeft ? 0 : nil).clipped()
                    .allowsHitTesting(!hideLeft).accessibilityHidden(hideLeft).disabled(hideLeft)
                if !hideLeft && !hideRight {
                    ResizeGrip(column:column, value:left) { value, finished in
                        let clamped = column.width(value, in:width)
                        if finished {
                            saved = clamped
                            dragging = nil
                        } else {
                            dragging = clamped
                        }
                    }
                    .frame(width:WorkspaceColumn.handle)
                }
                trailing
                    .frame(width:hideLeft ? width : right,height:bounds.size.height)
                    .frame(width:hideRight ? 0 : nil).clipped()
                    .allowsHitTesting(!hideRight).accessibilityHidden(hideRight).disabled(hideRight)
            }
            .onChange(of:hideLeft || hideRight) { _,_ in dragging = nil }
        }
    }
}

private struct ResizeGrip: NSViewRepresentable {
    let column: WorkspaceColumn
    let value: CGFloat
    let adjust: (CGFloat, Bool) -> Void

    func makeNSView(context: Context) -> WorkspaceGrip {
        let grip = WorkspaceGrip()
        grip.toolTip = "Drag to resize " + column.title + ". Double-click to reset."
        grip.setAccessibilityElement(true)
        grip.setAccessibilityRole(.splitter)
        grip.setAccessibilityLabel("Resize " + column.title)
        grip.setAccessibilityIdentifier(column.identifier)
        grip.setAccessibilityHelp(grip.toolTip)
        return grip
    }

    func updateNSView(_ grip: WorkspaceGrip, context: Context) {
        grip.value = value
        grip.initial = column.initial
        grip.adjust = adjust
    }
}

final class WorkspaceGrip: NSView {
    var value: CGFloat = 0
    var initial: CGFloat = 0
    var adjust: ((CGFloat, Bool) -> Void)?
    private var start: (x:CGFloat, width:CGFloat)?
    private var tracking: NSTrackingArea?
    private var hovered = false
    override var acceptsFirstResponder: Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }
    override func resetCursorRects() { addCursorRect(bounds,cursor:.resizeLeftRight) }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let tracking { removeTrackingArea(tracking) }
        let area = NSTrackingArea(rect:.zero,options:[.inVisibleRect,.activeInKeyWindow,.mouseEnteredAndExited],owner:self)
        addTrackingArea(area)
        tracking = area
    }
    override func mouseEntered(with event:NSEvent) { hovered = true; needsDisplay = true }
    override func mouseExited(with event:NSEvent) { hovered = false; needsDisplay = true }
    override func mouseDown(with event:NSEvent) {
        if event.clickCount == 2 {
            start = nil
            adjust?(initial,true)
        } else {
            start = (event.locationInWindow.x,value)
        }
        needsDisplay = true
    }
    override func mouseDragged(with event:NSEvent) { drag(to:event.locationInWindow.x,finished:false) }
    override func mouseUp(with event:NSEvent) { drag(to:event.locationInWindow.x,finished:true) }
    private func drag(to x:CGFloat,finished:Bool) {
        guard let start else { return }
        if finished { self.start = nil; needsDisplay = true }
        adjust?(max(1,start.width+x-start.x),finished)
    }

    override func accessibilityPerformIncrement() -> Bool { adjust?(value+24,true); return true }
    override func accessibilityPerformDecrement() -> Bool { adjust?(max(1,value-24),true); return true }
    override func keyDown(with event:NSEvent) {
        switch event.keyCode {
        case 123: _ = accessibilityPerformDecrement()
        case 124: _ = accessibilityPerformIncrement()
        default: super.keyDown(with:event)
        }
    }
    override func draw(_ dirtyRect:NSRect) {
        let ink = NSColor(OutpacePalette.teal)
        let hot = hovered || start != nil
        (hot ? ink.withAlphaComponent(0.18) : NSColor(OutpacePalette.surface)).setFill()
        bounds.fill()
        (hot ? ink : NSColor.separatorColor).setFill()
        NSRect(x:floor(bounds.midX),y:0,width:1,height:bounds.height).fill()
        (hot ? ink : NSColor.secondaryLabelColor).setFill()
        NSBezierPath(roundedRect:NSRect(x:bounds.midX-1.5,y:bounds.midY-17,width:3,height:34),
                     xRadius:1.5,yRadius:1.5).fill()
    }
}

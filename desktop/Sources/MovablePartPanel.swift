import SwiftUI

// Report the dock position across the clipped workspace columns. The actual
// panel stays mounted above the split so a drag can cross into the chat area.
struct PartPanelAnchor: PreferenceKey {
    static let defaultValue: Anchor<CGRect>? = nil
    static func reduce(value: inout Anchor<CGRect>?, nextValue: () -> Anchor<CGRect>?) {
        value = nextValue() ?? value
    }
}

struct MovablePartPanel<Content: View>: View {
    let dock: CGRect
    let bounds: CGSize
    @Binding var position: CGPoint?
    @ViewBuilder let content: () -> Content
    @GestureState private var drag: DragGesture.Value?
    @State private var hovered = false

    static func floating(_ origin: CGPoint, in bounds: CGSize) -> CGRect {
        let width = min(520, max(0, bounds.width - 16))
        let height = min(398, max(0, bounds.height - 16))
        let x = min(max(8,origin.x), bounds.width - width - 8)
        let y = min(max(8,origin.y), bounds.height - height - 8)
        return CGRect(x:x,y:y,width:width,height:height)
    }

    private var start: CGRect {
        if let position { return Self.floating(position,in:bounds) }
        return dock
    }

    private func moved(_ value: DragGesture.Value) -> CGRect {
        let size = Self.floating(.zero,in:bounds).size
        let relative = (value.startLocation.x - start.minX) / max(1,start.width)
        let origin = CGPoint(x:start.minX + value.translation.width + relative * (start.width - size.width),
                             y:start.minY + value.translation.height)
        return Self.floating(origin,in:bounds)
    }

    var body: some View {
        let frame = drag.map(moved) ?? start
        let detached = position != nil || drag != nil
        let shape = RoundedRectangle(cornerRadius:detached ? 12 : 0)
        VStack(spacing:0) {
            HStack(spacing:0) {
                ZStack {
                    Capsule().fill(hovered || detached ? OutpacePalette.teal : Color.secondary)
                        .frame(width:42,height:4)
                    Image(systemName:"arrow.up.and.down.and.arrow.left.and.right")
                        .foregroundStyle(.secondary).frame(maxWidth:.infinity,alignment:.leading).padding(.leading,12)
                }
                .frame(height:24)
                .contentShape(Rectangle())
                .textSelection(.disabled)
                .onHover { hovered = $0 }
                .gesture(DragGesture(minimumDistance:3,coordinateSpace:.named("part-workspace"))
                    .updating($drag) { value,state,_ in state = value }
                    .onEnded { position = moved($0).origin })
                .simultaneousGesture(TapGesture(count:2).onEnded { position = nil })
                .help("Drag to move part details. Double-click to return below the model.")
                .accessibilityIdentifier("move-part-panel")
                Button {
                    position = position == nil ? Self.floating(CGPoint(x:dock.minX-530,y:dock.minY),in:bounds).origin : nil
                } label: {
                    Image(systemName:position == nil ? "rectangle.on.rectangle" : "rectangle.bottomthird.inset.filled")
                        .frame(width:32,height:24).contentShape(Rectangle())
                }.buttonStyle(.plain)
                    .help(position == nil ? "Float part details" : "Dock below model")
                    .accessibilityLabel(position == nil ? "Float part details" : "Dock below model")
                    .accessibilityIdentifier("dock-part-panel")
            }.font(.caption).background(Color.secondary.opacity(hovered ? 0.13 : 0.065))
            content().frame(width:frame.width,height:max(0,frame.height-24),alignment:.topLeading)
        }
        .frame(width:frame.width,height:frame.height)
        .background(OutpacePalette.surface)
        .clipShape(shape)
        .overlay(shape.strokeBorder(Color.secondary.opacity(detached ? 0.45 : 0)).allowsHitTesting(false))
        .shadow(color:.black.opacity(detached ? 0.25 : 0),radius:12,y:4)
        .position(x:frame.midX,y:frame.midY)
    }
}

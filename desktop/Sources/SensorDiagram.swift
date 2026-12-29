import WebKit
import SwiftUI
import SceneKit

/// A functional plan is separate from both pin evidence and editable CAD.
struct SensorDiagram: Codable, Equatable {
    struct Block: Codable, Equatable {
        let label, role: String
        var occurrence: String?
        var proposed_mount: Bool?
        var function_id: String?
        var bus: String?
        var address: String?
    }
    struct Link: Codable, Equatable {
        let source, target, signal: String
        var source_port: String?
        var target_port: String?
        var branch: String?
    }
    let blocks: [Block]
    let links: [Link]

    static func receive(_ value: Any?) -> Self? {
        guard let object = value as? JSONObject,
              let data = try? JSONSerialization.data(withJSONObject: object), data.count <= 256_000,
              let plan = try? JSONDecoder().decode(Self.self, from: data),
              (2...128).contains(plan.blocks.count), (1...256).contains(plan.links.count) else { return nil }
        let names = Set(plan.blocks.map(\.label))
        guard names.count == plan.blocks.count,
              names == Set(plan.links.flatMap { [$0.source, $0.target] }),
              plan.links.allSatisfy({ $0.source != $0.target && (1...64).contains($0.signal.count) }),
              plan.blocks.allSatisfy({ (1...64).contains($0.label.count) && ($0.occurrence?.count ?? 0) <= 200 })
        else { return nil }
        return plan
    }
}

struct SensorReview: Equatable {
    typealias Link = SensorDiagram.Link
    struct Sensor: Identifiable, Equatable {
        let id: Int
        let label: String
        let part: String?
        let proposed: Bool
        var location: String {
            guard let part else { return "Location unresolved" }
            return (proposed ? "Proposed site · " : "CAD part · ") + part
        }
    }
    let sensors: [Sensor]
    let matchesByName: Bool
    let links: [Link]
    let pins: [WorkResult.Conductor]
    let reference: [Link]

    // Name matching is a display fallback for existing chats. It never opens a topic.
    private static func sensorName(_ name: String) -> Bool {
        let words = name.lowercased().split { !$0.isLetter }.map(String.init)
        let types: Set<String> = ["sensor","encoder","thermistor","accelerometer","photodiode","imu","lidar"]
        let hardware: Set<String> = ["bracket","guard","mount","holder","housing","cable","cover","fixture","plate"]
        return !types.isDisjoint(with: words) && hardware.isDisjoint(with: words)
    }

    init(history: CADChatHistory, run: String?, parts: [String:String], reference: [Link] = []) {
        let rows = history.messages.filter {
            $0.topicID == "electrical" && ($0.cadRun == nil || $0.cadRun == run)
        }
        let plan = rows.last(where: { $0.diagram != nil })?.diagram
        matchesByName = plan == nil
        var located = [Sensor]()
        if let plan {
            for block in plan.blocks where block.role == "sensor" {
                let id = block.occurrence.flatMap { parts[$0] == nil ? nil : $0 }
                located.append(.init(id: located.count+1, label: block.label, part: id,
                                     proposed: block.proposed_mount == true))
            }
        } else {
            for id in parts.keys.sorted() where Self.sensorName(parts[id] ?? id) {
                let name = parts[id] ?? id
                let label = name == id ? name : name + " · " + id
                located.append(.init(id: located.count+1, label: label, part: id, proposed: false))
            }
        }
        sensors = located
        self.reference = reference
        pins = rows.reversed().compactMap { $0.work?.schematic }.first(where: { !$0.isEmpty }) ?? []
        if let plan {
            links = plan.links
        } else if !pins.isEmpty || !reference.isEmpty {
            links = []
        } else if let routes = rows.reversed().compactMap({ $0.work?.routes }).first(where: { !$0.isEmpty }) {
            links = routes
        } else if !located.isEmpty {
            links = located.map { Link(source: $0.label, target: "Receiver unknown", signal: "Signal") }
        } else {
            // Older text-only plans supply no terminals. Show the open question
            // without turning a mention into an installed component or a pin map.
            let text = rows.last(where: { $0.role == "assistant" })?.text ?? ""
            let sensing = text.range(of: #"(?i)\b(sensors?|sensing|encoder|thermistor|detect)\b"#, options:.regularExpression) != nil
            links = [Link(source: sensing ? "Sensing input" : "Source unknown",
                          target: sensing ? "Receiver unknown" : "Load unknown",
                          signal: sensing ? "Signal" : "To define")]
        }
    }

    @MainActor func makeScene(_ model: ReviewScene) -> ReviewScene? {
        let keys = Set(sensors.compactMap(\.part))
        guard !keys.isEmpty, let copy = ReviewScene(guide:model, parts:Set(model.names),
                                                    separated:false, accent:keys) else { return nil }
        copy.frameIllustration(focus:[], aspect:1.5)
        for sensor in sensors {
            guard let part = sensor.part, let center = copy.centre(of:part) else { continue }
            let size = (copy.camera.camera?.orthographicScale ?? 1) * 0.18
            let badge = SCNPlane(width:size, height:size)
            let icon = NSImage(size:NSSize(width:96,height:96))
            icon.lockFocus()
            NSColor.black.setFill()
            NSBezierPath(ovalIn:NSRect(x:0,y:0,width:96,height:96)).fill()
            (sensor.proposed ? NSColor.systemOrange : NSColor.systemMint).setFill()
            NSBezierPath(ovalIn:NSRect(x:5,y:5,width:86,height:86)).fill()
            let number = NSAttributedString(string:String(sensor.id), attributes:[
                .font:NSFont.systemFont(ofSize:sensor.id < 100 ? 48 : 34,weight:.bold), .foregroundColor:NSColor.black])
            number.draw(at:NSPoint(x:48-number.size().width/2,y:48-number.size().height/2))
            icon.unlockFocus()
            let material = SCNMaterial()
            material.lightingModel = .constant
            material.diffuse.contents = icon
            material.readsFromDepthBuffer = false
            material.writesToDepthBuffer = false
            badge.materials = [material]
            let marker = SCNNode(geometry:badge)
            marker.name = "sensor-marker-\(sensor.id)"
            marker.categoryBitMask = 2
            marker.constraints = [SCNBillboardConstraint()]
            marker.simdPosition = center
            marker.renderingOrder = 100
            copy.scene.rootNode.addChildNode(marker)
        }
        return copy
    }
}

struct SensorCanvas: View {
    let review: SensorReview
    var model: ReviewScene?
    var locate: ((String) -> Void)?
    @State private var scene: ReviewScene?
    @State private var selected: String?

    var body: some View {
        VStack(spacing:0) {
            if let scene {
                ZStack(alignment:.bottomTrailing) {
                    CanvasView(model:scene, reset:0, select:{ key,_ in highlight(key) })
                        .accessibilityLabel("Sensor locations on the model")
                    Button("Fit") { scene.frameIllustration(focus:[],aspect:1.5); highlight(nil) }.padding(10)
                }.frame(minHeight:120, maxHeight:.infinity)
            }
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    if review.sensors.contains(where:{ $0.part != nil }) {
                        Text(review.matchesByName
                             ? "Possible sensors matched by part name. Confirm each location."
                             : "Select a numbered sensor to highlight its part. Markers show part centers.")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    if !review.links.isEmpty {
                        Text("Conceptual diagram").font(.headline)
                        Text("Proposed connections only. Confirm endpoints and pin assignments before wiring.")
                            .font(.callout).foregroundStyle(.secondary)
                        paths(review.links)
                    }
                    if !review.reference.isEmpty {
                        Text("Model connections · review only").font(.headline)
                        paths(review.reference)
                    }
                    if !review.pins.isEmpty { WiringDiagram(wires:review.pins) }
                    if review.links.isEmpty && !review.sensors.isEmpty {
                        Text("Sensor locations").font(.headline)
                        ForEach(review.sensors) { sensor in block(sensor.label) }
                    }
                    Button("Try the auto-dimming lamp example…") { DaylightExample.show() }
                        .buttonStyle(.link).accessibilityIdentifier("open-daylight")
                }.padding(16).frame(maxWidth:.infinity,alignment:.leading)
            }.frame(minHeight:155, maxHeight:scene == nil ? .infinity : 300)
        }.background(OutpacePalette.surface)
            .accessibilityIdentifier("sensor-diagram")
            .task(id: review) {
                selected = nil
                scene = model.flatMap { review.makeScene($0) }
            }
    }

    private func highlight(_ key: String?) {
        selected = key
        _ = scene?.update(active:key,cadOffset:.zero,highlighted:[],hidden:[])
    }

    private func paths(_ links: [SensorDiagram.Link]) -> some View {
        ForEach(links.indices,id:\.self) { index in
            let link = links[index]
            HStack(spacing:0) {
                block(link.source)
                VStack(spacing:3) {
                    Text(link.signal).font(.caption).multilineTextAlignment(.center)
                    HStack(spacing:-3) {
                        Rectangle().frame(height:1.5)
                        Image(systemName:"arrowtriangle.right.fill").font(.caption)
                    }
                }.foregroundStyle(OutpacePalette.teal).frame(minWidth:64,maxWidth:128)
                block(link.target)
            }.fixedSize(horizontal:false,vertical:true)
        }
    }

    private func block(_ label: String) -> some View {
        let sensor = review.sensors.first { $0.label == label }
        let active = selected != nil && selected == sensor?.part
        return Button {
            if let id = sensor?.part { highlight(id); locate?(id) }
        } label: {
            HStack(spacing:6) {
                if let sensor {
                    Text(String(sensor.id)).font(.caption.bold()).frame(width:24,height:24)
                        .foregroundStyle(.black).background(sensor.proposed ? Color.orange : .mint,in:Circle())
                }
                VStack(alignment:sensor == nil ? .center : .leading,spacing:3) {
                    Text(label).font(.callout.weight(.semibold))
                    if let sensor { Text(sensor.location).font(.caption).foregroundStyle(.secondary) }
                }
            }.padding(8).frame(maxWidth:.infinity,minHeight:56)
                .background(OutpacePalette.teal.opacity(active ? 0.22 : 0.08),in:RoundedRectangle(cornerRadius:9))
                .overlay(RoundedRectangle(cornerRadius:9).stroke(OutpacePalette.teal.opacity(active ? 1 : 0.55)))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(sensor?.part == nil)
    }
}

/// Keep the live STEP viewport mounted. Its own projection tracks saved and preview moves.
struct PlacementDiagram: View {
    @ObservedObject var workspace: OutpaceWorkspace
    @ObservedObject var chat: CADChatState

    private func markers(_ sensors: [SensorReview.Sensor], board: String) {
        let rows: [JSONObject] = sensors.compactMap { sensor in
            guard let part = sensor.part else { return nil }
            return ["part":part, "id":sensor.id, "proposed":sensor.proposed]
        }
        workspace.placementView?.callAsyncJavaScript("window.setSensorMarkers(board,markers)",
            arguments:["board":board, "markers":rows],in:nil,in:.page,completionHandler:nil)
    }

    var body: some View {
        let board = workspace.assemblyID ?? ""
        let parts = Dictionary(workspace.placementParts.map { ($0.id,$0.name) },uniquingKeysWith:{ a,_ in a })
        let wires = (workspace.inspection?.wires ?? []).map {
            SensorDiagram.Link(source:parts[$0.source] ?? $0.source,target:parts[$0.sink] ?? $0.sink,signal:$0.name)
        }
        let review = SensorReview(history:chat.history,run:nil,parts:parts,reference:wires)
        SensorCanvas(review:review,locate:{ workspace.placementAction("part",target:$0) })
            .onChange(of:review.sensors,initial:true) { _, sensors in markers(sensors,board:board) }
            .onDisappear { markers([],board:board) }
            .id(board)
    }
}

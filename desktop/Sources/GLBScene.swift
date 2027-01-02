import AppKit
import Foundation
import SceneKit
import simd

struct Bounds {
    var lo = SIMD3<Float>(repeating: .infinity)
    var hi = SIMD3<Float>(repeating: -.infinity)

    mutating func include(_ value: SIMD3<Float>) {
        lo = simd_min(lo, value)
        hi = simd_max(hi, value)
    }

    var corners: [SIMD3<Float>] {
        (0..<8).map { bits in
            SIMD3(bits & 1 == 0 ? lo.x : hi.x, bits & 2 == 0 ? lo.y : hi.y,
                  bits & 4 == 0 ? lo.z : hi.z)
        }
    }

    func translated(_ offset: SIMD3<Float>) -> Bounds {
        Bounds(lo: lo + offset, hi: hi + offset)
    }

    func overlaps(_ other: Bounds) -> Bool {
        let common = simd_min(hi, other.hi) - simd_max(lo, other.lo)
        return common.x > 1e-5 && common.y > 1e-5 && common.z > 1e-5
    }
}

struct CADWireframe: Decodable {
    let polylines_mm: [[[Float]]]
}

final class ReviewScene {
    weak var drawingView: SCNView?
    private lazy var miniatures = MiniCanvasImages()
    func miniature(_ keys:Set<String>, accent:Set<String>, wide:Bool) -> NSImage? {
        miniatures.image(keys,accent:accent,wide:wide,in:self)
    }
    let scene = SCNScene()
    let camera = SCNNode()
    private let aim = SCNNode()
    private var indexed: [String: SCNNode] = [:]
    private var bounds: [String: Bounds] = [:]
    private var homes: [String: SIMD3<Float>] = [:]
    private var annotations: [SCNNode] = []
    private var meshIDs: [String:Int] = [:]
    private var contrastShades: [String:Int]?
    private(set) var partShades: [String:Int] = [:]
    private var emphasized: String?
    private var originalColors: [String: [Any?]] = [:]
    private var scaleNode: SCNNode?
    private var edgeWireframe: SCNNode?
    private var showingWireframe = false
    private var scaleBounds: Bounds?
    private var previous: String?
    private var storyInk: [String:SCNGeometry] = [:]
    private var beforeSpotlight: [String:(SCNGeometry,CGFloat,Int)] = [:]
    private var total = Bounds()

    var names: [String] { indexed.keys.sorted() }
    var modelBounds: Bounds { total }
    func combinedBounds(_ keys:Set<String>) -> Bounds? {
        guard !keys.isEmpty else { return nil }
        var combined = Bounds()
        for key in keys {
            guard let box = bounds[key] else { return nil }
            combined.include(box.lo)
            combined.include(box.hi)
        }
        return combined
    }

    /// Only called on a disposable preview scene. Compute every pose from home.
    func placeProduct(_ product:Set<String>, near target:SceneContents.Group,
                      side:ProximityPreview.Side, gapMM:Double) throws -> ProximityPreview {
        guard product.isDisjoint(with:target.members), gapMM.isFinite, (0...100000).contains(gapMM),
              let a = combinedBounds(product), let b = combinedBounds(target.members) else {
            throw ReviewError.invalid("Choose a reference and a valid gap for this model.")
        }
        let move = ProximityPreview.translation(product:a,target:b,side:side,gapMM:gapMM)
        let hidden = Set(names).subtracting(product).subtracting(target.members)
        for (key,node) in indexed {
            node.isHidden = hidden.contains(key)
            if let home = homes[key] { node.simdWorldPosition = product.contains(key) ? home + move : home }
        }
        var combined = a.translated(move)
        combined.include(b.lo)
        combined.include(b.hi)
        resetCamera(framing:combined)
        return ProximityPreview(scene:self,target:target,hidden:hidden,offset:move,gapMM:gapMM,side:side)
    }

    func boundsForPair(_ pair:[String]) -> Bounds? {
        let boxes = pair.compactMap { bounds[$0] }
        guard boxes.count == 2 else { return nil }
        var frame = boxes[0]
        for point in boxes[1].corners { frame.include(point) }
        return frame
    }
    var framingBounds: Bounds {
        var combined = total
        if let scaleBounds { for corner in scaleBounds.corners { combined.include(corner) } }
        return combined
    }
    var cameraTarget: SIMD3<Float> { aim.simdPosition }
    private var section: SectionPlane?
    var sizeMetres: SIMD3<Float> { total.hi - total.lo }

    // The viewer uses Y-up metres. Report the world-aligned envelope in CAD XYZ.
    func envelopeMM(_ key:String) -> [Double]? {
        guard let b=bounds[key] else { return nil }
        let d = (b.hi-b.lo)*1000
        return [Double(d.x), Double(d.z), Double(d.y)]
    }

    func centre(of part: String) -> SIMD3<Float>? {
        bounds[part].map { ($0.lo + $0.hi) / 2 }
    }

    convenience init(data: Data) throws {
        func invalid() -> ReviewError { .invalid("The bundle contains an unsupported or invalid GLB.") }
        func uint(_ offset: Int) -> Int {
            data.withUnsafeBytes { Int(UInt32(littleEndian: $0.loadUnaligned(fromByteOffset: offset, as: UInt32.self))) }
        }
        guard data.count >= 28, Data(data.prefix(4)) == Data("glTF".utf8),
              uint(4) == 2, uint(8) == data.count else { throw invalid() }
        let jsonEnd = 20 + uint(12)
        guard jsonEnd + 8 <= data.count, uint(16) == 0x4E4F534A,
              uint(jsonEnd + 4) == 0x004E4942, jsonEnd + 8 + uint(jsonEnd) == data.count,
              let doc = try JSONSerialization.jsonObject(with: data.subdata(in: 20..<jsonEnd)) as? JSONObject
        else { throw invalid() }
        try self.init(document:doc, data:data, bin:jsonEnd + 8)
    }

    // The STEP viewer already stores float positions and UInt32 faces. Both paths
    // share index validation, normal calculation, placement and camera framing.
    init(document doc:JSONObject, data:Data, bin:Int) throws {
        func invalid() -> ReviewError { .invalid("Invalid model geometry.") }
        guard bin >= 0, bin <= data.count,
              let views = doc["bufferViews"] as? [JSONObject],
              let accessors = doc["accessors"] as? [JSONObject],
              let meshes = doc["meshes"] as? [JSONObject],
              let nodes = doc["nodes"] as? [JSONObject],
              let scenes = doc["scenes"] as? [JSONObject], let first = scenes.first,
              let roots = first["nodes"] as? [Int]
        else { throw invalid() }
        let materials = doc["materials"] as? [JSONObject] ?? []

        func accessor(_ id: Int, expected: Int, width: Int) throws -> (offset: Int, count: Int) {
            guard accessors.indices.contains(id),
                  let v = accessors[id]["bufferView"] as? Int, views.indices.contains(v),
                  let count = accessors[id]["count"] as? Int, count > 0, count <= 10_000_000,
                  let size = views[v]["byteLength"] as? Int, size >= 0,
                  accessors[id]["componentType"] as? Int == expected,
                  views[v]["buffer"] as? Int == 0,
                  views[v]["byteStride"] == nil
            else { throw invalid() }
            let start = views[v]["byteOffset"] as? Int ?? 0
            let extra = accessors[id]["byteOffset"] as? Int ?? 0
            guard start >= 0, extra >= 0, size <= data.count - bin,
                  start <= data.count - bin - size, extra <= size, count * width <= size - extra
            else { throw invalid() }
            return (bin + start + extra, count)
        }

        var built: [Int: SCNGeometry] = [:]
        func resolvedMesh(_ id: Int) throws -> SCNGeometry {
            if let known = built[id] { return known }
            guard meshes.indices.contains(id),
                  let faces = meshes[id]["primitives"] as? [JSONObject], let first = faces.first,
                  let attribs = first["attributes"] as? [String: Int], let pos = attribs["POSITION"]
            else { throw invalid() }
            let xyz = try accessor(pos, expected: 5126, width: 12)
            let vertices: [SIMD3<Float>] = data.withUnsafeBytes { buffer in
                (0..<xyz.count).map { n in
                    let location = xyz.offset + n * 12
                    return SIMD3(
                        buffer.loadUnaligned(fromByteOffset: location, as: Float.self),
                        buffer.loadUnaligned(fromByteOffset: location + 4, as: Float.self),
                        buffer.loadUnaligned(fromByteOffset: location + 8, as: Float.self)
                    )
                }
            }
            guard vertices.allSatisfy({ $0.x.isFinite && $0.y.isFinite && $0.z.isFinite })
            else { throw invalid() }
            var normals = Array(repeating: SIMD3<Float>.zero, count: vertices.count)
            var elements: [SCNGeometryElement] = [], finishes: [SCNMaterial] = []
            for face in faces {
                guard let details = face["attributes"] as? [String: Int], details["POSITION"] == pos,
                      let id = face["indices"] as? Int, (face["mode"] as? Int ?? 4) == 4
                else { throw invalid() }
                let info = try accessor(id, expected: 5125, width: 4)
                guard info.count.isMultiple(of: 3) else { throw invalid() }
                try data.withUnsafeBytes { buffer in
                    for i in stride(from: 0, to: info.count, by: 3) {
                        func index(_ n: Int) -> Int {
                            Int(buffer.loadUnaligned(fromByteOffset: info.offset + 4 * (i + n), as: UInt32.self))
                        }
                        let (a, b, c) = (index(0), index(1), index(2))
                        guard vertices.indices.contains(a), vertices.indices.contains(b),
                              vertices.indices.contains(c) else { throw invalid() }
                        let normal = simd_cross(vertices[b] - vertices[a], vertices[c] - vertices[a])
                        normals[a] += normal; normals[b] += normal; normals[c] += normal
                    }
                }
                elements.append(SCNGeometryElement(
                    data: data.subdata(in: info.offset..<(info.offset + info.count * 4)),
                    primitiveType: .triangles, primitiveCount: info.count / 3, bytesPerIndex: 4
                ))
                let material = SCNMaterial()
                material.lightingModel = .blinn
                material.isDoubleSided = true
                if let index = face["material"] as? Int, materials.indices.contains(index),
                   let info = materials[index]["pbrMetallicRoughness"] as? JSONObject,
                   let color = info["baseColorFactor"] as? [Double], color.count == 4 {
                    material.diffuse.contents = NSColor(srgbRed: color[0], green: color[1],
                        blue: color[2], alpha: 1)
                    material.transparency = CGFloat(color[3])
                } else {
                    material.diffuse.contents = NSColor(srgbRed: 0.56, green: 0.65, blue: 0.71, alpha: 1)
                }
                material.specular.contents = NSColor(white: 0.42, alpha: 1)
                material.shininess = 22
                finishes.append(material)
            }
            let geometry = SCNGeometry(sources: [
                SCNGeometrySource(vertices: vertices.map { SCNVector3($0.x, $0.y, $0.z) }),
                SCNGeometrySource(normals: normals.map {
                    let n = simd_length_squared($0) > 1e-20 ? simd_normalize($0) : SIMD3<Float>(0, 1, 0)
                    return SCNVector3(n.x, n.y, n.z)
                })
            ], elements: elements)
            geometry.materials = finishes
            built[id] = geometry
            return geometry
        }

        var seen = Set<Int>()
        func place(_ id: Int, in parent: SCNNode, depth: Int) throws {
            guard depth < 96, nodes.indices.contains(id), seen.insert(id).inserted
            else { throw invalid() }
            let raw = nodes[id], node = SCNNode()
            if let encoded = raw["matrix"] {
                guard let numbers = encoded as? [NSNumber], numbers.count == 16 else { throw invalid() }
                let values = numbers.map(\.floatValue)
                guard values.allSatisfy({ $0.isFinite }) else { throw invalid() }
                node.simdTransform = simd_float4x4(
                    SIMD4(values[0], values[1], values[2], values[3]),
                    SIMD4(values[4], values[5], values[6], values[7]),
                    SIMD4(values[8], values[9], values[10], values[11]),
                    SIMD4(values[12], values[13], values[14], values[15]))
            } else if raw["translation"] != nil || raw["rotation"] != nil || raw["scale"] != nil {
                throw invalid()
            }
            parent.addChildNode(node)
            if let mesh = raw["mesh"] as? Int {
                node.geometry = try resolvedMesh(mesh)
                node.categoryBitMask = 1
                let title = (raw["name"] as? String ?? "part-\(id)")
                let key = title.split(separator: " ").first.map(String.init) ?? "part-\(id)"
                guard indexed[key] == nil else { throw invalid() }
                node.name = key
                indexed[key] = node
                meshIDs[key] = mesh
                let world = worldBounds(node)
                for corner in world.corners { total.include(corner) }
                bounds[key] = world
                homes[key] = node.simdWorldPosition
            }
            for child in raw["children"] as? [Int] ?? [] { try place(child, in: node, depth: depth + 1) }
        }

        for root in roots { try place(root, in: scene.rootNode, depth: 0) }
        guard !indexed.isEmpty else { throw invalid() }
        scene.background.contents = NSColor(srgbRed: 0.092, green: 0.136, blue: 0.17, alpha: 1)
        camera.camera = SCNCamera()
        camera.camera?.fieldOfView = 34
        scene.rootNode.addChildNode(camera)
        scene.rootNode.addChildNode(aim)
        let light = SCNNode()
        light.light = SCNLight()
        light.light?.type = .ambient
        light.light?.intensity = 600
        scene.rootNode.addChildNode(light)
        let sun = SCNNode()
        sun.light = SCNLight()
        sun.light?.type = .directional
        sun.light?.intensity = 1150
        sun.eulerAngles = SCNVector3(-0.85, 0.54, 0.12)
        scene.rootNode.addChildNode(sun)
        resetCamera()
    }

    private func worldBounds(_ node: SCNNode) -> Bounds {
        let (a, b) = node.boundingBox
        let local = Bounds(lo: SIMD3(Float(a.x), Float(a.y), Float(a.z)),
                           hi: SIMD3(Float(b.x), Float(b.y), Float(b.z)))
        var result = Bounds()
        for corner in local.corners {
            let point = node.simdWorldTransform * SIMD4(corner.x, corner.y, corner.z, 1)
            result.include(SIMD3(point.x, point.y, point.z))
        }
        return result
    }

    /// Animate a disposable scene between saved positions. The final mesh is
    /// always the destination mesh. No interpolated position is measured.
    func playArrival(from source:ReviewScene, duration:Double) {
        let nodes=indexed.filter { source.indexed[$0.key] != nil }
        let transforms=nodes.mapValues { $0.simdTransform }
        SCNTransaction.begin()
        SCNTransaction.disableActions=true
        for (key,node) in nodes {
            if let original=source.indexed[key] {
                node.simdTransform=original.simdTransform
                node.simdPosition=source.homes[key] ?? original.simdWorldPosition
            }
        }
        SCNTransaction.commit()
        SCNTransaction.flush()
        SCNTransaction.begin()
        SCNTransaction.animationDuration=duration
        for (key,node) in nodes {
            if let target=transforms[key] {node.simdTransform=target}
        }
        SCNTransaction.commit()
    }

    func applyMotion(_ frame: MotionReview.Frame) {
        previous = nil
        total = Bounds()
        SCNTransaction.begin()
        SCNTransaction.disableActions = true
        for (name, pose) in frame.poses {
            guard let node = indexed[name] else { continue }
            let r = pose.rotation
            let t = pose.origin
            node.simdTransform = simd_float4x4(
                SIMD4(r[0][0], r[1][0], r[2][0], 0),
                SIMD4(r[0][1], r[1][1], r[2][1], 0),
                SIMD4(r[0][2], r[1][2], r[2][2], 0),
                SIMD4(t[0], t[1], t[2], 1))
            homes[name] = node.simdWorldPosition
            let world = worldBounds(node)
            bounds[name] = world
            for corner in world.corners { total.include(corner) }
        }
        SCNTransaction.commit()
    }

    func resetCamera(preset: CameraPreset = .isometric, projection: Projection = .perspective,
                     framing: Bounds? = nil) {
        let bounds = framing ?? total
        let center = (bounds.lo + bounds.hi) / 2
        let radius = max(simd_length(bounds.hi - bounds.lo), 0.04)
        aim.simdPosition = center
        camera.simdPosition = center + simd_normalize(preset.direction) * (1.8 * radius)
        camera.camera?.zNear = Double(radius) * 0.01
        camera.camera?.zFar = Double(radius) * 16
        camera.camera?.usesOrthographicProjection = projection == .parallel
        camera.camera?.orthographicScale = Double(radius) * 0.8
        camera.simdLook(at: center, up: preset.up, localFront: SIMD3(0, 0, -1))
    }

    var pose: ReviewCameraPose { ReviewCameraPose(node: camera, target: cameraTarget) }

    func applyCamera(_ pose: ReviewCameraPose) {
        pose.apply(to: camera)
        aim.simdPosition = pose.target
    }

    func loadWireframe(_ polylines: [[[Float]]]) {
        var points: [SCNVector3] = []
        var segments: [Int32] = []
        for line in polylines where line.count > 1 && line.allSatisfy({ $0.count == 3 }) {
            let base = Int32(points.count)
            points += line.map { SCNVector3($0[0] / 1_000, $0[2] / 1_000, -$0[1] / 1_000) }
            for index in 1..<line.count {
                segments += [base + Int32(index - 1), base + Int32(index)]
            }
        }
        guard !segments.isEmpty else { return }
        let material = SCNMaterial()
        material.diffuse.contents = NSColor(red: 0.46, green: 0.86, blue: 0.98, alpha: 1)
        material.lightingModel = .constant
        let lines = SCNGeometryElement(indices: segments, primitiveType: .line)
        let geometry = SCNGeometry(sources: [SCNGeometrySource(vertices: points)], elements: [lines])
        geometry.materials = [material]
        edgeWireframe?.removeFromParentNode()
        let node = SCNNode(geometry: geometry)
        node.isHidden = true
        scene.rootNode.addChildNode(node)
        edgeWireframe = node
    }

    /// Checkpoints contain final world transforms, not a kinematic trajectory.
    /// Never reconstruct a previous frame by subtracting translations from rotated geometry.
    func poseDiscrepancies(_ changes: [CADIteration.Change]) -> [String] {
        changes.compactMap { change in
            guard let node = indexed[change.occurrence], let home = homes[change.occurrence],
                  simd_distance(node.simdWorldPosition,home) < 0.000001 else { return change.occurrence }
            return nil
        }
    }

    /// A second scene, sharing only immutable mesh data. Never feeds back into placement, picks or export.
    init?(guide source: ReviewScene, parts: Set<String>, separated: Bool, accent: Set<String> = [], entry: GuideLayout.Face? = nil, spread:Float=0, callouts:[BuildGuideReport.Callout]=[]) {
        let keys = parts.sorted()
        guard !keys.isEmpty, keys.allSatisfy({source.indexed[$0] != nil}) else {return nil}
        var frames = [String:Bounds]()
        for key in keys { frames[key] = source.bounds[key] }
        let additions=separated ? GuideLayout.changes(frames,added:accent,entry:entry) : [:]
        var presentation = GuideLayout.offsets(frames,separated:separated && (accent.isEmpty || entry == nil))
        if spread>0, let whole=source.combinedBounds(parts) {
            // Separate repeated stacks radially so dense assemblies stay recognizable.
            let center=(whole.hi+whole.lo)/2
            for (key,box) in frames {presentation[key]=((box.hi+box.lo)/2-center)*spread}
        }
        for key in keys {
            guard let original=source.indexed[key], let geom=original.geometry,
                  let frame=frames[key], let offset=additions[key]?.offset ?? presentation[key] else {return nil}
            guard let mesh=geom.copy() as? SCNGeometry else {return nil}
            mesh.shaderModifiers=nil
            let material=SCNMaterial()
            material.isDoubleSided=true
            material.lightingModel = .blinn
            // The guide always uses its own ink, independent of CAD selections and section planes.
            let colors: [NSColor] = [
                NSColor(srgbRed:0.72,green:0.80,blue:0.84,alpha:1),
                NSColor(srgbRed:0.46,green:0.58,blue:0.68,alpha:1),
                NSColor(srgbRed:0.87,green:0.88,blue:0.84,alpha:1)]
            material.diffuse.contents = accent.contains(key) ?
                NSColor(srgbRed:0.13,green:0.89,blue:0.74,alpha:1) : colors[indexed.count % colors.count]
            material.specular.contents=NSColor(white:0.24,alpha:1)
            mesh.materials=[material]
            let node = SCNNode(geometry:mesh)
            node.name = key
            node.simdTransform = original.simdWorldTransform
            // Ignore transient drag offsets in the editable view.
            node.simdPosition = (source.homes[key] ?? original.simdWorldPosition) + offset
            scene.rootNode.addChildNode(node)
            indexed[key]=node
            homes[key]=node.simdWorldPosition
            bounds[key]=frame.translated(offset)
            for p in frame.corners {total.include(p+offset)}
        }
        scene.background.contents = NSColor(srgbRed:0.09,green:0.145,blue:0.17,alpha:1)
        for (index,mark) in callouts.prefix(3).enumerated() {
            guard let box=bounds[mark.occurrence] else {continue}
            let point=mark.anchor ?? [0.5,0.5,0.5]
            guard point.count == 3, point.allSatisfy({(0...1).contains($0)}) else {continue}
            let local=SIMD3<Float>(point[0],point[2],1-point[1])
            let target=box.lo+(box.hi-box.lo)*local
            pointer(index,at:target)
        }
        for mark in additions.values {
            alignmentArrow(from:mark.edge,to:mark.rim)
        }
        if separated && accent.isEmpty && keys.count <= 64 {
            var points=[SCNVector3]()
            for key in keys {
                guard let offset=presentation[key], let box=frames[key], simd_length_squared(offset)>0 else {continue}
                let home=(box.hi+box.lo)/2
                for i in 0..<12 {
                    for u:Float in [0,0.6] {
                        let p=home+offset*((Float(i)+u)/12)
                        points.append(SCNVector3(p.x,p.y,p.z))
                    }
                }
            }
            if !points.isEmpty {
                let lines=SCNGeometry(sources:[SCNGeometrySource(vertices:points)],
                    elements:[SCNGeometryElement(indices:points.indices.map{Int32($0)},primitiveType:.line)])
                let finish=SCNMaterial()
                finish.lightingModel = .constant
                finish.diffuse.contents=NSColor(srgbRed:0.5,green:0.99,blue:0.9,alpha:1)
                lines.materials=[finish]
                let guide=SCNNode(geometry:lines)
                guide.categoryBitMask=2
                scene.rootNode.addChildNode(guide)
            }
        }
        for light in source.scene.rootNode.childNodes where light.light != nil {
            scene.rootNode.addChildNode(light.clone())
        }
        camera.camera=SCNCamera()
        camera.camera?.fieldOfView=34
        scene.rootNode.addChildNode(camera)
        scene.rootNode.addChildNode(aim)
        resetCamera(projection:.parallel)
        camera.camera?.orthographicScale = Double(max(simd_length(sizeMetres),0.001))*0.61
    }

    // The billboard's origin stays on the feature as the reader rotates the scene.
    private func pointer(_ index:Int, at target:SIMD3<Float>) {
        let angle:[Float]=[2.62,0.52,-0.78]
        let image=NSImage(size:NSSize(width:200,height:200),flipped:false) { _ in
            let path=NSBezierPath()
            path.move(to:NSPoint(x:3,y:100))
            for (x,y) in [(53,122),(53,107),(155,107),(155,93),(53,93),(53,78)] {
                path.line(to:NSPoint(x:x,y:y))
            }
            path.close()
            let disk=NSBezierPath(ovalIn:NSRect(x:123,y:64,width:72,height:72))
            NSColor.white.setStroke()
            NSColor(calibratedRed:0.74,green:0.20,blue:0.04,alpha:1).setFill()
            for shape in [path,disk] {shape.lineWidth=6; shape.stroke(); shape.fill()}
            let number=NSString(string:String(index+1))
            let style:[NSAttributedString.Key:Any]=[.font:NSFont.boldSystemFont(ofSize:46),.foregroundColor:NSColor.white]
            let size=number.size(withAttributes:style)
            NSGraphicsContext.saveGraphicsState()
            let upright=NSAffineTransform()
            upright.translateX(by:159,yBy:100)
            upright.rotate(byRadians:-CGFloat(angle[index]))
            upright.concat()
            number.draw(at:NSPoint(x:-size.width/2,y:-size.height/2),withAttributes:style)
            NSGraphicsContext.restoreGraphicsState()
            return true
        }
        let span=CGFloat(max(simd_length(sizeMetres),0.001)*0.16)
        let plane=SCNPlane(width:span,height:span)
        let ink=SCNMaterial()
        ink.lightingModel = .constant
        ink.diffuse.contents=image
        ink.readsFromDepthBuffer=false
        ink.writesToDepthBuffer=false
        plane.materials=[ink]
        let pin=SCNNode()
        pin.simdPosition=target
        pin.constraints=[SCNBillboardConstraint()]
        let card=SCNNode(geometry:plane)
        card.simdEulerAngles.z=angle[index]
        card.simdPivot=matrix_identity_float4x4
        card.simdPivot.columns.3.x = -Float(span)/2
        card.renderingOrder=100+index
        card.categoryBitMask=2
        pin.addChildNode(card)
        scene.rootNode.addChildNode(pin)
    }

    /// The arrow spans the added gap only. Both ends are derived from the
    /// guide scene, with no movement or selectable geometry in the source.
    private func alignmentArrow(from:SIMD3<Float>,to:SIMD3<Float>) {
        let length=simd_distance(to,from)
        guard length>0.000001 else {return}
        let orientation=simd_quatf(from:SIMD3<Float>(0,1,0),to:simd_normalize(to-from))
        let ink=SCNMaterial()
        ink.lightingModel = .constant
        ink.diffuse.contents=NSColor(srgbRed:1,green:0.78,blue:0.30,alpha:1)
        func segment(_ shape:SCNGeometry,_ position:Float) {
            shape.materials=[ink]
            let node=SCNNode(geometry:shape)
            node.simdOrientation=orientation
            node.simdPosition=from+(to-from)*position
            node.categoryBitMask=2
            scene.rootNode.addChildNode(node)
        }
        let span=CGFloat(length)
        segment(SCNCylinder(radius:span*0.036,height:span*0.61),0.365)
        segment(SCNCone(topRadius:0,bottomRadius:span*0.12,height:span*0.29),0.81)
    }

    func setDisplay(_ display: ModelDisplay, section plane: SectionPlane?) {
        section = plane
        showingWireframe = display == .wireframe && edgeWireframe != nil && section == nil
        edgeWireframe?.isHidden = !showingWireframe
        for node in indexed.values {
            guard let geometry = node.geometry else { continue }
            for finish in geometry.materials {
                finish.fillMode = display == .wireframe ? .lines : .fill
            }
            if let plane {
                let axis = plane.worldNormal
                let at = plane.at_mm / 1000
                let comparison = plane.keep == .lower ? ">" : "<"
                geometry.shaderModifiers = [.fragment: """
                    #pragma body
                    float3 reviewWorld = (scn_frame.inverseViewTransform * float4(_surface.position, 1.0)).xyz;
                    if (dot(reviewWorld, float3(\(axis.x), \(axis.y), \(axis.z))) \(comparison) \(at))
                        discard_fragment();
                    """]
            } else {
                geometry.shaderModifiers = nil
            }
        }
    }

    func visibleHit(_ hit: SCNHitTestResult) -> Bool {
        hit.node.opacity > 0 && (section?.contains(hit.worldCoordinates) ?? true)
    }

    func update(active: String?, cadOffset: SIMD3<Float>, highlighted: Set<String>,
                hidden: Set<String>, clashes: Set<String> = []) -> [String] {
        if let previous, let home = homes[previous] { indexed[previous]?.simdWorldPosition = home }
        previous = active
        emphasize(active)
        let world = SIMD3(cadOffset.x, cadOffset.z, -cadOffset.y) / 1000
        if let active, let home = homes[active] { indexed[active]?.simdWorldPosition = home + world }
        for (key, node) in indexed { node.isHidden = showingWireframe || hidden.contains(key) }
        var hits: [String] = []
        if let active, let original = bounds[active], simd_length_squared(world) > 0 {
            let shifted = original.translated(world)
            hits = bounds.compactMap { key, value in key != active && shifted.overlaps(value) ? key : nil }.sorted()
        }
        for box in annotations { box.removeFromParentNode() }
        annotations = []
        let selected = active.map { Set([$0]) } ?? []
        for key in highlighted.union(hits).union(selected).sorted().prefix(60) where !hidden.contains(key) && section == nil {
            guard let original = bounds[key] else { continue }
            let box = key == active ? original.translated(world) : original
            show(box, selected: key == active, clash: clashes.contains(key))
        }
        return hits
    }

    /// Fit the projected bounds instead of the longest diagonal. Long tools
    /// can use the width of the page without clipping in narrow thumbnails.
    func frameIllustration(focus:Set<String>,aspect:Float,eye:SIMD3<Float>? = nil,margin:Double = 1, sweep:[Bounds] = [],inverted:Bool=false) {
        let boxes = sweep.isEmpty ? focus.compactMap {bounds[$0]} : sweep
        let targets = boxes.isEmpty ? Array(bounds.values) : boxes
        let turn=SIMD3<Float>(1,inverted ? -1 : 1,inverted ? -1 : 1)
        let forward=eye ?? simd_normalize(CameraPreset.isometric.direction*turn)
        let right=simd_normalize(simd_cross(SIMD3<Float>(0,turn.y,0),forward))
        let up=simd_cross(forward,right)
        var frame=Bounds()
        for box in targets {
            for p in box.corners {frame.include(SIMD3(simd_dot(p,right),simd_dot(p,up),simd_dot(p,forward)))}
        }
        let half=(frame.hi-frame.lo)*0.5
        let middle=(frame.hi+frame.lo)*0.5
        let center=right*middle.x+up*middle.y+forward*middle.z
        let radius=max(simd_length(sizeMetres),0.001)
        aim.simdPosition=center
        camera.simdPosition=center+forward*(2*radius)
        if sweep.isEmpty && eye == nil && !inverted {camera.simdLook(at:center)}
        else {camera.simdLook(at:center,up:up,localFront:SIMD3(0,0,-1))}
        camera.camera?.zNear=Double(radius)*0.001
        camera.camera?.zFar=Double(radius)*6
        camera.camera?.orthographicScale=Double(max(half.y,half.x/max(aspect,0.1),0.00001))*(boxes.isEmpty ? 1.18 : 1.24)*margin
    }

    // Temporary inspection style, independent of shared STEP materials and exports.
    private var cableStyle:[String:(SCNGeometry,CGFloat,Int)] = [:]
    private var shortcutNodes:[SCNNode] = []

    func clearCableStyle() {
        for (key,original) in cableStyle {
            guard let node=indexed[key] else { continue }
            node.geometry=original.0
            node.opacity=original.1
            node.renderingOrder=original.2
        }
        cableStyle.removeAll()
        for n in shortcutNodes {n.removeFromParentNode()}
        shortcutNodes.removeAll()
    }

    func inspectCable(wires:Set<String>, pads:Set<String>, obstacles:Set<String>,
                      shortcut:[[Double]] = [], crossings:[[Double]] = []) {
        clearCableStyle()
        for (key,node) in indexed where !node.isHidden {
            guard let original=node.geometry else {continue}
            cableStyle[key]=(original,node.opacity,node.renderingOrder)
            let wire=wires.contains(key), pad=pads.contains(key), hit=obstacles.contains(key)
            guard wire || pad || hit else {node.opacity=0.19; continue}
            guard let g=original.copy() as? SCNGeometry else {continue}
            let ink=SCNMaterial()
            let color:NSColor = wire ? NSColor(srgbRed:0.08,green:0.98,blue:0.82,alpha:1)
                                : pad ? .systemYellow : .systemRed
            ink.diffuse.contents=color
            ink.emission.contents=pad ? NSColor.black : color.withAlphaComponent(0.35)
            ink.isDoubleSided=true
            ink.readsFromDepthBuffer = false
            ink.writesToDepthBuffer = false
            if wire {ink.lightingModel = .constant}
            g.materials=[ink]
            node.geometry=g
            node.opacity=hit ? 0.33 : 1
            node.renderingOrder=hit ? 1 : (pad ? 6 : 5)
        }
        // Dotted straight comparison and interference markers are display-only.
        guard shortcut.count==2, (shortcut+crossings).allSatisfy({$0.count==3}) else {return}
        func xyz(_ a:[Double])->SIMD3<Float> {SIMD3(Float(a[0]),Float(a[2]),-Float(a[1]))/1000}
        let a=xyz(shortcut[0]), b=xyz(shortcut[1])
        let scale=min(0.004,max(0.0002,Double(simd_length(b-a))/110))
        let dot=SCNSphere(radius:scale)
        dot.segmentCount=8
        let hit=SCNSphere(radius:scale*3)
        for (shape,color) in [(dot,NSColor.white),(hit,NSColor.systemRed)] {
            let ink=SCNMaterial()
            ink.diffuse.contents=color
            ink.lightingModel = .constant
            ink.readsFromDepthBuffer=false
            ink.writesToDepthBuffer=false
            shape.materials=[ink]
        }
        func marker(_ p:SIMD3<Float>,_ g:SCNGeometry) {
            let n=SCNNode(geometry:g)
            n.simdPosition=p
            n.renderingOrder=g === dot ? 7 : 8
            // The markers should not intercept part picking.
            n.categoryBitMask=2
            scene.rootNode.addChildNode(n)
            shortcutNodes.append(n)
        }
        for i in 1..<32 {marker(a+(b-a)*(Float(i)/32),dot)}
        for point in crossings {marker(xyz(point),hit)}
    }

    func previousWire(_ points:[[Double]]) {
        let ball=SCNSphere(radius:0.0021)
        ball.segmentCount=8
        let ink=SCNMaterial()
        ink.lightingModel = .constant
        ink.diffuse.contents=NSColor.systemOrange
        ink.readsFromDepthBuffer=false
        ink.writesToDepthBuffer=false
        ball.materials=[ink]
        for p in points.prefix(70) where p.count==3 {
            let n=SCNNode(geometry:ball)
            n.simdPosition=SIMD3(Float(p[0]),Float(p[2]),-Float(p[1]))/1000
            n.renderingOrder=8
            n.categoryBitMask=2
            scene.rootNode.addChildNode(n)
            shortcutNodes.append(n)
        }
    }

    func showMount(_ post:String,plates:Set<String>,selected:String?) {
        let keep=Set(selected.map {[$0]} ?? Array(plates)).union([post])
        emphasize(post)
        for (key,node) in indexed {
            node.isHidden = !keep.contains(key)
            node.opacity = key==post || selected != nil ? 1 : 0.52
        }
        camera.camera?.usesOrthographicProjection=true
        if let selected,let plate=bounds[selected],let rod=bounds[post] {
            var seat=rod
            seat.lo.y=plate.lo.y
            seat.hi.y=plate.hi.y
            frameIllustration(focus:[],aspect:0.8,eye:simd_normalize(SIMD3<Float>(0.001,1,0.001)),margin:3,sweep:[seat])
        } else {
            frameIllustration(focus:keep,aspect:0.85,margin:1.3)
        }
    }

    func revealForMove(_ selected:String?) {
        for (key,node) in indexed {
            node.opacity = selected == nil || key == selected ? 1 : 0.09
        }
        movingSelection = selected != nil
        scaleNode?.isHidden = movingSelection
        guard let selected else {return}
        camera.camera?.usesOrthographicProjection = true
        let aspect=Float((drawingView?.bounds.width ?? 1)/max(drawingView?.bounds.height ?? 1,1))
        frameIllustration(focus:[selected],aspect:aspect,eye:simd_normalize(SIMD3<Float>(0.86,0.46,0.33)),margin:1.55)
    }

    func removeSpotlight() {
        for (key, prior) in beforeSpotlight {
            guard let node=indexed[key] else { continue }
            node.geometry=prior.0
            node.opacity=prior.1
            node.renderingOrder=prior.2
        }
        beforeSpotlight.removeAll()
    }

    // Temporary inspection only. Clone geometry so repeated instances can be
    // distinguished without changing the source mesh or the selection for edits.
    func spotlight(_ keys:Set<String>, frame:Bool, isolated:Bool=false) {
        removeSpotlight()
        guard !keys.isEmpty,keys.isSubset(of:Set(names)) else { return }
        for (key,node) in indexed where !node.isHidden {
            guard let original=node.geometry else {continue}
            beforeSpotlight[key]=(original,node.opacity,node.renderingOrder)
            guard keys.contains(key) else {
                if isolated { node.opacity=0 }
                else {
                    node.opacity=0.065
                    node.renderingOrder = -1
                }
                continue
            }
            guard let g=original.copy() as? SCNGeometry else {continue}
            let ink=SCNMaterial()
            ink.diffuse.contents=NSColor(srgbRed:0.08, green:0.92, blue:0.77, alpha:1)
            ink.emission.contents=NSColor(srgbRed:0.01, green:0.17, blue:0.13, alpha:1)
            // Keep the highlighted faces in the last transparency pass, above
            // even many overlapping ghosted surfaces on a dense assembly.
            ink.readsFromDepthBuffer=false
            ink.writesToDepthBuffer=false
            ink.transparency=0.94
            ink.isDoubleSided=true
            g.materials=[ink]
            node.geometry=g
            node.renderingOrder=4
        }
        if frame {
            camera.camera?.usesOrthographicProjection=true
            let size=drawingView?.bounds.size ?? CGSize(width:650,height:530)
            let ratio=Float(max(size.width,1)/max(size.height,1))
            frameIllustration(focus:keys,aspect:ratio,eye:subjectEye(keys),margin:1.28)
        }
    }

    private func subjectEye(_ keys:Set<String>) -> SIMD3<Float> {
        // Look across the broad face of thin stock rather than down its edge.
        var eye=SIMD3<Float>(0.76,0.63,1)
        if let key=keys.sorted().first,let b=bounds[key] {
            let size=b.hi-b.lo
            let axis=size.x<size.y ? (size.x<size.z ? 0:2) : (size.y<size.z ? 1:2)
            if size[axis]<size.max()*0.25 { eye[axis]=1.38 }
        }
        return simd_normalize(eye)
    }

    func changedParts(since prior:ReviewScene) -> Set<String> {
        var changed=Set<String>()
        for (key,b) in bounds {
            guard let old=prior.bounds[key] else {changed.insert(key); continue}
            if simd_distance(b.lo,old.lo)>0.000001 || simd_distance(b.hi,old.hi)>0.000001 { changed.insert(key) }
        }
        return changed
    }

    func focusVersion(_ keys:Set<String>) {
        setAssemblyColors(nil,muted:true)
        let selected=Set(names).intersection(keys)
        if !selected.isEmpty {
            for (name,node) in indexed {
                if selected.contains(name) {
                    if let geometry=node.geometry?.copy() as? SCNGeometry {
                        let material=SCNMaterial()
                        material.diffuse.contents=NSColor.systemOrange
                        material.emission.contents=NSColor.systemOrange.withAlphaComponent(0.32)
                        material.readsFromDepthBuffer=false
                        geometry.materials=[material]
                        node.geometry=geometry
                        node.renderingOrder=10
                    }
                } else { node.opacity=0.09 }
            }
        }
        scene.background.contents=NSColor(srgbRed:0.09,green:0.145,blue:0.17,alpha:1)
        // A diagonal camera can hide symmetric edits behind each other. Fit the
        // selected group but keep surrounding geometry in view as a scale reference.
        camera.camera?.usesOrthographicProjection=true
        let eye=subjectEye(selected)
        frameIllustration(focus:[],aspect:720.0/420.0,eye:eye)
        if !selected.isEmpty,let whole=camera.camera?.orthographicScale {
            frameIllustration(focus:selected,aspect:720.0/420.0,eye:eye,margin:1.04)
            if let zoom=camera.camera?.orthographicScale {
                camera.camera?.orthographicScale=max(whole*0.16,min(zoom,whole*1.18))
            }
        }
    }

    func swatch(_ key: String) -> NSColor? {
        guard let hex = partShades[key] else { return nil }
        return PartContrast.color(key == emphasized ? PartContrast.selected : hex)
    }

    private func emphasize(_ active: String?) {
        guard !partShades.isEmpty, active != emphasized else { return }
        let old = emphasized
        emphasized = active
        for name in [old, active].compactMap({$0}) {
            guard let color = swatch(name) else { continue }
            for material in indexed[name]?.geometry?.materials ?? [] { material.diffuse.contents = color }
        }
    }

    static let referenceTint = 0xF3A649
    func setAssemblyColors(_ groups: [String: Int]?, muted: Bool = false, references:Set<String> = []) {
        if muted, contrastShades == nil {
            contrastShades = PartContrast.assign(bounds,meshes:meshIDs)
        }
        partShades = muted ? (contrastShades ?? [:]) : [:]
        if muted {
            for key in references where indexed[key] != nil { partShades[key] = Self.referenceTint }
        }
        emphasized = nil
        for name in names {
            guard let node = indexed[name], let original = node.geometry else { continue }
            if originalColors[name] == nil {
                guard groups != nil || !partShades.isEmpty, let independent = original.copy() as? SCNGeometry else { continue }
                independent.materials = original.materials.compactMap { $0.copy() as? SCNMaterial }
                originalColors[name] = independent.materials.map { $0.diffuse.contents }
                node.geometry = independent
            }
            guard let geometry = node.geometry else { continue }
            let restore = originalColors[name] ?? []
            let tint = groups.flatMap { group -> NSColor? in
                guard let index = group[name] else { return NSColor(srgbRed: 0.56, green: 0.59, blue: 0.62, alpha: 1) }
                let hue = Double(index) * 0.61803398875
                return NSColor(hue: hue.truncatingRemainder(dividingBy: 1), saturation: 0.69, brightness: 0.86, alpha: 1)
            }
            for (index, material) in geometry.materials.enumerated() {
                material.diffuse.contents = swatch(name) ?? tint ?? (restore.indices.contains(index) ? restore[index] : nil)
            }
        }
    }

    private var automaticScale = false
    private var movingSelection = false

    func updateScaleVisibility(in view: SCNView) {
        guard automaticScale, let scaleNode, let scaleBounds, !movingSelection,
              view.bounds.width > 0, view.bounds.height > 0 else { return }
        func projected(_ box: Bounds) -> CGRect {
            box.corners.reduce(CGRect.null) { rect, corner in
                let p = view.projectPoint(SCNVector3(corner))
                return rect.union(CGRect(x: CGFloat(p.x), y: CGFloat(p.y), width: 1, height: 1))
            }
        }
        let covered = projected(total).intersects(projected(scaleBounds))
        if scaleNode.isHidden != covered { scaleNode.isHidden = covered }
    }

    func setScaleReference(_ reference: ScaleReference,product:Bounds?=nil) {
        scaleNode?.removeFromParentNode()
        scaleNode = nil
        scaleBounds = nil
        automaticScale = reference == .automatic
        let reference=reference.resolved(for:self,product:product)
        let width:Float, height:Float, halfDepth:Float
        switch reference {
        case .automatic,.hidden:return
        case .quarter: (width,height,halfDepth)=(0.02426,0.02426,0.01213)
        case .mug: (width,height,halfDepth)=(0.116,0.095,0.041)
        case .card: (width,height,halfDepth)=(0.086,0.054,0.0005)
        case .person: (width,height,halfDepth)=(0.51,1.75,0.105)
        }
        let floor = product?.lo.y ?? total.lo.y
        let gap = max(width * 0.22, sizeMetres.x * 0.12)
        let x = total.hi.x + gap + width / 2
        let z = (total.lo.z + total.hi.z) / 2
        let group = SCNNode()
        group.simdPosition = SIMD3(x, floor, z)
        group.categoryBitMask = 2
        let material = SCNMaterial()
        material.diffuse.contents = NSColor(srgbRed: 0.34, green: 0.69, blue: 0.78, alpha: 1)
        material.transparency = 0.62
        func add(_ geometry: SCNGeometry, _ offsetX: Float, _ y: Float) {
            geometry.materials = [material]
            let node = SCNNode(geometry: geometry)
            node.simdPosition = SIMD3(offsetX, y, 0)
            node.categoryBitMask = 2
            group.addChildNode(node)
        }
        if reference == .quarter {
            // US Mint dimensions. The raised symbol is a scale cue.
            material.transparency=1
            material.diffuse.contents=NSColor(white:0.74,alpha:1)
            let coin=SCNCylinder(radius:0.01213,height:0.00175)
            coin.radialSegmentCount=80
            add(coin,0,0.01213)
            group.childNodes.last?.eulerAngles.x = .pi/2
            let face=SCNText(string:"25¢",extrusionDepth:0.12)
            face.font=NSFont.systemFont(ofSize:12,weight:.bold)
            face.flatness=0.12
            let (lo,hi)=face.boundingBox
            let stamp=SCNNode(geometry:face)
            stamp.categoryBitMask=2
            stamp.simdScale=SIMD3(repeating:0.00058)
            stamp.simdPosition=SIMD3(-Float(lo.x+hi.x)*0.00029,0.01213-Float(lo.y+hi.y)*0.00029,0.00088)
            face.firstMaterial?.diffuse.contents=NSColor(white:0.25,alpha:1)
            group.addChildNode(stamp)
            group.eulerAngles.y = .pi/4
        } else if reference == .mug {
            material.transparency=1
            add(SCNTube(innerRadius:0.037,outerRadius:0.041,height:0.095),-0.017,0.0475)
            add(SCNCylinder(radius:0.041,height:0.006),-0.017,0.003)
            let shape=NSBezierPath()
            shape.move(to:NSPoint(x:0,y:0))
            shape.curve(to:NSPoint(x:0,y:64),controlPoint1:NSPoint(x:47,y:0),controlPoint2:NSPoint(x:47,y:64))
            shape.line(to:NSPoint(x:0,y:56))
            shape.curve(to:NSPoint(x:0,y:8),controlPoint1:NSPoint(x:35,y:56),controlPoint2:NSPoint(x:35,y:8))
            shape.close()
            add(SCNShape(path:shape,extrusionDepth:12),0.022,0.017)
            group.childNodes.last?.simdScale=SIMD3(repeating:0.001)
            group.childNodes.last?.simdPosition.z = -0.006
        } else if reference == .card {
            add(SCNBox(width: 0.086, height: 0.054, length: 0.001, chamferRadius: 0.0005), 0, 0.027)
        } else {
            add(SCNSphere(radius: 0.103), 0, 1.647)
            add(SCNBox(width: 0.32, height: 0.64, length: 0.18, chamferRadius: 0.045), 0, 1.23)
            for side: Float in [-1, 1] {
                add(SCNBox(width: 0.075, height: 0.56, length: 0.11, chamferRadius: 0.025), side * 0.209, 1.17)
                add(SCNBox(width: 0.115, height: 0.92, length: 0.14, chamferRadius: 0.025), side * 0.082, 0.46)
            }
        }
        var bounds = Bounds()
        bounds.include(SIMD3(x - width / 2, floor, z - halfDepth))
        bounds.include(SIMD3(x + width / 2, floor + height, z + halfDepth))
        scaleBounds = bounds
        scaleNode = group
        scene.rootNode.addChildNode(group)
    }

    func showCADEdges(_ edges: [CADReviewEdge], selected: CADTopologyReference?) {
        for highlighted in [false, true] {
            var vertices: [SCNVector3] = []
            var indices: [Int32] = []
            for edge in edges where (edge.reference == selected) == highlighted {
                let points = edge.world
                guard points.count > 1 else { continue }
                let first = Int32(vertices.count)
                vertices.append(contentsOf: points)
                for index in 1..<Int32(points.count) {
                    indices += [first + index - 1, first + index]
                }
            }
            guard !indices.isEmpty else { continue }
            let geometry = SCNGeometry(sources: [SCNGeometrySource(vertices: vertices)],
                elements: [SCNGeometryElement(indices: indices, primitiveType: .line)])
            let color = SCNMaterial()
            color.lightingModel = .constant
            color.diffuse.contents = highlighted ? NSColor.systemYellow : NSColor.systemCyan
            color.readsFromDepthBuffer = false
            geometry.materials = [color]
            let node = SCNNode(geometry: geometry)
            node.categoryBitMask = 2
            node.renderingOrder = highlighted ? 62 : 61
            annotations.append(node)
            scene.rootNode.addChildNode(node)
        }
    }

    func showMeasurement(_ pair: [[Double]], passed: Bool?) {
        guard pair.count == 2, pair.allSatisfy({ $0.count == 3 && $0.allSatisfy(\.isFinite) }) else { return }
        let positions = pair.map { SCNVector3(Float($0[0] / 1000), Float($0[2] / 1000), Float(-$0[1] / 1000)) }
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = passed == false ? NSColor.systemOrange : NSColor.systemCyan
        material.readsFromDepthBuffer = false
        let line = SCNGeometry(sources: [SCNGeometrySource(vertices: positions)],
            elements: [SCNGeometryElement(indices: [Int32(0), Int32(1)], primitiveType: .line)])
        line.materials = [material]
        let witness = SCNNode(geometry: line)
        let markerRadius = CGFloat(max(0.0003, min(0.003, simd_length(sizeMetres) * 0.005)))
        for point in positions {
            let dot = SCNSphere(radius: markerRadius)
            dot.materials = [material]
            let marker = SCNNode(geometry: dot)
            marker.position = point
            marker.categoryBitMask = 2
            witness.addChildNode(marker)
        }
        witness.categoryBitMask = 2
        witness.renderingOrder = 60
        annotations.append(witness)
        scene.rootNode.addChildNode(witness)
    }

    private func show(_ bounds: Bounds, selected: Bool, clash: Bool) {
        let vertices = bounds.corners.map { SCNVector3($0.x, $0.y, $0.z) }
        let indices: [Int32] = [0,1, 0,2, 0,4, 1,3, 1,5, 2,3, 2,6, 3,7, 4,5, 4,6, 5,7, 6,7]
        let lines = SCNGeometryElement(indices: indices, primitiveType: .line)
        let geo = SCNGeometry(sources: [SCNGeometrySource(vertices: vertices)], elements: [lines])
        let material = SCNMaterial()
        material.lightingModel = .constant
        material.diffuse.contents = clash ? NSColor.systemRed : (selected ? NSColor.systemCyan : NSColor.systemOrange)
        material.writesToDepthBuffer = false
        material.readsFromDepthBuffer = false
        geo.materials = [material]
        let target = SCNNode(geometry: geo)
        target.categoryBitMask = 2
        target.renderingOrder = clash ? 51 : 50
        annotations.append(target)
        scene.rootNode.addChildNode(target)
    }
}

// Comparison and contact playback own disposable copies of the verified CAD scene.
// No node here belongs to the editable viewport or to an exported assembly.
extension ReviewScene {
    func prepareStory(_ item:ReviewItem) {
        let contents=SceneContents.load(item,names:names)
        for group in contents.references {
            for key in group.members {
                if group.role != "payload" {indexed[key]?.isHidden=true}
                else { storyColor(key,.systemOrange) }
            }
        }
        camera.camera?.usesOrthographicProjection=true
    }
    func markCarrier(_ item: ReviewItem,test:TurnReplay) {
        let content=SceneContents.load(item,names:names)
        guard let group=content.parentFrames[test.floor],let floor=bounds[test.floor] else { return }
        let tolerance=SIMD3<Float>(repeating:0.0005)
        let near=Bounds(lo:floor.lo-tolerance,hi:floor.hi+tolerance)
        for (key,frame) in content.parentFrames where frame==group && key != test.floor {
            guard let box=bounds[key],box.overlaps(near),box.hi.y>floor.hi.y else {continue}
            storyColor(key,NSColor(srgbRed:0.05,green:0.7,blue:0.64,alpha:1))
        }
        storyColor(test.floor,NSColor(srgbRed:0.31,green:0.43,blue:0.5,alpha:1))
    }
    private func storyColor(_ key:String,_ color:NSColor) {
        guard let node=indexed[key],let geometry=node.geometry?.copy() as? SCNGeometry else {return}
        let ink=SCNMaterial()
        ink.diffuse.contents=color
        ink.isDoubleSided=true
        ink.specular.contents=NSColor(white:0.20,alpha:1)
        geometry.materials=[ink]
        node.geometry=geometry
    }
    func presentStory(region:Bounds,full:Bool,accent:Set<String>,trace:TurnReplay?,time:Double,aspect:Float,configure:Bool) {
        SCNTransaction.begin()
        SCNTransaction.disableActions=true
        defer {SCNTransaction.commit()}
        if configure {
            // A comparison reuses its two scenes. Drop the transient ink before
            // switching from Changes to a saved version, or back to Before.
            for (key,original) in storyInk { indexed[key]?.geometry=original }
            storyInk.removeAll()
            let span=simd_length(region.hi-region.lo)
            let margin=SIMD3<Float>(repeating:span*0.06)
            let near=Bounds(lo:region.lo-margin,hi:region.hi+margin)
            let teal=NSColor(srgbRed:0.015,green:0.78,blue:0.68,alpha:1)
            for (key,n) in indexed {
                guard let b=bounds[key],!n.isHidden else {continue}
                let local=b.overlaps(near) || accent.contains(key)
                n.opacity=full || local ? 1 : 0.14
                if accent.contains(key),let original=n.geometry {
                    storyInk[key]=original
                    storyColor(key,teal)
                }
            }
        }
        var angle:Float=0
        if let trace {
            let frame=trace.sample(time)
            angle=Float(frame[1]) * .pi/180
            for (i,k) in trace.loads.enumerated() {
                let off=2+3*i
                guard let node=indexed[k] else {continue}
                node.simdWorldPosition=SIMD3(Float(frame[off]),Float(frame[off+2]),-Float(frame[off+1]))/1000
                let lost=(trace.first_exit_s[k] ?? .infinity)<=time
                let color=lost ? NSColor.systemRed : NSColor.systemOrange
                node.geometry?.firstMaterial?.diffuse.contents=color
            }
        }
        if configure || trace != nil {
            let view=trace == nil ? SIMD3<Float>(0.40,0.82,1) :
                SIMD3<Float>(-sin(angle),1.68,cos(angle))
            let boxes=full ? bounds.compactMap{indexed[$0.key]?.isHidden==false ? $0.value:nil} : [region]
            frameIllustration(focus:[],aspect:aspect,eye:simd_normalize(view),margin:trace==nil ? 1.15:1.48,sweep:boxes)
        }
    }
}

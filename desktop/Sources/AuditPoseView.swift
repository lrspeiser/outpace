import SwiftUI

/// Only display saved endpoints on a private copy of the matching scene.
struct AuditPoses {
    struct Endpoint: Decodable {
        let name: String
        let frame: MotionReview.Frame
    }
    let scene: ReviewScene
    let endpoints: [Endpoint]

    static func load(_ audit: String) throws -> Self {
        func folder(_ id: String) throws -> URL {
            guard id.count == 32, id.range(of:"^[a-f0-9]{32}$", options:.regularExpression) != nil
            else { throw ReviewError.invalid("Unknown audit or CAD version.") }
            return AppPaths.workspace.appendingPathComponent("v2/" + id)
        }
        let root = try folder(audit)
        let record = json(root.appendingPathComponent("manifest.json"))
        guard record["run"] as? String == audit, record["status"] as? String == "design_audit",
              let run = record["selected"] as? String, let revision = record["revision"] as? String,
              let item = ReviewItem.load(folder:try folder(run), sample:false), item.revision == revision,
              item.projectID == record["project"] as? String, item.branch == record["branch"] as? String,
              let files = json(item.folder.appendingPathComponent("manifest.json"))["sha256"] as? [String:String],
              let digest = record["viewer_sha256"] as? String, files[item.viewer.lastPathComponent] == digest,
              let hashes = record["sha256"] as? [String:String] else {
            throw ReviewError.invalid("Missing or changed source model for this study.")
        }
        let scene = try ReviewScene(data:item.checkedViewer())
        let ids = Set(scene.names)
        var endpoints = [Endpoint]()
        for index in 0...32 {
            let name = "pose-" + String(index) + ".json"
            guard hashes[name] != nil else { break }
            let url = root.appendingPathComponent(name)
            guard let size = try url.resourceValues(forKeys:[.fileSizeKey]).fileSize, size <= 8 * 1024 * 1024
            else { throw ReviewError.invalid("Pose exceeds the viewer limit.") }
            let endpoint = try JSONDecoder().decode(Endpoint.self, from:ReviewItem.checkedFile(url,manifest:record))
            guard Set(endpoint.frame.poses.keys) == ids, endpoint.frame.poses.values.allSatisfy({ $0.valid }),
                  endpoint.name.count <= 80 else {
                throw ReviewError.invalid("Motion and scene parts differ.")
            }
            endpoints.append(endpoint)
        }
        guard !endpoints.isEmpty else { throw ReviewError.invalid("No poses recorded for this check.") }
        return Self(scene:scene,endpoints:endpoints)
    }

    func show(_ index: Int) {
        guard endpoints.indices.contains(index) else { return }
        scene.applyMotion(endpoints[index].frame)
        scene.resetCamera()
    }
}

struct AuditPoseView: View {
    let audit: String
    @State private var study: AuditPoses?
    @State private var selected = 0
    @State private var error: String?

    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            if let study {
                Text("Saved positions").font(.headline)
                Picker("Position",selection:$selected) {
                    ForEach(study.endpoints.indices,id:\.self) { i in
                        Text(String(i) + " · " + study.endpoints[i].name).tag(i)
                    }
                }.labelsHidden().onChange(of:selected) { _, index in study.show(index) }
                CanvasView(model:study.scene,reset:selected,select:{ _,_ in })
                    .frame(height:300).accessibilityLabel("Saved position " + study.endpoints[selected].name)
                Text("Only the starting position and reached endpoints are available. Check the travel report for obstructions.")
                    .font(.caption).foregroundStyle(.secondary)
            } else if let error {
                Text(error).font(.caption).foregroundStyle(.secondary)
            } else {
                Button("Inspect saved positions") {
                    do { study = try AuditPoses.load(audit) }
                    catch { self.error = error.localizedDescription }
                }
            }
        }
    }
}

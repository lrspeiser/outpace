import AppKit
import SceneKit
import SwiftUI

/// Shared by first run, File and Design chat. Browsing does not require an AI turn.
struct ExampleGallery: View {
    let request: ExampleQuery
    var ready = true
    var open: ((ExampleProject, ExampleCopy) throws -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var index: ExampleIndex?
    @State private var selected: String?
    @State private var busy = false
    @State private var error: String?
    @State private var preview: ReviewScene?
    @State private var download: ExampleCopy?

    private var projects: [ExampleProject] { index?.ranked(for: request) ?? [] }
    private var chosen: ExampleProject? { projects.first { $0.id == selected } ?? projects.first }

    var body: some View {
        VStack(alignment:.leading, spacing:14) {
            HStack {
                Text("Example projects").font(.title2.bold())
                if let index { Text(index.source).font(.caption).foregroundStyle(.secondary) }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                Button("Refresh",systemImage:"arrow.clockwise") { Task { await reload() } }.disabled(busy)
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
            }
            if let error { Text(error).foregroundStyle(.orange).textSelection(.enabled) }
            if let item = chosen {
                if !request.topic.isEmpty && request.score(item) == 0 {
                    Text("No exact topic match. Here are all the available examples.").foregroundStyle(.secondary)
                }
                HStack(alignment:.top,spacing:18) {
                    ScrollView {
                        VStack(alignment:.leading,spacing:5) {
                            ForEach(projects) { project in
                                Button {
                                    selected = project.id
                                    preview = nil
                                    download = nil
                                    error = nil
                                } label: {
                                    VStack(alignment:.leading,spacing:5) {
                                        Text(verbatim:project.title).font(.headline)
                                        Text(verbatim:project.tags.prefix(3).joined(separator:" · "))
                                            .font(.caption).foregroundStyle(.secondary)
                                    }.frame(maxWidth:.infinity,alignment:.leading).padding(10)
                                        .background(OutpacePalette.teal.opacity(item.id == project.id ? 0.2 : 0.025),
                                                    in:RoundedRectangle(cornerRadius:8))
                                }.buttonStyle(.plain).disabled(busy)
                                .accessibilityIdentifier("example-" + project.id)
                            }
                        }
                    }.frame(width:205)
                    Divider()
                    VStack(alignment:.leading,spacing:10) {
                        ScrollView {
                            VStack(alignment:.leading,spacing:11) {
                                Text(verbatim:item.title).font(.title3.bold())
                                Text(verbatim:item.description)
                                if let preview {
                                    SceneView(scene:preview.scene,pointOfView:preview.camera,
                                              options:[.allowsCameraControl,.autoenablesDefaultLighting])
                                        .frame(height:200).clipShape(RoundedRectangle(cornerRadius:8))
                                }
                                ForEach(Array(item.lessons.enumerated()),id:\.offset) { number,lesson in
                                    HStack(alignment:.top) {
                                        Text("\(number + 1)").bold().foregroundStyle(OutpacePalette.teal)
                                        Text(verbatim:lesson)
                                    }
                                }
                                Text("Try asking").font(.headline)
                                Text(verbatim:item.prompt).textSelection(.enabled)
                            }.frame(maxWidth:.infinity,alignment:.leading)
                        }.id(item.id)
                        Divider()
                        if let download {
                            HStack {
                                Text(download.source).foregroundStyle(.secondary)
                                Button("Show files in Finder") {
                                    NSWorkspace.shared.open(URL(fileURLWithPath:download.folder,isDirectory:true))
                                }
                            }
                        } else {
                            Text(!ready ? "Finish the current operation before opening a project." :
                                 open == nil ? "Explore the model and save the full kit on this Mac without signing in." :
                                 "Create a separate project with the model and a read-only connection to its local files. Your current design stays unchanged.")
                                .font(.callout).foregroundStyle(.secondary)
                            HStack {
                                Button(open == nil ? "Download & explore" : "Open a local copy") {
                                    Task { await load(item) }
                                }.buttonStyle(.borderedProminent).disabled(busy || !ready)
                                    .accessibilityIdentifier("open-example-copy")
                                Text(ByteCountFormatter.string(fromByteCount:Int64(item.size),countStyle:.file))
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            } else {
                Spacer()
                if busy { Text("Looking for examples on GitHub…").foregroundStyle(.secondary) }
                Spacer()
            }
            Link("Outpace examples on GitHub ↗",destination:URL(string:"https://github.com/lrspeiser/outpace/tree/main/examples/gallery")!)
                .font(.callout)
        }.padding(20).frame(width:710,height:505).interactiveDismissDisabled(busy)
            .task { await reload() }
    }

    @MainActor private func reload() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        error = nil
        do {
            let data = try await DesktopWorkflowCommand.run(["action":"examples","operation":"list"])
            index = try JSONDecoder().decode(ExampleIndex.self,from:data)
            download = nil
            preview = nil
        } catch { self.error = error.localizedDescription }
    }

    @MainActor private func load(_ item: ExampleProject) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        error = nil
        do {
            let data = try await DesktopWorkflowCommand.run(["action":"examples",
                "operation":open == nil ? "download" : "open","id":item.id,"sha256":item.sha256])
            let copy = try JSONDecoder().decode(ExampleCopy.self,from:data)
            if let open {
                try open(item,copy)
                dismiss()
            } else {
                download = copy
                let scene = try ReviewScene(data:Data(contentsOf:URL(fileURLWithPath:copy.scene)))
                scene.setAssemblyColors(nil,muted:false)
                preview = scene
            }
        } catch { self.error = error.localizedDescription }
    }
}

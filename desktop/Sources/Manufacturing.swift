import SwiftUI
import CryptoKit
import UniformTypeIdentifiers

struct ManufacturingReceipt: Codable, Equatable {
    struct File: Codable, Equatable, Identifiable {
        let filename, sha256: String
        let bytes: Int
        var id: String { filename }
        var ext: String { (filename as NSString).pathExtension.lowercased() }
        var title: String {
            if filename.hasSuffix(".gcode.3mf") { return "Sliced 3MF" }
            if ext == "3mf" { return "Model 3MF" }
            if ext == "zip" { return "All files · ZIP" }
            if filename.contains("-bend-layout") { return "Bend layout · DXF" }
            if filename.hasPrefix("flat-") { return "Blank · " + ext.uppercased() }
            return ext.uppercased()
        }
    }
    let run, revision, folder, label, process, warning: String
    let part: String?
    let files: [File]
    struct Plate: Codable, Equatable {
        let printer, filament, bed, total_time: String
        let parts: [String]
        let grams: Double
    }
    var plate: Plate?
    var needsAttention: Bool?
    var isForm: Bool { process == "preform" && files.count == 1 && files.first?.ext == "form" }
    var formAction: String { needsAttention == false ? "Review & send…" : "Review issues…" }
    // Immutable UI context for a completed export. Older receipts can still
    // reopen by run, part and process alone. Never use these values to export.
    struct Setup: Codable, Equatable {
        var equipment: ShopMachine?
        var copies: [String] = []
        var material, finish, tolerances: String?
        var fitOnly: Bool?
    }
    var setup: Setup?
    static func timeLabel(_ time:Double) -> String {
        let date = Date(timeIntervalSince1970:time)
        return date.formatted(date:Calendar.current.isDateInToday(date) ? .omitted : .abbreviated,time:.standard)
    }
    var formats: String {
        files.filter { $0.ext != "zip" }.map { $0.ext.uppercased() }.joined(separator:" · ")
    }
    var summary: String {
        if isForm { return label + "\n" + warning + " Nothing sent." }
        if printFile?.filename.hasSuffix(".gcode.3mf") == true { return chatLabel }
        let action = plate == nil ? ManufacturingChooser.title(process) : "Sliced plate"
        return [label, action, formats].filter{!$0.isEmpty}.joined(separator:" · ")
    }
    func matches(_ item:ReviewItem) -> Bool {
        item.id == run && item.revision == revision && !item.iteration
    }
    func occurrences(in data:BuildGuideReport) -> [String] {
        guard run == data.run, revision == data.revision else { return [] }
        if let part {
            guard let row = data.modeled.first(where:{$0.id == part}) else { return [] }
            if let copy = setup?.copies.first, row.occurrences.contains(copy) { return [copy] }
            return Array(row.occurrences.prefix(1))
        }
        let keys = setup?.copies ?? plate?.parts ?? []
        guard Set(keys).isSubset(of:Set(data.modeled.flatMap(\.occurrences))) else { return [] }
        return keys
    }

    func checkedURL(_ file: File) throws -> URL {
        let base = AppPaths.workspace.resolvingSymlinksInPath().appendingPathComponent("desktop/manufacturing")
        let url = base.appendingPathComponent(folder).appendingPathComponent(file.filename)
        guard folder.range(of:#"^[0-9a-f]{32}$"#,options:.regularExpression) != nil,
              file.filename.range(of:#"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,185}$"#,options:.regularExpression) != nil,
              (isForm || ["3mf","stl","step","pdf","dxf","svg","csv","zip"].contains(file.ext)),
              url.resolvingSymlinksInPath().path == url.path,
              let data = try? Data(contentsOf:url,options:.mappedIfSafe), data.count == file.bytes,
              SHA256.hash(data:data).map({ String(format:"%02x",$0) }).joined() == file.sha256 else {
            throw ReviewError.invalid("File changed or unavailable. Generate it again from this CAD version.")
        }
        return url
    }

    var printFile: File? {
        isForm ? files.first : process == "print" ? files.first { $0.ext == "3mf" } : nil
    }
    var primary: File? { printFile ?? files.first { ["step","dxf","csv"].contains($0.ext) } ?? files.first }
    var chatLabel: String {
        if isForm { return summary }
        if printFile?.filename.hasSuffix(".gcode.3mf") == true { return label + "\nSliced 3MF · Review in Studio. Nothing sent." }
        guard let file = primary else { return label }
        let detail = plate != nil ? "Editable 3MF" : printFile == nil ? ManufacturingChooser.title(process) : "Unsliced 3MF"
        return file.filename + "\n" + label + " · " + detail
    }

    enum Action { case save, studio, preform, show, openWith }

    @MainActor var printerApp: PrinterApp? {
        if isForm { return PrinterApp.preform.url == nil ? nil : .preform }
        return printFile == nil ? nil : PrinterApp.preferred(sliced:plate != nil)
    }

    @MainActor static func studioURL() throws -> URL {
        guard let url=PrinterApp.bambu.url else {
            throw ReviewError.invalid("Bambu Studio isn’t installed. Save the 3MF to open in a slicer.")
        }
        return url
    }

    /// Only a checked export from this receipt can be handed to another app.
    @MainActor func use(_ file: File, action: Action) async throws -> URL? {
        guard files.contains(file) else { throw ReviewError.invalid("Unknown export.") }
        let url = try await Task.detached { try self.checkedURL(file) }.value
        switch action {
        case .show: NSWorkspace.shared.activateFileViewerSelecting([url])
        case .studio:
            guard !isForm, file == printFile else { throw ReviewError.invalid("Choose a 3MF print file.") }
            try await Self.openStudio(url)
        case .preform:
            guard file == printFile, plate == nil else { throw ReviewError.invalid("Use an unsliced 3MF for PreForm.") }
            if isForm {
                guard try await FormReview.present(self,file,url:url) else { return nil }
                let staged = try await Task.detached {
                    let bytes = try Data(contentsOf:url)
                    guard SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == file.sha256 else {
                        throw ReviewError.invalid("The print file changed. Prepare it again.")
                    }
                    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("Outpace-"+UUID().uuidString)
                    try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
                    let copy = folder.appendingPathComponent(file.filename)
                    try bytes.write(to:copy,options:.atomic)
                    return copy
                }.value
                try await PrinterApp.preform.open(staged)
            } else { try await PrinterApp.preform.open(url) }
        case .openWith:
            let panel = NSOpenPanel()
            panel.allowedContentTypes = [.applicationBundle]
            panel.directoryURL = URL(fileURLWithPath:"/Applications")
            panel.prompt = "Open with"
            panel.message = "Choose an app for " + file.filename
            guard panel.runModal() == .OK, let app = panel.url else {return nil}
            let verified = try await Task.detached { try self.checkedURL(file) }.value
            _ = try await NSWorkspace.shared.open([verified],withApplicationAt:app,configuration:.init())
        case .save:
            let panel = NSSavePanel()
            panel.nameFieldStringValue = file.filename
            panel.directoryURL = FileManager.default.urls(for:.downloadsDirectory,in:.userDomainMask).first
            panel.prompt = "Save"
            guard panel.runModal() == .OK, let dest = panel.url else {return nil}
            try await Task.detached {
                let bytes = try Data(contentsOf:self.checkedURL(file))
                guard SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == file.sha256 else {
                    throw ReviewError.invalid("The file changed. Generate it again.")
                }
                try bytes.write(to:dest,options:.atomic)
            }.value
            return dest
        }
        return nil
    }

    @MainActor static func openStudio(_ url:URL) async throws {
        try await PrinterApp.bambu.open(url)
    }
}

struct ManufacturingFiles: View {
    let receipt: ManufacturingReceipt
    @AppStorage(PrinterApp.preference) private var preferredPrinter = ""
    private var targetApp: PrinterApp? {
        if receipt.isForm { return receipt.printerApp }
        return PrinterApp.destination(preference:preferredPrinter,available:PrinterApp.allCases.filter{$0.url != nil},sliced:receipt.plate != nil)
    }
    @State private var error: String?
    @State private var saved: URL?
    @State private var checking = false

    private func use(_ file: ManufacturingReceipt.File, action: ManufacturingReceipt.Action) {
        checking = true
        error = nil
        Task { @MainActor in
            defer { checking = false }
            do {
                if let destination = try await receipt.use(file,action:action) { saved = destination }
            } catch { self.error = error.localizedDescription }
        }
    }

    @ViewBuilder private func printActions(_ file:ManufacturingReceipt.File) -> some View {
        if let app=targetApp {
            Button(receipt.isForm ? receipt.formAction : "Open in "+app.name) { use(file,action:app == .preform ? .preform : .studio) }.buttonStyle(.borderedProminent)
            Button(receipt.isForm ? "Save .form…" : "Save 3MF…") { use(file,action:.save) }
        } else {
            Button(receipt.isForm ? "Save .form…" : "Save 3MF…") { use(file,action:.save) }.buttonStyle(.borderedProminent)
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            Text(receipt.label + " · " + ManufacturingChooser.title(receipt.process))
                .font(.callout.bold()).fixedSize(horizontal:false,vertical:true)
            if let printFile = receipt.printFile {
                Text(printFile.filename).font(.callout).textSelection(.enabled)
                if targetApp == nil {
                    Text(receipt.isForm ? "Install PreForm to review this project." : receipt.plate != nil ? "Install Bambu Studio to review this plate." : "Choose a printer app in Settings → Equipment or save the 3MF.").font(.caption)
                        .fixedSize(horizontal:false,vertical:true)
                }
                ViewThatFits(in:.horizontal) {
                    HStack { printActions(printFile) }
                    VStack(alignment:.leading) { printActions(printFile) }
                }.controlSize(.small).disabled(checking)
            }
            ForEach(receipt.files.filter{$0.id != receipt.printFile?.id}) { file in
                HStack(spacing:9) {
                    MiniCanvas(model:nil,keys:[],symbol:file.ext == "zip" ? "archivebox" : "doc",
                               format:file.ext).frame(width:48,height:48)
                    VStack(alignment:.leading,spacing:3) {
                        Text(file.filename).font(.callout.weight(.medium))
                            .fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                        Text(ByteCountFormatter.string(fromByteCount:Int64(file.bytes),countStyle:.file))
                            .font(.caption).foregroundStyle(.secondary)
                    }.frame(maxWidth:.infinity,alignment:.leading)
                    if file.ext != "zip" {
                        Button {use(file,action:.openWith)} label:{Image(systemName:"arrow.up.right.square")}
                            .help("Open with…").accessibilityLabel("Open " + file.filename + " with…")
                    }
                    Button("Save…") {use(file,action:.save)}
                        .accessibilityLabel("Save " + file.filename)
                }.disabled(checking).controlSize(.small)
            }
            if let first=receipt.files.first {
                Button("Show in Finder",systemImage:"folder") {use(first,action:.show)}
                    .controlSize(.small).disabled(checking)
            }
            Text(receipt.warning).font(.caption).foregroundStyle(receipt.plate == nil ? Color.secondary : Color.orange).fixedSize(horizontal:false,vertical:true)
            if let saved { Button("Show " + saved.lastPathComponent) { NSWorkspace.shared.activateFileViewerSelecting([saved]) }.buttonStyle(.link) }
            if let error { Text(error).font(.caption).foregroundStyle(.orange) }
        }.padding(10).background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:9))
    }
}

struct ManufacturingChooser: View {
    let project: CADProjectKey
    let report: BuildGuideReport
    let selection: String?
    let step: BuildGuideReport.Step?
    let blocked: String?
    let saveExport: (ManufacturingReceipt, CADProjectKey) throws -> Void
    let adapt: (String) -> Void
    var lockSelection = false
    var sourcing = false
    var equipment: ShopMachine?
    var processChoice: String?
    var restored: ManufacturingReceipt?
    @State private var chosen: String?
    @State private var method: String?
    @State private var receipt: ManufacturingReceipt?
    @State private var failure: String?
    @State private var working = false
    @State private var task: Task<Void,Never>?
    @State private var details = false
    @State private var material = ""
    @State private var finish = ""
    @State private var tolerance = ""

    static let methods = [("print","3D print","3MF, STL, STEP"),("router","CNC router","STEP, flat DXF"),
                          ("mill","CNC mill","PDF, STEP"),("lathe","Lathe","PDF, STEP"),
                          ("laser","Laser cut","SVG, DXF"),("waterjet","Waterjet","DXF"),
                          ("sheet","Sheet metal","DXF, STEP, PDF"),("mold","Injection mold","STEP, PDF"),
                          ("supplier","Supplier packet","ZIP + BOM")]
    static func title(_ id:String) -> String { methods.first{$0.0 == id}?.1 ?? "Assembly BOM" }
    private var items: [BuildGuideReport.Item] {
        let rows = (step.map {report.stepItems($0)} ?? report.items).filter{$0.id.hasPrefix("part:")}
        if lockSelection {
            guard let selection else { return [] }
            return rows.filter { $0.occurrences.contains(selection) }
        }
        if step?.print_step == true {
            let make = Set(report.guide?.instructions.filter{$0.route=="make"}.flatMap(\.items) ?? [])
            return rows.filter{make.contains($0.id)}
        }
        return rows
    }
    private var selected: BuildGuideReport.Item? {
        if let chosen { return items.first{$0.id==chosen} }
        if let selection, let row = items.first(where:{$0.occurrences.contains(selection)}) { return row }
        return items.count == 1 ? items.first : nil
    }
    private func clear() {
        task?.cancel()
        task = nil
        working = false
        failure = nil
        receipt = nil
        method = nil
    }
    private func pick(_ id: String?) {
        clear()
        chosen = id
        material = ""
        finish = ""
        tolerance = ""
        details = false
    }
    private func generate(_ mode:String) {
        clear()
        method = mode
        var choice = ["process":mode]
        if mode != "bom" {
            guard let selected else { return }
            choice["part"] = selected.id
            for (key,value) in [("material",material),("finish",finish),("tolerances",tolerance)] {
                let clean = value.trimmingCharacters(in:.whitespacesAndNewlines)
                if !clean.isEmpty { choice[key] = clean }
            }
        }
        let named = equipment.flatMap { $0.process == mode ? $0 : nil }
        if mode == "router", named?.handoff == "step" { choice["handoff"]="step" }
        let copy = selected?.occurrences.first(where:{$0 == selection}) ?? selected?.occurrences.first
        let setup = ManufacturingReceipt.Setup(equipment:named, copies:mode == "bom" ? [] : [copy].compactMap{$0},
            material:choice["material"], finish:choice["finish"], tolerances:choice["tolerances"])
        working = true
        task = Task { @MainActor in
            defer { if !Task.isCancelled { working = false } }
            do {
                var result = try await GoalMCP().manufacture(project,run:report.run,choice:choice)
                try Task.checkCancellation()
                guard result.revision == report.revision else { throw ReviewError.invalid("Reload this version.") }
                result.setup = setup
                receipt = result
                try saveExport(result,project)
            } catch { if !Task.isCancelled { failure = error.localizedDescription } }
        }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:7) {
            HStack {
                Label(sourcing ? "Supplier files" : "Part files",systemImage:"cube").fontWeight(.semibold)
                Spacer()
                if step == nil && (!lockSelection || sourcing) {
                    Button("Assembly BOM ↓") { generate("bom") }.buttonStyle(.link).disabled(working)
                        .accessibilityIdentifier("make-bom")
                }
            }
            if !items.isEmpty {
                if !lockSelection {
                    Menu {
                        ForEach(items,id:\.id) { item in Button(item.label) { pick(item.id) } }
                    } label: { Text(selected?.label ?? "Pick in CAD or choose a part") }
                    .accessibilityIdentifier("make-part")
                }
                if let selected {
                    HStack {
                        if let process = processChoice ?? equipment?.process, !sourcing {
                            Button("Prepare " + Self.title(process) + " files") { generate(process) }
                                .buttonStyle(.borderedProminent).accessibilityIdentifier("make-machine-files")
                        } else if sourcing {
                            Button("Prepare quote files") { generate("supplier") }.buttonStyle(.borderedProminent)
                        } else {
                        Menu {
                            ForEach(Self.methods,id:\.0) { row in Button(row.1+"  ·  "+row.2) { generate(row.0) } }
                        } label: { Text(method.flatMap{$0=="bom" ? nil : Self.title($0)} ?? "Generate files for…") }
                        .accessibilityIdentifier("make-process")
                        }
                        Button { details.toggle() } label: { Image(systemName:"slider.horizontal.3") }
                            .help("Optional material, finish and tolerances")
                    }
                    if details {
                        TextField("Material",text:$material)
                        TextField("Finish",text:$finish)
                        TextField("Critical tolerances",text:$tolerance)
                        Text("Included with drawings and quote requests. CAD stays unchanged.").font(.caption)
                    }
                    if method == nil && step?.print_step == true {
                        Button("Get 3MF, STL & STEP") { generate("print") }
                            .buttonStyle(.borderedProminent).accessibilityIdentifier("make-print-files")
                    }
                    if let method, method != "bom", !working {
                        Button("Ask Agent to adapt for "+Self.title(method)) {
                            let specs = [material,finish,tolerance].filter{!$0.isEmpty}.joined(separator:" · ")
                            adapt("Review \(selected.id) for \(Self.title(method)). \(specs) Use manufacturing_review. Show the issues and compare the current part with an editable alternative for this process. Preserve the mating interfaces, check fit, and compare mass and estimated costs for 1, 100 and 100,000. State assumptions and unknowns. Leave the original intact.")
                        }.buttonStyle(.link).disabled(blocked != nil).help(blocked ?? "Request an editable alternative in CAD Chat")
                    }
                }
            }
            if working {
                HStack { ProgressView().controlSize(.small);Text("Generating files…");Button("Cancel"){clear()} }
            } else if let receipt {
                ManufacturingFiles(receipt:receipt).id(receipt.folder)
            } else if let failure {
                Text(failure).font(.caption).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true)
                if let method { Button("Try again") { generate(method) } }
            }
        }.onChange(of:selection) { _,_ in pick(nil) }
            .onChange(of:[material,finish,tolerance]) { _,_ in clear() }
            .onAppear {
                guard let prior = restored, prior.part == selected?.id, let setup = prior.setup else { return }
                material = setup.material ?? ""
                finish = setup.finish ?? ""
                tolerance = setup.tolerances ?? ""
                details = !material.isEmpty || !finish.isEmpty || !tolerance.isEmpty
            }
            // Navigation detaches the editor. Only an explicit cancel or change of inputs cancels the job.
    }
}

/// Scope exports to the exact run and occurrence, even for repeated components.
struct SelectedPartFiles: View {
    let project: CADProjectKey
    let run, selection: String
    let blocked: String?
    let saveExport: (ManufacturingReceipt, CADProjectKey) throws -> Void
    let adapt: (String) -> Void
    @State private var report: BuildGuideReport?
    @State private var error: String?

    var body: some View {
        VStack(alignment:.leading) {
            if let report {
                let matches = report.items.filter { $0.id.hasPrefix("part:") && $0.occurrences.contains(selection) }
                if matches.count == 1 {
                    ManufacturingChooser(project:project,report:report,selection:selection,step:nil,
                                         blocked:blocked,saveExport:saveExport,adapt:adapt,lockSelection:true)
                } else { Text("No unique manufacturing part matches this selection.") }
            } else if let error { Text(error).foregroundStyle(.orange) }
            else { ProgressView("Looking up part…") }
        }.frame(maxWidth:.infinity,alignment:.leading)
            .task(id:run) {
                do {
                    let value = try await GoalMCP().buildGuide(project, run:run)
                    try Task.checkCancellation()
                    guard value.run == run else { throw ReviewError.invalid("Reopen this CAD result.") }
                    report = value
                } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
            }
    }
}

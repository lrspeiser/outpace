import SwiftUI

/// A Mac-local handoff preference. An installed slicer is not a paired printer.
enum PrinterApp: String, CaseIterable {
    case bambu, preform

    static let preference = "outpace.preferredSlicer" + (ProcessInfo.processInfo.environment["MCCAD_OUT"].map { "." + $0 } ?? "")
    var name: String { self == .bambu ? "Bambu Studio" : "PreForm" }
    var brand: String { self == .bambu ? "Bambu Lab" : "Formlabs" }
    var identifier: String { self == .bambu ? "com.bambulab.bambu-studio" : "com.formlabs.PreForm" }
    var meshFile: String { self == .bambu ? "model.3mf" : "model.stl" }
    var download: URL {
        URL(string: self == .bambu ? "https://bambulab.com/en/download/studio" : "https://formlabs.com/software/preform/")!
    }
    var guide: URL {
        URL(string: self == .bambu ? "https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode" :
            "https://developer.formlabs.com/getting-started/install/")!
    }

    @MainActor var url: URL? {
        let standard = URL(fileURLWithPath:self == .bambu ? "/Applications/BambuStudio.app" : "/Applications/PreForm.app",isDirectory:true)
        if Bundle(url:standard)?.bundleIdentifier == identifier { return standard }
        guard let candidate = NSWorkspace.shared.urlForApplication(withBundleIdentifier:identifier),
              Bundle(url:candidate)?.bundleIdentifier == identifier else { return nil }
        return candidate
    }

    static func destination(preference:String, available:[Self], sliced:Bool) -> Self? {
        // A sliced Bambu plate must retain its printer-specific setup.
        if sliced { return available.contains(.bambu) ? .bambu : nil }
        if let selected=Self(rawValue:preference) { return available.contains(selected) ? selected : nil }
        return available.first
    }

    @MainActor static func preferred(sliced:Bool = false) -> Self? {
        destination(preference:UserDefaults.standard.string(forKey:preference) ?? "",
                    available:allCases.filter { $0.url != nil },sliced:sliced)
    }

    @MainActor func open(_ file:URL? = nil) async throws {
        guard let app=url else { throw ReviewError.invalid("Install " + name + " or choose another app in Settings → Equipment.") }
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        if let file {
            guard file.isFileURL, file.pathExtension.lowercased()=="3mf" ||
                  (self == .preform && ["stl","form"].contains(file.pathExtension.lowercased())) else {
                throw ReviewError.invalid("Choose a compatible model file.")
            }
            config.createsNewApplicationInstance = true
            if self == .preform {
                // PreForm can drop the initial open-document event during job setup.
                config.arguments = [file.path]
                _ = try await NSWorkspace.shared.openApplication(at:app,configuration:config)
            } else {
                _ = try await NSWorkspace.shared.open([file],withApplicationAt:app,configuration:config)
            }
        } else {
            _ = try await NSWorkspace.shared.openApplication(at:app,configuration:config)
        }
    }

    // Give the slicer a disposable copy so saving there cannot replace a signed checkpoint.
    func stageModel(_ item:ReviewItem) throws -> URL {
        let data=try item.checkedFile(item.folder.appendingPathComponent(meshFile))
        let folder=FileManager.default.temporaryDirectory.appendingPathComponent("Outpace-"+UUID().uuidString,isDirectory:true)
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        let file=folder.appendingPathComponent(meshFile)
        try data.write(to:file,options:.atomic)
        return file
    }
}

struct PrinterCheck: Decodable {
    let vendor:String
    let saved, checked, ready:Bool
    let label, sample, detail, connection:String?
}

struct PrinterSetup: View {
    @AppStorage(PrinterApp.preference) private var preference = ""
    @State private var selected:PrinterApp?
    @State private var saved:[String:PrinterCheck] = [:]
    @State private var result:PrinterCheck?
    @State private var installed:[PrinterApp] = []
    @State private var server = false
    @State private var failure:String?
    @State private var busy:String?

    private func refresh() {
        installed=PrinterApp.allCases.filter { $0.url != nil }
        server = [URL(fileURLWithPath:"/Applications"), FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")].contains {
            Bundle(url:$0.appendingPathComponent("PreFormServer.app"))?.bundleIdentifier == "com.formlabs.PreFormServer"
        }
    }
    private func run(_ app:PrinterApp,_ action:String) {
        guard busy == nil else {return}
        busy=action
        failure=nil
        result=nil
        Task { @MainActor in
            defer { busy=nil }
            do {
                let outcome=try await GoalMCP().printerSetup(app,action:action)
                if action == "forget" {
                    saved[app.rawValue]=nil
                    if preference == app.rawValue {preference=""}
                    return
                }
                if action == "connect", outcome.ready {
                    preference=app.rawValue
                    saved[app.rawValue]=outcome
                    NotificationCenter.default.post(name:ShopInventory.changed,object:nil)
                }
                result=outcome
            } catch { failure=error.localizedDescription }
        }
    }
    @ViewBuilder private func setup(_ app:PrinterApp) -> some View {
        let record=saved[app.rawValue]
        let bambu=app == .bambu
        let available=installed.contains(app) && (bambu || server)
        HStack {
            Label(app.brand,systemImage:"printer").font(.headline)
            Spacer()
            if installed.contains(app) {
                Button("Open "+app.name) {
                    Task { @MainActor in
                        do { try await app.open(); failure=nil }
                        catch { failure=error.localizedDescription; refresh() }
                    }
                }
            } else { Link("Get "+app.name,destination:app.download) }
        }
        if !installed.contains(app) {
            Text("Install "+app.name+" in Applications, then come back here. You can also save a model without connecting.")
        } else if !available {
            Text("PreForm opens your files. Add PreForm Server so Outpace can check the resin, build supports and estimate time. Put PreFormServer.app in Applications.")
            Link("Get PreForm Server",destination:URL(string:"https://developer.formlabs.com/guides/headless-preform-server/")!)
        } else {
            if result?.ready != true {
                Text(bambu ? "1. In Studio, choose your stock printer, nozzle, plate, filament and process. Save your settings.\n2. In Device, sign in and select your printer. You can slice offline. Studio handles delivery."
                           : "1. Turn on your printer and connect over USB or the same network. Select it in PreForm.\n2. Check that the installed tank and cartridge match.")
                if let label=record?.label { Text("Last saved · "+label).foregroundStyle(.secondary) }
            }
            if let busy {
                HStack {
                    ProgressView().controlSize(.small)
                    Text(busy == "connect" ? "Checking setup and preparing a small sample locally…" : "Checking setup…")
                }
            } else if let check=result {
                if let label=check.label {
                    Label(label,systemImage:"checkmark.circle.fill").foregroundStyle(OutpacePalette.teal).fontWeight(.medium)
                }
                if let sample=check.sample, !sample.isEmpty { Text(sample) }
                if let detail=check.detail { Text(detail).foregroundStyle(check.ready ? Color.secondary : Color.orange) }
            }
            if result?.ready == true, result?.sample?.isEmpty == false {
                Text(bambu ? "In chat, ask “Print it on my Bambu.”" : "In chat, ask “Print it on my Formlabs.”").bold()
            } else {
                Text("Saving tests a sample and sets the default for “Print it”. Nothing is sent.").font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                if result?.ready == true && result?.sample?.isEmpty == false {
                    Button("Done") {selected=nil;result=nil}.buttonStyle(.borderedProminent)
                } else if result?.ready == true {
                    Button("Test & save") { run(app,"connect") }.buttonStyle(.borderedProminent)
                } else {
                    Button(bambu ? "Check Studio settings" : "Find printer") {run(app,"check")}.buttonStyle(.borderedProminent)
                }
                Spacer()
                if record != nil { Button("Forget setup") { run(app,"forget") }.help("Clears this Mac’s Outpace preference. Your vendor account is unchanged.") }
            }.disabled(busy != nil)
        }
        if let failure { Text(failure).foregroundStyle(.orange) }
    }
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("Connect your printer").font(.title2.bold())
                Spacer()
                if selected != nil { Button("All printers") {selected=nil;result=nil;failure=nil}.disabled(busy != nil) }
            }
            if let selected { setup(selected) }
            else {
                Text("Choose how to prepare a print. You review every job before sending.")
                ForEach(PrinterApp.allCases,id:\.rawValue) { app in
                    Button { selected=app;refresh() } label: {
                        HStack {
                            Image(systemName:"printer").foregroundStyle(OutpacePalette.teal)
                            VStack(alignment:.leading,spacing:4) {
                                Text(app.brand+" · "+app.name).fontWeight(.medium)
                                Text(saved[app.rawValue].flatMap{$0.label}.map{"Saved · "+$0} ??
                                    (app == .bambu ? "Prepare a 3MF and send from Studio" : "Check resin and prepare a supported FORM file"))
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Image(systemName:"chevron.right")
                        }.padding(12).background(.quaternary,in:RoundedRectangle(cornerRadius:10))
                    }.buttonStyle(.plain).accessibilityIdentifier("connect-"+app.rawValue)
                }
                Picker("Default for “Print it”",selection:$preference) {
                    Text("Automatic").tag("")
                    ForEach(PrinterApp.allCases,id:\.rawValue) { app in Text(app.name).tag(app.rawValue) }
                }
                DisclosureGroup("Advanced · developer tools") {
                    VStack(alignment:.leading,spacing:5) {
                        Text("For custom integrations. Normal file preparation needs no change to printer security.")
                        Link("Formlabs developer kit",destination:PrinterApp.preform.guide)
                        Link("Bambu Lab developer mode",destination:PrinterApp.bambu.guide)
                    }.font(.caption).frame(maxWidth:.infinity,alignment:.leading)
                }
            }
        }.fixedSize(horizontal:false,vertical:true)
        .task {
            refresh()
            for app in PrinterApp.allCases {
                if let record=try? await GoalMCP().printerSetup(app,action:"status"),record.saved,saved[app.rawValue]==nil {
                    saved[app.rawValue]=record
                }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)) { _ in refresh() }
        .interactiveDismissDisabled(busy != nil)
    }
}

struct EquipmentSettings:View {
    @State private var editing=false
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            PrinterSetup()
            Divider()
            HStack {
                Text("Add other machines or import a team workshop from GitHub.").foregroundStyle(.secondary)
                Spacer()
                Button("My equipment…") { editing=true }
            }
        }.padding(24).frame(width:562)
         .sheet(isPresented:$editing) { EquipmentReview(suggestions:[],saved:{ _ in }) }
    }
}

import SwiftUI

/// A Mac-local handoff preference. An installed slicer is not a paired printer.
enum PrinterApp: String, CaseIterable {
    case bambu, preform

    static let preference = "outpace.preferredSlicer"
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

struct PrinterSetup:View {
    @AppStorage(PrinterApp.preference) private var preference = ""
    @State private var installed:[PrinterApp] = []
    @State private var server = false
    @State private var error:String?
    private func refresh() {
        installed=PrinterApp.allCases.filter { $0.url != nil }
        server = [URL(fileURLWithPath:"/Applications"), FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")].contains {
            Bundle(url:$0.appendingPathComponent("PreFormServer.app"))?.bundleIdentifier == "com.formlabs.PreFormServer"
        }
    }
    private func row(_ app:PrinterApp) -> some View {
        HStack {
            VStack(alignment:.leading,spacing:4) {
                Text(app.brand+" · "+app.name).fontWeight(.medium)
                Text(installed.contains(app) ? "App installed on this Mac" : "Install the app to open your model here.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if installed.contains(app) {
                Button("Open "+app.name) {
                    Task { @MainActor in
                        do { try await app.open();error=nil }
                        catch { self.error=error.localizedDescription;refresh() }
                    }
                }
            } else { Link("Get "+app.name,destination:app.download) }
        }.padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:9))
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12) {
            Text("Print from Outpace").font(.title2.bold())
            Text("Open your model in a printer app. Choose the printer there, check the material and supports, then send the job yourself.")
                .fixedSize(horizontal:false,vertical:true)
            ForEach(PrinterApp.allCases,id:\.rawValue) { app in row(app) }
            if installed.contains(.preform) {
                if server {
                    Text("In chat, say “Print it on my Formlabs.” Outpace checks the connected printer’s resin and prepares supports. Review and send in PreForm.")
                        .font(.callout).fixedSize(horizontal:false,vertical:true)
                } else {
                    Link("Get PreForm Server for automatic supports",destination:URL(string:"https://developer.formlabs.com/guides/headless-preform-server/")!)
                    Text("Place PreFormServer.app in Applications, then ask chat to print on your Formlabs.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Picker("Open models in",selection:$preference) {
                Text("Automatic").tag("")
                ForEach(PrinterApp.allCases,id:\.rawValue) { app in Text(app.name).tag(app.rawValue) }
            }.accessibilityIdentifier("preferred-printer-app")
            if let app=PrinterApp.destination(preference:preference,available:installed,sliced:false) {
                Text("Mesh previews open in "+app.name+" as "+(app == .bambu ? "3MF" : "STL")+". Sliced Bambu plates stay in Bambu Studio.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            } else {
                Text("Save a file until your printer app is installed, or choose another app.").font(.caption)
            }
            DisclosureGroup("Advanced · automate printer workflows") {
                VStack(alignment:.leading,spacing:7) {
                    Text("For custom integrations only. You can open files without installing a developer kit or changing printer security settings.")
                        .fixedSize(horizontal:false,vertical:true)
                    Link("Formlabs · install the PreForm developer kit",destination:PrinterApp.preform.guide)
                    Link("Bambu Lab · developer mode guide",destination:PrinterApp.bambu.guide)
                }.font(.callout).frame(maxWidth:.infinity,alignment:.leading).padding(.top,4)
            }
            if let error { Text(error).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true) }
        }.onAppear { refresh() }
         .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)) { _ in refresh() }
    }
}

struct EquipmentSettings:View {
    @State private var editing=false
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            PrinterSetup()
            Divider()
            HStack {
                Text("Save bed sizes and other machines for Make.").foregroundStyle(.secondary)
                Spacer()
                Button("My equipment…") { editing=true }
            }
        }.padding(24).frame(width:562)
         .sheet(isPresented:$editing) { EquipmentReview(suggestions:[],saved:{ _ in }) }
    }
}

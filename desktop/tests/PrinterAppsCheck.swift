import AppKit
import Foundation

/// Run with desktop/verify-printer-apps.sh [path/to/mesh-checkpoint].
/// Inspect the handoff without launching a slicer or contacting a printer.
@main enum PrinterAppsCheck {
    @MainActor static func main() throws {
        let both = PrinterApp.allCases
        precondition(PrinterApp.destination(preference:"",available:[],sliced:false) == nil)
        precondition(PrinterApp.destination(preference:"",available:both,sliced:false) == .bambu)
        precondition(PrinterApp.destination(preference:"preform",available:both,sliced:false) == .preform)
        precondition(PrinterApp.destination(preference:"",available:[.preform],sliced:false) == .preform)
        precondition(PrinterApp.destination(preference:"preform",available:[.bambu],sliced:false) == nil)
        precondition(PrinterApp.destination(preference:"preform",available:both,sliced:true) == .bambu)
        precondition(PrinterApp.destination(preference:"preform",available:[.preform],sliced:true) == nil)
        precondition(PrinterApp.preform.guide.host=="developer.formlabs.com")
        precondition(PrinterApp.bambu.guide.host=="wiki.bambulab.com")
        precondition(PrinterApp.bambu.meshFile=="model.3mf" && PrinterApp.preform.meshFile=="model.stl")
        let draft = ManufacturingReceipt(run:"run",revision:"rev",folder:"x",label:"Form Studio 1",
            process:"preform",warning:"Review the supports.",part:nil,
            files:[.init(filename:"Supported-model.form",sha256:"",bytes:3)],needsAttention:true)
        precondition(draft.isForm && draft.primary?.ext == "form" && draft.formAction == "Fix in PreForm")
        precondition(draft.printerApp != .bambu && draft.summary.contains("Nothing sent"))
        var checked = draft
        checked.needsAttention = false
        precondition(checked.formAction == "Review in PreForm")
        let encoded = try JSONEncoder().encode(CADChatMessage.export(checked,from:"design"))
        let decoded = try JSONDecoder().decode(CADChatMessage.self,from:encoded)
        precondition(decoded.postedFrom == "design" && decoded.manufacturing == checked)
        for app in both {
            if let url=app.url {
                let info=Bundle(url:url)!
                precondition(info.bundleIdentifier==app.identifier)
                let types=(info.infoDictionary?["CFBundleDocumentTypes"] as? [[String:Any]]) ?? []
                let formats=types.flatMap { $0["CFBundleTypeExtensions"] as? [String] ?? [] }.map{$0.lowercased()}
                precondition(formats.contains("3mf"))
                if app == .preform { precondition(formats.contains("stl")) }
                print("Found",app.name,formats.filter { ["3mf","stl"].contains($0) })
            }
        }
        if let path=CommandLine.arguments.dropFirst().first {
            let folder=URL(fileURLWithPath:path,isDirectory:true)
            guard let item=ReviewItem.load(folder:folder,sample:false) else { fatalError("No mesh checkpoint") }
            for app in both {
                let url=try app.stageModel(item)
                defer { try? FileManager.default.removeItem(at:url.deletingLastPathComponent()) }
                let original=folder.appendingPathComponent(app.meshFile)
                let data=try Data(contentsOf:original)
                let staged=try Data(contentsOf:url)
                precondition(staged==data && url != original)
                try Data([1]).write(to:url,options:.atomic)
                let manifest=json(folder.appendingPathComponent("manifest.json"))
                precondition((try? ReviewItem.checkedFile(url,manifest:manifest)) == nil)
                let unchanged=try Data(contentsOf:original)
                precondition(data==unchanged)
                print("Checked",app.name,app.meshFile,data.count,"bytes. Modified copy rejected.")
            }
        }
        print("Printer app checks passed. No print submitted.")
    }
}

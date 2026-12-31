import SwiftUI
import UniformTypeIdentifiers
import WebKit

private enum STEPChooser:EnvironmentKey {
    static let defaultValue:@MainActor () -> URL? = {
        let panel=NSOpenPanel()
        panel.allowedContentTypes=["step","stp"].compactMap{UTType(filenameExtension:$0)}
        panel.allowsMultipleSelection=false
        return panel.runModal() == .OK ? panel.url:nil
    }
}

extension EnvironmentValues {
    var chooseCADStep:@MainActor () -> URL? {
        get {self[STEPChooser.self]}
        set {self[STEPChooser.self]=newValue}
    }
}

struct CADAccountRow: View {
    @State private var request:CADExchangeRequest?
    @AppStorage(CADSite.preference) private var choice=""
    var body:some View {
        HStack {
            Label("CAD account",systemImage:"cube.transparent").font(.headline)
            Text(choice.isEmpty ? "Optional · Sign in now or later from chat." :
                "Preferred · " + choice + " · STEP exchange").foregroundStyle(.secondary)
            Spacer()
            Button(choice.isEmpty ? "Connect CAD…" : "Manage CAD…") {request = .init(kind:.account)}
                .accessibilityIdentifier("connect-cad")
        }.sheet(item:$request) { CADExchangeView(request:$0) }
    }
}

struct CADExportSource {
    let label:String
    let load:() throws -> URL
    func prepare(in folder:URL) throws -> CADTransfer {
        let original=try load()
        let file=try CADTransfer.pin(original)
        let target=folder.appendingPathComponent("Outpace-"+file.digest.prefix(10)+".step")
        try FileManager.default.copyItem(at:original,to:target)
        let copy=try CADTransfer.pin(target)
        guard copy.digest==file.digest else {throw ReviewError.invalid("The design changed. Try exporting again.")}
        return copy
    }
}

struct CADExchangeView:View {
    let request:CADExchangeRequest
    var project:String?
    var source:CADExportSource?
    var add:((CADTransfer,CADSite,Bool) async throws -> Void)?
    var separate:((URL)->Void)?
    var receipt:((String)throws -> Void)?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.chooseCADStep) private var pickSTEP
    @StateObject private var browser=CADBrowser()
    @State private var selection:CADSite?
    @State private var outgoing:CADTransfer?
    @State private var temp:URL?
    @State private var saving=false
    @State private var status=""
    @State private var warning=""
    @State private var showForget=false
    private var site:CADSite {selection ?? request.site}
    private var target:URL? { site==request.site ? request.link ?? site.home : site.home }
    private var account:Bool {request.kind == .account}
    private var give:Bool {request.kind == .give}
    private var title:String {account ? "Connect CAD" : give ? "Export a STEP copy" : "Import a STEP copy"}
    private var name:String {project ?? "a separate assembly"}
    private var instruction:String {
        if account {
            if site.access == .browser {return "Sign in using your usual browser. Download a STEP there or export it from Fusion. In project chat choose + → Import STEP from CAD. Outpace remembers this preference only."}
            return site == .files ? site.instruction :
                "Sign in on the provider’s site. Outpace remembers this browser session on this Mac. You choose each file from project chat."
        }
        if give {
            if site.access == .browser {return "Save a copy, then upload it to your hub in your browser. Confirm the destination in Autodesk."}
            return site == .files ? "Save this STEP, then import it into your CAD program." :
                "Open the destination and use its Import or Upload button. You’ll approve the file before the site receives it."
        }
        return site.instruction
    }
    var body:some View {
        let available=NSScreen.main?.visibleFrame ?? CGRect(x:0,y:0,width:1024,height:760)
        VStack(alignment:.leading,spacing:15) {
            HStack {
                Text(title).font(.title2.bold())
                Spacer()
                if browser.page != nil {
                    Button("Back to choices") {browser.close()}
                }
                Button(browser.delivered ? "Done" : "Close"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            if let file=browser.incoming {
                review(file)
            } else if give && outgoing==nil {
                if saving {ProgressView("Preparing a verified copy…")}
                else if warning.isEmpty { Text("Open a saved CAD version with a STEP file, then choose Export STEP again.") }
            } else {
                if let web=browser.page {
                    HStack {
                        Button {web.goBack()} label:{Image(systemName:"chevron.backward")}.help("Previous page")
                        Text(browser.host).font(.headline).textSelection(.enabled)
                        if browser.busy {ProgressView().controlSize(.small)}
                        Spacer()
                        if account {remember}
                        if !give && !account {choose}
                        if give,let file=outgoing {save(file)}
                        fallback
                    }
                    Text(browser.delivered ? "File shared with the site. Finish the import there and verify the new document." : instruction)
                        .fixedSize(horizontal:false,vertical:true)
                    CADWebPage(web:web).id(ObjectIdentifier(web)).clipShape(RoundedRectangle(cornerRadius:8))
                } else {
                    choices
                }
            }
            if !warning.isEmpty || !browser.problem.isEmpty {
                Text(warning.isEmpty ? browser.problem : warning).foregroundStyle(.orange).textSelection(.enabled)
            }
            if !status.isEmpty { Text(status).foregroundStyle(OutpacePalette.teal) }
        }
        .padding(22).frame(width:min(available.width-60,browser.page==nil || browser.incoming != nil ? 630:1080))
        .frame(height:browser.page==nil || browser.incoming != nil ? nil : min(available.height-120,760))
        .background(OutpacePalette.surface)
        .preferredColorScheme(.dark).tint(OutpacePalette.teal)
        .disabled(saving).interactiveDismissDisabled(saving)
        .task { if give,let source {prepare(source)} }
        .onDisappear {
            browser.close()
            if let temp {try? FileManager.default.removeItem(at:temp)}
        }
        .alert("Share this STEP with " + browser.pendingHost + "?",isPresented:Binding(
            get:{!browser.pendingHost.isEmpty},set:{_ in})) {
                Button("Cancel",role:.cancel){browser.answer(false)}
                Button("Share STEP"){
                    let host=browser.pendingHost
                    browser.answer(true)
                    if browser.delivered,let file=outgoing {
                        do {try receipt?("Provided \(file.url.lastPathComponent) to \(host). Finish importing it on the site.")}
                        catch {warning=error.localizedDescription}
                    }
                }
        } message:{
            Text("\(source?.label ?? "") · \(outgoing?.details ?? "")\nThe site can read this copy immediately. Check the destination on the site.")
        }
        .alert("Forget this CAD session?",isPresented:$showForget){
            Button("Cancel",role:.cancel){}
            Button("Forget",role:.destructive){
                Task {
                    do {
                        try await site.forget()
                        status="Cleared this CAD session. Project copies are unchanged."
                    } catch {warning="Close other CAD windows and try again."}
                }
            }
        }
    }
    @ViewBuilder private var choices:some View {
        Picker("CAD program",selection:Binding(get:{site},set:{
            selection=$0;status="";warning="";browser.close()
        })){
            ForEach(CADSite.allCases){Text($0.rawValue).tag($0)}
        }.pickerStyle(.segmented).labelsHidden()
        if let file=outgoing {
            Label(source?.label ?? name,systemImage:"cube").font(.headline)
            Text(file.url.lastPathComponent+" · "+file.details).textSelection(.enabled)
        } else if !account {
            Label("Destination · "+name,systemImage:"folder").font(.headline)
        }
        Text(instruction).fixedSize(horizontal:false,vertical:true)
        if let url=target {
            Text("Opens \(url.host ?? site.rawValue) · Your AI can’t read this browser session.")
                .font(.callout).foregroundStyle(.secondary)
        }
        HStack {
            if site.access == .browser {
                Button("Open Fusion in browser"){if let target {NSWorkspace.shared.open(target)}}
                    .buttonStyle(.borderedProminent)
            } else if site.access == .session {
                Button(account ? "Sign in to "+site.rawValue : "Open "+site.rawValue){
                    warning="";status=""
                    browser.open(site,link:target,kind:request.kind)
                    browser.upload=outgoing
                }.buttonStyle(.borderedProminent).accessibilityIdentifier("open-cad-site")
            }
            if let file=outgoing {save(file)}
            else if !account {choose}
            else if site.access != .session {remember}
            Spacer()
            if account && site.profile != nil {
                Button("Forget session…"){showForget=true}
            }
        }
        if site.access == .session {
            Divider()
            Text(account ? "If your sign-in needs a separate browser, export a STEP there and choose it in chat. Browser sessions stay separate." :
                "If sign-in or transfers are blocked, use your browser and move the STEP file manually.")
                .font(.callout).foregroundStyle(.secondary)
            fallback
        }
    }
    private var fallback:some View {
        Button("Open in browser"){ if let target { NSWorkspace.shared.open(target) } }
    }
    private var remember:some View {
        Button("Use "+site.rawValue){
            UserDefaults.standard.set(site.rawValue,forKey:CADSite.preference)
            do {
                try receipt?("Preferred CAD program on this Mac · "+site.rawValue+". Use + in chat to import or export a STEP.")
                dismiss()
            } catch {warning=error.localizedDescription}
        }.buttonStyle(.borderedProminent).help("Set your preferred CAD program. Sign-in can expire.")
    }
    private var choose:some View {
        Button("Choose STEP…"){
            if let file=pickSTEP() {
                browser.close()
                selection = .files
                warning=""
                browser.receive(file)
            }
        }.accessibilityIdentifier("choose-cad-step")
    }
    @ViewBuilder private func review(_ file:CADTransfer) -> some View {
        Label(file.url.lastPathComponent,systemImage:"cube").font(.headline).textSelection(.enabled)
        Text(site.rawValue+" · "+file.details).foregroundStyle(.secondary)
        if add != nil && file.bytes<=32*1024*1024 {
            Text("Add to \(name)? Chats and MCP on this branch can read this file on this Mac. Your AI may process its geometry. The original stays unchanged.")
            Text("This is a snapshot. Reimport to get later edits. STEP carries shape, without the native feature history.").font(.callout).foregroundStyle(.secondary)
            if request.draft != nil {
                Text("Ask Outpace to inspect the parts and address your message").font(.headline)
                Text(request.question).lineLimit(3).foregroundStyle(.secondary).textSelection(.enabled)
            }
            HStack {
                if request.draft != nil { addButton(file,ask:true).buttonStyle(.borderedProminent) }
                addButton(file,ask:false)
            }
        } else if file.bytes>32*1024*1024 {
            Text("Chat sources are limited to 32 MiB. Open this file separately to inspect it.")
        }
        HStack {
            if let separate {
                Button("Open as separate assembly"){
                    do {
                        guard try CADTransfer.pin(file.url).digest==file.digest else {throw ReviewError.invalid("The file changed. Choose it again.")}
                        separate(file.url)
                        dismiss()
                    } catch {warning=error.localizedDescription}
                }
            }
            Spacer()
            Button("Choose another file"){warning="";browser.close()}
        }
    }
    private func addButton(_ file:CADTransfer,ask:Bool)->some View {
        Button(ask ? "Add and ask Outpace" : "Add to project"){
            saving=true
            Task {
                defer {saving=false}
                do {try await add?(file,site,ask);dismiss()}
                catch {warning=error.localizedDescription}
            }
        }.accessibilityIdentifier(ask ? "ask-cad-step":"add-cad-step")
    }
    private func prepare(_ source:CADExportSource){
        saving=true
        defer {saving=false}
        do {
            let dir=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
            temp=dir
            outgoing=try source.prepare(in:dir)
        } catch {warning=error.localizedDescription}
    }
    private func save(_ file:CADTransfer)->some View {
        Button("Save a copy…"){
            let panel=NSSavePanel()
            panel.nameFieldStringValue=file.url.lastPathComponent
            if panel.runModal() == .OK,let url=panel.url {
                do {
                    try Data(contentsOf:file.url).write(to:url,options:.atomic)
                    try receipt?("Saved a STEP copy · "+url.lastPathComponent+". Import it in your CAD program.")
                    dismiss()
                } catch {warning=error.localizedDescription}
            }
        }
    }
}

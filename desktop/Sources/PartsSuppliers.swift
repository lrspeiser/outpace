import SwiftUI

struct SupplierPreferences:Codable {
    enum Store:String, CaseIterable, Identifiable {
        case adafruit, rev, andymark, gobilda, wcp, mcmaster
        var id:String {rawValue}
        var title:String {
            switch self {
            case .adafruit:"Adafruit"
            case .rev:"REV Robotics"
            case .andymark:"AndyMark"
            case .gobilda:"goBILDA"
            case .wcp:"WestCoast Products"
            case .mcmaster:"McMaster-Carr"
            }
        }
        var detail:String {
            switch self {
            case .adafruit:"Electronics · published volume discounts"
            case .rev:"Electronics and hardware · REV part numbers"
            case .andymark:"Sheet stock in the Outpace catalog"
            case .gobilda:"Fastener packs in the Outpace catalog"
            case .wcp:"Robotics · exact product variants"
            case .mcmaster:"Requires a configured API certificate, token and currency"
            }
        }
        var example:String {
            switch self {
            case .adafruit:"1893"
            case .rev:"REV-11-1850"
            case .andymark:"am-0980"
            case .gobilda:"2800-0004-0010"
            case .wcp:"WCP-1315"
            case .mcmaster:"91290A115"
            }
        }
    }
    struct Shop:Identifiable {
        let id,name,detail,url:String
    }
    static let shops=[
        Shop(id:"xometry",name:"Xometry",detail:"Machining, printing and custom fabrication",url:"https://www.xometry.com/how-xometry-works/request-a-quote/"),
        Shop(id:"sendcutsend",name:"SendCutSend",detail:"Sheet cutting and bending",url:"https://sendcutsend.com/")
    ]
    var enabled=Set(Store.allCases.filter{$0 != .mcmaster}.map(\.rawValue)+shops.map(\.id))
    var stores:[Store] { Store.allCases.filter{enabled.contains($0.id)} }

    static var folder:URL { AppPaths.workspace.appendingPathComponent("desktop") }
    static var path:URL {folder.appendingPathComponent("supplier-preferences.json")}
    static func load()->Self {
        guard FileManager.default.fileExists(atPath:path.path) else{return Self()}
        return (try? JSONDecoder().decode(Self.self,from:Data(contentsOf:path))) ?? Self(enabled:[])
    }
    func save() throws {try Self.write(self,to:Self.path)}
    private static func write<T:Encodable>(_ value:T,to file:URL) throws {
        try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
        try JSONEncoder().encode(value).write(to:file,options:.atomic)
    }

    struct Listing:Codable {
        let vendor,sku:String
    }
    static func file(_ run:String) throws ->URL {
        guard run.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil else { throw ReviewError.invalid("No CAD version selected.") }
        return folder.appendingPathComponent("supplier-links").appendingPathComponent(run+".json")
    }
    static func links(_ run:String) throws ->[String:Listing] {
        let url=try file(run)
        if !FileManager.default.fileExists(atPath:url.path){return [:]}
        return try JSONDecoder().decode([String:Listing].self,from:Data(contentsOf:url))
    }
    static func update(_ listing:Listing?,run:String,id:String)throws {
        var map=try links(run)
        map[id]=listing
        try write(map,to:file(run))
    }
}

struct SupplierPicker:View {
    @Binding var selection:SupplierPreferences
    let apply:()->Void
    @State private var draft=SupplierPreferences.load()
    @State private var problem:String?
    @Environment(\.dismiss) private var dismiss
    var body:some View {
        VStack(alignment:.leading,spacing:9) {
            Text("Suppliers on this Mac").font(.headline)
            Text("When you open CAD, Outpace checks matching part numbers at their assigned stores. Only product IDs or public catalog paths go to the stores. Prices can change at checkout.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ForEach(SupplierPreferences.Store.allCases){ store in
                option(store.id,store.title,store.detail)
            }
            Divider()
            Text("Custom quotes").font(.headline)
            Text("Open a quote site and choose the files to share. Outpace never uploads CAD automatically.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ForEach(SupplierPreferences.shops){shop in option(shop.id,shop.name,shop.detail)}
            if let problem { Text(problem).foregroundStyle(.orange) }
            HStack {
                Button("Use defaults"){draft=SupplierPreferences()}
                Spacer()
                Button("Cancel"){dismiss()}
                Button("Save & refresh"){
                    do {try draft.save(); selection=draft; dismiss();apply()}
                    catch {problem=error.localizedDescription}
                }.keyboardShortcut(.defaultAction)
            }
        }.frame(width:405).padding(17)
    }
    private func option(_ key:String,_ name:String,_ help:String)->some View {
        Toggle(isOn:Binding(get:{draft.enabled.contains(key)},set:{
            if $0 {draft.enabled.insert(key)} else {draft.enabled.remove(key)}
        })){
            VStack(alignment:.leading,spacing:1) {
                Text(name)
                Text(help).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

struct LinkListing:View {
    let preferences:SupplierPreferences
    let run:String
    let line:PartsLine
    let refresh:()->Void
    @Environment(\.dismiss) private var dismiss
    @State private var store=SupplierPreferences.Store.adafruit
    @State private var sku=""
    @State private var linked=false
    @State private var problem:String?
    var body:some View {
        VStack(alignment:.leading,spacing:9) {
            Text("Compare a listing for "+line.name).font(.headline)
            if preferences.stores.isEmpty {Text("Enable a store in Suppliers first.")}
            else {
                Picker("Store",selection:$store){
                    ForEach(preferences.stores){s in Text(s.title).tag(s)}
                }
                Text(store.detail).font(.caption)
                TextField("Supplier part number, e.g. "+store.example,text:$sku)
                Text("Checks this listing for the current CAD version on this Mac. Verify fit and pack size before buying. This won’t change the CAD or place an order.")
                    .foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            }
            if let problem {Text(problem).foregroundStyle(.orange)}
            HStack {
                if linked { Button("Remove link"){save(nil)} }
                Spacer()
                Button("Cancel"){dismiss()}
                Button("Check price"){save(.init(vendor:store.id,sku:sku))}
                    .keyboardShortcut(.defaultAction).disabled(!preferences.enabled.contains(store.id) ||
                        sku.range(of:"^[A-Za-z0-9-]{1,48}$",options:.regularExpression)==nil)
            }
        }.frame(width:340).padding(16)
        .onAppear {
            let prior=try? SupplierPreferences.links(run)[line.id]
            linked=prior != nil
            let selected=preferences.stores.first{$0.id==(prior?.vendor ?? line.item?.vendor)}
            store=selected ?? preferences.stores.first ?? .adafruit
            if selected != nil { sku=prior?.sku ?? line.item?.sku ?? "" }
        }
        .onChange(of:store){ prior,_ in if prior != store && !linked {sku=""} }
    }
    private func save(_ listing:SupplierPreferences.Listing?) {
        do {try SupplierPreferences.update(listing,run:run,id:line.id);dismiss();refresh()}
        catch {problem=error.localizedDescription}
    }
}

struct QuoteRequest:View {
    let preferences:SupplierPreferences
    let run:String
    let part:ProductionPlan.Part
    let builds:Int
    @State private var message=""
    @State private var note=""
    @State private var busy=false
    @State private var saved:URL?

    static func files(_ run:String,_ id:String)->[URL] {
        guard run.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil,
              id.range(of:"^part:[a-zA-Z0-9_.-]+$",options:.regularExpression) != nil else {return []}
        let dir=AppPaths.workspace.appendingPathComponent("v2/"+run)
        let entries=json(dir.appendingPathComponent("manifest.json"))["sha256"] as? [String:String] ?? [:]
        return ["step","stl","dxf"].compactMap{ ext in
            let name="part-"+String(id.dropFirst(5))+"."+ext
            return entries[name] == nil ? nil : dir.appendingPathComponent(name)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Get a custom quote").font(.headline)
            Text("Review the request, then share only the files you choose. Check material and tolerances with the shop.").fixedSize(horizontal:false,vertical:true)
            TextEditor(text:$message).frame(height:105).padding(5).background(.quaternary,in:RoundedRectangle(cornerRadius:6))
            HStack {
                Button("Copy request"){
                    NSPasteboard.general.clearContents()
                    note=NSPasteboard.general.setString(message,forType:.string) ? "Copied request." : "Couldn’t copy."
                }
                let files=Self.files(run,part.id)
                ForEach(files,id:\.self){url in
                    Button("Save "+url.pathExtension.uppercased()){save(url)}.disabled(busy)
                }
            }
            if Self.files(run,part.id).isEmpty {Text("No separate CAD file for this part. Ask in Parts chat for an export.").font(.caption)}
            if !note.isEmpty {Text(note).font(.caption)}
            if let saved {Button("Show in Finder"){NSWorkspace.shared.activateFileViewerSelecting([saved])}}
            Divider()
            ForEach(SupplierPreferences.shops.filter{preferences.enabled.contains($0.id)}){ shop in
                if let url=URL(string:shop.url){Link("Open "+shop.name+" ↗",destination:url)}
            }
            Text("After the shop replies, select the matching option and use Enter cost for the full batch.").font(.caption).foregroundStyle(.secondary)
        }.frame(width:396).padding()
        .onAppear {
            message="Please quote "+String(part.count*builds)+" × "+part.name+". Material to confirm: "+part.family+". Please include setup, tooling, shipping, lead time and any minimum order. "+part.check
        }
    }
    private func save(_ url:URL) {
        let dialog=NSSavePanel()
        dialog.nameFieldStringValue=url.lastPathComponent
        guard dialog.runModal() == .OK,let target=dialog.url else {return}
        busy=true
        Task {
            defer {busy=false}
            do {
                try await Task.detached {
                    let manifest=json(url.deletingLastPathComponent().appendingPathComponent("manifest.json"))
                    let bytes=try ReviewItem.checkedFile(url,manifest:manifest)
                    try bytes.write(to:target,options:.atomic)
                }.value
                saved=target
                note="Saved "+target.lastPathComponent
            } catch {note=error.localizedDescription}
        }
    }
}

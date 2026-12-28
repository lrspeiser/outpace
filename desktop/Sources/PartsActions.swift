import SwiftUI
import WebKit

/// One image per visible row. STEP thumbnails come from the current viewer's
/// existing mesh cache. Supplier-only lines have no model to photograph.
struct PartsImage: View {
    let model: ReviewScene?
    let board: OutpaceWorkspace?
    let run: String
    let key: String?
    var enlarged = false
    @State private var preview: NSImage?

    var body: some View {
        Group {
            if let key, let model {
                MiniCanvas(model:model,keys:[key])
            } else if let preview {
                Image(nsImage:preview).resizable().scaledToFit()
            } else {
                Image(systemName:key == nil ? "shippingbox" : "cube.transparent")
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width:enlarged ? 126 : 52,height:enlarged ? 112 : 46)
        .background(MiniCanvas.paper,in:RoundedRectangle(cornerRadius:7))
        .accessibilityHidden(true)
        .help(key == nil ? "No CAD model for this supplier line" : "CAD preview")
        .task(id:[run,key ?? "",String(board?.placementRevision ?? -1)]) {
            preview = nil
            guard let board, let key, board.assemblyID == run, let page = board.placementView else {return}
            let revision = board.placementRevision
            let value = try? await page.callAsyncJavaScript(
                "return window.partThumbnail(board,revision,key)",
                arguments:["board":run,"revision":revision,"key":key],in:nil,contentWorld:.page)
            guard !Task.isCancelled, board.assemblyID == run, board.placementRevision == revision,
                  let url = value as? String, url.hasPrefix("data:image/png;base64,"),
                  let data = Data(base64Encoded:String(url.dropFirst(22))) else {return}
            preview = NSImage(data:data)
        }
    }
}

extension PartsLine {
    var supplierURL:URL? {
        guard item?.available != false else { return nil }
        return [item?.configure_url,item?.product_url].compactMap{$0}.first {
            $0.scheme == "https" && $0.host != nil && $0.user == nil && $0.password == nil
        }
    }
}

struct SupplierReview: View {
    let line: PartsLine
    let builds: Int
    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Review order").font(.headline)
            Text(line.name).fontWeight(.medium)
            Text(line.supplier).textSelection(.enabled)
            Text("\((line.count * builds).formatted()) needed for \(builds.formatted()) " + (builds == 1 ? "build" : "builds"))
            if let item = line.item, let order = item.purchase(builds), let pack = item.units_per_pack {
                Text("\(order.packs) packs × \(pack) pieces · \(item.money(order.packs * order.price) ?? "Check price")")
            }
            if let note=line.item?.note { Text(note).font(.callout) }
            if let url = line.supplierURL {
                Text("Confirm the part, pack size and price on the supplier’s site. Nothing has been ordered.")
                    .foregroundStyle(.secondary)
                Link("Open \(url.host ?? "supplier") ↗",destination:url).buttonStyle(.borderedProminent)
            }
        }.fixedSize(horizontal:false,vertical:true).padding(16).frame(width:345)
    }
}

struct PartsPlateSheet: View {
    @ObservedObject var state:ProjectPartsState
    let plan:ProductionPlan
    let stepRevision:Int?
    let model:ReviewScene?
    let board:OutpaceWorkspace?
    @Environment(\.dismiss) private var dismiss
    @State private var printer:ShopMachine?
    @State private var custom = ShopMachine(id:"manual",name:"Custom bed")
    @State private var manual = false
    @State private var ready = false
    @State private var studioInstalled = false
    @State private var result:PlateLayout?
    @State private var error:String?
    @State private var busy = false
    @State private var ticket = UUID()

    private var machine:ShopMachine { manual ? custom : printer ?? custom }
    private var selection:[String] { state.plateSelection.sorted() }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("Bambu print plate").font(.title2.bold())
                Spacer()
                Button("Done"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            Text("One plate · \(selection.count) of 32 pieces · Each selected copy appears once, regardless of build quantity.")
                .foregroundStyle(.secondary)
            HStack(alignment:.top,spacing:18) {
                VStack(alignment:.leading) {
                    ScrollView {
                        LazyVStack {
                            ForEach(selection,id:\.self) { key in
                                HStack {
                                    PartsImage(model:model,board:board,run:plan.run,key:key)
                                    VStack(alignment:.leading) {
                                        Text(plan.part(key)?.name ?? key).lineLimit(2)
                                        if plan.part(key)?.count != 1 {Text(key).font(.caption).foregroundStyle(.secondary)}
                                    }
                                    Spacer()
                                    Button {state.plateSelection.remove(key)} label:{Image(systemName:"minus.circle")}
                                        .buttonStyle(.plain).help("Remove from plate")
                                }
                            }
                        }
                    }
                    Button("Edit selection"){dismiss()}
                    if let receipt=result?.receipt {
                        Divider()
                        ManufacturingFiles(receipt:receipt,studioInstalled:studioInstalled).id(receipt.folder)
                    }
                }.frame(width:266)
                Divider()
                ScrollView {
                    VStack(alignment:.leading,spacing:10) {
                        if let printer {
                            Toggle("Use \(printer.title)",isOn:Binding(get:{!manual},set:{manual = !$0}))
                            if printer.id != "studio" && !manual {
                                Text("Bed dimensions only. Uncheck to enter a different size.").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        if manual || printer == nil {
                            HStack {
                                Text("Bed size")
                                TextField("Width",value:$custom.width,format:.number).frame(width:65)
                                Text("×")
                                TextField("Depth",value:$custom.depth,format:.number).frame(width:65)
                                Text("mm")
                            }
                            Text("Confirm the usable bed size. Manual dimensions omit printer exclusion zones.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        if busy || !ready { ProgressView("Arranging parts…").controlSize(.small) }
                        if let error { Text(error).foregroundStyle(.orange).fixedSize(horizontal:false,vertical:true) }
                        if let result {
                            PlateDrawing(parts:result.parts,paths:result.paths,plan:plan,area:result.area,proposed:true)
                        }
                        Text("This plate is for review. Confirm dimensions and materials before use. Nothing is sent to a printer.")
                            .font(.callout).foregroundStyle(.secondary)
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            }
        }.padding(20).frame(width:764,height:555)
        .task {
            studioInstalled = (try? ManufacturingReceipt.studioURL()) != nil
            printer = try? await GoalMCP().workshop().active.flatMap { $0.process == "print" ? $0 : nil }
            ready = true
        }
        .task(id:PlateInput(ready:ready, keys:selection, machine:machine)) {
            result=nil
            error=nil
            guard ready else {return}
            guard !selection.isEmpty else { dismiss();return }
            busy=true
            let id = UUID()
            ticket=id
            defer { if id == ticket {busy=false} }
            do {
                try await Task.sleep(nanoseconds:350_000_000)
                let keys = selection
                let device = try JSONSerialization.jsonObject(with:JSONEncoder().encode(machine))
                var query:JSONObject = ["action":"parts_plate","run":plan.run,"occurrences":keys,"machine":device,"export":true]
                if let stepRevision {query["step_revision"]=stepRevision}
                let data = try await DesktopWorkflowCommand.run(query)
                try Task.checkCancellation()
                let layout = try JSONDecoder().decode(PlateLayout.self,from:data)
                guard layout.run == plan.run, layout.parts.sorted() == keys, layout.receipt?.run == plan.run,
                      layout.receipt?.printFile != nil else {throw ReviewError.invalid("Reopen this parts list to prepare the plate.")}
                if id == ticket {result=layout}
            } catch { if id == ticket && !Task.isCancelled {self.error=error.localizedDescription} }
        }
    }
    private struct PlateInput:Equatable {
        let ready:Bool
        let keys:[String]
        let machine:ShopMachine
    }
}

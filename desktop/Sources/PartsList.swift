import SwiftUI
import UniformTypeIdentifiers

/// The same production state drives this list, the CAD inspector and the
/// assembly guide. A comparison is local to this CAD result and build quantity.
struct PartsList: View {
    @ObservedObject var state:ProjectPartsState
    let run:String
    let title:String
    var imported = false
    var canLocate = true
    let locate:(String)->Void
    let chat:()->Void
    let close:()->Void

    private var filter:PartsLine.Filter { state.listFilter }
    private var search:String { state.listSearch }
    @State private var info = false
    @State private var receipt = ""
    @State private var saved:URL?
    @State private var error:String?
    private var n:Int { state.quantity }
    private var plan:ProductionPlan? { state.plan?.run == run ? state.plan : nil }

    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack(spacing:12) {
                VStack(alignment:.leading,spacing:3) {
                    Text("Parts & cost").font(.title2.bold())
                    Text(title).font(.callout).lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary).help(title)
                }
                Spacer(minLength:4)
                Button("Parts chat",systemImage:"bubble.left",action:chat)
                Button("Back to design",systemImage:"cube",action:close).keyboardShortcut(.cancelAction)
            }
            if let estimate=state.estimate,estimate.run == run {
                let rows=PartsLine.join(estimate,plan:plan)
                if rows.isEmpty {
                    ContentUnavailableView("No part records",systemImage:"shippingbox",
                        description:Text("Open a CAD version with components to compare how to make or buy them."))
                } else { table(rows) }
            } else if let failure=state.error {
                ContentUnavailableView {
                    Label("Couldn’t open this parts list",systemImage:"exclamationmark.triangle")
                } description:{Text(failure)} actions:{
                    Button("Retry"){ Task{await state.open(run)} }
                }
            } else {
                ProgressView("Reading this version’s parts…").frame(maxWidth:.infinity,maxHeight:.infinity)
            }
        }.padding(18).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .background(OutpacePalette.surface)
            .accessibilityIdentifier("parts-list")
            .alert("Couldn’t export parts",isPresented:Binding(get:{error != nil},set:{if !$0 {error=nil}})) {
                Button("OK"){error=nil}
            } message:{ Text(error ?? "") }
    }

    private func table(_ rows:[PartsLine]) -> some View {
        let query = search.trimmingCharacters(in:.whitespacesAndNewlines)
        let visible = rows.filter{$0.matches(query) && $0.matches(filter,state)}
        let modeled = rows.compactMap(\.part)
        let pieces = modeled.reduce(0){$0+$1.count}
        let extras = rows.count-modeled.count
        return VStack(alignment:.leading,spacing:11) {
            HStack {
                Text("\(rows.count.formatted()) lines · \(pieces.formatted()) CAD pieces per build").fontWeight(.medium)
                Spacer()
                if let plan, !plan.totals.isEmpty {
                    Picker("Builds",selection:$state.quantity) {
                        ForEach(plan.totals){Text($0.volume.formatted()).tag($0.volume)}
                    }.pickerStyle(.segmented).fixedSize()
                }
            }
            HStack(spacing:6) {
                let cost=state.subtotal(n)
                if let amount=cost.batch {
                    Text((cost.missing>0 ? "Partial " : "") + dollars(amount) + (n == 1 ? " per build" : " batch · "+dollars(amount,per:n)+" per build"))
                        .fontWeight(.semibold).monospacedDigit().foregroundStyle(OutpacePalette.teal)
                }
                if cost.missing>0 {Text("\(cost.missing) unpriced").foregroundStyle(.orange)}
                Text(imported ? "STEP · each instance is separate" : "CAD estimates · USD" + (extras>0 ? " · excludes \(extras) supplier lines" : ""))
                    .foregroundStyle(.secondary)
                Button {info.toggle()} label:{Image(systemName:"info.circle")}
                    .buttonStyle(.plain).help("What’s included in this estimate?")
                    .popover(isPresented:$info) {
                        VStack(alignment:.leading,spacing:8) {
                            Text("How costs are calculated").font(.headline)
                            Text(plan?.scope ?? state.estimate?.scope ?? "")
                            if let plan {Text(plan.assumptions)}
                            Text("The lowest priced option starts each comparison. Choices apply to this version and quantity while it’s open. Export to keep a copy.")
                        }.padding().frame(width:360).textSelection(.enabled)
                    }
            }.font(.callout)
            HStack(spacing:8) {
                TextField("Find part, ID, material or SKU",text:$state.listSearch).textFieldStyle(.roundedBorder)
                    .accessibilityIdentifier("find-bom-part")
                Picker("Show",selection:$state.listFilter) {
                    ForEach(PartsLine.Filter.allCases,id:\.self){Text($0.rawValue).tag($0)}
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
                Menu("Export",systemImage:"square.and.arrow.up") {
                    Button("Parts list · \(rows.count) lines (CSV)…"){export(rows)}
                    Button("All options & quantities (CSV)…"){export(rows,compare:true)}
                    if visible.count != rows.count {
                        Button("Filtered list · \(visible.count) lines (CSV)…"){export(visible)}.disabled(visible.isEmpty)
                    }
                    Divider()
                    Button("Copy visible rows for spreadsheet"){export(visible,copy:true)}.disabled(visible.isEmpty)
                    Button("Copy all options & quantities"){export(rows,compare:true,copy:true)}
                }.menuStyle(.button).fixedSize().tint(OutpacePalette.teal)
                    .accessibilityIdentifier("export-bom")
            }
            if !receipt.isEmpty {
                HStack {
                    Text(receipt).lineLimit(1).truncationMode(.middle)
                    if let saved {
                        Button("Show in Finder"){NSWorkspace.shared.activateFileViewerSelecting([saved])}
                    }
                    Spacer()
                    Button { receipt="" } label:{Image(systemName:"xmark")}.accessibilityLabel("Dismiss export status")
                }.font(.callout).buttonStyle(.plain).foregroundStyle(OutpacePalette.teal)
            }
            HStack(spacing:10) {
                Text("Part · \(visible.count.formatted())").frame(maxWidth:.infinity,alignment:.leading)
                Text("Needed").frame(width:70,alignment:.trailing)
                Text("Make or buy").frame(maxWidth:.infinity,alignment:.leading)
                Text("Batch").frame(width:106,alignment:.trailing)
            }.font(.caption.bold()).foregroundStyle(.secondary).padding(.leading,31).padding(.trailing,14)
            if visible.isEmpty {
                ContentUnavailableView {
                    Label("No matching parts",systemImage:"magnifyingglass")
                } actions:{ Button("Show all parts"){state.listSearch="";state.listFilter = .all} }
            } else {
                ScrollViewReader { scroll in
                    ScrollView {
                        LazyVStack(spacing:3) {
                            ForEach(visible) { line in entry(line).id(line.id) }
                        }
                    }.onAppear {
                        if let id=state.expandedLine { scroll.scrollTo(id,anchor:.top) }
                    }
                }
            }
            Text("Select a row to compare options. Export your choices before switching versions. Prices are estimates.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func entry(_ line:PartsLine) -> some View {
        let open = state.expandedLine == line.id
        let route=line.method(state,n)
        let amount=line.amount(state,n)
        let label = route?.title ?? (line.item?.method == "buy" ? "Buy" : line.item?.method == "make" ? "Make" : "Choose an option")
        return VStack(alignment:.leading,spacing:0) {
            Button { state.expandedLine = open ? nil : line.id } label:{
                HStack(spacing:10) {
                    Image(systemName:open ? "chevron.down" : "chevron.right").font(.caption.bold()).frame(width:11)
                        .foregroundStyle(open ? OutpacePalette.teal : Color.secondary)
                    VStack(alignment:.leading,spacing:2) {
                        Text(line.name).fontWeight(.semibold)
                        Text(imported ? line.id : line.supplier.isEmpty ? line.material : line.supplier)
                            .foregroundStyle(.secondary).font(.caption)
                    }.frame(maxWidth:.infinity,alignment:.leading)
                    Text((line.count*n).formatted()).monospacedDigit().frame(width:70,alignment:.trailing)
                    Text(label).frame(maxWidth:.infinity,alignment:.leading)
                    Text(amount == nil ? "Unpriced" : line.part == nil ? line.item?.money(amount) ?? "—" : dollars(amount))
                        .foregroundStyle(amount == nil ? Color.orange : Color.primary).monospacedDigit()
                        .frame(width:106,alignment:.trailing)
                }.multilineTextAlignment(.leading).padding(.leading,10).padding(.trailing,14).padding(.vertical,9)
                    .contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityIdentifier("bom-row/"+line.id)
                .accessibilityValue(open ? "Expanded" : "Collapsed")
            if open { detail(line,route).padding(.horizontal,16).padding(.bottom,13) }
        }.background(open ? OutpacePalette.teal.opacity(0.09) : Color.white.opacity(0.04),in:RoundedRectangle(cornerRadius:7))
    }

    @ViewBuilder private func detail(_ line:PartsLine,_ current:ProductionPlan.Route?) -> some View {
        VStack(alignment:.leading,spacing:8) {
            Divider()
            HStack {
                Text("\(line.count.formatted()) per build · \(line.material)" + (line.part == nil ? "" : " (assumed)")).textSelection(.enabled)
                Spacer()
                if let first=line.occurrences.first {
                    Button("Show in CAD"){locate(first)}.disabled(!canLocate)
                    if line.occurrences.count > 1 {
                        Menu("Copies") {
                            ForEach(line.occurrences,id:\.self){ key in Button(key){locate(key)} }
                        }.fixedSize().disabled(!canLocate)
                    }
                }
            }
            if let part=line.part {
                HStack {
                    Text("Compare options").fontWeight(.medium)
                    Spacer()
                    Text("Batch").frame(width:110,alignment:.trailing)
                    Text("Per piece").frame(width:92,alignment:.trailing)
                }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,8)
                ForEach(part.routes) { option in
                    let active=current?.id == option.id
                    let cost=state.batch(part,option,n)
                    Button { state.choose(part,n,option.id) } label:{
                        HStack {
                            Image(systemName:active ? "checkmark.circle.fill" : "circle")
                            Text(option.title).multilineTextAlignment(.leading)
                            Spacer(minLength:4)
                            Text(cost == nil ? "Unpriced" : dollars(cost)).frame(width:110,alignment:.trailing)
                            Text(dollars(cost,per:n*part.count)).frame(width:92,alignment:.trailing)
                        }.monospacedDigit().padding(.horizontal,8).padding(.vertical,5)
                            .foregroundStyle(active ? OutpacePalette.teal : Color.primary)
                            .background(active ? OutpacePalette.teal.opacity(0.11) : .clear,in:RoundedRectangle(cornerRadius:5))
                            .contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityAddTraits(active ? .isSelected : [])
                        .accessibilityIdentifier("bom-route/"+option.id)
                }
                if let current {
                    HStack(alignment:.top) {
                        VStack(alignment:.leading,spacing:3) {
                            Text(current.change)
                            Text(part.check).foregroundStyle(.secondary)
                            if state.quotes[n]?[part.id]?[current.id] != nil {Text("Using your entered batch cost.")}
                            else if let piece=current.piece_cost {
                                Text("Per piece · \(dollars(piece.material + piece.allowance)) material · \(dollars(piece.labor)) labor · \(dollars(current.setup)) setup per batch").foregroundStyle(.secondary)
                            } else if let lot=current.lot(n),lot.ordered != lot.required {
                                Text("Order \(lot.ordered.formatted()) for \(lot.required.formatted()) required.")
                            }
                        }.textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                        Spacer()
                        BatchAmount(part:part,route:current,volume:n){state.choose(part,n,current.id,amount:$0)}
                            .id([line.id,current.id,String(n)])
                        if state.overrides[n]?[part.id] != nil {
                            Button("Reset"){ state.choose(part,n,"auto") }.controlSize(.small)
                        }
                    }
                }
            }
            if let item=line.item {
                if let url=item.product_url,url.scheme=="https" { Link("Open supplier · "+line.supplier,destination:url) }
                if let url=item.configure_url,url.scheme=="https" {Link("Configure order",destination:url)}
                if let price=item.money(item.unit_minor) {
                    Text("Saved supplier price · \(price) per pack of \(item.units_per_pack ?? 1)" +
                         (item.observed_at.map{" · "+String($0.prefix(10))} ?? "")).textSelection(.enabled)
                }
                if item.available == false {Text("Supplier marked this unavailable.").foregroundStyle(.orange)}
                if let note=item.note {Text(note).textSelection(.enabled)}
                if line.part == nil && n != 1 {Text("Recheck supplier pricing and pack sizes for this quantity.")}
            }
        }.font(.callout)
    }

    private func export(_ rows:[PartsLine], compare:Bool=false, copy:Bool=false) {
        let data=PartsExport.render(rows,design:title,run:run,state:state,compare:compare,csv:!copy)
        if copy {
            NSPasteboard.general.clearContents()
            guard NSPasteboard.general.setString(data,forType:.string) else {error="Cannot access the clipboard.";return}
            receipt = compare ? "Copied all options and quantities." : "Copied \(rows.count) rows for a spreadsheet."
            saved=nil
            return
        }
        let panel=NSSavePanel()
        panel.allowedContentTypes=[.commaSeparatedText]
        let label=title.components(separatedBy:CharacterSet(charactersIn:"/:").union(.newlines)).joined(separator:"-")
        panel.nameFieldStringValue=String(label.prefix(48))+(compare ? " - all options" : " - parts x\(n)")+".csv"
        guard panel.runModal() == .OK, let url=panel.url else {return}
        do {
            try ("\u{feff}"+data).write(to:url,atomically:true,encoding:.utf8)
            receipt = "Saved "+url.lastPathComponent
            saved=url
        } catch {self.error=error.localizedDescription}
    }
}

struct ImportedPartsList:View {
    @ObservedObject var workspace:OutpaceWorkspace
    let run:String
    let locate:(String)->Void
    @ObservedObject var state:ProjectPartsState

    var body:some View {
        PartsList(state:state,run:run,title:workspace.assemblyName,imported:true,
                  canLocate:!workspace.busy && !workspace.preview &&
                    !["checking","exporting","reading"].contains(workspace.inspection?.status ?? ""),
                  locate:locate,chat:{workspace.navigate(.parts)},close:{workspace.navigate(.design)})
            .onChange(of:workspace.placementParts,initial:true) { _, instances in
                if state.estimate?.run != run { state.resetChoices() }
                let plan=ProductionPlan.imported(run,instances:instances)
                state.show(ProjectEstimate(run:run,items:[],subtotal_minor:[:],unpriced_purchase_lines:0,
                    unassigned_lines:instances.count,scope:plan.scope,production:plan))
            }
    }
}

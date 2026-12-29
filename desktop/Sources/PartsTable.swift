import Foundation

/// The purchase list can include supplies with no CAD occurrence. Keep those
/// separate from modeled costs, even if the supplier SKU or part name matches.
struct PartsLine: Identifiable {
    let item: ProjectEstimate.Item?
    let part: ProductionPlan.Part?
    let id, name:String
    let occurrences:[String]
    let count:Int

    private init(item:ProjectEstimate.Item, part:ProductionPlan.Part?) {
        self.item=item
        self.part=part
        id=item.id
        name=item.item
        occurrences=item.occurrences
        count=item.quantity
    }

    private init(part:ProductionPlan.Part) {
        self.item=nil
        self.part=part
        id=part.id
        name=part.name
        occurrences=part.occurrences
        count=part.count
    }
    var supplier:String { [item?.vendor,item?.sku].compactMap{$0}.joined(separator:" · ") }
    var material:String { part?.family ?? "Supplier item" }

    static func join(_ estimate:ProjectEstimate, plan:ProductionPlan?) -> [Self] {
        let parts = plan?.run == estimate.run ? plan?.parts ?? [] : []
        let byID = Dictionary(parts.map{ ($0.id,$0) },uniquingKeysWith:{ first,_ in first })
        let ids = Set(estimate.items.map(\.id))
        return estimate.items.map { Self(item:$0,part:byID[$0.id]) }
            + parts.filter{ !ids.contains($0.id) }.map{ Self(part:$0) }
    }

    enum Filter:String, CaseIterable {
        case all = "All", make = "Make", buy = "Buy", open = "Unpriced"
    }
    func matches(_ query:String) -> Bool {
        query.isEmpty || [name,id,material,supplier].contains{$0.localizedStandardContains(query)}
            || occurrences.contains{$0.localizedStandardContains(query)}
            || part?.routes.contains{$0.title.localizedStandardContains(query)} == true
    }
    @MainActor func method(_ state:ProjectPartsState, _ volume:Int) -> ProductionPlan.Route? {
        guard let part else {return nil}
        // The first unpriced fallback is not a recommendation.
        let picked = state.overrides[volume]?[id] ?? state.plan?.totals.first{$0.volume == volume}?.choices[id]
        return part.routes.first{$0.id == picked}
    }
    @MainActor func amount(_ state:ProjectPartsState, _ volume:Int) -> Int? {
        if let part {
            guard let route=method(state,volume) else {return nil}
            return state.batch(part,route,volume)
        }
        if item?.lookup_status=="live",let buy=item?.purchase(volume) {return buy.packs*buy.price}
        return volume == 1 ? item?.total_minor : nil
    }
    @MainActor func matches(_ filter:Filter,_ state:ProjectPartsState) -> Bool {
        let route = method(state,state.quantity)
        switch filter {
        case .all: return true
        case .make: return route?.id == "make" || (route == nil && item?.method == "make")
        case .buy: return route.map{$0.id != "make"} ?? (item?.method == "buy")
        case .open: return amount(state,state.quantity) == nil
        }
    }
}

// STEP imports identify instances, not interchangeable SKUs. Never coalesce
// on the display name, guess material, or manufacture a price.
extension ProductionPlan {
    static func imported(_ run:String, instances:[PlacementInfo.Part]) -> Self {
        let volumes = [1,10,100,100000]
        let lots = volumes.map{ Lot(volume:$0,required:$0,ordered:$0,batch:nil) }
        func option(_ id:String,_ title:String,_ check:String) -> Route {
            Route(piece_cost:nil,id:id,title:title,sketch:"",change:check,basis:"Needs review",
                  price:nil,days:nil,setup:0,tooling:0,freight:0,minimum:1,pack:1,multiple:1,lots:lots)
        }
        let options = [
            option("make","Make in house","Confirm stock, tolerances and available tools."),
            option("catalog","Buy stock","Match a supplier drawing to the critical interfaces."),
            option("local","Buy custom","Prepare a dimensioned drawing for a supplier quote.")
        ]
        let parts = instances.map {
            Part(id:$0.id,name:$0.name,family:"Unknown material",check:"Verify material and fit before committing.",
                 grams:nil,density:nil,minutes:nil,processing:nil,cycle:nil,rate:0,count:1,has_stl:false,
                 occurrences:[$0.id],routes:options)
        }
        return Self(run:run,scope:"One row per STEP instance. Prices and materials are unknown.",
                    assumptions:"Use the drawings to confirm which parts can share a supplier or setup.",
                    parts:parts,totals:volumes.map{ Total(volume:$0,missing:parts.count,batch:nil,choices:[:]) })
    }
}

enum PartsExport {
    static let headings = [
        "Design","CAD version","ID","Part","Per build","Builds","Required","Material (assumed)",
        "Assigned method","Option","Selected","Cost basis","Ordered pieces","Batch cost","Currency","Per required piece","Setup","Tooling","Freight","Days to start",
        "Design change","Check","Supplier","SKU","Supplier URL","Configure URL","Pieces per pack",
        "Price per pack","Supplier currency","Supplier basis","Observed","Available","Note","CAD instances"
    ]

    // CSV quoting alone doesn't prevent spreadsheets from evaluating formulas.
    static func cell(_ raw:String, csv:Bool) -> String {
        var value = raw
        if let first = raw.trimmingCharacters(in:.whitespacesAndNewlines).first, "=+-@＝＋－＠".contains(first) {
            value = "'" + raw
        }
        if !csv { return value.components(separatedBy:.newlines.union(.init(charactersIn:"\t"))).joined(separator:" ") }
        return "\"" + value.replacingOccurrences(of:"\"",with:"\"\"") + "\""
    }
    static func money(_ cents:Int?) -> String {
        guard let cents else { return "" }
        return String(format:"%ld.%02ld",cents/100,cents%100)
    }

    @MainActor static func render(_ lines:[PartsLine], design:String, run:String, state:ProjectPartsState,
                                  compare:Bool = false, csv:Bool = true) -> String {
        func row(_ values:[String]) -> String {
            values.map{cell($0,csv:csv)}.joined(separator:csv ? "," : "\t") + (csv ? "\r\n" : "\n")
        }
        var result = row(headings)
        for line in lines {
            let item = line.item
            let volumes = compare && (line.part != nil || item?.lookup_status == "live") ? state.plan?.totals.map(\.volume) ?? [state.quantity] : [state.quantity]
            var supplier:[String] = [item?.vendor ?? "",item?.sku ?? "",item?.product_url?.absoluteString ?? ""]
            supplier += [
                            item?.configure_url?.absoluteString ?? "",item?.units_per_pack.map(String.init) ?? ""]
            supplier += [
                            money(item?.unit_minor),item?.currency ?? "",item?.basis ?? "",item?.observed_at ?? ""]
            supplier += [
                            item?.available.map{ $0 ? "Yes" : "No" } ?? "",item?.note ?? "",line.occurrences.joined(separator:" | ")]
            for n in volumes {
                let chosen = line.method(state,n)
                if let buy=item?.purchase(n) { supplier[5]=money(buy.price) }
                let routes = line.part?.routes ?? []
                let options:[ProductionPlan.Route?] = compare && !routes.isEmpty ? routes.map{Optional($0)} : [chosen]
                let prefix:[String] = [design,run,line.id,line.name,String(line.count),String(n),String(n * line.count),
                              line.part?.family ?? "",item?.method ?? ""]
                for option in options {
                    var basis = "Unpriced"
                    var price:Int?
                    var ordered = ""
                    if let part=line.part, let option {
                        price = state.batch(part,option,n)
                        if let lot=option.lot(n), option.price != nil { ordered = String(lot.ordered) }
                        if state.quotes[n]?[line.id]?[option.id] != nil { basis="Entered cost" }
                        else if price != nil { basis=option.id == "catalog" ? (item?.lookup_status=="live" ? "Supplier listing" : "Saved listing") : "Estimate" }
                    } else if line.part == nil, let total=line.amount(state,n) {
                        price=total
                        basis=item?.lookup_status=="live" ? "Supplier listing" : "Saved listing"
                        if let buy=item?.purchase(n), let size=item?.units_per_pack { ordered=String(buy.packs*size) }
                    }
                    let selected = option.map { $0.id == chosen?.id ? "Yes" : "No" } ?? ""
                    let each = price.map { String(format:"%.4f",Double($0)/100/Double(max(1,line.count*n))) } ?? ""
                    let model = basis == "Estimate" ? option : nil
                    let currency = line.part == nil ? item?.currency ?? "" : "USD"
                    var cost = [option?.title ?? "",selected,basis,ordered,money(price),currency,each]
                    cost += [money(model?.setup),money(model?.tooling),money(model?.freight),model?.days.map(String.init) ?? ""]
                    cost += [option?.change ?? "",line.part?.check ?? ""]
                    result += row(prefix + cost + supplier)
                }
            }
        }
        return result
    }
}

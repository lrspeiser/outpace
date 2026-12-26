import SwiftUI

struct ComponentFamily:Identifiable {
    let id:String
    let members:[String]
    static func list(_ graph:ComponentGraph?,model:ReviewScene,contents:SceneContents) -> [Self] {
        let keys=Set(model.names)
        let checked=graph.flatMap{Set($0.occurrences.keys)==keys ? $0:nil}
        let product=checked?.product ?? (contents.product.isEmpty ? keys.subtracting(contents.external):contents.product)
        return Dictionary(grouping:product) {checked?.occurrences[$0]?.part ?? $0}
            .map {Self(id:$0.key,members:$0.value.sorted())}.sorted {$0.id.localizedStandardCompare($1.id) == .orderedAscending}
    }
}

struct ComponentListView:View {
    let model:ReviewScene
    let contents:SceneContents
    let run:String
    let inspect:(String)->Void
    @AppStorage(DisplayUnits.key) private var units=DisplayUnits.metric
    @State private var scene:ReviewScene?
    @State private var graph:ComponentGraph?
    @State private var families=[ComponentFamily]()
    @State private var selected:String?
    @State private var separated=true
    @State private var isolated=false
    @State private var query=""
    private var current:ComponentFamily? {
        guard let selected else {return nil}
        return families.first{$0.members.contains(selected)}
    }
    private var matches:[ComponentFamily] {
        families.filter { item in
            query.isEmpty || SceneContents.label(item.id).localizedCaseInsensitiveContains(query) ||
            item.members.contains{SceneContents.label($0).localizedCaseInsensitiveContains(query)}
        }
    }
    private func refresh() {
        let all=Set(families.flatMap(\.members))
        let focus=Set([selected].compactMap{$0})
        let visible=isolated && !focus.isEmpty ? focus:all
        let dense=visible.count>32
        let copy=ReviewScene(guide:model,parts:visible,separated:separated && !dense && visible.count>1,
                             spread:dense && separated ? 1.65:0)
        copy?.frameIllustration(focus:[],aspect:1.45)
        copy?.setAssemblyColors(nil,muted:true)
        _=copy?.update(active:selected,cadOffset:.zero,highlighted:[],hidden:[])
        scene=copy
    }
    private func choose(_ key:String?) {
        if key == nil || isolated {isolated=false;selected=key;refresh();return}
        selected=key
        _=scene?.update(active:key,cadOffset:.zero,highlighted:[],hidden:[])
    }

    var body:some View {
        VStack(spacing:0) {
            HStack {
                Text("\(families.count) types · \(families.reduce(0){ $0+$1.members.count }) pieces").font(.headline)
                Spacer()
                Toggle("Exploded",isOn:$separated).toggleStyle(.switch).controlSize(.small)
                    .disabled(isolated || families.flatMap(\.members).count < 2).accessibilityIdentifier("component-exploded")
            }.padding(12)
            ZStack(alignment:.bottomTrailing) {
                if let scene {
                    CanvasView(model:scene,reset:0,select:{key,_ in choose(key)})
                        .accessibilityLabel("Component view")
                } else { Text("No physical components available") }
                Button("Fit"){refresh()}.padding(10)
            }.frame(minHeight:135,maxHeight:.infinity)
            if let selected,let current {
                detail(current,selected).padding(12).background(.white.opacity(0.04))
            } else {
                Text("Select a piece or a row for details. External objects and reserved spaces are excluded.")
                    .foregroundStyle(.secondary).font(.callout).padding(10)
            }
            Divider()
            TextField("Find a component or part ID",text:$query).padding(10)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing:3) {
                        ForEach(matches) { item in
                            Button {
                                let hit=item.members.first{!query.isEmpty && SceneContents.label($0).localizedCaseInsensitiveContains(query)}
                                choose(hit ?? item.members.first)
                            } label:{
                                HStack(spacing:12) {
                                    MiniCanvas(model:model,keys:Set(item.members.prefix(1))).frame(width:54,height:46)
                                    Text(SceneContents.label(item.id)).lineLimit(2)
                                    Spacer()
                                    Text("× \(item.members.count)").monospacedDigit()
                                }.padding(.horizontal,12).padding(.vertical,3).contentShape(Rectangle())
                            }.buttonStyle(.plain).background(current?.id==item.id ? OutpacePalette.teal.opacity(0.18):.clear)
                                .id(item.id).accessibilityIdentifier("component-"+item.id)
                        }
                        if matches.isEmpty {Text("No matching components").foregroundStyle(.secondary)}
                    }
                }.onChange(of:selected){_,_ in if let current {proxy.scrollTo(current.id)}}
            }.frame(minHeight:100,idealHeight:255,maxHeight:290)
        }.background(OutpacePalette.surface)
         .task(id:ObjectIdentifier(model)) {
            let parsed=await Task.detached { [run] in ComponentGraph.load(run) }.value
            guard !Task.isCancelled else {return}
            graph=parsed
            families=ComponentFamily.list(parsed,model:model,contents:contents)
            refresh()
         }.onChange(of:separated){_,_ in refresh()}
    }

    private func detail(_ family:ComponentFamily,_ name:String) -> some View {
        HStack(spacing:12) {
            MiniCanvas(model:model,keys:[name]).frame(width:74,height:74)
            VStack(alignment:.leading,spacing:5) {
                HStack {
                    Text(SceneContents.label(family.id)).bold()
                    Spacer()
                    Button {choose(nil)} label:{ Image(systemName:"xmark") }.accessibilityLabel("Clear selection")
                }
                Menu(SceneContents.label(name)) {
                    ForEach(family.members,id:\.self){key in Button(SceneContents.label(key)){choose(key)}}
                }.fixedSize().controlSize(.small)
                if let size=model.envelopeMM(name) {
                    Text(units.sizes(size) + " · In assembly").font(.caption).textSelection(.enabled)
                }
                if let path=graph?.path(for:[name]),!path.isEmpty {Text(path).font(.caption).foregroundStyle(.secondary)}
                ViewThatFits(in:.horizontal) {
                    HStack{actions(name)}
                    VStack(alignment:.leading){actions(name)}
                }.controlSize(.small)
            }
        }
    }
    @ViewBuilder private func actions(_ name:String) -> some View {
        Button(isolated ? "Show all":"Isolate"){isolated.toggle();refresh()}
        Button("Open part details"){inspect(name)}
    }
}

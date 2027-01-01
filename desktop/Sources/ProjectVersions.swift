import SwiftUI
import SceneKit

/// The same checked previews and review tickets are used by desktop and external MCP clients.
struct ProjectVersions: View {
    let project:String
    let open:(String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var page:JSONObject = [:]
    @State private var review:JSONObject = [:]
    @State private var choices:[String:String] = [:]
    @State private var option = ""
    @State private var name = ""
    @State private var note = ""
    @State private var purpose = ""
    @State private var busy = ""
    @State private var error = ""
    @State private var source = ""
    @State private var restore = ""
    @State private var focus = ""
    @State private var confirmation = false
    @State private var overviewOnly = false
    @State private var historyOnly = false
    private var rows:[JSONObject] { page["variations"] as? [JSONObject] ?? [] }
    private var options:[JSONObject] { page["options"] as? [JSONObject] ?? [] }
    private var conflicts:[JSONObject] { review["conflicts"] as? [JSONObject] ?? [] }
    private var preview:String? { review["ticket"] as? String }
    private var current:String { page["ref"] as? String ?? "" }
    private var selected:String { rows.first{$0["project"] as? String == source}?["name"] as? String ?? "Variation" }
    private var label:String {
        if !restore.isEmpty { return "Restore as a new version" }
        if review["mode"] as? String == "chat" { return "Link discussion" }
        return review["mode"] as? String == "revision" ? "Merge into original" : "Merge as working preview"
    }
    private func show(_ key:String) {
        dismiss()
        open(key)
    }
    private func clearReview() {
        source=""; restore=""; review=[:]; choices=[:]; error=""; focus=""; overviewOnly=false
    }
    private func send(_ action:String, _ extra:JSONObject = [:]) {
        guard busy.isEmpty else {return}
        var request:JSONObject=["action":action,"project":project]
        if !option.isEmpty { request["run"]=option }
        if action=="compare" || action=="review" {
            if !source.isEmpty { request["source"]=source }
            if !restore.isEmpty { request["restore"]=restore }
            request["resolutions"]=choices
            request["comparison"]=review["comparison"]
        }
        for (k,v) in extra { request[k]=v }
        error=""
        busy=["review":"Building CAD and checking for overlaps…","create":"Copying your starting design…","apply":"Saving the reviewed version…"][action] ?? "Reading versions…"
        Task { @MainActor in
            defer { busy="" }
            do {
                let result=try await GoalMCP().versions(request)
                switch action {
                case "list": page=result
                case "compare","review":
                    review=result
                    if conflicts.isEmpty { focus="" }
                default:
                    if let id=result["project"] as? String { show(id) }
                }
            } catch { self.error=error.localizedDescription }
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Label("Versions",systemImage:"point.3.connected.trianglepath.dotted").font(.title2.bold())
                Text(page["name"] as? String ?? "").foregroundStyle(.secondary).lineLimit(1)
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            Divider()
            if review.isEmpty && !previous.isEmpty {
                Picker("Versions",selection:$historyOnly) {
                    Text("Variations").tag(false)
                    Text("Earlier versions").tag(true)
                }.pickerStyle(.segmented).labelsHidden()
            }
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    if review.isEmpty { if historyOnly {historyList} else {overview} } else { comparison }
                }.frame(maxWidth:.infinity,alignment:.leading).padding(3)
            }
            if !error.isEmpty {
                Text(error).foregroundStyle(.orange).textSelection(.enabled)
                Button("Reload versions") { clearReview(); option=""; send("list") }
            }
            if !busy.isEmpty { HStack { ProgressView().controlSize(.small); Text(busy) } }
        }
        .disabled(!busy.isEmpty).interactiveDismissDisabled(!busy.isEmpty)
        .padding(22).frame(width:736,height:605)
        .background(OutpacePalette.surface).tint(OutpacePalette.teal)
        .preferredColorScheme(.dark)
        .task { send("list") }
        .alert(label,isPresented:$confirmation) {
            Button("Cancel",role:.cancel) {}
            Button(label) { if let preview { send("apply",["ticket":preview,"confirm":true]) } }
        } message: {
            Text("Earlier versions and conversations stay available. If this project is shared, the result will sync to its members.")
        }
    }
    @ViewBuilder private var overview:some View {
        if let family = page["family"] as? [JSONObject], !family.isEmpty {
            Text("Switching opens that version’s chat and CAD. Your work stays in its current version.")
                .foregroundStyle(.secondary)
            ForEach(family.indices,id:\.self) { index in branch(family[index]) }
            Divider()
        }
        if page["parent"] as? String != nil {
            Text("You’re in a variation. Changes stay here until you merge them into the original.").font(.headline)
            TextField("What should the reviewer look for?",text:$note,axis:.vertical).lineLimit(1...4)
            HStack {
                Button("Request review") { send("request_review",["note":note]) }.buttonStyle(.borderedProminent)

            }
            Divider()
        }
        Text("Try an idea in a separate chat").font(.headline)
        Text("Start from this design. The original stays intact. Whole-project sharing includes this variation and its chat.").foregroundStyle(.secondary)
        if options.count>1 {
            Picker("Start from",selection:$option) {
                Text("Choose a preview").tag("")
                ForEach(options.indices,id:\.self) { i in
                    Text(options[i]["label"] as? String ?? "Option").tag(options[i]["id"] as? String ?? "")
                }
            }
        }
        TextField("Name the change you want to try",text:$name)
        HStack {
            TextField("What should be different, and why? (optional)",text:$purpose,axis:.vertical).lineLimit(1...3)
            Button("Create variation") { send("create",["name":name,"note":purpose]) }.buttonStyle(.borderedProminent)
                .disabled(name.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || (options.count>1 && option.isEmpty))
        }
    }
    @ViewBuilder private var historyList: some View {
        if !previous.isEmpty {
            Text("Earlier versions").font(.headline)
            Text("Compare with the current CAD. Restoring adds a new version and keeps your later work.").foregroundStyle(.secondary)
            ForEach(previous.indices,id:\.self) { i in
                let item=previous[i]
                HStack {
                    Text(item.0)
                    Spacer()
                    Button("Compare & restore") { clearReview(); restore=item.1; send("compare",["restore":item.1]) }
                }
            }
        }
    }
    private var previous:[(String,String)] {
        var seen:Set<String>=[current,""]
        var result=[(String,String)]()
        for event in page["history"] as? [[String:String]] ?? [] {
            for k in ["after","before"] {
                if let ref=event[k],seen.insert(ref).inserted {
                    let title=event["title"] ?? "CAD"
                    result.append((k=="before" ? "Before · "+title : title,ref))
                }
            }
        }
        for event in page["revisions"] as? [JSONObject] ?? [] {
            if let ref=event["revision"] as? String,seen.insert(ref).inserted {
                result.append(((event["title"] as? String ?? "Saved CAD")+" · "+String(ref.prefix(8)),ref))
            }
        }
        return result
    }
    private func branch(_ row:JSONObject) -> some View {
        let key = row["project"] as? String ?? ""
        let selected = key == project
        let child = rows.contains { $0["project"] as? String == key }
        let title = row["name"] as? String ?? key
        let status = row["displayState"] as? String ?? ""
        return HStack(alignment:.center,spacing:12) {
            Image(systemName:selected ? "checkmark.circle.fill" : "arrow.turn.down.right")
                .foregroundStyle(selected ? OutpacePalette.teal : Color.secondary)
            VStack(alignment:.leading,spacing:5) {
                HStack {
                    Text(title).font(.headline).lineLimit(2)
                    if selected { Text("You’re here").font(.caption.bold()).foregroundStyle(OutpacePalette.teal) }
                }
                Text(status + " · " + String(row["messages"] as? Int ?? 0) + " messages")
                    .font(.caption).foregroundStyle(.secondary)
                if let why = row["purpose"] as? String, !why.isEmpty {
                    Text(why).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                }
                if let effect = row["effect"] as? String, !effect.isEmpty {
                    Text(effect).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                }
            }
            Spacer()
            if !selected { Button("Switch") { show(key) }.accessibilityLabel("Switch to " + title) }
            if child {
                Button("Compare") { clearReview(); source=key; send("compare",["source":key]) }
                    .disabled(options.count>1 && option.isEmpty)
            }
        }
        .padding(12).background(selected ? OutpacePalette.teal.opacity(0.10) : Color.white.opacity(0.035),
                                 in:RoundedRectangle(cornerRadius:10))
        .padding(.leading,CGFloat(min(3,row["depth"] as? Int ?? 0))*12)
    }
    private func readable(_ path:String) -> String {
        let keys=path.split(separator:"/").map(String.init)
        var tail=keys.filter{!["source","graph","frames","features","metadata"].contains($0)}
        if tail.count>=2,let axis=Int(tail.last ?? ""), (0...2).contains(axis),
           ["size","origin","point_mm"].contains(tail[tail.count-2]) {
            tail.removeLast(2); tail.append(["X","Y","Z"][axis]+" (mm)")
        }
        return tail.joined(separator:" · ").replacingOccurrences(of:"_",with:" ")
    }
    private func value(_ row:JSONObject,_ side:String) -> String {
        guard let field=row[side] as? JSONObject else {return "Unavailable"}
        if let v=field["value"] { return String(describing:v).prefix(68).description }
        return field["present"] as? Bool == false ? "Removed" : "Changed geometry"
    }
    private var changes:[JSONObject] { review["changes"] as? [JSONObject] ?? [] }
    private var highlights:Set<String> {
        let picked=changes.filter { focus.isEmpty || $0["path"] as? String == focus }
        return Set(picked.flatMap { $0["parts"] as? [String] ?? [] })
    }
    @ViewBuilder private var comparison:some View {
        Button("‹  All versions") { clearReview(); send("list") }.buttonStyle(.link)
        Text(restore.isEmpty ? "Compare with "+selected : "What would change if you restored this?").font(.title3.bold())
        if let n=review["note"] as? String,!n.isEmpty { Text(n) }
        HStack {
            VersionPicture(title:"Current",project:project,ref:review["current"] as? String ?? "",focus:overviewOnly ? [] : highlights)
            VersionPicture(title:restore.isEmpty ? selected : "Earlier",project:source.isEmpty ? project : source,ref:review["incoming"] as? String ?? "",focus:overviewOnly ? [] : highlights)
            if let run=review["run"] as? String {
                VersionPicture(title:"Result",project:project,ref:run,focus:overviewOnly ? [] : highlights)
            }
        }
        if !highlights.isEmpty {
            HStack {
                Label(overviewOnly ? "Whole assembly" : "Affected parts are orange. Surrounding parts are transparent.",systemImage:"circle.fill").font(.caption).foregroundStyle(overviewOnly ? Color.secondary : .orange)
                Spacer()
                Button(overviewOnly ? "Highlight changes" : "Show whole assembly") {overviewOnly.toggle()}
            }
        }
        if !conflicts.isEmpty {
            Text("Both designs changed the same detail. Pick what to keep.").font(.headline)
            ForEach(conflicts.indices,id:\.self) { i in
                let row=conflicts[i]
                let path=row["path"] as? String ?? ""
                VStack(alignment:.leading) {
                    Button(readable(path)+" · started at "+value(row,"base")) {focus=path}.buttonStyle(.plain)
                    Picker("Keep",selection:Binding(get:{choices[path] ?? ""},set:{choices[path]=$0;focus=path})) {
                        Text("Choose…").tag("")
                        Text("Current · "+value(row,"target")).tag("target")
                        Text("Variation · "+value(row,"source")).tag("source")
                        Text("Starting value").tag("base")
                    }.pickerStyle(.segmented)
                }
            }
        }
        if review["alreadyMerged"] as? Bool == true {
            Text("This variation is in the merge history. To bring it back after a rollback, choose its earlier version.").foregroundStyle(.secondary)
        } else if review["blocked"] as? Bool == true {
            Text("Checks blocked this change. Return to the variation to correct the fit or missing evidence.").foregroundStyle(.orange)
            ForEach((review["issues"] as? [JSONObject] ?? []).indices,id:\.self) { i in
                let row=(review["issues"] as? [JSONObject] ?? [])[i]
                Text((row["code"] as? String ?? "Check")+" · "+((row["occurrences"] as? [String]) ?? []).joined(separator:" and "))
            }
        } else if preview != nil {
            if review["mode"] as? String=="draft" {
                Text("Working preview only. No solid overlap was detected. Requirements and motion still need verification.").foregroundStyle(.orange)
            } else if review["mode"] as? String=="chat" {
                Text("CAD stays unchanged. The original chat will point to the discussion in the variation.")
            } else { Text("CAD checks passed. The result keeps the previous history.") }
            HStack {
                Button(label) { confirmation=true }.buttonStyle(.borderedProminent)
                Button("Review choices again") {choices=[:]; send("compare",["resolutions":JSONObject()])}
            }
        } else {
            Button(restore.isEmpty ? "Check combined design" : "Preview restore") { send("review") }
                .buttonStyle(.borderedProminent).disabled(conflicts.count != choices.count)
        }
        if !changes.isEmpty {
            Divider()
            Text("Current → "+(restore.isEmpty ? "variation" : "earlier version")).font(.headline)
            Text("Select a change to highlight matching parts. Independent edits are kept together.").foregroundStyle(.secondary)
            ForEach(changes.indices,id:\.self) { i in
                let row=changes[i]
                let path=row["path"] as? String ?? ""
                Button {focus=focus==path ? "" : path; overviewOnly=false} label:{
                    HStack {
                        Text(readable(path)); Spacer()
                        Text((row["before"] as? String ?? "")+"  →  "+(row["after"] as? String ?? "")).monospacedDigit()
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain).foregroundStyle(focus==path ? OutpacePalette.teal : Color.primary)
            }
        }
    }
}

struct VersionPicture:View {
    let title,project,ref:String
    let focus:Set<String>
    var embedded:String? = nil
    @State private var image:NSImage?
    @State private var failed=false
    @State private var materialized:[String:String]=[:]
    var body:some View {
        VStack {
            ZStack {
                RoundedRectangle(cornerRadius:10).fill(MiniCanvas.paper)
                if ref.isEmpty { Text("Chat only") }
                else if let image { Image(nsImage:image).resizable().scaledToFit() }
                else if failed { Text("Open CAD to inspect").foregroundStyle(.secondary) }
                else { ProgressView().controlSize(.small) }
            }.frame(height:156)
            Text(title).font(.callout.bold()).lineLimit(1)
        }.task(id:ref+focus.sorted().joined(separator:"/")) {
            guard !ref.isEmpty else {return}
            failed=false; image=nil
            do {
                let id:String
                if embedded != nil {id=ref}
                else if ref.count==64 {
                    if let run=materialized[ref] {id=run}
                    else { id=try await GoalMCP().versionModel(project,ref); materialized[ref]=id }
                } else {id=ref}
                let keys=focus
                let bytes=embedded.flatMap{Data(base64Encoded:$0)}
                let result=try await Task.detached(priority:.userInitiated) { () throws -> Data? in
                    if let bytes {return try Self.picture(bytes,keys)}
                    return try Self.render(id,keys)
                }.value
                guard !Task.isCancelled else {return}
                guard let result else {failed=true;return}
                image=NSImage(data:result)
            } catch { failed=true }
        }
    }
    nonisolated static func render(_ id:String,_ keys:Set<String>) throws ->Data? {
        guard id.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil,
              let item=ReviewItem.load(folder:AppPaths.workspace.appendingPathComponent("v2/"+id),sample:false)
        else {throw ReviewError.invalid("This version has no 3D preview.")}
        return try picture(item.checkedViewer(),keys)
    }
    nonisolated static func picture(_ data:Data,_ keys:Set<String>) throws ->Data? {
        let model=try ReviewScene(data:data)
        model.focusVersion(keys)
        let renderer=SCNRenderer(device:MTLCreateSystemDefaultDevice(),options:nil)
        renderer.scene=model.scene
        renderer.pointOfView=model.camera
        return renderer.snapshot(atTime:0,with:CGSize(width:720,height:420),antialiasingMode:.multisampling2X).tiffRepresentation
    }
}

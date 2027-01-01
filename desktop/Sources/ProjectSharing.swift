import SwiftUI

enum ShareCommand {
    static func call(_ operation: JSONObject) async throws -> JSONObject {
        let data = try await DesktopWorkflowCommand.run(["action":"sharing","sharing":operation])
        guard let result = try JSONSerialization.jsonObject(with: data) as? JSONObject else {
            throw ReviewError.invalid("Outpace did not receive a sharing result.")
        }
        return result
    }

    static func grotto(_ operation: JSONObject) async throws -> JSONObject {
        let data = try await DesktopWorkflowCommand.run(["action":"grotto","grotto":operation])
        guard let result = try JSONSerialization.jsonObject(with:data) as? JSONObject else {
            throw ReviewError.invalid("Unable to read the sharing response.")
        }
        return result
    }

    // A background exchange can still hold the lock when the sheet opens.
    // Retry reads only. Never repeat a write on an ambiguous failure.
    static func status(_ repo: String) async throws -> JSONObject {
        for _ in 0..<6 {
            do { return try await call(["action":"status","repo":repo]) }
            catch {
                guard error.localizedDescription.contains("already running for this project") else { throw error }
                try await Task.sleep(for:.seconds(1.5))
            }
        }
        return try await call(["action":"status","repo":repo])
    }

    // Inspect only the local bindings. Never start a network task for an unshared design.
    static func background(_ key: CADProjectKey) -> (String,Bool)? {
        let binding = AppPaths.workspace.appendingPathComponent("grotto/account/session.json")
        if FileManager.default.fileExists(atPath:binding.path) {
            guard let data = try? Data(contentsOf:binding),
                  let info = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  info["state"] as? String == "signed_in" else { return nil }
        }
        let folder = AppPaths.workspace.appendingPathComponent("sharing")
        let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        for file in files ?? [] where file.pathExtension == "json" {
            guard let data = try? Data(contentsOf:file),
                  let entry = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  entry["project"] as? String == key.project, entry["branch"] as? String == key.branch,
                  entry["state"] as? String == "synced", let repo = entry["repo"] as? String else { continue }
            let automatic = entry["auto_sync"] as? Bool == true
            let compute = (entry["device"] as? String).map { $0 == entry["compute_device"] as? String } ?? false
            if automatic || compute { return (repo, automatic) }
        }
        return nil
    }
}

struct ProjectSharing: View {
    let key: CADProjectKey
    let revision: String?
    let title: String
    let canShare: Bool
    let messages: Int
    let previews: Int
    let received: (JSONObject) -> Void
    let projectRows: [CADProjectKey:LibraryEntry]
    let openSynced: (LibraryEntry) -> Void
    let syncProblem: String
    @State private var projectFilter = ""
    @Environment(\.dismiss) private var dismiss
    @State var joining = false
    @State private var session = JSONObject()
    @State private var live = JSONObject()
    @State private var available = [JSONObject]()
    @State private var syncAll = false
    @State private var ownSync = true
    @State private var trustOwn = false
    @State private var comparison = JSONObject()
    @State var startReview = false
    @State private var mergeResult = JSONObject()
    @State private var picks = [String:String]()
    @State private var autoStart = true
    @State private var feature = "outline"
    @State private var dimension = "width"
    @State private var sweep = "80, 90, 100, 110"
    @State private var massStudy = true
    @State private var launchBrowser = false
    private var signedIn: Bool { session["state"] as? String == "signed_in" }
    private var pendingSignIn: Bool { ["pending","starting"].contains(session["state"] as? String ?? "") }
    private var enabled: Bool { live["compute_enabled"] as? Bool ?? details["compute_enabled"] as? Bool ?? false }
    @State private var repo = ""
    @State private var target = ""
    @State private var include = false
    @State private var wholeProject = true
    @State private var busy = ""
    @State private var message = ""
    @State private var failed = false
    @State private var username = ""
    @State private var account = ""
    @State private var profile = JSONObject()
    @State private var details = JSONObject()
    @State private var saved = [JSONObject]()
    @State private var invites = [JSONObject]()
    @State private var confirmation = ""
    @State private var pending = JSONObject()

    private var admin: Bool { details["administrator"] as? Bool == true }
    private var approved: Bool { details["approved"] as? Bool == true }
    private var automatic: Bool { details["auto_sync"] as? Bool == true }
    private var linked: Bool { details["project"] as? String != nil }
    private var match: JSONObject? { saved.first { $0["repo"] as? String == repo } }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Image(systemName:"person.2.badge.plus").font(.title2).foregroundStyle(.teal)
                Text(!comparison.isEmpty ? "Review changes" : (joining ? "Project sync" : "Share project")).font(.title2.bold())
                Spacer()
                if signedIn {
                    Menu(account) { Button("Sign out of GitHub") { connect("sign_out") } }.fixedSize().disabled(!busy.isEmpty)
                }
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            if !comparison.isEmpty {
                reviewPanel.disabled(!busy.isEmpty)
            } else {
            Picker("Sharing", selection:$joining) {
                Text("This design").tag(false)
                Text("Project sync").tag(true)
            }.labelsHidden().pickerStyle(.segmented).disabled(!busy.isEmpty)
                .onChange(of: joining) { _,_ in selectProject() }
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    if !signedIn { loginPanel }
                    else if joining && repo.isEmpty { joinPanel }
                    else if repo.isEmpty {
                        Text(title).font(.headline)
                        createPanel
                    }
                    if signedIn && !repo.isEmpty { projectPanel }
                }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,6)
                    .disabled(!busy.isEmpty)
            }
            }
            Divider()
            HStack {
                if !busy.isEmpty { ProgressView().controlSize(.small) }
                Text(busy.isEmpty ? message : busy).foregroundStyle(failed ? Color.red : Color.secondary)
                    .font(.callout).textSelection(.enabled).lineLimit(4)
                Spacer()
            }.frame(minHeight:24)
        }.padding(22).frame(width:comparison.isEmpty ? 600:810,height:comparison.isEmpty ? 610:690)
            .task {
                connect("account")
                var tick = 0
                while !Task.isCancelled {
                    do { try await Task.sleep(for:.seconds(2)) } catch { return }
                    tick += 1
                    if pendingSignIn { connect("account") }
                    else if signedIn && !approved && !repo.isEmpty && match?["state"] as? String == "pending" && tick % 6 == 0 {
                        perform("status")
                    }
                    else if signedIn && approved && linked && tick % 25 == 0 {
                        updateNetwork(automatic || enabled ? "pulse" : "presence")
                    }
                }
            }
            .alert(confirmation,isPresented:Binding(get:{ !confirmation.isEmpty },set:{ if !$0 { confirmation="" } })) {
                Button("Cancel",role:.cancel) {}
                Button("Confirm") {
                    guard let action = pending.removeValue(forKey:"action") as? String else { return }
                    if action=="compute_permission" { updateNetwork(action,pending) } else { perform(action,pending) }
                }
            }
    }

    @ViewBuilder private var createPanel: some View {
        if canShare {
            if wholeProject {
                Label("Keep this project in sync",systemImage:"icloud").foregroundStyle(.teal)
                Text("Your Macs get the same sent chats, CAD, previews and open checks. Only you have access until you invite someone.")
                Text("\(messages) messages · \(previews) current options · Unsent drafts and sign-ins stay here.").font(.callout).foregroundStyle(.secondary)
            } else {
                Text("Only accepted CAD and notes will sync. Chats and previews stay on this Mac.")
            }
            Button("Create private project") {
                var params:JSONObject = ["project":key.project,"branch":key.branch,"scope":wholeProject ? "workspace" : "cad","include_attachments":include]
                if let revision { params["revision"]=revision }
                let what = wholeProject ? "sent chats, previews, checks, linked designs and saved CAD" : "accepted CAD and notes"
                ask("Create a private GitHub project with " + what + (include ? " and brief attachments?" : "?"),"create",params)
            }.buttonStyle(.borderedProminent).accessibilityIdentifier("create-private-project")
            Text("Next, invite a teammate or open Project sync on your other Mac.").font(.caption)
            DisclosureGroup("Advanced") {
                VStack(alignment:.leading,spacing:10) {
                    if revision != nil && key.branch == "main" {
                        Toggle("Include chats, previews and linked designs",isOn:$wholeProject)
                        Text("Turn this off to share only approved CAD and notes with a reviewer.").font(.caption)
                    }
                    Toggle("Include original brief attachments and future uploads",isOn:$include)
                    Text("Enable this if teammates need the source documents. Check them for private details first.").font(.caption)
                    syncOption
                }.padding(.top,8)
            }
        } else {
            Text("Open the project chat you want to share. You can invite someone before the first CAD preview.")
        }
    }

    private func rowFor(_ item:JSONObject) -> LibraryEntry? {
        guard let key = item["project"] as? String else { return nil }
        return projectRows[CADProjectKey(project:key,branch:item["branch"] as? String ?? "main")]
    }

    private func titleFor(_ item:JSONObject) -> String {
        if let title = rowFor(item)?.title { return title }
        if let p = item["project"] as? String { return p }
        return "Private project · " + String((item["repo"] as? String ?? "").suffix(6))
    }

    private var waiting:[JSONObject] { saved.filter { $0["state"] as? String == "pending" } }
    private var reviews:[JSONObject] { saved.filter { $0["state"] as? String == "conflict" } }
    private var visibleLinks:[JSONObject] {
        saved.filter { rowFor($0) != nil && $0["state"] as? String == "synced" }
    }

    @ViewBuilder private func connectionRow(_ item:JSONObject) -> some View {
        if let name = item["repo"] as? String {
            HStack {
                VStack(alignment:.leading,spacing:3) {
                    Text(titleFor(item)).lineLimit(2)
                    Text(linkStatus(item)).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                if let row = rowFor(item) {
                    Button("Open") { dismiss(); openSynced(row) }
                }
                Button(item["state"] as? String == "pending" ? "Check access" :
                       (item["state"] as? String == "conflict" ? "Review" : "Manage")) { select(name) }
            }.padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
        }
    }

    @ViewBuilder private var joinPanel: some View {
        if signedIn {
            Label("\(visibleLinks.count) linked projects in Projects",systemImage:"icloud")
                .font(.headline).foregroundStyle(.teal)
            Text("Open your designs in the left sidebar. This screen manages private Outpace copies on GitHub and invitations. Other GitHub repositories stay separate.").font(.callout)
            if !syncProblem.isEmpty { Text(syncProblem).foregroundStyle(.orange).font(.callout) }
            if !reviews.isEmpty {
                Text("Choose which edits to keep").font(.headline)
                ForEach(reviews.indices,id:\.self) { i in connectionRow(reviews[i]) }
            }
            if !waiting.isEmpty {
                Text("Allow this Mac to open a project · \(waiting.count)").font(.headline)
                Text("GitHub found an encrypted project. Open Outpace on the original computer or ask the owner to approve this Mac. Choose Check access for instructions.").font(.callout).foregroundStyle(.secondary)
                ForEach(waiting.indices,id:\.self) { i in connectionRow(waiting[i]) }
            }
        }
        if let id = session["id"] as? Int {
            Toggle("Sync my Outpace projects automatically",isOn:Binding(get:{syncAll},set:{ value in
                busy = "Updating project sync…"
                Task {
                    defer { busy = "" }
                    do {
                        _ = try await ShareCommand.call(["action":"library_configure","account_id":id,"enabled":value,"confirm":true])
                        syncAll = value
                    } catch { failed = true; message = error.localizedDescription }
                }
            })).toggleStyle(.switch)
            Text("Keep Outpace running on both devices. Saved chats, CAD, previews and STEP assemblies sync, even when closed. This also approves your other devices signed in to this GitHub account. Drafts, Trash and original reference uploads stay local. Turning this off keeps existing links.").font(.caption).foregroundStyle(.secondary)
            if !syncAll {
            Toggle("Sync new projects privately",isOn:Binding(get:{ownSync},set:{ value in
                ownSync = value
                GitHubProjects.configure(id,enabled:value)
                if !value { trustOwn = false }
            })).toggleStyle(.switch)
            Text(ownSync ? "Your first message starts a private GitHub project. Sent chats, previews and CAD sync while Outpace is running, even after you close the project." : "New designs stay here. Open Share project to connect one later.")
                .font(.callout).foregroundStyle(.secondary)
            Text("Existing links keep their settings. Unsent drafts, sign-ins and original uploads stay local by default.").font(.caption).foregroundStyle(.secondary)
            }
        }
        if !invites.isEmpty { Text("Invitations").font(.headline) }
        ForEach(invites.indices,id:\.self) { idx in
            let item = invites[idx]
            if let name = item["repo"] as? String, let invitation = item["invitation"] as? Int {
                Button("Accept \(name)") {
                    ask("Accept this GitHub invitation and register this Mac with \(name)?","join",["repo":name,"invitation":invitation])
                }
            }
        }
        ForEach(available.indices,id:\.self) { idx in
            if let name = available[idx]["repo"] as? String, !saved.contains(where: { $0["repo"] as? String == name }) {
                Button((available[idx]["owner_id"] as? Int == session["id"] as? Int ? "My project · " : "Join ") + name) { ask("Register this Mac with " + name + "?","join",["repo":name]) }
            }
        }
        if busy.isEmpty && !failed && invites.isEmpty && available.isEmpty && saved.isEmpty {
            Text("No shared designs yet. Start a design or open a local file.").foregroundStyle(.secondary)
        }
        Button("Check for projects and invitations") { discover() }
        DisclosureGroup("Manage individual projects") {
            Text("Find a project to open it, change how it syncs or invite a teammate.").font(.caption)
            TextField("Search by project or repository",text:$projectFilter).textFieldStyle(.roundedBorder)
            let matches = saved.filter { item in
                item["state"] as? String == "synced" && (projectFilter.isEmpty ||
                titleFor(item).localizedCaseInsensitiveContains(projectFilter) ||
                (item["repo"] as? String ?? "").localizedCaseInsensitiveContains(projectFilter))
            }.sorted { titleFor($0).localizedStandardCompare(titleFor($1)) == .orderedAscending }
            if matches.isEmpty { Text("No matching projects").foregroundStyle(.secondary) }
            ForEach(matches.indices,id:\.self) { i in connectionRow(matches[i]) }
        }
        DisclosureGroup("Advanced") {
            if let id = session["id"] as? Int, ownSync, !syncAll {
                Toggle("Trust my other devices automatically",isOn:Binding(get:{trustOwn},set:{ value in
                    trustOwn = value
                    UserDefaults.standard.set(value,forKey:GitHubProjects.preference(id) + ".trustOwnDevices")
                }))
                Text("Skip device review for requests from your GitHub account, including pending ones. Anyone who signs in as you could receive your projects. Leave off to approve each device yourself.").font(.caption)
            }
            Text("If a project is missing, enter its private repository name or refresh the list.").font(.caption)
            HStack {
                TextField("owner/outpace-…",text:$target).textFieldStyle(.roundedBorder)
                Button("Request access") {
                    perform("join",["repo":target.trimmingCharacters(in:.whitespacesAndNewlines)])
                }.disabled(target.isEmpty)
                Button("Refresh list") { discover() }
            }
            syncOption
        }
        if failed { Button("Retry") { discover() } }
    }

    private func projectName(_ item: JSONObject) -> String? {
        if let row = rowFor(item) { return row.title }
        guard let project = item["project"] as? String else { return nil }
        let key = CADProjectKey(project:project,branch:item["branch"] as? String ?? "main")
        return CADChatLibrary(workspace:AppPaths.workspace).history(key)?.projectName ?? project
    }

    private func linkStatus(_ item: JSONObject) -> String {
        if item["state"] as? String == "conflict" { return "Review edits" }
        if item["project"] == nil { return "This Mac needs access" }
        if item["auto_sync"] as? Bool != true { return "Paused" }
        if rowFor(item) == nil { return "Outside Projects · check Trash or the local preview" }
        let scope = item["scope"] as? String == "workspace" ? "Whole project" : "CAD only"
        if let stamp = item["last_sync"] as? Double {
            return scope + " · Last sync " + Date(timeIntervalSince1970:stamp).formatted(date:.abbreviated,time:.shortened)
        }
        return scope
    }

    @ViewBuilder private var projectPanel: some View {
        if joining { Button("Back to project sync") { selectProject() }.buttonStyle(.link) }
        Text(projectName(match ?? details) ?? repo).font(.headline)
        if details["scope"] as? String == "workspace" {
            Label("Whole project · chats, previews and open checks", systemImage:"bubble.left.and.bubble.right")
            if linked {
                Text(automatic ? "Saved changes sync even when this project is closed. Keep Outpace running on both Macs." : "Sync is paused. Choose Sync now to exchange saved changes.").font(.caption)
            }
        } else if linked {
            Text("Accepted CAD and notes only. Chats and previews stay local.").font(.caption)
        }
        if approved {
            HStack {
                Button("Sync now") { perform("sync") }.buttonStyle(.borderedProminent)

                Text(details["conflict"] is JSONObject ? "Sync paused" : details["local_changes"] as? Bool == true ? "Local edits" : details["remote_changes"] as? Bool == true ? "Updates available" : linked ? "Up to date" : "Ready to download")
            }
            if details["conflict"] is JSONObject {
                HStack {
                    Label("Both copies changed. Choose what to share next.",systemImage:"exclamationmark.triangle")
                        .foregroundStyle(.orange)
                    Spacer()
                    Button("Review changes",action:openReview).buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("review-shared-changes")
                }
            }
            if admin { accessPanel }
        } else if !details.isEmpty {
            Text("This Mac needs permission to open the encrypted copy").font(.headline)
            if let owner = details["owner_login"] as? String, owner == details["login"] as? String {
                Text("Open Outpace on the computer that first shared this project. With automatic sync on, leave both apps open. If it still waits, open Share project there, compare the device codes below and choose Approve device.")
            } else {
                Text("Ask @" + (details["owner_login"] as? String ?? "the project owner") + " to open Share project on the original computer, compare device codes with you and choose Approve device.")
            }
            HStack {
                Button("Check again") { perform("status") }.buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("recheck-device-approval")
                Text(match?["auto_sync"] as? Bool == true ? "You can close this window. The design will download after approval." : "After approval, choose Sync now.").font(.callout)
            }
            DisclosureGroup("Compare device codes for manual approval") {
                Text("Compare the full fingerprints with the owner before manual approval.")
                Text("This Mac · " + (details["device"] as? String ?? ""))
                Text("Owner · " + (details["owner_device"] as? String ?? ""))
            }.font(.system(.caption,design:.monospaced))
        }
        if match != nil {
            DisclosureGroup("Advanced") {
                VStack(alignment:.leading,spacing:10) {
                    if approved && linked {
                        Toggle("Automatically sync saved changes",isOn:Binding(get:{ automatic },set:{ perform("automatic",["enabled":$0]) }))
                        Text("Pause to review edits before sending them. Sync now still works while paused.").font(.caption)
                        if admin { devicesPanel }
                        DisclosureGroup("Direct transfer and shared computing") {
                            Text("Use a direct connection to speed up a transfer or let another approved Mac run a study. GitHub keeps the project copy.").font(.caption)
                            if details["multipart"] as? Bool != true { Button("Offer via WireGuard") { perform("offer",["seconds":90]) } }
                            networkPanel
                        }
                    }
                    Text("Connection · " + repo).font(.caption)
                    Text("Disconnect to stop exchanging changes on this Mac. Both saved copies remain.").font(.caption)
                }.padding(.vertical,8)
                if approved { Button("Refresh") { perform("status") } }
                if !linked, let device=match?["device"] as? String, match?["compute_device"] as? String == device, live["compute_enabled"] as? Bool != false {
                    Button("Disable compute on this Mac") { updateNetwork("compute_permission",["enabled":false]) }
                }
                if !approved && (match?["auto_sync"] as? Bool == true) {
                    Button("Pause automatic sync") { perform("automatic",["enabled":false]) }
                }
                Button("Disconnect this Mac…") { ask("Remove this local link? The design, device key and GitHub copy remain.","disconnect",[:]) }
            }
        }
    }

    private func openReview() {
        startReview=false
        if details["scope"] as? String == "workspace" { perform("review_conflict") }
        else { comparison=["cad":true]; perform("merge_preview",["revision":details["revision"] ?? ""]) }
    }
    @ViewBuilder private var reviewPanel:some View {
        let cad=comparison["cad"] as? Bool == true
        let pin:JSONObject = cad ? ["revision":details["revision"] ?? ""] :
            ["local_marker":comparison["local_marker"] ?? "","remote_marker":comparison["remote_marker"] ?? ""]
        HStack {
            Button("Back to sharing") { comparison=[:];mergeResult=[:];picks=[:] }
            if cad {Text("Choose how to combine the CAD edits.")}
            else {Text("Choose one whole project to sync, including its chats and CAD. The other stays in Saved copies.")}
        }
        if cad {
            ScrollView {
                VStack(alignment:.leading) {
                    if let rev=details["revision"] as? String {
                        let conflict=details["conflict"] as? JSONObject ?? [:]
                        let id=details["project"] as? String ?? key.project
                        HStack {
                            VersionPicture(title:"This Mac",project:id,ref:rev,focus:[])
                            VersionPicture(title:"Shared copy",project:id,ref:conflict["run"] as? String ?? conflict["revision"] as? String ?? "",focus:[])
                        }
                        mergePanel(rev)
                    }
                }
            }
        } else { SyncReview(review:comparison) }
        Divider()
        HStack {
            Button("Decide later") { dismiss() }
            Spacer()
            Button("Use this Mac’s copy") { ask("Share this Mac’s entire version? The other copy stays saved.","resolve",pin.merging(["choice":"local"]){ _,new in new }) }
            Button("Use shared copy") { ask("Use the shared version here? Your current work stays saved separately.","resolve",pin.merging(["choice":"remote"]){ _,new in new }) }
        }
    }

    private func valueLabel(_ field: JSONObject, _ key: String) -> String {
        guard let entry = field[key] as? JSONObject, entry["present"] as? Bool == true else { return "Removed" }
        return entry["value"].map { String(describing:$0) } ?? "Complex value · review branch"
    }

    @ViewBuilder private func mergePanel(_ rev: String) -> some View {
        let fields = mergeResult["conflicts"] as? [JSONObject] ?? []
        ForEach(fields.indices,id:\.self) { i in
            let field = fields[i]
            if let path = field["path"] as? String {
                Text(path).font(.caption.monospaced())
                Picker("Use",selection:Binding(get:{ picks[path] ?? "" },set:{ picks[path]=$0 })) {
                    Text("Choose").tag("")
                    Text("Mine · " + valueLabel(field,"target")).tag("target")
                    Text("Shared copy · " + valueLabel(field,"source")).tag("source")
                }
            }
        }
        if let handle = mergeResult["handle"] as? String, let merged = mergeResult["revision"] as? String,
           mergeResult["can_commit"] as? Bool == true {
            Text("CAD checks passed").font(.headline)
            if let changes = mergeResult["changed"] as? [String] {
                Text(changes.joined(separator:", ")).font(.callout)
            }
            Button("Review choices again") { mergeResult=[:]; picks=[:] }
            Button("Apply merge") { ask("Merge the reviewed versions into main? Automatic sync will publish the result if enabled.","merge_apply",["revision":rev,"preview":handle,"merged_revision":merged]) }.buttonStyle(.borderedProminent)
        } else {
            if let issues = mergeResult["issues"] as? [JSONObject] {
                ForEach(issues.indices,id:\.self) { index in
                    Text(issues[index]["code"] as? String ?? "CAD check failed").foregroundStyle(.orange)
                }
            }
            Button(fields.isEmpty ? "Preview merge" : "Check selected changes") {
                perform("merge_preview",["revision":rev,"resolutions":picks])
            }.disabled(fields.contains { (picks[$0["path"] as? String ?? ""] ?? "").isEmpty })
        }
    }

    @ViewBuilder private var accessPanel: some View {
        Divider()
        Text("Access").font(.headline)
        Text("Invite each GitHub username here, then approve their Mac. Membership in a different repository doesn’t grant access.").font(.caption).foregroundStyle(.secondary)
        HStack {
            TextField("GitHub username",text:$username).textFieldStyle(.roundedBorder)
                .onChange(of:username) { _,_ in profile = [:] }
            Button("Look up") { perform("lookup",["username":username.trimmingCharacters(in:.whitespaces)]) }.disabled(username.isEmpty)
        }
        if let login = profile["login"] as? String, let id = profile["id"] as? Int {
            HStack {
                Text("@\(login) · \(id)")
                Button("Invite") { ask("Invite @\(login) to edit this private project?","invite",["username":login,"github_id":id]) }
                Button("Revoke…") { ask("Remove @\(login) and all their devices from future updates?","revoke",["username":login,"github_id":id]) }
            }
        }
        let requests = details["requests"] as? [JSONObject] ?? []
        ForEach(requests.indices,id:\.self) { idx in
            if let login = requests[idx]["login"] as? String, let fp = requests[idx]["device"] as? String {
                Text("Request from @\(login)").bold()
                Text(fp).font(.system(.caption,design:.monospaced))
                Button("Approve device") { ask("Did you verify this fingerprint with @\(login)?\n\(fp)","approve",["device":fp]) }
            }
        }
    }

    @ViewBuilder private var devicesPanel: some View {
        DisclosureGroup("Approved devices") {
            Text("Remove an old Mac to stop it receiving future changes. It keeps copies already downloaded.").font(.caption)
            let devices = details["devices"] as? [JSONObject] ?? []
            ForEach(devices.indices,id:\.self) { idx in
                if let login = devices[idx]["login"] as? String, let fp = devices[idx]["device"] as? String {
                    HStack {
                        Label("@\(login) · \(fp.prefix(16))",systemImage:"checkmark.shield").font(.caption).help(fp)
                        if fp != details["owner_device"] as? String {
                            Button("Remove Mac…") {
                                ask("Stop future access for this Mac? @\(login) keeps GitHub access.\n\(fp)","revoke_device",["device":fp])
                            }.controlSize(.small)
                        }
                    }
                }
            }
        }
    }

    private func ask(_ prompt:String,_ action:String,_ params:JSONObject) {
        pending = params
        pending["action"]=action
        confirmation=prompt
    }
    private func select(_ name:String) {
        live=[:]
        comparison=[:]
        mergeResult=[:]; picks=[:]
        repo=name
        details=[:]
        profile=[:]
        message=""
        failed=false
        if !repo.isEmpty { perform("status") }
    }
    private func accountProjects(_ data: JSONObject) -> [JSONObject] {
        guard let id = session["id"] as? Int else { return [] }
        return (data["projects"] as? [JSONObject] ?? []).filter { $0["uid"] as? Int == id }
    }

    private func selectProject() {
        guard signedIn else { return }
        if joining { select(""); discover(); return }
        let active = saved.first { $0["project"] as? String == key.project && $0["branch"] as? String == key.branch }
        select(canShare ? (active?["repo"] as? String ?? "") : "")
    }
    private func perform(_ action:String, _ extra:JSONObject = [:]) {
        guard busy.isEmpty else { return }
        var params:JSONObject = ["action":action,"confirm":true,"render":true]
        if !repo.isEmpty { params["repo"]=repo }
        if ["create","join"].contains(action) { params["auto_sync"] = autoStart }
        params.merge(extra) { _,v in v }
        failed=false
        busy = action=="offer" ? "Offering for 90 seconds. Click Sync now on the other Mac…" : "Working with \(action == "list" ? "local projects" : "GitHub")…"
        if ["review_conflict","merge_preview"].contains(action) {busy="Comparing saved changes…"}
        Task {
            var chained=false
            defer { if action != "list" && !chained { busy="" } }
            do {
                let output = try await (action=="status" ? ShareCommand.status(repo) : ShareCommand.call(params))
                let status = output["state"] as? String ?? ""
                if action=="list" {
                    saved = accountProjects(output)
                    busy=""
                    selectProject()
                    return
                }
                if action=="identity" { account = "@" + (output["login"] as? String ?? "") }
                if action=="lookup" { profile=output }
                if action=="inbox" { invites = output["invitations"] as? [JSONObject] ?? [] }
                if action=="review_conflict" {
                    guard status=="review" else {throw ReviewError.invalid("Sync and reopen Review changes to compare the latest copies.")}
                    comparison=output
                    message="Differences are shown side by side. Nothing has changed yet."
                    return
                }
                if action=="merge_preview" {
                    mergeResult=output
                    message = output["can_commit"] as? Bool == true ? "Ready to merge" :
                        (output["conflicts"] as? [JSONObject])?.isEmpty == false ? "Choose a value for each conflicting field." : "Cannot merge these versions. Review both designs and CAD checks."
                    return
                }
                if ["merge_apply","sync","resolve"].contains(action) {
                    comparison=[:];mergeResult=[:];picks=[:]
                }
                if action=="status" {
                    mergeResult=[:]; picks=[:]
                    details=output
                    if startReview && approved && output["conflict"] is JSONObject {
                        chained=true;busy="";openReview();return
                    }
                    if approved && !linked && match?["state"] as? String == "pending" && match?["auto_sync"] as? Bool == true {
                        Task { @MainActor in perform("sync") }
                        return
                    }
                }
                if let id = session["id"] as? Int, action=="join" || action=="disconnect", let name=params["repo"] as? String {
                    GitHubProjects.ignore(name,id:id,value:action=="disconnect")
                }
                if action=="join" || action=="create" {
                    live=[:]
                    details=[:]
                    repo=(output["repo"] ?? params["repo"]) as? String ?? ""
                    invites=[]
                }
                if action=="disconnect" { repo=""; details=[:]; live=[:] }
                let captions = ["linked":"Already linked. Use Sync now to exchange edits.","pending":"Awaiting approval","published":"Published to GitHub","conflict":"Both versions saved. Select Review changes to compare them.","received":"Received design","delivered":"Transfer verified","expired":"Offer expired without a verified receipt","current":"Already up to date","invited":"GitHub invitation sent","approved":"Device approved","revoked":"Access revoked","disconnected":"This Mac is disconnected","automatic":"Automatic sync enabled","manual":"Automatic sync paused","already_member":"Already a member"]
                message = output["message"] as? String ?? captions[status] ?? (action=="inbox" ? "\(invites.count) invitations" : "")
                if action == "create" && status == "published" { message = "Created. Invite a teammate under Access." }
                if let via=output["transport"] as? String, via != "none" { message += " · " + (via=="github" ? "GitHub" : "Grotto WireGuard") }
                if let error=output["render_error"] as? String { failed=true; message += " · " + error }
                if ["received","current","conflict"].contains(status) { received(output) }
                if !["identity","lookup","inbox","status","offer"].contains(action) {
                    let links=try await ShareCommand.call(["action":"list"])
                    saved=accountProjects(links)
                    if !repo.isEmpty && status != "offline" {
                        details=try await ShareCommand.status(repo)
                    }
                }
                if !approved || !linked { live=[:] }
                if approved && linked && !["identity","lookup","inbox","offer"].contains(action) {
                    live = (try? await ShareCommand.grotto(["action":"presence","repo":repo])) ?? [:]
                }
            } catch { busy=""; failed=true; message=error.localizedDescription }
        }
    }
}

extension ProjectSharing {
    @ViewBuilder private var loginPanel: some View {
        Label("Share designs with GitHub", systemImage: "lock.shield").font(.headline)
        Text("Sign in to sync new projects privately between your Macs. You can switch this off in Project sync or work locally without signing in.")
        if pendingSignIn {
            if let code = session["code"] as? String {
                Text("Enter this code on GitHub. If Mobile doesn’t respond, choose a passkey or password in the browser.").foregroundStyle(.secondary)
                HStack {
                    Text(code).font(.system(.title,design:.monospaced).bold())
                    Button("Copy code") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(code, forType:.string)
                    }
                    Link("Open GitHub", destination:URL(string:"https://github.com/login/device")!)
                }
            } else { ProgressView("Starting sign-in…").controlSize(.small) }
            Button("Cancel sign-in") { connect("sign_out") }
        } else {
            if let reason = session["message"] as? String { Text(reason).foregroundStyle(.orange) }
            Text("GitHub will show GitHub CLI, included in Outpace. Its standard permissions include private repositories, reading organizations and gists. Review them on GitHub before approving.").font(.callout).foregroundStyle(.secondary)
            HStack {
                Button("Continue with GitHub") { connect("sign_in") }.buttonStyle(.borderedProminent)
                Menu("Other options") { Button("Use existing GitHub CLI sign-in") { connect("sign_in",existing:true) } }.fixedSize()
            }
        }
    }

    @ViewBuilder private var syncOption: some View {
        Toggle("Sync saved changes automatically",isOn:$autoStart)
        Text("Turn this off to exchange updates only when you choose Sync now.").font(.caption)
    }

    private func connect(_ action:String, existing:Bool = false) {
        guard busy.isEmpty else { return }
        if action=="sign_in" { launchBrowser = !existing }
        message=""; failed=false
        busy = "Checking GitHub sign-in…"
        Task {
            do {
                let info = try await ShareCommand.grotto(["action":action,"confirm":true,"use_existing":existing])
                busy=""
                session=info
                account=(info["login"] as? String).map { "@" + $0 } ?? ""
                if signedIn {
                    launchBrowser=false
                    syncAll = (info["id"] as? Int).map { GitHubProjects.wholeLibrary($0) } ?? false
                    ownSync = (info["id"] as? Int).map { GitHubProjects.enabled($0) } ?? false
                    trustOwn = (info["id"] as? Int).map { GitHubProjects.trusted($0) } ?? false
                    perform("list")
                } else if info["state"] as? String == "pending" && launchBrowser {
                    launchBrowser=false
                    NSWorkspace.shared.open(URL(string:"https://github.com/login/device")!)
                } else if action=="sign_out" {
                    launchBrowser=false
                    saved=[]; available=[]; invites=[]; live=[:]; profile=[:]; details=[:]
                    repo=""; message=""; failed=false
                } else if info["state"] as? String == "expired" {
                    failed=true
                    message="The code expired. Start sign-in again."
                }
            } catch { busy=""; failed=true; message=error.localizedDescription }
        }
    }

    private func discover() {
        guard busy.isEmpty, signedIn else { return }
        busy="Checking invitations and private projects…"
        Task {
            defer { busy="" }
            do {
                let result=try await ShareCommand.grotto(["action":"shared"])
                saved=accountProjects(["projects":result["local"] as? [JSONObject] ?? []])
                available=result["projects"] as? [JSONObject] ?? []
                invites=result["invitations"] as? [JSONObject] ?? []
                failed=false
                message=""
            } catch { failed=true; message=error.localizedDescription }
        }
    }

    @ViewBuilder private var networkPanel: some View {
        HStack {
            Text("Project activity").font(.headline)
            Spacer()
            if let t = (live["last_sync"] ?? details["last_sync"]) as? Double {
                Text("Last sync " + Date(timeIntervalSince1970:t).formatted(date:.abbreviated,time:.shortened)).font(.caption).foregroundStyle(.secondary)
            }
        }
        let people = live["people"] as? [JSONObject] ?? []
        if people.isEmpty { Text("No recent device activity.").foregroundStyle(.secondary) }
        ForEach(people.indices,id:\.self) { i in
            let person = people[i]
            let here = person["device"] as? String == live["device"] as? String
            HStack {
                Circle().fill(person["online"] as? Bool == true ? Color.green : Color.secondary).frame(width:8,height:8)
                Text("@" + (person["login"] as? String ?? "") + (here ? " · This Mac" : ""))
                Text(person["activity"] as? String ?? "away").foregroundStyle(.secondary)
                if person["compute"] as? Bool == true { Image(systemName:"cpu").help("Available for project studies") }
                Spacer()
                if let t = person["last_seen"] as? Double { Text(Date(timeIntervalSince1970:t),style:.relative).font(.caption) }
            }
            if let t = person["last_edit"] as? Double {
                Text("Last published edit " + Date(timeIntervalSince1970:t).formatted(date:.abbreviated,time:.shortened))
                    .foregroundStyle(.secondary).font(.caption).padding(.leading,16)
            }
        }
        HStack {
            Button("Share activity now") { updateNetwork("pulse") }
            if enabled { Button("Check results") { updateNetwork("compute_status") } }
        }
        Divider()
        Toggle("Distributed compute on this Mac",isOn:Binding(get:{ enabled },set:{ value in
            if value {
                ask("Allow approved devices in this project to request limited numerical studies on this Mac? This shares activity while open and uses local CPU power. No paid machines or remote commands.","compute_permission",["enabled":true])
            } else { updateNetwork("compute_permission",["enabled":false]) }
        }))
        if enabled { studyPanel }
        else { Text("Sharing works with compute off. Enable it on two approved Macs to split a study.").font(.caption).foregroundStyle(.secondary) }
    }

    @ViewBuilder private var studyPanel: some View {
        Picker("Study", selection:$massStudy) {
            Text("Sketch mass").tag(true)
            Text("Carrier benchmark").tag(false)
        }.pickerStyle(.segmented)
        if massStudy {
            Text("Rebuild this design at several values of a driving sketch dimension. The saved design stays unchanged.").font(.caption)
            HStack {
                TextField("Sketch ID",text:$feature)
                TextField("Dimension ID",text:$dimension)
                TextField("Values in mm",text:$sweep)
            }.textFieldStyle(.roundedBorder)
        } else {
            Text("Compare stock carrier designs using the standard load and power limits. This runs a separate benchmark.").font(.caption)
        }
        let job = live["job"] as? JSONObject ?? [:]
        let state = job["state"] as? String ?? "idle"
        if state != "idle" {
            Text((job["kind"] as? String ?? "Study") + " · " + state + " · " + String(job["completed"] as? Int ?? 0) + " of " + String(job["devices"] as? Int ?? 0) + " devices")
            if let count = job["evaluated"] as? Int {
                Text(String(count) + " alternatives evaluated")
                if let feasible=job["feasible"] as? Int { Text(String(feasible) + " pass all benchmark limits") }
                if let best=job["selected"] as? JSONObject, let ident=best["id"] as? String { Text("Selected " + ident).font(.caption.monospaced()) }
                let rows = job["rows"] as? [JSONObject] ?? []
                ForEach(rows.indices,id:\.self) { i in
                    let mm=rows[i]["mm"] as? Double ?? 0
                    let mass=(rows[i]["mass_g"] as? Double).map { String(format:"%.2f g",$0) } ?? "Invalid dimension"
                    Text(String(format:"%g mm  ·  ",mm) + mass).monospacedDigit()
                }
                if !rows.isEmpty { Text("Calculated mass only. Check fit and strength separately.").font(.caption) }
            }
        }
        if state=="waiting" { Button("Cancel study") { updateNetwork("compute_cancel") } }
        else { Button("Run distributed study") { startStudy() }.buttonStyle(.borderedProminent) }
    }

    private func startStudy() {
        var recipe: JSONObject = ["kind":"carrier.v1"]
        if massStudy {
            let pieces=sweep.components(separatedBy:",")
            let values=pieces.compactMap { Double($0.trimmingCharacters(in:.whitespaces)) }
            guard values.count == pieces.count, (2...24).contains(values.count), Set(values).count == values.count,
                  values.allSatisfy({ $0 > 0 && $0 <= 5000 }) else {
                failed=true; message="Enter 2 to 24 different positive values in mm, separated by commas."; return
            }
            let request:JSONObject=["feature":feature,"dimension":dimension,"values_mm":values]
            recipe=["kind":"sketch_mass.v1","sweep":request]
        }
        updateNetwork("compute_start",["recipe":recipe])
    }

    private func updateNetwork(_ action:String,_ extra:JSONObject = [:]) {
        guard busy.isEmpty, !repo.isEmpty else { return }
        var params:JSONObject=["action":action,"repo":repo,"confirm":true]
        params.merge(extra) { _,v in v }
        busy = action=="compute_start" ? "Rebuilding alternatives…" : "Updating project activity…"
        Task {
            defer { busy="" }
            do {
                live=try await ShareCommand.grotto(params)
                failed=false
                message=live["state"] as? String == "offline" ? "Compute disabled locally. GitHub is offline." : ""
            } catch { failed=true; message=error.localizedDescription }
        }
    }
}

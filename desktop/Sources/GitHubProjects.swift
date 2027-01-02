import SwiftUI

// A personal sync preference is scoped to the signed-in GitHub account on this Mac.
// Never infer consent for an old conversation from an empty revision or a draft flag.
@MainActor final class GitHubProjects: ObservableObject {
    @Published var label = "Connect GitHub"
    @Published private(set) var reviewCopies = [String:String]()

    // Archived copies survive resolution. Only a live conflict needs attention.
    static func pendingReviews(_ folder: URL, account: Int) -> [String:String] {
        struct Binding: Decodable {
            struct Conflict: Decodable { let branch:String }
            let uid:Int
            let project,branch,state:String
            let conflict:Conflict
        }
        var result = [String:String]()
        let files = try? FileManager.default.contentsOfDirectory(at:folder,includingPropertiesForKeys:nil)
        for file in files ?? [] where file.pathExtension == "json" {
            guard (try? file.resourceValues(forKeys:[.isSymbolicLinkKey]).isSymbolicLink) == false,
                  let data = try? Data(contentsOf:file),
                  let record = try? JSONDecoder().decode(Binding.self,from:data),
                  record.uid == account, record.state == "conflict" else { continue }
            let parent = CADProjectKey(project:record.project,branch:record.branch)
            let copy = CADProjectKey(project:record.project,branch:record.conflict.branch)
            result[LibraryEntry.design(parent)] = LibraryEntry.design(copy)
        }
        return result
    }
    @Published private(set) var syncedHeads = [CADProjectKey:String]()
    @Published private(set) var projectEdits = [String:TimeInterval]()
    @Published private(set) var activeUpdate = 0

    // Wake the existing poller after a save. Coalesce a burst of changes and keep the
    // active editor on its normal guarded path, separate from background downloads.
    func savedWork() {
        guard let id = account, Self.wholeLibrary(id) else { return }
        next = min(next, Date().addingTimeInterval(1))
    }
    @Published var problem = ""
    @Published var running = false
    @Published var saving = false
    private var receiver: Process?
    private var receiverID: Int?
    private var nextLaunch = Date.distantPast

    func keepChatConnected() {
        let id = Self.sessionID()
        guard let id, Self.enabled(id) else {
            if receiver?.isRunning == true { receiver?.terminate() }
            return
        }
        if receiver?.isRunning == true {
            if receiverID != id { receiver?.terminate() }
            return
        }
        guard Date() >= nextLaunch, let app = Bundle.main.executableURL else { return }
        nextLaunch = Date().addingTimeInterval(15)
        let folder = AppPaths.workspace.appendingPathComponent("sharing")
        guard let files = try? FileManager.default.contentsOfDirectory(atPath:folder.path),
              files.contains(where: { $0.hasSuffix(".json") }) else { return }
        let task = Process()
        task.executableURL = app
        task.arguments = ["--chat-sync"]
        task.standardInput = FileHandle.nullDevice
        task.standardOutput = FileHandle.nullDevice
        do { try task.run(); receiver = task; receiverID = id } catch { return }
    }
    private var next = Date.distantPast
    private var cursor = 0
    private var ownerCursor = 0
    private var inactiveCursor = 0
    private var nextInactive = Date.distantPast
    private var nextOwner = Date.distantPast
    private var nextDiscovery = Date.distantPast
    private var account: Int?
    private var remote = [JSONObject]()
    private var invitationCount = 0
    private var errors = [String:String]()
    private var awaiting = Set<String>()

    static func preference(_ id: Int) -> String { "Outpace.github.projects.\(id)" }
    static func wholeLibrary(_ id: Int) -> Bool {
        let url = AppPaths.workspace.appendingPathComponent("desktop/library-sync-\(id).json")
        guard let data = try? Data(contentsOf:url),
              let prefs = try? JSONSerialization.jsonObject(with:data) as? JSONObject else { return false }
        return prefs["enabled"] as? Bool == true
    }

    static func enabled(_ id: Int) -> Bool {
        (UserDefaults.standard.object(forKey:preference(id)) as? Bool) ?? true
    }
    static func trusted(_ id: Int) -> Bool {
        UserDefaults.standard.bool(forKey:preference(id) + ".trustOwnDevices")
    }
    static func ignore(_ repo: String, id: Int, value: Bool) {
        UserDefaults.standard.set(value,forKey:preference(id) + "." + repo.lowercased())
    }
    static func sessionID() -> Int? {
        let file = AppPaths.workspace.appendingPathComponent("grotto/account/session.json")
        guard let data = try? Data(contentsOf:file),
              let info = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
              info["state"] as? String == "signed_in" else { return nil }
        return info["id"] as? Int
    }
    static func configure(_ id: Int, enabled: Bool) {
        let defaults = UserDefaults.standard
        defaults.set(enabled,forKey:preference(id))
        if !enabled {
            defaults.removeObject(forKey:preference(id) + ".new")
            defaults.removeObject(forKey:preference(id) + ".trustOwnDevices")
        }
    }
    func refresh() {
        next = .distantPast; nextDiscovery = .distantPast; nextOwner = .distantPast
        nextInactive = .distantPast
    }
    // Only newly started, empty, standalone conversations are registered by the UI.
    // Keep their IDs across a switch or restart until their first sent message.
    func track(_ key: CADProjectKey) {
        guard key.branch == "main", let id = Self.sessionID(), Self.enabled(id) else { return }
        let pref = Self.preference(id) + ".new"
        let defaults = UserDefaults.standard
        var drafts = defaults.stringArray(forKey:pref) ?? []
        if !drafts.contains(key.project) {
            drafts.append(key.project)
            defaults.set(drafts,forKey:pref)
        }
    }
    private func candidate(_ id: Int, saved: [JSONObject]) -> String? {
        let pref = Self.preference(id) + ".new"
        let defaults = UserDefaults.standard
        let old = defaults.stringArray(forKey:pref) ?? []
        guard !old.isEmpty else { return nil }
        var ready: String?
        let remaining = old.filter { project in
            guard !project.isEmpty, !project.contains("/"), ![".",".."].contains(project),
                  !saved.contains(where:{ $0["project"] as? String == project }) else { return false }
            let file = AppPaths.workspace.appendingPathComponent("desktop/conversations/\(project)/main.json")
            guard let data = try? Data(contentsOf:file),
                  let doc = try? JSONSerialization.jsonObject(with:data) as? JSONObject,
                  doc["project"] as? String == project, doc["designLink"] == nil,
                  doc["sharedGeneration"] == nil, (doc["branch"] as? String ?? "main") == "main" else { return false }
            guard ready == nil, (doc["pending"] as? [Any] ?? []).isEmpty,
                  doc["revision"] != nil || (doc["messages"] as? [JSONObject] ?? []).contains(where:{ $0["role"] as? String == "user" })
            else { return true }
            ready = project
            // Never retry a create automatically after an ambiguous network failure.
            return false
        }
        if remaining != old { defaults.set(remaining,forKey:pref) }
        return ready
    }

    private func exchange(_ name: String, id: Int, changed: () -> Void) async throws {
        guard Self.sessionID() == id else { return }
        saving = true
        defer { saving = false }
        let result = try await ShareCommand.call(["action":"sync","repo":name,
            "account_id":id,"confirm":true,"render":true])
        let state = result["state"] as? String ?? ""
        if ["conflict","received"].contains(state) || result["received_changes"] as? Bool == true { changed() }
        if state == "received" { awaiting.remove(name) }
        if let error = result["render_error"] as? String { errors[name] = error }
        else if state == "offline" { errors[name] = "Offline. Your saved changes will sync when you reconnect." }
        else if state == "conflict" { errors[name] = "Both copies are saved. Select Review changes to compare them." }
        else { errors.removeValue(forKey:name) }
    }

    func check(key: CADProjectKey?, busy: [String] = [], changed: @escaping () -> Void) {
        guard !running, Date() >= next else { return }
        next = Date().addingTimeInterval(15)
        guard let id = Self.sessionID() else {
            reviewCopies = [:]; syncedHeads = [:]; projectEdits = [:]
            label = "Connect GitHub"; problem = ""; account = nil; remote = []; return
        }
        let pending = Self.pendingReviews(AppPaths.workspace.appendingPathComponent("sharing"),account:id)
        if reviewCopies != pending { reviewCopies = pending }
        if account != id {
            account = id; syncedHeads = [:]; projectEdits = [:]; remote = []; invitationCount = 0; nextDiscovery = .distantPast
            errors.removeAll(); awaiting.removeAll(); label = "Checking GitHub…"
        }
        let defaults = UserDefaults.standard
        let since = Self.preference(id) + ".since"
        if defaults.object(forKey:since) == nil {
            // Fresh installations can request a user's existing private projects.
            // On upgrade, do not automatically enroll a Mac in previously skipped projects.
            let index = AppPaths.workspace.appendingPathComponent("desktop/conversations")
            let existing = (try? FileManager.default.contentsOfDirectory(atPath:index.path)) ?? []
            let fresh = existing.allSatisfy { name in
                let file = index.appendingPathComponent(name).appendingPathComponent("main.json")
                guard let data = try? Data(contentsOf:file),
                      let doc = try? JSONSerialization.jsonObject(with:data) as? JSONObject else { return false }
                return (doc["messages"] as? [Any])?.isEmpty == true && doc["revision"] == nil
            }
            defaults.set(fresh ? Date(timeIntervalSince1970:0) : Date(),forKey:since)
        }
        running = true
        Task {
            defer {
                running = false; saving = false
                // Give the open editor a turn even after a slow library request.
                next = max(next, Date().addingTimeInterval(1.5))
            }
            do {
                let list = try await ShareCommand.call(["action":"list"])
                guard Self.sessionID() == id else { return }
                let all = list["projects"] as? [JSONObject] ?? []
                let saved = all.filter { $0["uid"] as? Int == id }
                var heads = [CADProjectKey:String]()
                var edits = [String:TimeInterval]()
                for row in saved where row["state"] as? String == "synced" {
                    guard let project = row["project"] as? String,
                          let branch = row["branch"] as? String else { continue }
                    let key = CADProjectKey(project:project, branch:branch)
                    if let stamp = row["activity_at"] as? Double, stamp > 0 {
                        edits[LibraryEntry.design(key)] = stamp
                    }
                    if let revision = row["revision"] as? String, !revision.isEmpty { heads[key] = revision }
                }
                if projectEdits != edits { projectEdits = edits }
                if syncedHeads != heads { syncedHeads = heads }
                let names = Set(saved.compactMap { $0["repo"] as? String })
                awaiting.formIntersection(names)
                errors = errors.filter { !$0.key.contains("/") || names.contains($0.key) }
                if Self.wholeLibrary(id) {
                    var request: JSONObject = ["action":"library_sync","account_id":id]
                    if let key { request["active"] = key.project }
                    if !busy.isEmpty { request["busy"] = busy }
                    let result = try await ShareCommand.call(request)
                    guard Self.sessionID()==id else {return}
                    let changes = result["changes"] as? [JSONObject] ?? []
                    if changes.contains(where: { $0["state"] as? String == "active_update" }) {
                        activeUpdate += 1
                    }
                    if changes.contains(where: { ["published","received"].contains($0["state"] as? String ?? "") }) {
                        // The list above predates this transfer. Refresh the head and activity promptly.
                        savedWork()
                    }
                    if changes.contains(where:{ ["received","conflict"].contains($0["state"] as? String ?? "") }) {
                        changed()
                    }
                    problem = changes.compactMap { $0["message"] as? String }.first ?? ""
                    let waiting = saved.filter { $0["state"] as? String == "pending" }.count
                    if !problem.isEmpty { label = "Review sync" }
                    else if saved.contains(where:{$0["state"] as? String == "conflict"}) {label = "Review competing edits"}
                    else if waiting > 0 { label = "Project sync · \(waiting) waiting" }
                    else { label = "Project sync" }
                    return
                }
                if Self.enabled(id), let project = candidate(id,saved:all) {
                    label = "Saving privately…"; saving = true
                    do {
                        _ = try await ShareCommand.call(["action":"create","account_id":id,
                            "project":project,"scope":"workspace","auto_sync":true,"confirm":true])
                        errors.removeValue(forKey:"create")
                        label = "Saved to GitHub"; refresh()
                    } catch {
                        errors["create"] = "Open Share project to retry. " + error.localizedDescription
                        label = "Review sync"; problem = errors["create"] ?? ""
                    }
                    return
                }

                // Independent jobs. A revoked link or an old pending request must not
                // prevent another project from receiving changes.
                let auto = saved.filter { $0["auto_sync"] as? Bool == true }
                let synced = auto.filter { $0["state"] as? String == "synced" }
                let inactive = synced.filter {
                    guard let project = $0["project"] as? String else { return false }
                    return project != key?.project
                }
                if Date() >= nextInactive, !inactive.isEmpty,
                   let name = inactive[inactiveCursor % inactive.count]["repo"] as? String {
                    nextInactive = Date().addingTimeInterval(max(12,55 / Double(inactive.count)))
                    inactiveCursor += 1
                    do { try await exchange(name,id:id,changed:changed) }
                    catch { errors[name] = error.localizedDescription }
                }
                guard Self.sessionID() == id else { return }
                let pending = auto.filter { $0["state"] as? String == "pending" }
                if !pending.isEmpty, let name = pending[cursor % pending.count]["repo"] as? String {
                    cursor += 1
                    do {
                        let status = try await ShareCommand.status(name)
                        if status["approved"] as? Bool == true {
                            try await exchange(name,id:id,changed:changed)
                        } else { errors.removeValue(forKey:name) }
                    } catch { errors[name] = error.localizedDescription }
                }
                let owned = synced.filter { row in
                    guard let device = row["device"] as? String else { return false }
                    return device == row["owner_device"] as? String
                }
                if !owned.isEmpty, Date() >= nextOwner,
                   let name = owned[ownerCursor % owned.count]["repo"] as? String {
                    ownerCursor += 1
                    nextOwner = Date().addingTimeInterval(max(12,55 / Double(owned.count)))
                    do {
                        let status = try await ShareCommand.status(name)
                        let requests = status["requests"] as? [JSONObject] ?? []
                        if status["administrator"] as? Bool == true, !requests.isEmpty {
                            awaiting.insert(name)
                            if let fp = requests.first(where: { $0["github_id"] as? Int == id })?["device"] as? String,
                               Self.enabled(id), Self.trusted(id), Self.sessionID() == id {
                                _ = try await ShareCommand.call(["action":"approve","repo":name,
                                    "account_id":id,"device":fp,"confirm":true])
                                if requests.count == 1 { awaiting.remove(name) }
                            }
                        } else { awaiting.remove(name) }
                    } catch { errors[name] = error.localizedDescription }
                }
                if Date() >= nextDiscovery {
                    nextDiscovery = Date().addingTimeInterval(60)
                    let result = try await ShareCommand.grotto(["action":"shared"])
                    remote = result["projects"] as? [JSONObject] ?? []
                    invitationCount = (result["invitations"] as? [JSONObject])?.count ?? 0
                }
                guard Self.sessionID() == id else { return }
                let unseen = remote.filter { row in
                    guard let name = row["repo"] as? String else { return false }
                    return !names.contains(name)
                }
                let start = defaults.object(forKey:since) as? Date ?? .distantFuture
                if Self.enabled(id), let name = unseen.first(where: { item in
                    guard let name = item["repo"] as? String, item["owner_id"] as? Int == id,
                          let stamp = item["updated"] as? String,
                          let updated = ISO8601DateFormatter().date(from:stamp), updated >= start else { return false }
                    return !defaults.bool(forKey:Self.preference(id) + "." + name.lowercased())
                })?["repo"] as? String {
                    _ = try await ShareCommand.call(["action":"join","repo":name,"account_id":id,
                        "auto_sync":true,"confirm":true,"render":true])
                    changed(); next = .distantPast
                }
                let count = unseen.count + invitationCount
                problem = errors.values.sorted().first ?? ""
                if saved.contains(where: { $0["state"] as? String == "conflict" }) { label = "Review competing edits" }
                else if !errors.isEmpty { label = "Review sync" }
                else if !awaiting.isEmpty { label = "Approve a Mac" }
                else if !pending.isEmpty { label = "Project sync · \(pending.count) waiting" }
                else if count > 0 { label = "Project sync (\(count))" }
                else { label = "Project sync" }
            } catch {
                label = "GitHub needs attention"
                problem = error.localizedDescription
                next = Date().addingTimeInterval(60)
            }
        }
    }
}

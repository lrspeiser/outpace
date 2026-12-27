import SwiftUI

// Keep policy local to this Mac and the verified numeric account. Joining a
// teammate's repository and inviting users are always explicit sheet actions.
@MainActor final class GitHubProjects: ObservableObject {
    @Published var label = "Connect GitHub"
    @Published var problem = ""
    @Published var running = false
    private var next = Date.distantPast
    private var cursor = 0
    private var ownerCursor = 0
    private var newDrafts = [CADProjectKey:Int]()
    private var inactiveCursor = 0
    private var nextInactive = Date.distantPast
    private var nextDiscovery = Date.distantPast
    private var account: Int?
    private var remote = [JSONObject]()
    private var invitationCount = 0

    static func preference(_ id: Int) -> String { "Outpace.github.projects.\(id)" }
    static func enabled(_ id: Int) -> Bool { UserDefaults.standard.bool(forKey:preference(id)) }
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
    func refresh() { next = .distantPast; nextDiscovery = .distantPast }
    func track(_ key: CADProjectKey) {
        guard key.branch == "main", let id = Self.sessionID(), Self.enabled(id) else { return }
        newDrafts[key] = id
    }

    func check(key: CADProjectKey, revision: String?, draft: Bool, changed: @escaping () -> Void) {
        guard !running else { return }
        if draft && revision == nil && newDrafts[key] == nil && Date() >= next { track(key) }
        let create = revision != nil && newDrafts[key] != nil
        guard create || Date() >= next else { return }
        next = Date().addingTimeInterval(15)
        let draftOwner = create ? newDrafts.removeValue(forKey:key) : nil
        guard let id = Self.sessionID() else {
            label = "Connect GitHub"; problem = ""; account = nil; remote = []; return
        }
        if account != id {
            account = id; remote = []; invitationCount = 0; nextDiscovery = .distantPast
            label = "Checking GitHub…"
        }
        running = true
        Task {
            defer { running = false }
            do {
                let list = try await ShareCommand.call(["action":"list"])
                let saved = (list["projects"] as? [JSONObject] ?? []).filter { $0["uid"] as? Int == id }
                if draftOwner == id, let revision, Self.enabled(id), !saved.contains(where: {
                    $0["project"] as? String == key.project && $0["branch"] as? String == key.branch
                }) {
                    // Do not retry creation after an ambiguous network failure.
                    label = "Saving privately…"
                    _ = try await ShareCommand.call(["action":"create","account_id":id,
                        "project":key.project,"revision":revision,"auto_sync":true,"confirm":true])
                    label = "Saved to GitHub"; problem = ""; refresh(); return
                }
                if Date() >= nextDiscovery {
                    let result = try await ShareCommand.grotto(["action":"shared"])
                    remote = result["projects"] as? [JSONObject] ?? []
                    invitationCount = (result["invitations"] as? [JSONObject])?.count ?? 0
                    nextDiscovery = Date().addingTimeInterval(180)
                }
                guard Self.sessionID() == id else { return }
                let unseen = remote.filter { row in
                    guard let name = row["repo"] as? String else { return false }
                    return !saved.contains { $0["repo"] as? String == name }
                }
                let pending = saved.filter { $0["state"] as? String == "pending" && $0["auto_sync"] as? Bool == true }
                let count = unseen.count + invitationCount
                label = !pending.isEmpty ? "Waiting for approval" : count > 0 ? "GitHub projects (\(count))" : "GitHub projects"
                problem = ""
                if saved.contains(where: { $0["state"] as? String == "conflict" }) { label = "Review competing edits" }
                if !pending.isEmpty {
                    let item = pending[cursor % pending.count]; cursor += 1
                    if let repo = item["repo"] as? String {
                        let status = try await ShareCommand.status(repo)
                        if status["approved"] as? Bool == true {
                            let result = try await ShareCommand.call(["action":"sync","repo":repo,
                                "account_id":id,"confirm":true,"render":true])
                            if result["state"] as? String == "received" {
                                changed(); label = "Project downloaded"
                                if let error = result["render_error"] as? String { problem = error }
                            }
                        } else if status["owner_login"] as? String == status["login"] as? String {
                            label = "Open the original Mac"
                        }
                    }
                }
                guard Self.enabled(id), Self.sessionID() == id else { return }
                if let name = unseen.first(where: { item in
                    guard let name = item["repo"] as? String, item["owner_id"] as? Int == id else { return false }
                    return !UserDefaults.standard.bool(forKey:Self.preference(id) + "." + name.lowercased())
                })?["repo"] as? String {
                    _ = try await ShareCommand.call(["action":"join","repo":name,"account_id":id,
                        "auto_sync":true,"confirm":true,"render":true])
                    changed(); next = .distantPast
                }
                // Closed CAD designs can exchange accepted revisions. Whole conversation
                // projects still require the open, idle editor to protect unsent changes.
                if Date() >= nextInactive {
                    nextInactive = Date().addingTimeInterval(60)
                    let inactive = saved.filter {
                        $0["scope"] as? String == "cad" && $0["state"] as? String == "synced" &&
                        $0["auto_sync"] as? Bool == true && $0["project"] as? String != key.project
                    }
                    if !inactive.isEmpty, let repo = inactive[inactiveCursor % inactive.count]["repo"] as? String {
                        inactiveCursor += 1
                        let result = try await ShareCommand.call(["action":"sync","repo":repo,
                            "account_id":id,"confirm":true,"render":true])
                        if ["conflict","received"].contains(result["state"] as? String ?? "") { changed() }
                        if let error = result["render_error"] as? String { problem = error }
                    }
                }
                let owned = saved.filter { row in
                    guard let device = row["device"] as? String else { return false }
                    return device == row["owner_device"] as? String &&
                    row["state"] as? String == "synced" && row["auto_sync"] as? Bool == true &&
                    row["uid"] as? Int == id
                }
                guard !owned.isEmpty else { return }
                let item = owned[ownerCursor % owned.count]; ownerCursor += 1
                guard let name = item["repo"] as? String else { return }
                let status = try await ShareCommand.status(name)
                guard status["administrator"] as? Bool == true else { return }
                let requests = status["requests"] as? [JSONObject] ?? []
                if let fp = requests.first(where: { $0["github_id"] as? Int == id })?["device"] as? String,
                   Self.enabled(id), Self.sessionID() == id {
                    _ = try await ShareCommand.call(["action":"approve","repo":name,
                        "account_id":id,"device":fp,"confirm":true])
                } else if !requests.isEmpty { label = "Review device requests" }
            } catch {
                label = "GitHub needs attention"
                problem = error.localizedDescription
                next = Date().addingTimeInterval(60)
            }
        }
    }
}

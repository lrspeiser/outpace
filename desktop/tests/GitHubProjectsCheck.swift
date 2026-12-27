// Compile with Sources/GitHubProjects.swift only. No network or real credentials.
import Foundation

typealias JSONObject = [String: Any]
struct CADProjectKey: Hashable {
    let project: String
    var branch = "main"
}
enum AppPaths {
    static let workspace = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
}
@MainActor enum ShareCommand {
    static var saved = [JSONObject]()
    static var calls = [String]()
    static var approved = false
    static func call(_ params: JSONObject) async throws -> JSONObject {
        let action = params["action"] as! String
        if action == "list" { return ["projects":saved] }
        precondition(params["account_id"] as? Int == 731 && params["confirm"] as? Bool == true)
        if action == "create" {
            precondition(params["include_attachments"] == nil && params["scope"] as? String == "workspace"
                         && params["auto_sync"] as? Bool == true && params["project"] as? String == "fixture")
        } else { precondition(params["repo"] as? String == "mine") }
        if action == "approve" { precondition(params["device"] as? String == "laptop") }
        calls.append(action)
        return ["state":"received"]
    }
    static func grotto(_ params: JSONObject) async throws -> JSONObject {
        ["projects":[["repo":"other","owner_id":912],["repo":"mine","owner_id":731,"updated":"2026-04-01T00:00:00Z"]]]
    }
    static func status(_ repo: String) async throws -> JSONObject {
        ["administrator":true,"approved":approved,"requests":[["github_id":912,"device":"guest"],["github_id":731,"device":"laptop"]]]
    }
}
@main enum Check {
    @MainActor static func main() async throws {
        let dir = AppPaths.workspace.appendingPathComponent("grotto/account")
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
        defer { try? FileManager.default.removeItem(at: AppPaths.workspace) }
        try Data(#"{"state":"signed_in","id":731}"#.utf8).write(to:dir.appendingPathComponent("session.json"))
        let sync = GitHubProjects()
        let key = CADProjectKey(project:"fixture")
        let pref = GitHubProjects.preference(731)
        func clear() {
            for k in ["",".new",".since",".mine",".trustOwnDevices"] {
                UserDefaults.standard.removeObject(forKey:pref+k)
            }
        }
        clear()
        defer { clear() }
        func tick(_ active: CADProjectKey? = nil) async {
            sync.refresh()
            sync.check(key:active) {}
            while sync.running { await Task.yield() }
            precondition(sync.problem.isEmpty)
        }
        precondition(GitHubProjects.enabled(731) && !GitHubProjects.trusted(731))
        GitHubProjects.configure(731,enabled:false)
        await tick()
        precondition(ShareCommand.calls.isEmpty)
        GitHubProjects.configure(731,enabled:true)
        await tick()
        precondition(ShareCommand.calls == ["join"])
        ShareCommand.saved = [["repo":"mine","state":"pending","uid":731,"auto_sync":true]]
        await tick()
        precondition(ShareCommand.calls == ["join"])
        ShareCommand.approved = true
        await tick()
        precondition(ShareCommand.calls.last == "sync")
        let owned:JSONObject = ["repo":"mine","state":"synced","auto_sync":true,"uid":731,
                                "device":"root","owner_device":"root","project":"another","scope":"workspace"]
        ShareCommand.saved = [owned]
        await tick(key)
        precondition(ShareCommand.calls.last == "sync" && !ShareCommand.calls.contains("approve"))
        UserDefaults.standard.set(true,forKey:pref + ".trustOwnDevices")
        await tick(key)
        precondition(ShareCommand.calls.last == "approve")
        GitHubProjects.configure(731,enabled:false)
        let count = ShareCommand.calls.count
        await tick(CADProjectKey(project:"another"))
        precondition(ShareCommand.calls.count == count)
        await tick()
        precondition(ShareCommand.calls.count == count+1 && ShareCommand.calls.last == "sync")
        var paused = owned
        paused["auto_sync"] = false
        ShareCommand.saved = [paused,["repo":"not-mine","uid":888,"auto_sync":true,"state":"synced","project":"other"]]
        await tick()
        precondition(ShareCommand.calls.count == count+1)
        GitHubProjects.configure(731,enabled:true)
        let folder = AppPaths.workspace.appendingPathComponent("desktop/conversations/fixture")
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
        let file = folder.appendingPathComponent("main.json")
        try Data(#"{"project":"fixture","messages":[],"composerText":"unsent"}"#.utf8).write(to:file)
        sync.track(key)
        await tick(key)
        precondition(!ShareCommand.calls.contains("create"))
        try Data(#"{"project":"fixture","messages":[{"role":"user","text":"Help design this."}]}"#.utf8).write(to:file)
        let relaunched = GitHubProjects()
        relaunched.check(key:nil) {}
        while relaunched.running { await Task.yield() }
        await tick()
        precondition(ShareCommand.calls.filter { $0=="create" }.count == 1)
        GitHubProjects.ignore("mine",id:731,value:true)
        ShareCommand.saved = []
        await tick()
        precondition(ShareCommand.calls.filter { $0=="join" }.count == 1)
        print("PASS first saved message, relaunch, closed project sync, device review, account isolation, pause and disconnect")
    }
}

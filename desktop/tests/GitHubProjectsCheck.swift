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
            precondition(params["include_attachments"] == nil && params["scope"] == nil)
        } else { precondition(params["repo"] as? String == "mine") }
        if action == "approve" { precondition(params["device"] as? String == "laptop") }
        calls.append(action)
        return ["state":"received"]
    }
    static func grotto(_ params: JSONObject) async throws -> JSONObject {
        ["projects":[["repo":"other","owner_id":912],["repo":"mine","owner_id":731]]]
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
        func tick(_ revision: String? = nil) async {
            sync.refresh()
            sync.check(key:key,revision:revision,draft:revision == nil) {}
            while sync.running { await Task.yield() }
            precondition(sync.problem.isEmpty)
        }
        let pref = GitHubProjects.preference(731)
        UserDefaults.standard.removeObject(forKey:pref)
        UserDefaults.standard.removeObject(forKey:pref + ".mine")
        defer {
            UserDefaults.standard.removeObject(forKey:pref)
            UserDefaults.standard.removeObject(forKey:pref + ".mine")
        }
        await tick()
        precondition(ShareCommand.calls.isEmpty)
        UserDefaults.standard.set(true,forKey:pref)
        await tick()
        precondition(ShareCommand.calls == ["join"])
        ShareCommand.saved = [["repo":"mine","state":"pending","uid":731,"auto_sync":true]]
        await tick()
        precondition(ShareCommand.calls == ["join"])
        ShareCommand.approved = true
        await tick()
        precondition(ShareCommand.calls.last == "sync")
        ShareCommand.saved = [["repo":"mine","state":"synced","auto_sync":true,"uid":731,
                               "device":"root","owner_device":"root","project":"another"]]
        await tick()
        precondition(ShareCommand.calls.last == "approve")
        await tick("first")
        await tick("next")
        precondition(ShareCommand.calls.filter { $0=="create" }.count == 1)
        ShareCommand.saved = [["repo":"mine","state":"synced","auto_sync":true,"uid":731,
                               "scope":"cad","project":"other"]]
        let closed = GitHubProjects()
        closed.check(key:key,revision:"next",draft:false) {}
        while closed.running { await Task.yield() }
        precondition(ShareCommand.calls.last == "sync")
        GitHubProjects.ignore("mine",id:731,value:true)
        ShareCommand.saved = []
        await tick("next")
        precondition(ShareCommand.calls.filter { $0=="join" }.count == 1)
        print("GitHub project coordination passed")
    }
}

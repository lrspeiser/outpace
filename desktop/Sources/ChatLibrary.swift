import Foundation

struct CADProjectKey: Hashable {
    let project: String
    let branch: String

    init(project: String, branch: String = "main") {
        self.project = project
        self.branch = branch
    }
}

struct CADChatProject: Identifiable, Equatable {
    let id: CADProjectKey
    let title: String
    let revision: String?
    let previewRun: String?
    let referenceRun: String?
    let link: DesignLink?
    let threads: ProjectThreads
    let updated: TimeInterval
    let received: Bool

    init(_ history: CADChatHistory) {
        received = history.sharedGeneration != nil
        let sent = history.messages.compactMap(\.recorded_at).filter { $0.isFinite && $0 > 0 }.max()
        updated = sent ?? history.startedAt ?? 0
        id = history.key
        title = history.projectName
        threads = ProjectThreads(history)
        revision = history.revision
        previewRun = history.pendingOption(viewing:history.viewedRun)?.id
            ?? history.viewedRun
            ?? history.messages.last(where:{$0.iteration?.mesh_summary != nil})?.iteration?.id
            ?? history.flowStudies?.last?.checkpoint?.id
        // A shared or compacted example can lose its machine-local folder.
        // Resolve the original run against the example manifest and branch.
        referenceRun = history.revision == nil
            ? history.messages.first(where:{$0.role=="assistant" && $0.cadRun != nil})?.cadRun : nil
        link = history.designLink
    }
}

struct CADChatLibrary {
    private let directory: URL

    init(workspace: URL) {
        directory = workspace.appendingPathComponent("desktop", isDirectory: true)
    }

    private var activeFile: URL { directory.appendingPathComponent("chat-history.json") }
    private var conversations: URL { directory.appendingPathComponent("conversations", isDirectory: true) }

    var active: CADChatHistory? { load(activeFile) }

    func history(_ key: CADProjectKey) -> CADChatHistory? {
        guard let file = file(for: key), let saved = load(file), saved.key == key else { return nil }
        return saved
    }

    var projects: [CADChatProject] {
        let fm = FileManager.default
        let folders = (try? fm.contentsOfDirectory(at: conversations, includingPropertiesForKeys: nil,
                                                  options: .skipsHiddenFiles)) ?? []
        return folders.flatMap { folder -> [CADChatProject] in
            let files = (try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil,
                                                     options: .skipsHiddenFiles)) ?? []
            return files.compactMap { url in
                guard url.pathExtension == "json" else { return nil }
                let key = CADProjectKey(project: folder.lastPathComponent,
                                        branch: url.deletingPathExtension().lastPathComponent)
                return history(key).map(CADChatProject.init)
            }
        }
    }

    func save(_ history: CADChatHistory, activate: Bool = true) throws {
        guard let file = file(for: history.key) else { throw CocoaError(.fileWriteInvalidFileName) }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                                                withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        // Coordinate the last comparison and rename with incoming project sync.
        let lock = directory.appendingPathComponent(".conversation.lock")
        let fd = open(lock.path, O_CREAT | O_RDWR | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { throw CocoaError(.fileWriteNoPermission) }
        defer { close(fd) }
        guard flock(fd, LOCK_EX) == 0 else { throw CocoaError(.fileWriteUnknown) }
        let saved = load(file)
        if let generation = saved?.sharedGeneration, generation != history.sharedGeneration {
            throw ReviewError.invalid("A shared update arrived. Reopen this chat before saving.")
        }
        var latest = history
        if let saved { latest.messages = history.includingDeliveries(from:saved) }
        let bytes = try JSONEncoder().encode(latest)
        try bytes.write(to: file, options: .atomic)
        // Preserve the active snapshot so older McCAD versions can still open this conversation.
        if activate { try bytes.write(to: activeFile, options: .atomic) }
    }

    private func file(for key: CADProjectKey) -> URL? {
        guard [key.project, key.branch].allSatisfy({
            $0.range(of: "^[a-z][a-z0-9_-]{0,47}$", options: .regularExpression) != nil
        }) else { return nil }
        return conversations.appendingPathComponent(key.project, isDirectory: true)
            .appendingPathComponent(key.branch + ".json")
    }

    private func load(_ file: URL) -> CADChatHistory? {
        guard let data = try? Data(contentsOf: file) else { return nil }
        return try? JSONDecoder().decode(CADChatHistory.self, from: data)
    }
}

extension CADChatHistory {
    func includingDeliveries(from saved: Self) -> [CADChatMessage] {
        var ids = Set(messages.compactMap(\.chatID))
        let new = saved.messages.filter { row in
            guard (row.peerDelivery == true || row.viaMCP == true), let id = row.chatID else { return false }
            return ids.insert(id).inserted
        }
        guard !new.isEmpty else { return messages }
        var result = messages + new
        let indices = result.indices.filter { result[$0].chatID != nil }
        let ordered = indices.map { result[$0] }.sorted {
            ($0.recorded_at ?? 0, $0.chatID ?? "") < ($1.recorded_at ?? 0, $1.chatID ?? "")
        }
        for (i,row) in zip(indices,ordered) { result[i] = row }
        return result
    }
}

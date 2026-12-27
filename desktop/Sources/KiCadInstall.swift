import Foundation
import CryptoKit

/// An explicit, user-local install of the upstream universal Mac distribution.
/// Keep the URL, length and GitHub release asset digest pinned together.
struct KiCadInstall {
    static let release = "10.0.9"
    static let bytes: Int64 = 1_405_002_986
    static let digest = "1d4ee0a26649559b257616255f1efbfbf4094ebd3fe493bb72cf7a5a6a8ec742"
    static let source = URL(string:"https://github.com/KiCad/kicad-source-mirror/releases/download/10.0.9/kicad-unified-universal-10.0.9.dmg")!
    static let relativeCLI = "KiCad.app/Contents/MacOS/kicad-cli"
    let applications: URL
    let search: [URL]
    let files = FileManager.default
    var target: URL { applications.appendingPathComponent("KiCad") }

    struct Failure: LocalizedError {
        let message: String
        var errorDescription: String? { message }
        init(_ message: String) { self.message = message }
    }

    init(applications: URL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications"),
         search: [URL]? = nil) {
        self.applications = applications.standardizedFileURL
        if let search { self.search = search; return }
        let env = ProcessInfo.processInfo.environment
        var locations = [URL]()
        if let path = env["MCCAD_KICAD_CLI"], path.hasPrefix("/") { locations.append(URL(fileURLWithPath:path)) }
        for dir in (env["PATH"] ?? "").split(separator:":") where dir.hasPrefix("/") {
            locations.append(URL(fileURLWithPath:String(dir)).appendingPathComponent("kicad-cli"))
        }
        for root in [URL(fileURLWithPath:"/Applications"),applications] {
            locations.append(root.appendingPathComponent("KiCad/" + Self.relativeCLI))
            locations.append(root.appendingPathComponent(Self.relativeCLI))
        }
        self.search = locations
    }

    func detect() -> URL? {
        (search + [target.appendingPathComponent(Self.relativeCLI)]).first { files.isExecutableFile(atPath:$0.path) }
    }

    @discardableResult
    static func run(_ exe: String, _ args: [String], in folder: URL? = nil) throws -> String {
        let task = Process(), pipe = Pipe()
        task.executableURL = URL(fileURLWithPath:exe)
        task.arguments = args
        task.currentDirectoryURL = folder
        task.standardInput = FileHandle.nullDevice
        task.standardOutput = pipe
        task.standardError = pipe
        var env = ProcessInfo.processInfo.environment
        if let folder { env["KICAD_CONFIG_HOME"] = folder.path }
        task.environment = env
        try task.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        let output = String(decoding:data, as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines)
        guard task.terminationStatus == 0 else {
            throw Failure(URL(fileURLWithPath:exe).lastPathComponent + " failed. " + output.suffix(400))
        }
        return output
    }

    static func verify(_ url: URL) throws {
        let file = try FileHandle(forReadingFrom:url)
        defer { try? file.close() }
        var hash = SHA256()
        guard try file.seekToEnd() == bytes else { throw Failure("Incomplete KiCad download. Try again.") }
        try file.seek(toOffset:0)
        while let data = try file.read(upToCount:1024*1024), !data.isEmpty {
            try Task.checkCancellation()
            hash.update(data:data)
        }
        guard hash.finalize().map({ String(format:"%02x",$0) }).joined() == digest else {
            throw Failure("KiCad download did not match the release checksum. Nothing was installed.")
        }
    }

    func install(report: @Sendable (String) -> Void) async throws -> URL {
        if let existing = detect() { return existing }
        guard !files.fileExists(atPath:target.path) else { throw Failure("Check the existing KiCad folder in Applications. Outpace will not replace it.") }
        try files.createDirectory(at:applications,withIntermediateDirectories:true)
        if let space = try applications.resourceValues(forKeys:[.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage,
           space < 7_500_000_000 { throw Failure("Free at least 7.5 GB for the KiCad download and installation.") }
        let tmp = applications.appendingPathComponent(".outpace-kicad-" + UUID().uuidString)
        try files.createDirectory(at:tmp,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        let mount = tmp.appendingPathComponent("volume")
        var mounted = false
        defer {
            if mounted {
                do { try Self.run("/usr/bin/hdiutil",["detach",mount.path]); mounted = false }
                catch { NSLog("Eject the read-only KiCad volume at %@",mount.path) }
            }
            if !mounted { try? files.removeItem(at:tmp) }
        }
        report("Downloading KiCad " + Self.release + " · 1.41 GB")
        let (download,response) = try await URLSession.shared.download(from:Self.source)
        defer { try? files.removeItem(at:download) }
        guard (response as? HTTPURLResponse)?.statusCode == 200, response.url?.scheme == "https"
        else { throw Failure("Could not download KiCad. Check the connection and try again.") }
        report("Verifying KiCad download…")
        let disk = tmp.appendingPathComponent("KiCad.dmg")
        try files.moveItem(at:download,to:disk)
        try Self.verify(disk)
        try Self.run("/usr/bin/hdiutil",["attach","-readonly","-nobrowse","-mountpoint",mount.path,disk.path])
        mounted = true
        try Task.checkCancellation()
        report("Installing KiCad in your Applications folder…")
        let staged = tmp.appendingPathComponent("KiCad")
        try Self.run("/usr/bin/ditto",[mount.appendingPathComponent("KiCad").path,staged.path])
        try Self.run("/usr/bin/codesign",["--verify","--deep","--strict",staged.appendingPathComponent("KiCad.app").path])
        let version = try Self.run(staged.appendingPathComponent(Self.relativeCLI).path,["version"],in:tmp)
        guard version.split(separator:"\n").contains(Substring(Self.release)) else { throw Failure("KiCad version check failed.") }
        try Task.checkCancellation()
        if let existing = detect() { return existing }
        try files.moveItem(at:staged,to:target)
        return target.appendingPathComponent(Self.relativeCLI)
    }

    static func checkLamp(_ zip: URL, cli: URL) throws -> String {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:tmp,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        defer { try? FileManager.default.removeItem(at:tmp) }
        try run("/usr/bin/ditto",["-x","-k",zip.path,tmp.path])
        let root = tmp.appendingPathComponent("Daylight")
        let version = try run(cli.path,["version"],in:tmp).split(separator:"\n").last ?? "unknown"
        for (cmd,name) in [(["sch","erc"],"board.kicad_sch"),(["pcb","drc","--schematic-parity"],"board.kicad_pcb")] {
            try run(cli.path,cmd + ["--exit-code-violations","--output",name + ".txt",name],in:root)
        }
        return "KiCad " + version + " · ERC, DRC and schematic parity passed"
    }
}

import Foundation

// Exercise the same controller as the Mac window. Never write to a normal Applications folder.
@main @MainActor enum KiCadInstallCheck {
    static func main() async throws {
        guard CommandLine.arguments.count == 3 else {
            throw KiCadInstall.Failure("Supply a new scratch directory and Daylight-KiCad.zip.")
        }
        let root = URL(fileURLWithPath: CommandLine.arguments[1]).standardizedFileURL
        let zip = URL(fileURLWithPath: CommandLine.arguments[2]).standardizedFileURL
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        let installer = KiCadInstall(applications: root, search: [])
        let setup = LampSetup(installer: installer)
        precondition(setup.cli == nil)
        do {
            try KiCadInstall.verify(zip)
            fatalError("Truncated download accepted")
        } catch is KiCadInstall.Failure {}
        for pass in 1...2 {
            print(setup.note)
            setup.check(zip)
            var last = ""
            while setup.running {
                if setup.note != last { last = setup.note; print(last) }
                if pass == 2 { precondition(!setup.note.contains("Downloading")) }
                try await Task.sleep(nanoseconds: 200_000_000)
            }
            print(setup.note)
            precondition(setup.cli != nil && setup.note.hasSuffix("passed"))
        }
        let found = try await installer.install { _ in fatalError("Downloaded twice") }
        precondition(found == setup.cli)
    }
}

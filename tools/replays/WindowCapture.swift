// Only the frontmost large window belonging to the isolated Outpace process.
// No desktop capture, app view snapshots, cursor drawing or composited CAD.
import AppKit
import Foundation

@main enum WindowCapture {
    static func main() async throws {
        let args = CommandLine.arguments
        guard args.count == 3, let pid = Int32(args[1]), pid > 0 else { exit(2) }
        let dest = URL(fileURLWithPath: args[2])
        let expected = dest.appendingPathComponent("test").standardizedFileURL
        guard NSRunningApplication(processIdentifier: pid)?.executableURL?.standardizedFileURL == expected
        else { throw CocoaError(.fileReadNoPermission) }
        func flag(_ name: String) -> Bool {
            FileManager.default.fileExists(atPath: dest.appendingPathComponent(name).path)
        }
        let folder = dest.appendingPathComponent("frames")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        while !flag("end") && kill(pid, 0) == 0 {
            let t = ProcessInfo.processInfo.systemUptime
            let rows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], 0)
                as? [[String: Any]] ?? []
            guard let row = rows.first(where: { row in
                guard (row["kCGWindowOwnerPID"] as? NSNumber)?.int32Value == pid,
                      let b = row["kCGWindowBounds"] as? [String: Any] else { return false }
                return (b["Width"] as? NSNumber)?.intValue ?? 0 > 680
                    && (b["Height"] as? NSNumber)?.intValue ?? 0 > 390
            }), let id = (row["kCGWindowNumber"] as? NSNumber)?.uint32Value else {
                try await Task.sleep(nanoseconds: 200_000_000)
                continue
            }
            let target = folder.appendingPathComponent(String(format: "%.6f.jpg", t))
            let shot = Process()
            shot.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
            shot.arguments = ["-l", String(id), "-x", "-o", "-t", "jpg", target.path]
            try shot.run()
            shot.waitUntilExit()
            if shot.terminationStatus != 0 { throw CocoaError(.fileReadUnknown) }
            let delay = flag("slow") ? 1.7 : (flag("idle") ? 3.0 : 0.155)
            let remaining = delay - (ProcessInfo.processInfo.systemUptime - t)
            try await Task.sleep(nanoseconds: UInt64(max(0.02, remaining) * 1e9))
        }
    }
}

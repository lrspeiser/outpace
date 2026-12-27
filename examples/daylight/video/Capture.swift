import AppKit
import SwiftUI

/// Render the actual Mac footer in a private window without running an installation.
@main @MainActor enum Capture {
    static func main() throws {
        let args = CommandLine.arguments
        let archive = URL(fileURLWithPath: args[1]).standardizedFileURL
        let folder = archive.deletingLastPathComponent()
        let absent = KiCadInstall(applications: folder.appendingPathComponent("empty"), search: [])
        let detected = KiCadInstall()
        precondition(absent.detect() == nil && detected.detect() != nil)
        _ = NSApplication.shared
        for (name, installer) in [("install",absent),("check",detected)] {
            let content = LampTools(archive: archive, installer: installer)
                .frame(width: 772, height: 60)
                .background(Color(red: 0.07, green: 0.15, blue: 0.18))
                .preferredColorScheme(.dark)
            let view = NSHostingView(rootView:content)
            let frame = NSRect(x:0,y:0,width:772,height:60)
            let window = NSWindow(contentRect:frame,styleMask:.borderless,backing:.buffered,defer:false)
            window.appearance = NSAppearance(named:.darkAqua)
            window.contentView = view
            view.frame = frame
            window.display()
            view.layoutSubtreeIfNeeded()
            guard let rep = view.bitmapImageRepForCachingDisplay(in:frame) else { fatalError() }
            view.cacheDisplay(in:frame,to:rep)
            try rep.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(name + ".png"))
        }
    }
}

import AppKit
import CryptoKit

/// Local confirmation is a native action. Chat, links and MCP can only prepare a file.
@MainActor enum FormReview {
    private struct Review: Decodable {
        let serial, image, label, summary: String
        let allowed, already_requested: Bool
    }

    static func present(_ receipt: ManufacturingReceipt, _ file: ManufacturingReceipt.File, url:URL) async throws -> Bool {
        let folder = url.deletingLastPathComponent()
        guard FileManager.default.fileExists(atPath:folder.appendingPathComponent("review.proof").path) else {
            return true // Earlier builds stay reviewable in PreForm.
        }
        var request:JSONObject = ["action":"form_job","folder":receipt.folder,"digest":file.sha256,"run":receipt.run]
        let data = try await DesktopWorkflowCommand.run(request)
        let review = try JSONDecoder().decode(Review.self,from:data)
        let picture = folder.appendingPathComponent("Review.png")
        let bytes = try Data(contentsOf:picture)
        guard SHA256.hash(data:bytes).map({String(format:"%02x",$0)}).joined() == review.image,
              let image = NSImage(data:bytes) else {
            throw ReviewError.invalid("Generate a fresh print preview to review this job.")
        }
        let preview = NSImageView(frame:NSRect(x:0,y:0,width:395,height:315))
        preview.image = image
        preview.imageScaling = .scaleProportionallyUpOrDown
        preview.setAccessibilityLabel("PreForm view of this supported build")
        let sheet = NSAlert()
        sheet.accessoryView = preview
        sheet.messageText = review.label
        sheet.informativeText = review.serial + "\n" + (review.already_requested ?
            "A send was already requested. Check the printer queue before preparing another." : review.summary)
        sheet.addButton(withTitle:"Close")
        sheet.addButton(withTitle:"Open in PreForm")
        if review.allowed { sheet.addButton(withTitle:"Send to queue…") }
        switch sheet.runModal() {
        case .alertSecondButtonReturn: return true
        case .alertThirdButtonReturn where review.allowed: break
        default: return false
        }
        let prompt = NSAlert()
        prompt.messageText = "Send this build to " + review.serial + "?"
        prompt.informativeText = review.label + "\nQueue one copy of the build shown here. Changes in a separate PreForm window are excluded. Start printing at the machine."
        prompt.addButton(withTitle:"Cancel")
        prompt.addButton(withTitle:"Send to queue")
        guard prompt.runModal() == .alertSecondButtonReturn else {return false}
        request["serial"] = review.serial
        request["confirm_queue"] = true
        let progress = NSPanel(contentRect:NSRect(x:0,y:0,width:360,height:72),styleMask:[.titled],backing:.buffered,defer:false)
        progress.title = "Checking the printer and sending the file…"
        let indicator = NSProgressIndicator(frame:NSRect(x:20,y:25,width:320,height:20))
        indicator.isIndeterminate = true
        progress.contentView?.addSubview(indicator)
        progress.center()
        progress.orderFront(nil)
        indicator.startAnimation(nil)
        defer { progress.orderOut(nil) }
        let result = try await DesktopWorkflowCommand.run(request)
        guard let response = try JSONSerialization.jsonObject(with:result) as? JSONObject,
              let id = response["job_id"] as? String, !id.isEmpty else {
            throw ReviewError.invalid("Couldn’t verify delivery. Check the printer queue before retrying.")
        }
        progress.orderOut(nil)
        let done = NSAlert()
        done.messageText = "Queued on " + review.serial
        done.informativeText = "Check the build platform and resin before starting at the printer.\nJob " + id
        done.runModal()
        return false
    }
}

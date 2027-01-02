import SwiftUI
import AppKit
import PDFKit

/// The read surface is a single native selection. Buttons are siblings of the
/// glyphs, so dragging through several messages never selects UI labels or icons.
struct TranscriptEntry: Equatable, Identifiable {
    let id: String
    let author: String
    let text: String
    var mine = false
    var update = false
    var literal = false
    var itemized = false
    var visual:ChatVisual?
    var makePlan: MakePlan?
    var modelID: ObjectIdentifier?
    var panelHeight: CGFloat? { makePlan != nil ? MakePreview.height : research?.height ?? visual?.height }
    var current = false
    var export: ManufacturingReceipt?
    var returnToMake = false
    var fileLibrary = false
    var research: ResearchFinding?
    var canReply = false
    var action: String?
    var symbol = "arrow.up.right.square"
    var summary: String?
    var foldable = false
    var expanded = false
    var button: String?
    var buttonID = ""
    var isArrival = false
    var arrivalNote:String?

    var source: String { author + "\n" + text }
}

struct ChatTranscript: NSViewRepresentable {
    @AppStorage(PrinterApp.preference) private var printerPreference = ""
    let identity: String
    let entries: [TranscriptEntry]
    var jump:String?
    var ticket:UUID?
    var references: [WorkflowFile] = []
    let action: (String) -> Void
    let toggleReply: (String) -> Void
    var makeModel: ReviewScene?
    var expand: ((ExpandedVisual)->Void)? = nil
    let reuse: ((String) -> Void)?
    var choose: ((String,String) -> Void)? = nil

    func sizeThatFits(_ proposal:ProposedViewSize, nsView:NSScrollView, context:Context) -> CGSize? {
        guard let width = proposal.width, let height = proposal.height,
              width.isFinite, height.isFinite else { return nil }
        return CGSize(width:width,height:height)
    }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = TranscriptScroll()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        let storage = NSTextStorage()
        let layout = NSLayoutManager()
        storage.addLayoutManager(layout)
        let container = NSTextContainer(containerSize: NSSize(width: 350, height: CGFloat.greatestFiniteMagnitude))
        layout.addTextContainer(container)
        container.widthTracksTextView = true
        let view = TranscriptView(frame: NSRect(x:0,y:0,width:350,height:1), textContainer:container)
        view.minSize = .zero
        view.maxSize = NSSize(width:CGFloat.greatestFiniteMagnitude,height:CGFloat.greatestFiniteMagnitude)
        view.isVerticallyResizable = true
        view.isHorizontallyResizable = false
        // Resize in fit(to:) after recording the line the reader is on.
        view.autoresizingMask = []
        view.textContainerInset = NSSize(width:12,height:14)
        view.drawsBackground = false
        view.isEditable = false
        view.isSelectable = true
        view.isRichText = true
        view.usesFindBar = true
        view.linkTextAttributes = [.foregroundColor:NSColor(OutpacePalette.teal),
                                   .underlineStyle:NSUnderlineStyle.single.rawValue]
        view.setAccessibilityIdentifier("thread-transcript")
        view.setAccessibilityLabel("Conversation")
        scroll.documentView = view
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        guard let view = scroll.documentView as? TranscriptView else { return }
        view.references = references
        view.makeModel = makeModel
        view.openItem = action
        view.toggleReply = toggleReply
        view.expand = expand
        view.reuse = reuse
        view.choose = choose
        view.render(entries, identity: identity, printer:printerPreference)
        view.requestJump(jump,ticket:ticket)
    }
}

final class TranscriptScroll: NSScrollView {
    private lazy var latest: NSButton = {
        let button = NSButton(title:"↓ Latest",target:self,action:#selector(goToLatest))
        button.bezelStyle = .rounded
        button.controlSize = .small
        button.setAccessibilityIdentifier("chat-latest")
        button.setAccessibilityLabel("Jump to latest message")
        button.toolTip = "Jump to the newest message and follow replies"
        button.sizeToFit()
        button.isHidden = true
        addSubview(button)
        return button
    }()
    override init(frame frameRect:NSRect) {
        super.init(frame:frameRect)
        // Unlike clip-view bounds notifications this excludes window resizing,
        // layout changes and divider drags that occur while the mouse is down.
        NotificationCenter.default.addObserver(self,selector:#selector(userScrolled),
            name:NSScrollView.didLiveScrollNotification,object:self)
    }
    required init?(coder: NSCoder) { fatalError("Create the transcript in code") }

    @objc private func userScrolled() {
        (documentView as? TranscriptView)?.trackPosition()
    }
    @objc private func goToLatest() {
        (documentView as? TranscriptView)?.resumeFollowing()
    }
    func showLatest(_ show:Bool) { latest.isHidden = !show }
    override func reflectScrolledClipView(_ clipView:NSClipView) {
        super.reflectScrolledClipView(clipView)
        if let event = NSApp.currentEvent, event.type == .keyDown,
           [115,116,119,121,125,126].contains(event.keyCode),
           window?.firstResponder === documentView { userScrolled() }
    }
    override func layout() {
        super.layout()
        (documentView as? TranscriptView)?.fit(to:contentSize)
        if !latest.isHidden {
            let area = contentView.frame
            latest.setFrameOrigin(.init(x:area.midX - latest.frame.width/2,
                y:isFlipped ? area.maxY-latest.frame.height-8 : area.minY+8))
        }
    }
}

@MainActor final class TranscriptView: NSTextView {
    var references: [WorkflowFile] = []
    private var sourceWindow: NSWindow?
    override func clicked(onLink link: Any, at charIndex: Int) {
        guard let url = link as? URL, url.scheme == "outpace-pdf" else {
            super.clicked(onLink:link, at:charIndex)
            return
        }
        guard let file = references.first(where: { $0.id == url.host && $0.media_type == "application/pdf" }),
              let index = Int(url.lastPathComponent), index > 0,
              let pdf = PDFDocument(url:file.localFile), index <= pdf.pageCount,
              let page = pdf.page(at:index-1) else { NSSound.beep(); return }
        let panel = sourceWindow ?? NSWindow(contentRect:NSRect(x:0,y:0,width:750,height:800),
            styleMask:[.titled,.resizable,.closable], backing:.buffered, defer:false)
        panel.isReleasedWhenClosed = false
        if sourceWindow == nil { panel.center() }
        sourceWindow = panel
        panel.title = "\(file.filename) · \(index) / \(pdf.pageCount)"
        let reader = PDFView(frame:panel.contentView!.bounds)
        panel.contentView = reader
        reader.displayMode = .singlePage
        reader.document = pdf
        reader.autoScales = true
        reader.go(to:page)
        let query = URLComponents(url:url,resolvingAgainstBaseURL:false)?.queryItems?.first(where:{$0.name=="q"})?.value
        var terms = query.map { [$0] } ?? []
        // A page-only citation can still name the exact section in its visible title.
        if terms.isEmpty, let storage = textStorage, storage.length > charIndex, charIndex >= 0 {
            var range = NSRange()
            if storage.attribute(.link,at:charIndex,effectiveRange:&range) != nil {
                let title = storage.attributedSubstring(from:range).string
                let section = title.components(separatedBy:"·")[0].trimmingCharacters(in:.whitespacesAndNewlines)
                if section.count >= 3 && !section.lowercased().hasPrefix("page ") { terms.append(section) }
                // For descriptive titles, find an exact identifier from the cited paragraph.
                let text = storage.string as NSString
                let paragraph = text.paragraphRange(for:range)
                let excerpt = text.substring(with:NSRange(location:paragraph.location,length:range.location-paragraph.location))
                let ids = excerpt.matches(of:#/\b[A-Z]{1,5}[-.]?[0-9]{1,6}[A-Z]?\b/#)
                terms += ids.suffix(6).reversed().map { String($0.output) }
            }
        }
        if let words = page.string as NSString? {
            for term in terms where !term.isEmpty {
                let literal = NSRegularExpression.escapedPattern(for:term)
                let pos = words.range(of:"(?<![A-Za-z0-9])" + literal + "(?![A-Za-z0-9])",
                                      options:[.regularExpression,.caseInsensitive])
                if pos.location != NSNotFound,let selection = page.selection(for:pos) {
                    selection.color = .systemYellow
                    reader.highlightedSelections = [selection]
                    break
                }
            }
        }
        panel.makeKeyAndOrderFront(nil)
    }

    private(set) var rows = [TranscriptEntry]()
    private var threadID = ""
    private var offsets = [Int]()
    private var controls = [NSButton]()
    weak var makeModel: ReviewScene?
    var openItem: ((String) -> Void)?
    var toggleReply: ((String) -> Void)?
    var reuse: ((String) -> Void)?
    var choose: ((String,String) -> Void)?
    var expand: ((ExpandedVisual)->Void)?
    private var panels = [Int:NSView]()
    private var pendingScroll = false
    private var jumpID:String?
    private var jumpTicket:UUID?
    private var jumpPending=false
    func requestJump(_ id:String?,ticket:UUID?) {
        if jumpID != id || ticket != jumpTicket {
            let explicit = ticket != jumpTicket
            jumpID=id; jumpTicket=ticket
            jumpPending = id != nil && (explicit || followReplies)
            if jumpPending {
                readingLine = nil
                visualAnchor = nil
                enclosingScrollView?.needsLayout = true
            }
        }
    }

    override func drawBackground(in rect:NSRect) {
        super.drawBackground(in:rect)
        guard let layoutManager else {return}
        for i in rows.indices where rows[i].isArrival && offsets.indices.contains(i) {
            let end=i+1<offsets.count ? offsets[i+1] : (textStorage?.length ?? 0)
            guard end>offsets[i], end<=string.utf16.count else {continue}
            let first=layoutManager.glyphIndexForCharacter(at:offsets[i])
            let last=layoutManager.glyphIndexForCharacter(at:end-1)
            let top=layoutManager.lineFragmentRect(forGlyphAt:first,effectiveRange:nil).minY+textContainerOrigin.y-4
            let bottom=layoutManager.lineFragmentRect(forGlyphAt:last,effectiveRange:nil).maxY+textContainerOrigin.y+2
            let box=NSRect(x:5,y:top,width:max(1,bounds.width-10),height:bottom-top)
            guard rect.intersects(box) else {continue}
            let ink=NSColor(OutpacePalette.teal)
            ink.withAlphaComponent(0.12).setFill()
            NSBezierPath(roundedRect:box,xRadius:7,yRadius:7).fill()
            ink.setFill()
            NSBezierPath(roundedRect:NSRect(x:5,y:top,width:3,height:bottom-top),xRadius:1.5,yRadius:1.5).fill()
        }
    }
    private var followReplies = true
    private var lastSize = CGSize.zero

    private var visualAnchor:(id:String,inset:CGFloat)?

    private func show(_ visual:ExpandedVisual, in id:String) {
        // Remember the position before AppKit reflows the text at the new width.
        if let index = rows.firstIndex(where: { $0.id == id }), let panel = panels[index] {
            visualAnchor = (id,panel.frame.minY - visibleRect.minY)
            followReplies = false
            pendingScroll = false
        }
        expand?(visual)
    }

    private struct ReadingLine {
        let id: String
        let offset: Int
        let inset: CGFloat
    }
    private var readingLine: ReadingLine?
    private var fitting = false

    func resumeFollowing() {
        followReplies = true
        pendingScroll = true
        readingLine = nil
        visualAnchor = nil
        jumpPending = false
        enclosingScrollView?.needsLayout = true
    }

    private func currentLine() -> ReadingLine? {
        guard let layoutManager, let textContainer, layoutManager.numberOfGlyphs > 0 else { return nil }
        let point = NSPoint(x:0,y:max(0,visibleRect.minY-textContainerOrigin.y+1))
        let glyph = min(layoutManager.numberOfGlyphs-1,layoutManager.glyphIndex(for:point,in:textContainer))
        let character = layoutManager.characterIndexForGlyph(at:glyph)
        guard let index = offsets.lastIndex(where:{ $0 <= character }), rows.indices.contains(index) else {return nil}
        let line = layoutManager.lineFragmentRect(forGlyphAt:glyph,effectiveRange:nil)
        return ReadingLine(id:rows[index].id,offset:character-offsets[index],
                           inset:line.minY+textContainerOrigin.y-visibleRect.minY)
    }

    func trackPosition() {
        guard !fitting else { return }
        visualAnchor = nil
        pendingScroll = false
        jumpPending = false
        followReplies = visibleRect.maxY >= bounds.height - 12
        readingLine = followReplies ? nil : currentLine()
        (enclosingScrollView as? TranscriptScroll)?.showLatest(!followReplies)
    }

    override func copy(_ sender: Any?) {
        let selection = selectedRange()
        guard selection.length > 0 else { return }
        // A complete selection preserves the source Markdown including tables.
        let text = selection.length == (string as NSString).length
            ? rows.map(\.source).joined(separator:"\n\n")
            : (string as NSString).substring(with: selection)
        putOnClipboard(text)
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        let menu = NSMenu()
        let index = characterIndexForInsertion(at: convert(event.locationInWindow, from:nil))
        if let row = offsets.lastIndex(where: { $0 <= index }) {
            menu.addItem(withTitle:"Copy message", action:#selector(copyRow(_:)),keyEquivalent:"").tag = row
            if let title = rows[row].destination {
                menu.addItem(withTitle:title,action:#selector(openSaved(_:)),keyEquivalent:"").tag = row
            }
            if reuse != nil && rows[row].mine {
                menu.addItem(withTitle:"Edit and resend…",action:#selector(editRow(_:)),keyEquivalent:"").tag = row
            }
        }
        menu.addItem(withTitle:"Select All",action:#selector(selectAll(_:)),keyEquivalent:"a")
        if selectedRange().length > 0 {
            menu.addItem(withTitle:"Copy",action:#selector(copy(_:)),keyEquivalent:"c")
        }
        for item in menu.items { item.target = self }
        return menu
    }

    @objc private func editRow(_ sender:NSMenuItem) {
        if rows.indices.contains(sender.tag) { reuse?(rows[sender.tag].text) }
    }

    @objc private func copyRow(_ sender: NSObject) {
        let index = (sender as? NSButton)?.tag ?? (sender as? NSMenuItem)?.tag ?? -1
        guard rows.indices.contains(index) else { return }
        putOnClipboard(rows[index].text)
        if let button = sender as? NSButton {
            let image = NSImage(systemSymbolName:"doc.on.doc",accessibilityDescription:"Copy message")
            button.image = NSImage(systemSymbolName:"checkmark", accessibilityDescription:"Copied")
            DispatchQueue.main.asyncAfter(deadline:.now()+1) { [weak button] in
                button?.image = image
            }
        }
    }

    @objc private func openSaved(_ sender:NSMenuItem) {
        guard rows.indices.contains(sender.tag) else {return}
        openItem?(rows[sender.tag].id)
    }

    @objc private func openRow(_ sender:NSButton) {
        guard rows.indices.contains(sender.tag) else { return }
        if sender.identifier?.rawValue == "chat-expand-reply" { toggleReply?(rows[sender.tag].id) }
        else { openItem?(rows[sender.tag].id) }
    }

    @objc private func exportFile(_ sender:NSButton) {
        guard rows.indices.contains(sender.tag), let receipt = rows[sender.tag].export,
              let file = receipt.primary else { return }
        let action: ManufacturingReceipt.Action = sender.identifier?.rawValue == "chat-open-bambu" ? .studio : (sender.identifier?.rawValue == "chat-open-preform" ? .preform : .save)
        sender.isEnabled = false
        Task { @MainActor in
            defer { sender.isEnabled = true }
            do {
                _ = try await receipt.use(file,action:action)
            } catch {
                let alert = NSAlert()
                alert.messageText = "Couldn’t use " + file.filename
                alert.informativeText = error.localizedDescription
                if let window = sender.window { _ = await alert.beginSheetModal(for:window) }
                else { alert.runModal() }
            }
        }
    }

    @objc private func openShopFiles(_ sender:NSButton) {
        guard rows.indices.contains(sender.tag),let receipt=rows[sender.tag].export,
              let window,window.attachedSheet==nil else{return}
        let sheet=NSPanel(contentRect:NSRect(x:0,y:0,width:min(1100,window.frame.width-16),
                                           height:min(784,window.frame.height-64)),
                          styleMask:[.titled,.resizable,.closable],backing:.buffered,defer:false)
        sheet.title=receipt.label+" · Shop review"
        sheet.isReleasedWhenClosed=false
        sheet.contentView=NSHostingView(rootView:ShopFilesReview(receipt:receipt) { [weak sheet] in
            if let sheet {sheet.sheetParent?.endSheet(sheet)}
        })
        window.beginSheet(sheet)
    }

    private func addRowControl(_ index:Int,_ title:String,_ id:String,more:Bool = false) {
        let button = NSButton(title:title,target:self,action:more ? #selector(openRow(_:)) : #selector(exportFile(_:)))
        button.tag = index
        if id == "chat-review-drawing" {button.action = #selector(openShopFiles(_:))}
        button.identifier = NSUserInterfaceItemIdentifier(id)
        button.setAccessibilityIdentifier(id)
        button.setAccessibilityLabel(title)
        button.toolTip = title
        button.bezelStyle = .rounded
        button.controlSize = .small
        button.font = NSFont.systemFont(ofSize:12,weight:.medium)
        if id == "chat-open-bambu" || id == "chat-open-preform" { button.bezelColor = NSColor(OutpacePalette.teal) }
        controls.append(button)
        addSubview(button)
    }

    private func addControl(_ index:Int, title:String, symbol:String, action:Selector) {
        let button = NSButton(image:NSImage(systemSymbolName:symbol, accessibilityDescription:title) ?? NSImage(),
                              target:self,action:action)
        button.tag = index
        button.toolTip = title
        button.isBordered = false
        button.contentTintColor = action == #selector(copyRow(_:)) ? .secondaryLabelColor : NSColor(OutpacePalette.teal)
        button.setAccessibilityLabel(title)
        button.setAccessibilityIdentifier(action == #selector(copyRow(_:)) ? "copy-message" : "open-attachment")
        controls.append(button)
        addSubview(button)
    }

    func fit(to size:CGSize) {
        guard size.width > 80, size.height > 0, let layoutManager, let textContainer else { return }
        guard !fitting else { return }
        fitting = true
        defer {
            fitting = false
            (enclosingScrollView as? TranscriptScroll)?.showLatest(!followReplies && visibleRect.maxY < bounds.height - 12)
        }
        if frame.width != size.width { setFrameSize(NSSize(width:size.width,height:frame.height)) }
        layoutManager.ensureLayout(for:textContainer)
        // The trailing newline's extra insertion line inherits a research panel's
        // height. Stop at the last real line so it doesn't push the finding away.
        let count = layoutManager.numberOfGlyphs
        let endY = count > 0 ? layoutManager.lineFragmentRect(forGlyphAt:count-1,effectiveRange:nil).maxY : 0
        let height = max(size.height,ceil(endY + 2 * textContainerInset.height + 18))
        if height != frame.height { setFrameSize(NSSize(width:size.width,height:height)) }
        for (index,panel) in panels where rows.indices.contains(index) {
            guard let panelHeight = rows[index].panelHeight else { continue }
            let end = index+1 < offsets.count ? offsets[index+1] : textStorage?.length ?? 0
            let last = layoutManager.glyphIndexForCharacter(at:end-1)
            let line = layoutManager.lineFragmentRect(forGlyphAt:last,effectiveRange:nil)
            panel.frame = CGRect(x:textContainerOrigin.x + 4, y:textContainerOrigin.y + line.minY,
                                 width:max(50,size.width - 2 * textContainerOrigin.x - 14),height:panelHeight).integral
        }
        var fileX:CGFloat = 0
        for button in controls where offsets.indices.contains(button.tag) {
            let row = rows[button.tag]
            if (row.export != nil || row.summary != nil || row.button != nil) && button.action != #selector(copyRow(_:)) {
                let end = button.tag+1 < offsets.count ? offsets[button.tag+1] : textStorage?.length ?? 0
                let last = layoutManager.glyphIndexForCharacter(at:end-1)
                let line = layoutManager.lineFragmentRect(forGlyphAt:last,effectiveRange:nil)
                if row.button != nil || row.summary != nil || button.identifier?.rawValue == "chat-save-export" { fileX = textContainerOrigin.x }
                let narrow = size.width < 372
                if button.identifier?.rawValue == "chat-export-formats" {
                    button.title = narrow ? "…" : "All files…"
                    button.toolTip = "All files and formats"
                }
                let width: CGFloat
                switch button.identifier?.rawValue {
                case _ where row.button != nil: width = min(size.width-35, max(120,button.intrinsicContentSize.width+10))
                case "chat-expand-reply": width = 122
                case "chat-open-preform": width = row.export?.isForm == true ? 144 : row.returnToMake ? 74 : 144
                case "chat-open-bambu":
                    if row.returnToMake {
                        button.title = narrow ? "Studio" : "Bambu Studio"
                        button.toolTip = "Open in Bambu Studio"
                        width = narrow ? 62 : 104
                    } else { width = narrow ? 155 : 164 }
                case "chat-save-export": width = narrow ? 88 : 97
                case "chat-review-drawing": width = narrow ? 85 : 104
                case "chat-return-make":
                    button.title = narrow ? "Make" : "Open in Make"
                    width = narrow ? 60 : 113
                default: width = narrow ? 32 : 86
                }
                if narrow && fileX == textContainerOrigin.x { fileX = 5 }
                button.frame = NSRect(x:fileX,y:textContainerOrigin.y + line.midY - 13,width:width,height:26).integral
                fileX += width + (narrow ? 0 : 3)
                continue
            }
            let glyph = layoutManager.glyphIndexForCharacter(at:offsets[button.tag])
            let line = layoutManager.lineFragmentRect(forGlyphAt:glyph, effectiveRange:nil)
            let baseline = line.minY + layoutManager.location(forGlyphAt:glyph).y
            let x = bounds.width - (button.action == #selector(copyRow(_:)) ? 38 : 66)
            var top = baseline - 17
            // Put the action at the foot of a reply longer than the viewport.
            // It remains reachable when the chat scrolls to the newest answer.
            let end = button.tag+1 < offsets.count ? offsets[button.tag+1] : textStorage?.length ?? 0
            if end > offsets[button.tag] {
                let last = layoutManager.glyphIndexForCharacter(at:end-1)
                let bottom = layoutManager.lineFragmentRect(forGlyphAt:last,effectiveRange:nil).maxY
                if bottom - top > max(260,size.height-45) { top = bottom }
            }
            button.frame = CGRect(x:x,y:textContainerOrigin.y+top,width:24,height:24).integral
        }
        // A changing progress strip resizes the transcript even without a new
        // message. Stay at the latest answer until the reader scrolls up.
        let resize = lastSize != size
        lastSize = size
        if jumpPending, size.height>1,let id=jumpID,let i=rows.firstIndex(where:{$0.id==id}) {
            let first=layoutManager.glyphIndexForCharacter(at:offsets[i])
            let y=layoutManager.lineFragmentRect(forGlyphAt:first,effectiveRange:nil).minY+textContainerOrigin.y-12
            jumpPending=false;pendingScroll=false
            scroll(NSPoint(x:0,y:max(0,min(height-size.height,y))))
            followReplies=visibleRect.maxY>=height-12
            readingLine = followReplies ? nil : currentLine()
        } else if let anchor = visualAnchor, let index = rows.firstIndex(where: { $0.id == anchor.id }),
           let panel = panels[index] {
            let y = max(0,min(height-size.height,panel.frame.minY-anchor.inset))
            if abs(visibleRect.minY-y) > 0.5 { scroll(NSPoint(x:0,y:y)) }
        } else if !followReplies, let anchor = readingLine,
                  let i = rows.firstIndex(where: { $0.id == anchor.id }) {
            // A pixel offset alone would land on a different message when long
            // paragraphs rewrap, or when an older request expands above the reader.
            let end = i+1 < offsets.count ? offsets[i+1] : textStorage?.length ?? 0
            if end > offsets[i] {
                let glyph = layoutManager.glyphIndexForCharacter(at:min(offsets[i]+anchor.offset,end-1))
                let line = layoutManager.lineFragmentRect(forGlyphAt:glyph,effectiveRange:nil)
                let y = max(0,min(height-size.height,line.minY+textContainerOrigin.y-anchor.inset))
                if abs(visibleRect.minY-y) > 0.5 { scroll(NSPoint(x:0,y:y)) }
            }
        } else if pendingScroll || (resize && followReplies && selectedRange().length == 0) {
            pendingScroll = false
            scroll(NSPoint(x:0,y:max(0,height-size.height)))
        }
    }

    private var lastPrinter=""
    func render(_ next:[TranscriptEntry], identity:String, printer:String = "") {
        let printerChanged = printer != lastPrinter
        lastPrinter = printer
        let switched = threadID != identity
        guard switched || printerChanged || rows != next, let storage = textStorage else { return }
        let selection = selectedRange()
        if switched || rows.last(where: { $0.mine })?.id != next.last(where: { $0.mine })?.id {
            followReplies = true
            visualAnchor = nil
            readingLine = nil
            if switched { jumpID = nil; jumpTicket = nil; jumpPending = false }
        }
        // Append or re-render just the streaming tail. Preserve existing selection
        // and the reader's position when replies arrive above an open composer.
        let prefix = (switched || printerChanged) ? 0 : zip(rows,next).prefix(while: { $0 == $1 }).count
        let start = prefix < offsets.count ? offsets[prefix] : storage.length
        controls.removeAll { button in
            guard button.tag >= prefix else { return false }
            button.removeFromSuperview()
            return true
        }
        // A research choice or an earlier comparison can change above a live
        // illustration. Reuse the page when its message is still in this thread.
        var retained = [String:(TranscriptEntry, NSView)]()
        for index in panels.keys.filter({ $0 >= prefix }) {
            guard let panel = panels.removeValue(forKey:index) else { continue }
            if !switched, case .drawing = rows[index].visual {
                retained[rows[index].id] = (rows[index], panel)
            } else { panel.removeFromSuperview() }
        }
        defer { for (_,panel) in retained.values { panel.removeFromSuperview() } }
        offsets.removeLast(offsets.count-prefix)
        rows = next
        threadID = identity
        storage.beginEditing()
        storage.deleteCharacters(in:NSRange(location:start,length:storage.length-start))
        for i in prefix..<next.count {
            let row = next[i]
            offsets.append(storage.length)
            let heading = NSMutableParagraphStyle()
            heading.paragraphSpacingBefore = i == 0 ? 0 : 20
            heading.paragraphSpacing = 6
            heading.tailIndent = -55
            heading.minimumLineHeight = 18
            let color = row.mine || row.isArrival ? NSColor(OutpacePalette.teal) : NSColor.secondaryLabelColor
            storage.append(NSAttributedString(string:(row.isArrival ? "New  ·  " : "") + row.author+"\n",attributes:[
                .font:NSFont.systemFont(ofSize:12,weight:.semibold), .foregroundColor:color, .paragraphStyle:heading]))
            storage.append(Self.body(row))
            if let note=row.arrivalNote {
                storage.append(NSAttributedString(string:"\n"+note,attributes:[
                    .font:NSFont.systemFont(ofSize:12,weight:.medium),.foregroundColor:NSColor(OutpacePalette.teal)]))
            }
            // The trailing separator belongs to this row, including on incremental updates.
            storage.append(NSAttributedString(string:"\n"))
            addControl(i,title:"Copy message",symbol:"doc.on.doc",action:#selector(copyRow(_:)))
            if let card = row.research, let key = card.key {
                let block = NSMutableParagraphStyle()
                block.minimumLineHeight = card.height + 4
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:block]))
                let panel = NSHostingView(rootView:ResearchPanel(card:card, enabled:row.canReply) { [weak self] label in
                    self?.choose?(key,label)
                })
                panel.sizingOptions = []
                panels[i] = panel
                addSubview(panel)
            } else if let plan = row.makePlan {
                let block = NSMutableParagraphStyle()
                block.minimumLineHeight = MakePreview.height + 4
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:block]))
                let panel = NSHostingView(rootView:MakePreview(plan:plan,model:makeModel) { [weak self] in
                    self?.openItem?(row.id)
                })
                panel.identifier = NSUserInterfaceItemIdentifier("chat-make-parts")
                panel.sizingOptions = []
                panels[i] = panel
                addSubview(panel)
            } else if let visual = row.visual {
                let block = NSMutableParagraphStyle()
                block.minimumLineHeight = visual.height + 4
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:block]))
                if let (old, panel) = retained[row.id], old == row {
                    panels[i] = panel
                    retained[row.id] = nil
                    continue
                }
                let panel = NSHostingView(rootView:InlineVisual(visual:visual,title:row.text,current:row.current) {
                    [weak self] value in self?.show(value,in:row.id)
                })
                panel.sizingOptions = []
                panel.identifier = NSUserInterfaceItemIdentifier(visual.identifier)
                panels[i] = panel
                addSubview(panel)
            } else if let receipt = row.export, receipt.isForm {
                let bar = NSMutableParagraphStyle()
                bar.minimumLineHeight = 34
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:bar]))
                addRowControl(i,"Save .form…","chat-save-export")
                if receipt.printerApp != nil { addRowControl(i,receipt.formAction,"chat-open-preform") }
            } else if row.fileLibrary, let receipt = row.export, let primary = receipt.primary {
                let bar = NSMutableParagraphStyle()
                bar.minimumLineHeight = 34
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:bar]))
                addRowControl(i,"Save " + primary.ext.uppercased() + "…","chat-save-export")
                if receipt.files.contains(where:{$0.ext=="pdf"}) {
                    addRowControl(i,"View PDF","chat-review-drawing")
                    if row.returnToMake {addRowControl(i,"Open in Make","chat-return-make",more:true)}
                } else if row.returnToMake {
                    if let app = receipt.printerApp { addRowControl(i,app.name,app == .preform ? "chat-open-preform" : "chat-open-bambu") }
                    addRowControl(i,"Open in Make","chat-return-make",more:true)
                } else {
                    if let app = receipt.printerApp { addRowControl(i,"Open in "+app.name,app == .preform ? "chat-open-preform" : "chat-open-bambu") }
                    addRowControl(i,"All files…","chat-export-formats",more:true)
                }
            } else if (row.buttonID == "daylight-chat-preview" || row.buttonID == "chat-simulation" || row.buttonID == "chat-replay-turn" || row.buttonID == "chat-motion-session" ||
                       (row.isArrival && ["chat-return-activity","chat-return-result"].contains(row.buttonID))),
                      let title = row.button {
                let bar = NSMutableParagraphStyle()
                bar.minimumLineHeight = 34
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:bar]))
                addRowControl(i,title,row.buttonID,more:true)
            } else if row.foldable || (row.summary != nil && row.button == nil) {
                let bar = NSMutableParagraphStyle()
                bar.minimumLineHeight = 34
                storage.append(NSAttributedString(string:"\n",attributes:[.paragraphStyle:bar]))
                addRowControl(i,row.expanded ? "Show less" : "Read full reply","chat-expand-reply",more:true)
            } else if row.destination == nil, let title = row.action {
                addControl(i,title:title,symbol:row.symbol,action:#selector(openRow(_:)))
            }
        }
        storage.endEditing()
        if !switched && NSMaxRange(selection) <= storage.length { setSelectedRange(selection) }
        else { setSelectedRange(NSRange(location:0,length:0)) }
        pendingScroll = switched || (followReplies && selection.length == 0)
        enclosingScrollView?.needsLayout = true
    }

    private static func body(_ row:TranscriptEntry) -> NSAttributedString {
        let result = NSMutableAttributedString()
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineSpacing = 3
        paragraph.paragraphSpacing = 5
        let base: [NSAttributedString.Key: Any] = [
            .font:NSFont.systemFont(ofSize:14), .paragraphStyle:paragraph,
            .foregroundColor:row.update ? NSColor.secondaryLabelColor : NSColor.labelColor
        ]
        if let card = row.research {
            result.append(NSAttributedString(string:card.title+"\n",attributes:[
                .font:NSFont.systemFont(ofSize:16,weight:.semibold),.paragraphStyle:paragraph,
                .foregroundColor:NSColor.labelColor]))
            result.append(NSAttributedString(string:card.finding, attributes:[
                .font:NSFont.systemFont(ofSize:14),.paragraphStyle:paragraph,.foregroundColor:NSColor.labelColor]))
            return result
        }
        if case .comparison = row.visual { return result }
        if row.export != nil {
            let file = NSMutableAttributedString(string:row.text,attributes:base)
            let first = (row.text as NSString).range(of:"\n")
            if first.location != NSNotFound {
                file.addAttributes([.font:NSFont.systemFont(ofSize:14,weight:.semibold),
                                    .foregroundColor:NSColor(OutpacePalette.teal)],
                                   range:NSRange(location:0,length:first.location))
            }
            return file
        }
        if row.mine || row.literal { return NSAttributedString(string:row.text,attributes:base) }
        let body = row.expanded ? row.text : row.summary ?? row.text
        // Markdown treats a single newline as a space. Keep each saved option
        // or planned check distinct without adding formatting to copied text.
        if row.itemized {
            for line in body.split(whereSeparator:\.isNewline) {
                if result.length > 0 { result.append(NSAttributedString(string:"\n",attributes:base)) }
                let item = NSMutableAttributedString(string:line.hasPrefix("• ") ? String(line) : "• " + line,
                                                     attributes:base)
                let dash = (item.string as NSString).range(of:" — ")
                if dash.location != NSNotFound {
                    item.addAttribute(.font,value:NSFont.systemFont(ofSize:14,weight:.semibold),
                                      range:NSRange(location:0,length:dash.location))
                }
                result.append(item)
            }
            return result
        }
        for block in ChatMarkdown.blocks(body) {
            if result.length > 0 { result.append(NSAttributedString(string:"\n",attributes:base)) }
            if !block.cells.isEmpty {
                let table = block.cells.map { $0.map { String($0.characters) }.joined(separator:"  ·  ") }.joined(separator:"\n")
                result.append(NSAttributedString(string:table,attributes:base))
                continue
            }
            if let marker = block.marker {
                result.append(NSAttributedString(string:String(repeating:"  ",count:min(block.indent,4))+marker+" ",attributes:base))
            }
            for run in block.text.runs {
                var attributes = base
                let intent = run.inlinePresentationIntent ?? []
                if block.heading != nil || intent.contains(.stronglyEmphasized) {
                    attributes[.font] = NSFont.systemFont(ofSize:block.heading == nil ? 14 : 15,weight:.semibold)
                } else if block.code || intent.contains(.code) {
                    attributes[.font] = NSFont.monospacedSystemFont(ofSize:12,weight:.regular)
                } else if intent.contains(.emphasized) { attributes[.font] = NSFontManager.shared.convert(NSFont.systemFont(ofSize:14),toHaveTrait:.italicFontMask) }
                if let link = run.link { attributes[.link] = link }
                result.append(NSAttributedString(string:String(block.text[run.range].characters),attributes:attributes))
            }
        }
        return result.length == 0 ? NSAttributedString(string:row.text,attributes:base) : result
    }
}

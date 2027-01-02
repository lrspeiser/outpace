import Foundation
import AppKit
import CryptoKit
import zlib

@main
enum ProjectChatsCheck {
    static func stepPictures() throws {
        // Two occurrences share one Z-up mesh. The saved offset belongs only to the second.
        let root=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer {try? FileManager.default.removeItem(at:root)}
        let board=root.appendingPathComponent("boards/test")
        let folder=root.appendingPathComponent("assets/sample")
        for path in [board,folder] {try FileManager.default.createDirectory(at:path,withIntermediateDirectories:true)}
        func save(_ doc:JSONObject, _ path:URL) throws {
            try JSONSerialization.data(withJSONObject:doc).write(to:path)
        }
        let points:[Float]=[0,0,0, 10,0,0, 0,4,0, 0,0,2]
        let faces:[UInt32]=[0,1,2, 0,3,1, 0,2,3, 3,2,1]
        var input=points.withUnsafeBytes{Data($0)}
        input.append(faces.withUnsafeBytes{Data($0)})
        var count=compressBound(uLong(input.count))
        var compressed=Data(count:Int(count))
        let result=compressed.withUnsafeMutableBytes { dest in
            input.withUnsafeBytes { src in
                compress(dest.bindMemory(to:Bytef.self).baseAddress,&count,
                         src.bindMemory(to:Bytef.self).baseAddress,uLong(src.count))
            }
        }
        precondition(result==Z_OK)
        compressed=compressed.prefix(Int(count))
        let binary=folder.appendingPathComponent("mesh-v1.bin")
        try compressed.write(to:binary)
        let sha=SHA256.hash(data:compressed).map{String(format:"%02x",$0)}.joined()
        try save(["size":compressed.count,"definitions":["3":[0,4,12]],"sha":sha,"source":"geom"],
                 folder.appendingPathComponent("mesh-v1.json"))
        let parts:[JSONObject]=[0,15].map { x in
            ["ref":3,"id":"p\(x)","matrix":[[1,0,0,x],[0,1,0,0],[0,0,1,0],[0,0,0,1]]]
        }
        try save(["items":parts,"sha256":"original","geometry_sha256":"geom"],folder.appendingPathComponent("index.json"))
        let state=board.appendingPathComponent("state.json")
        try save(["sha":"original","source":"sample","offsets":["p15":[5,0,1]]],state)
        let view=ProjectPreview.step(root:root,board:"test",updated:1)
        let model=try view.scene()
        precondition(model.names.count==2 && abs(model.sizeMetres.x-0.030)<0.00001)
        precondition(abs(model.sizeMetres.y-0.003)<0.00001 && abs(model.sizeMetres.z-0.004)<0.00001)
        precondition(view.identity != ProjectPreview.step(root:root,board:"test",updated:2).identity)
        precondition((try? ProjectPreview.step(root:root,board:"../test",updated:1).scene())==nil)
        try save(["sha":"different","source":"sample","offsets":[:]],state)
        precondition((try? view.scene())==nil)
        try save(["sha":"original","source":"sample","offsets":[:]],state)
        try Data([1,2,3]).write(to:binary)
        precondition((try? view.scene())==nil)
        print("Verified STEP thumbnail placement, revision refresh and invalid mesh handling.")
    }

    static func savedWorkResults() throws {
        var history = CADChatHistory(project:"fixture",branch:"prototype",turn:"current")
        let report:JSONObject = ["tool":"motion_run","topic":"simulate","title":"Motion results",
            "summary":"Status · unresolved","component":false,"limited":false,
            "fields":[["label":"Status","value":"unresolved"]]]
        let packet:JSONObject = ["turn":"current","project":"fixture","branch":"prototype","result":report]
        func parse(_ changes:JSONObject = [:]) -> CADChatMessage? {
            WorkResult.receive(packet.merging(changes){_,new in new},history:history,origin:"design",run:"v2")
        }
        precondition(parse(["turn":"stale"]) == nil && parse(["branch":"main"]) == nil)
        precondition(parse(["project":"other"]) == nil && parse(["result":[:]]) == nil)
        let card = parse()!
        precondition(!card.isDialogue && card.postedFrom == "design" && card.topicID == "simulate")
        history.messages.append(card)
        precondition(parse() == nil && history.singleDestination(run:"v2") == nil)
        var component = report
        component["component"] = true
        component["title"] = "Cover"
        component["topic"] = "inline"
        component["tool"] = "design_team_results"
        history.messages.append(parse(["result":component])!)
        let restored = try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(history))
        let link = ResultLink(restored.messages[0])
        precondition(link.run == "v2" && link.panel == .simulate && link.result.fields[0].value == "unresolved")
        precondition(restored.messages[1].work?.component == true && restored.messages[1].postedFrom == nil)
        precondition(WorkspacePanel.recent(messages:restored.messages,activity:[]) == [.simulate])
        let worker = restored.messages[1]
        let later = CADChatMessage(role:"assistant",text:"Revised",cadRun:"v2",topic:"design",work:worker.work)
        let other = CADChatMessage(role:"assistant",text:"Another",cadRun:"v3",topic:"design",work:worker.work)
        // The focused action follows this version's result until a new request.
        let destinations: [ChatEntry] = [.local(worker),.local(later),.local(other)]
        let ids = Set(destinations.map(\.id))
        let v2 = ChatEntry.latestDestination(in:destinations,available:ids,run:"v2")
        precondition(v2?.id == destinations[1].id)
        precondition(ChatEntry.latestDestination(in:destinations,available:ids,run:"v3")?.id == destinations[2].id)
        precondition(ChatEntry.latestDestination(in:destinations,available:[destinations[0].id],run:"v2")?.id == destinations[0].id)
        precondition(ChatEntry.latestDestination(in:destinations,available:ids,run:"v1") == nil)
        let newQuestion = ChatEntry.local(CADChatMessage(role:"user",text:"What else?"))
        precondition(ChatEntry.latestDestination(in:destinations+[newQuestion],available:ids,run:nil) == nil)
        let reply = TranscriptEntry(id:"saved",author:"Outpace",text:"Complete details",summary:"Brief",button:"Review costs")
        precondition(reply.destination == "Review costs" && reply.source.contains("Complete details"))
        var bad = WorkResult(tool:"placement_wiring",title:"Review",summary:"Overview")
        bad.wiringRun = "../other"
        bad.wiringSource = "source"
        precondition(CableTrial.load(bad) == nil)
        var pin = link
        pin.result.schematic = [.init(name:"A",start:"X",end:"Y",status:"missing evidence",flagged:true)]
        precondition(pin.attention.contains("X → Y") && pin.attention.contains("missing evidence"))
        print("Verified section guidance, request boundaries, full transcript copy and version-specific routing.")

        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at:root) }
        var initial = PanelFeed(scope:"fixture/prototype",panel:"design")
        var inbox = PanelInbox()
        inbox.receive(initial,root:root)
        let cost = WorkResult(tool:"cost",title:"Make or buy",summary:"Batch",quantity:100)
        initial.add(.parts,"v2/100","100 parts",run:"v2",work:cost,revision:"first")
        inbox.receive(initial,root:root)
        var relaunched = PanelInbox()
        relaunched.receive(PanelFeed(scope:"fixture/prototype",panel:"parts"),root:root)
        let event = relaunched.updates[0].activity
        let back = ResultLink(event)
        precondition(back.run == "v2" && event.origin == "design" && back.revision == "first")
        precondition(back.result.quantity == 100 && back.panel == .parts && relaunched.counts.isEmpty)
        relaunched.receive(PanelFeed(scope:"fixture/main",panel:"parts"),root:root)
        precondition(relaunched.updates.isEmpty)
        var placement = PanelFeed(scope:"step/separate",panel:nil)
        placement.add(.simulate,"contact","One possible contact")
        relaunched.receive(placement,root:root)
        precondition(relaunched.updates.first?.panel == "simulate")
        let side = #"{"run":"v1","manifest_sha256":"hash","viewer_file":"assembly.glb","issues":[],"issue_count":0}"#
        let value = #"{"baseline":\#(side),"candidate":\#(side),"difference":{"status":"same","changes":[]}}"#
        let comparison = try JSONDecoder().decode(ViewerComparisonReport.self,from:Data(value.utf8))
        let roundTrip = try JSONDecoder().decode(ViewerComparisonReport.self,from:JSONEncoder().encode(comparison))
        precondition(roundTrip == comparison)
        print("Verified saved result links, worker cards, report isolation, STEP activity and signed comparison references.")
    }

    static func manufacturingChoices() throws {
        let first = ShopMachine(name:"Existing")
        var inventory = ShopInventory(machines:[first])
        let next = SuggestedMachine(name:"Desktop",process:"print",width:nil,depth:nil)
        let added = inventory.add([next,next])
        precondition(added.count == 1 && inventory.active?.id == first.id)
        precondition(inventory.machines.first?.width == 0 && inventory.machines.first?.depth == 0)
        precondition(inventory.add([next]).isEmpty)
        let entry = CADChatMessage(role:"assistant",text:"Review",suggestedMachines:[next])
        let restored = try JSONDecoder().decode(CADChatMessage.self,from:JSONEncoder().encode(entry))
        precondition(restored.suggestedMachines == [next])

        let review = """
        {"run":"a","revision":"b","status":"preview","stale":false,"items":[
        {"id":"part:a","item":"Shell","method":"unassigned","quantity":2,"occurrences":["a1","a2"]},
        {"id":"part:b","item":"Contact","method":"unassigned","quantity":1,"occurrences":["b"]}],
        "materials":[
        {"items":["part:a"],"job":"Protect","needs":[{"property":"impact","reason":"Handle drops"}],
         "material":"Polymer","route":"print","print_use":"candidate","check":"Drop test"},
        {"items":["part:b"],"job":"Conduct","needs":[{"property":"electrical","reason":"Carry current"}],
         "material":"Copper","route":"buy","print_use":"avoid","check":"Verify rating"}]}
        """
        let report = try JSONDecoder().decode(BuildGuideReport.self,from:Data(review.utf8))
        precondition(report.routesSummary.map(\.title) == ["Print · 1 type / 2 pieces","Buy · 1 type / 1 piece"])
        precondition(report.priority?.item == "Contact")
        precondition(report.modeled.filter(report.offBed).flatMap(\.occurrences) == ["b"])
    }

    static func sceneRoles() {
        let data = Data("""
        {"graph":{"frames":{"feed":{},"slide":{"parent":"feed"},"line":{}},
        "occurrences":{"guide":{"frame":"feed"},"jaw":{"frame":"slide"},
        "base":{"role":"product"},"sample":{"frame":"slide","role":"payload"},
        "post":{"frame":"line","role":"surroundings"},"rail":{"frame":"line","role":"surroundings"},
        "die":{"role":"tooling"},"clear":{"role":"keep_out"}}}}
        """.utf8)
        let keys:Set<String> = ["base","guide","jaw","sample","post","rail","die","clear"]
        let scene = SceneContents.decode(data,names:keys)
        precondition(scene.product == ["base","guide","jaw"])
        precondition(scene.external == keys.subtracting(scene.product))
        precondition(scene.groups.first { $0.key == "feed" }?.members == ["jaw","guide"])
        precondition(scene.references.map(\.key) == ["line","clear","die","sample"])
        precondition(scene.references.first?.members == ["post","rail"])
        let snapshot = scene.context(hidden:["rail","sample"])
        let rows = snapshot["elements"] as? [JSONObject]
        precondition(rows?.first?["visible"] as? [String] == ["post"])
        precondition(rows?.last?["visible_count"] as? Int == 0)
        precondition(SceneContents.decode(data,names:["base"]).references.isEmpty)
        let simple = SceneContents.decode(Data(#"{"graph":{"occurrences":{"clip":{}}}}"#.utf8),names:["clip"])
        precondition(simple.references.isEmpty && !simple.canGroup)
        let box = Bounds(lo:[-1,0,-1],hi:[1,2,1])
        let target = Bounds(lo:[4,4,2],hi:[6,6,4])
        let automatic = ProximityPreview.translation(product:box,target:target,side:.nearest,gapMM:500)
        precondition(automatic == [2.5,0,3])
        precondition(ProximityPreview.translation(product:box,target:target,side:.front,gapMM:0) == [5,0,5])
        precondition(ProximityPreview.translation(product:box,target:target,side:.above,gapMM:0) == [5,6,3])
        print("Verified product and reference roles, nested frames, visibility, placement and single-part fallback.")
    }

    @MainActor static func projectTree() throws {
        var opener=CADChatHistory(project:"opener",isDraft:true,branch:"prototype")
        precondition(ProjectThreads(opener).topics.isEmpty && opener.projectName == "New Project")
        opener.messages=[CADChatMessage(role:"user",text:"I want to build a can opener.")]
        precondition(opener.projectName == "Can opener")
        var compact=CADChatHistory(project:"example-first")
        compact.messages=[CADChatMessage(role:"assistant",text:"Example",cadRun:"lamp")]
        precondition(CADChatProject(compact).referenceRun=="lamp")
        compact.revision="edit"
        precondition(CADChatProject(compact).referenceRun==nil)
        var empty=ProjectThreads(opener)
        empty.include([.init(id:"panel-history/first",text:"Saved",kind:"update",section:nil,run:"v1",panel:"history")])
        precondition(empty.topics.isEmpty && !empty.hasFiles)
        opener.messages.append(.init(role:"assistant",text:"One bearing",topic:"purchasing",postedFrom:"design",postTurn:"one"))
        opener.messages.append(.init(role:"assistant",text:"Rim gauge",topic:"environment",postedFrom:"design",postTurn:"one"))
        opener.messages.append(.init(role:"assistant",text:"Try the latch",topic:"checks",postTurn:"two",threadTitle:"Latch tests"))
        opener.saveDraft("Check contact",in:"simulate")
        let copy=try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(opener))
        let saved=CADChatProject(copy)
        precondition(Set(saved.threads.topics) == [.environment,.purchasing,.checks,.simulate])
        precondition(copy.threadName(.purchasing) == "Order Parts" && copy.threadName(.checks) == "Latch tests")
        precondition(saved.threads.labels[.checks] == "Latch tests" && copy.draft(in:"simulate") == "Check contact")
        precondition(ProjectThreads.title("Order Parts",for:.checks) == nil)
        precondition(ProjectThreads.title("All messages",for:.history) == nil)
        precondition(ProjectThreads.title("https://untrusted.invalid",for:.make) == nil)
        precondition(ProjectThreads.title("Other",for:.environment) == nil)
        var child=CADChatHistory(project:"latch",title:"Latch")
        child.designLink=DesignLink(kind:.subsystem,project:"opener",branch:"prototype",run:nil,focus:nil,parentTitle:nil)
        let root=LibraryEntry(id:LibraryEntry.design(saved.id),kind:.design,title:saved.title,detail:"Prototype")
        let nested=LibraryEntry(id:LibraryEntry.design(child.key),kind:.design,title:"Latch",detail:"")
        let projects=[saved,CADChatProject(child)]
        let tree=ProjectNode.tree([nested,root],projects:projects)
        precondition(tree.map(\.id) == [root.id,nested.id] && tree.last?.ancestors == [root.id])
        precondition(ProjectNode.tree([nested],projects:projects).first?.ancestors == [])
        var recent = CADChatHistory(startedAt:50,project:"recent")
        recent.messages = [.init(role:"user",text:"Lamp",recorded_at:300),
                           .init(role:"assistant",text:"Earlier",recorded_at:200)]
        let reopened = try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(recent))
        precondition(CADChatProject(reopened).updated == 300)
        let lamp = LibraryEntry(id:LibraryEntry.design(recent.key),kind:.design,title:"Lamp",detail:"")
        let board = LibraryEntry(id:"step/board",kind:.step,title:"Board",detail:"")
        let entries = [board,root,nested,lamp]
        let family = [CADChatProject(CADChatHistory(project:"opener",branch:"prototype")),CADChatProject(child),CADChatProject(reopened)]
        let order = ProjectNode.tree(entries,projects:family,activity:[board.id:280,nested.id:400])
        precondition(order.map(\.id) == [root.id,nested.id,lamp.id,board.id] && order[0].updated == 400)
        let revised = ProjectNode.tree(entries,projects:family,activity:[board.id:500])
        precondition(revised.map(\.id) == [board.id,lamp.id,root.id,nested.id])
        precondition(revised.last?.dateLabel == "Date unavailable")
        let promoted=ProjectNode.tree(entries,projects:family,activity:[board.id:500],edits:[nested.id:600])
        precondition(promoted.map(\.id)==[root.id,nested.id,board.id,lamp.id])
        precondition(promoted.first?.updated == 600)
        let today = ProjectNode.tree([lamp],projects:family,activity:[lamp.id:Date().timeIntervalSince1970])
        precondition(today[0].dateLabel.hasPrefix("Today"))
        let day=Date(timeIntervalSince1970:1_800_000_000)
        let time=day.formatted(date:.omitted,time:.shortened)
        let node=ProjectNode(entry:lamp,ancestors:[],kind:nil,updated:day.timeIntervalSince1970)
        precondition(node.label(at:day) == "Today · " + time)
        precondition(node.label(at:Calendar.current.date(byAdding:.day,value:1,to:day)!) == "Yesterday · " + time)
        precondition(node.label(at:day.addingTimeInterval(10*86400)).hasSuffix(" · "+time))
        precondition(node.label(at:day.addingTimeInterval(500*86400)).hasSuffix(" · "+time))
        var received = recent
        received.sharedGeneration = String(repeating:"a",count:64)
        received.composerText = "Unsent"
        let receivedNode = ProjectNode.tree([lamp],projects:[CADChatProject(received)],activity:[lamp.id:9999])
        precondition(receivedNode.first?.updated == 300)
        let edited=ProjectNode.tree([board,lamp],projects:[CADChatProject(received)],
                                    activity:[lamp.id:9999,board.id:400],edits:[lamp.id:450])
        precondition(edited.first?.entry.id == lamp.id && edited.first?.updated == 450)
        let newerChat=ProjectNode.tree([lamp],projects:[CADChatProject(received)],edits:[lamp.id:200])
        precondition(newerChat.first?.updated == 300)
        let stamp = "incoming-0123456789abcdef"
        let remote = LibraryEntry(id:"design/recent/"+stamp,kind:.design,title:"Review · Lamp",detail:"")
        let backup = LibraryEntry(id:"design/recent/outgoing-1123456789abcdef",kind:.design,title:"Review · Lamp",detail:"")
        let named = LibraryEntry(id:"design/recent/incoming-parts",kind:.design,title:"Parts",detail:"")
        let rows = ProjectNode.tree([remote,backup,named,lamp],projects:family,activity:[remote.id:900,backup.id:600])
        let grouped = ProjectNode.Groups(rows)
        precondition(grouped.visible.map(\.id) == [lamp.id,named.id])
        precondition(grouped.copies[lamp.id]?.map(\.id) == [remote.id,backup.id])
        precondition(grouped.visible.first?.updated == 300)
        precondition(ProjectNode.Groups(rows.filter{$0.id != lamp.id}).visible.count == 3)
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
        defer { try? FileManager.default.removeItem(at:folder) }
        for state in ["conflict","synced"] {
            let record:JSONObject=["uid":7,"state":state,"project":"recent","branch":"main","conflict":["branch":stamp]]
            try JSONSerialization.data(withJSONObject:record).write(to:folder.appendingPathComponent("shared.json"))
            precondition(GitHubProjects.pendingReviews(folder,account:7) == (state=="conflict" ? [lamp.id:remote.id] : [:]))
            precondition(GitHubProjects.pendingReviews(folder,account:8).isEmpty)
        }
        print("Verified local update times, grouped sync copies, archived parents and unresolved reviews.")
        print("Verified project hierarchy, topic names, draft persistence and hidden empty threads.")
    }

    static func collaboration(_ directory: URL) throws {
        let library = CADChatLibrary(workspace:directory)
        let key = CADProjectKey(project:"new-idea")
        var first = CADChatHistory(project:key.project,title:"Before CAD",isDraft:true)
        first.messages = [CADChatMessage(role:"user",text:"What could jam?")]
        try library.save(first)
        let chat = CADChatState(workspace:directory)
        chat.draft = "private note"
        var incoming = first
        incoming.sharedGeneration = String(repeating:"1",count:64)
        incoming.messages.append(CADChatMessage(role:"user",text:"Try checking the fork.",sharedAuthor:"teammate",topic:"checks"))
        try library.save(incoming,activate:false)
        precondition((try? library.save(first)) == nil)
        precondition(chat.openSharedConversation(key))
        precondition(chat.history.revision == nil && chat.history.messages.last?.author == "@teammate")
        precondition(chat.draft == "private note" && library.active?.composerText == "private note")
        precondition(CADChatState(workspace:directory).history.messages.count == 2)
        var parallel = incoming
        parallel.messages.append(CADChatMessage(role:"user",text:"Same thought",sharedAuthor:"teammate",peerDelivery:true))
        try library.save(parallel,activate:false)
        incoming.messages.append(CADChatMessage(role:"user",text:"Same thought"))
        incoming.composerText = "still typing"
        try library.save(incoming)
        try library.save(incoming)
        let after = library.history(key)!
        precondition(after.messages.count == 4 && after.composerText == "still typing")
        precondition(Set(after.messages.compactMap(\.chatID)).count == 4)
        precondition(after.messages.suffix(2).filter { $0.sharedAuthor == "teammate" }.count == 1)
        let old = try JSONDecoder().decode(CADChatMessage.self,from:Data(#"{"role":"user","text":"old"}"#.utf8))
        precondition(old.chatID == nil)
        print("Shared chat keeps both simultaneous sends and the private composer on a stale save.")
    }

    @MainActor static func readingLayout() {
        for size:CGFloat in [1040,1180,1440,1900] {
            let projects = WorkspaceColumn.projects.width(900,in:size)
            let room = size - WorkspaceColumn.handle - projects
            let chat = WorkspaceColumn.chat.width(1900,in:room)
            precondition(projects >= 182 && projects <= 380)
            precondition(chat >= 354 && room - WorkspaceColumn.handle - chat >= 344)
        }
        precondition(WorkspaceColumn.chat.width(731,in:1400) == 731)
        precondition(WorkspaceColumn.chat.width(731,in:800) == 447)
        precondition(WorkspaceColumn.projects.width(0,in:1040) == 232)

        // Exercise actual NSTextView wrapping and NSScrollView positioning.
        _ = NSApplication.shared
        let scroll = TranscriptScroll(frame:NSRect(x:0,y:0,width:412,height:380))
        let storage = NSTextStorage()
        let layout = NSLayoutManager()
        let box = NSTextContainer(containerSize:NSSize(width:412,height:CGFloat.greatestFiniteMagnitude))
        box.widthTracksTextView = true
        storage.addLayoutManager(layout)
        layout.addTextContainer(box)
        let text = TranscriptView(frame:NSRect(x:0,y:0,width:412,height:380),textContainer:box)
        text.isEditable = false
        text.isVerticallyResizable = true
        text.textContainerInset = NSSize(width:12,height:14)
        scroll.documentView = text
        let body = String(repeating:"Check the draft and review each clearance before continuing. ",count:40)
        var rows = (0..<12).map { TranscriptEntry(id:"row-\($0)",author:"Engineer",text:body) }
        let ticket = UUID()
        func resize(_ width:CGFloat) {
            scroll.setFrameSize(NSSize(width:width,height:380))
            scroll.layoutSubtreeIfNeeded()
            text.fit(to:scroll.contentSize)
        }
        text.render(rows,identity:"example")
        text.requestJump(nil,ticket:ticket)
        resize(412)
        precondition(abs(text.visibleRect.maxY-text.bounds.maxY)<2)
        let index = (text.string as NSString).length/2
        func y() -> CGFloat {
            let glyph = layout.glyphIndexForCharacter(at:index)
            return layout.lineFragmentRect(forGlyphAt:glyph,effectiveRange:nil).minY+text.textContainerOrigin.y
        }
        text.scroll(NSPoint(x:0,y:y()))
        NotificationCenter.default.post(name:NSScrollView.didLiveScrollNotification,object:scroll)
        let selected = NSRange(location:index,length:19)
        text.setSelectedRange(selected)
        resize(810)
        precondition(abs(y()-text.visibleRect.minY)<40 && text.selectedRange() == selected)
        text.setSelectedRange(NSRange(location:index,length:0))
        rows.append(TranscriptEntry(id:"new",author:"Engineer",text:body,isArrival:true))
        text.render(rows,identity:"example")
        text.requestJump("new",ticket:ticket)
        resize(426)
        precondition(abs(y()-text.visibleRect.minY)<40)
        text.requestJump("new",ticket:UUID())
        resize(426)
        precondition(text.visibleRect.minY > y())
        text.resumeFollowing()
        resize(680)
        precondition(abs(text.visibleRect.maxY-text.bounds.maxY)<2)
        print("Verified divider limits, selected text, line anchoring, incoming replies, explicit jumps and Latest.")
    }

    @MainActor static func partsList() throws {
        let pieces = ["A","B"].map { PlacementInfo.Part(id:$0,name:"Same name") }
        let imported = ProductionPlan.imported("step",instances:pieces)
        let state=ProjectPartsState()
        let supplier=ProjectEstimate.Item(id:"extra:hardware",item:"Bolt, \"short\"",quantity:6,method:"buy",
            occurrences:[],vendor:"Supplier",sku:"123",product_url:URL(string:"https://example.org/bolt"),
            configure_url:nil,ordered_units:2,units_per_pack:5,unit_minor:139,total_minor:278,currency:"EUR",
            basis:"listing",observed_at:nil,available:true,note:"Check pitch")
        let estimate=ProjectEstimate(run:"step",items:[supplier],subtotal_minor:["EUR":278],
            unpriced_purchase_lines:0,unassigned_lines:2,scope:"Sample",production:imported)
        state.show(estimate)
        let rows=PartsLine.join(estimate,plan:imported)
        precondition(rows.map(\.id)==["extra:hardware","A","B"])
        precondition(rows[0].matches("123") && rows[0].matches(.buy,state) && rows[0].amount(state,1)==278)
        precondition(rows[0].amount(state,100)==nil && rows[1].method(state,1)==nil)
        precondition(rows.filter{$0.matches(.open,state)}.count==2)
        var current=supplier
        current.lookup_status="live"
        current.price_breaks=[.init(minimum:1,unit_minor:139),.init(minimum:100,unit_minor:110)]
        precondition(current.purchase(100)?.packs==120 && current.purchase(100)?.price==110)
        let defaults=SupplierPreferences()
        precondition(defaults.stores.count==5 && !defaults.enabled.contains("mcmaster"))
        precondition(QuoteRequest.files("../../outside","part:wheel").isEmpty)
        precondition(QuoteRequest.files(String(repeating:"a",count:32),"part:../wheel").isEmpty)
        state.choose(imported.parts[0],100,"make",amount:12345)
        precondition(rows[1].amount(state,100)==12345 && rows[1].matches(.make,state))
        precondition(rows[1].method(state,1)==nil && rows[2].method(state,100)==nil)
        let all=PartsExport.render(rows,design:"Sample",run:"step",state:state,compare:true)
        // One supplier line plus all three routes for each part at every volume.
        precondition(imported.totals.map(\.volume) == [1,10,100,100000])
        let records = all.components(separatedBy:"\r\n").filter { !$0.isEmpty }
        precondition(records.count == 1 + 1 + 2 * 3 * 4)
        precondition(all.contains("\"Bolt, \"\"short\"\"\"") && all.contains("\"123.45\"") && all.contains("https://example.org/bolt"))
        precondition(PartsExport.cell("  =1+1",csv:true)=="\"'  =1+1\"")
        precondition(PartsExport.cell("a\tb\nc",csv:false)=="a b c")
        let tab=PartsExport.render(rows,design:"Sample",run:"step",state:state,csv:false)
        precondition(tab.split(separator:"\n").allSatisfy{$0.components(separatedBy:"\t").count==PartsExport.headings.count})
        let workspace=OutpaceWorkspace()
        workspace.partsList=true
        workspace.navigate(.design)
        precondition(!workspace.partsList)
        print("Verified parts choices, duplicate STEP names, unpriced rows, supplier extras, export and navigation.")
    }

    static func composerSuggestions() {
        var calls = 0
        let focus = ChatFocus("Checks remain", "Review checks", prompt:"Show me the open checks.") { calls += 1 }
        func hint(_ project:String = "part", _ branch:String = "main", _ topic:String = "design",
                  _ run:String = "v1", _ destination:String = "a") -> ComposerSuggestion {
            ComposerSuggestion(focus:focus, project:CADProjectKey(project:project,branch:branch),
                               topic:topic, run:run, destination:destination)!
        }
        let accepted = hint()
        precondition(!accepted.matches(nil,draft:accepted.text))
        precondition(!accepted.matches(accepted,draft:""))
        precondition(accepted.matches(accepted,draft:accepted.text))
        precondition(!accepted.matches(accepted,draft:accepted.text+" Explain the first one."))
        for other in [hint("another"),hint("part","trial"),hint("part","main","checks"),
                      hint("part","main","design","v2"),hint("part","main","design","v1","b")] {
            precondition(!other.matches(accepted,draft:accepted.text))
        }
        precondition(calls == 0)
        print("Composer acceptance is explicit and scoped to one destination, thread and version.")
    }

    // Run real child processes with a release gate so completions can arrive in
    // either order without relying on timing or using a model account.
    static func testChatWorker() throws {
        let packet = try JSONSerialization.jsonObject(with:Data(readLine()!.utf8)) as! JSONObject
        let path = packet["text"] as! String
        let name = URL(fileURLWithPath:path).lastPathComponent
        func emit(_ event:JSONObject) throws {
            FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:event) + Data([10]))
        }
        try emit(["event":"status","text":name])
        for _ in 0..<1000 {
            if FileManager.default.fileExists(atPath:path) {
                try emit(["event":"delta","text":"Reply " + name])
                try emit(["event":"option","option":["id":name,"label":name,"revision":name,
                    "mass_g":12,"issues":[],"ready":true] as JSONObject])
                try emit(["event":"done"])
                return
            }
            Thread.sleep(forTimeInterval:0.02)
        }
        exit(4)
    }

    static func concurrentProjects() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at:root) }
        let chat = CADChatState(workspace:root)
        let library = CADChatLibrary(workspace:root)
        func wait(_ description: String, _ condition: () -> Bool) {
            let until = Date().addingTimeInterval(8)
            while !condition() && Date()<until {
                RunLoop.main.run(until:Date().addingTimeInterval(0.02))
            }
            precondition(condition(), description)
        }
        func send(_ name:String) {
            chat.draft = root.appendingPathComponent(name).path
            chat.send(provider:.codex,model:"",viewing:nil)
            precondition(chat.running && chat.canLeave)
        }
        func release(_ name:String) throws {
            try Data().write(to:root.appendingPathComponent(name))
        }
        let first = chat.history.key
        send("first")
        wait("First process started") { chat.status == "first" }
        send("followup")
        precondition(chat.history.queue.count == 1)
        chat.draft = "Keep this first draft"
        chat.newChat()
        let second = chat.history.key
        precondition(first != second && chat.draft.isEmpty && chat.updates[first]?.status == .working)
        send("second")
        wait("Second process started") { chat.status == "second" }
        precondition(chat.busyProjects == [first.project,second.project].sorted())
        chat.draft = "Keep this second draft"
        chat.openProject(first,navigating:true)
        precondition(chat.running && chat.status=="first" && chat.draft=="Keep this first draft")
        precondition(chat.updates[second]?.status == .working)
        try release("second")
        wait("Background turn finished") { chat.updates[second]?.status == .ready }
        precondition(chat.history.key == first && chat.status=="first" && chat.history.options.isEmpty)
        precondition(library.active?.key == first && library.history(second)?.options.first?.id=="second")
        chat.openProject(second,navigating:true)
        precondition(!chat.running && chat.draft=="Keep this second draft" && chat.updates[second]==nil)
        precondition(chat.history.messages.last?.text=="Reply second" && chat.history.options.first?.id=="second")
        send("third")
        chat.stop()
        wait("Only the selected worker stopped") { !chat.running }
        precondition(chat.hasWork && chat.updates[first]?.status == .working)
        precondition(chat.busyProjects == [first.project])
        try release("first")
        wait("Queue dispatched in background") { library.history(first)?.messages.last?.text.hasSuffix("/followup") == true }
        precondition(chat.hasWork && library.active?.key == second)
        try release("followup")
        wait("Last worker finished") { !chat.hasWork }
        precondition(chat.busyProjects.isEmpty)
        let restored = CADChatState(workspace:root)
        precondition(restored.history.key==second && restored.history.options.first?.id=="second")
        precondition(restored.history.messages.last?.text=="Stopped.")
        restored.openProject(first)
        precondition(restored.history.messages.last?.text=="Reply followup" && restored.history.options.first?.id=="followup")
        precondition(restored.draft=="Keep this first draft")
        print("Verified concurrent workers, late previews, scoped stop, draft isolation and launch selection.")
    }

    @MainActor static func parallelSubsystems(_ item:ReviewItem, _ seed: CADChatOption) throws {
        let root=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at:root) }
        let chat=CADChatState(workspace:root)
        let owner=CADProjectKey(project:item.projectID!,branch:item.branch)
        chat.openProject(owner,title:"Test bench")
        chat.draft="Keep the main draft"
        let context=AssemblyChatContext(item:item,revision:item.revision!,owner:owner,groups:[],existingTitles:[],
            focus:nil,canReturn:false,parts:[],canSplit:true,suggestions:[],isCurrent:{true},openChild:{_ in},
            returnToParent:{},openApproved:{_ in},create:{_,_,_,_ in preconditionFailure()})
        let jobs=["Cut","Feed"].map { SubsystemRequest(name:$0,task:root.appendingPathComponent($0).path) }
        let seeds=jobs.map { DesignSeed(project:$0.name.lowercased(),turn:"seed",option:seed) }
        var revision=CADChatHistory()
        revision.turn="new"
        revision.optionsTurn="new"
        func candidate(_ id:String,_ name:String) throws -> CADChatOption {
            try JSONDecoder().decode(CADChatOption.self,from:JSONSerialization.data(withJSONObject:
                ["id":id,"label":name,"revision":"new-"+id,"mass_g":1,"ready":true,"issues":[]]))
        }
        revision.options=try [candidate("1","Guard"),candidate("2","Guard")]
        precondition(SubsystemWork.changed(revision,seed:seed)?.id=="2")
        revision.viewedRun="1"
        precondition(SubsystemWork.changed(revision,seed:seed)==nil)
        revision.viewedRun=nil
        revision.options.append(try candidate("3","New concept"))
        precondition(SubsystemWork.changed(revision,seed:seed)==nil)
        precondition(SubsystemRequest.valid(jobs,existing:[]))
        precondition(!SubsystemRequest.valid([jobs[0],jobs[0]],existing:[]))
        precondition(!SubsystemRequest.valid(jobs,existing:["FEED"]))
        try chat.startSubsystems(context,requests:jobs,seeds:seeds,provider:.codex,model:"")
        precondition(chat.history.key==owner && chat.draft=="Keep the main draft" && chat.hasWork)
        let cut=CADProjectKey(project:"cut"), feed=CADProjectKey(project:"feed")
        precondition(chat.updates[cut]?.status == .working && chat.updates[feed]?.status == .working)
        precondition(chat.busyProjects == [owner.project,cut.project,feed.project].sorted())
        chat.openProject(feed,navigating:true)
        precondition(chat.history.designLink?.parent == owner && chat.history.options.first?.id == seed.id)
        precondition(SubsystemWork.changed(chat.history,seed:seed)==nil)
        chat.stop()
        try Data().write(to:root.appendingPathComponent("Cut"))
        let end=Date().addingTimeInterval(8)
        while chat.hasWork && Date()<end { RunLoop.main.run(until:Date().addingTimeInterval(0.02)) }
        let batch=chat.subsystemWork[owner]!
        precondition(batch.finished && !chat.hasWork && chat.busyProjects.isEmpty && batch.plan == nil && batch.report == nil)
        precondition(batch.jobs.first?.version?.run=="Cut" && batch.jobs.last?.issue=="Stopped")
        let library=CADChatLibrary(workspace:root)
        precondition(library.history(cut)?.designLink?.submittedRuns==["Cut"])
        precondition(library.history(feed)?.designLink?.submittedRuns==[])
        precondition(library.active?.key==feed && library.history(owner)?.messages.last?.text.contains("paused")==true)
        precondition(library.history(owner)?.draft(in:"design")=="Keep the main draft")
        print("Verified two subsystem workers, independent stop, single submission and no check against an unchanged copy.")
    }

    static func main() throws {
        if CommandLine.arguments.dropFirst().first=="--chat" { try testChatWorker(); return }
        if CommandLine.arguments.dropFirst().first=="--quick-answer" { return }
        try concurrentProjects()
        composerSuggestions()
        let axis=DragAxis(1,vector:CGPoint(x:3,y:4),slope:0)!
        precondition(axis.shift(CGSize(width:6,height:8),snap:0)==2)
        precondition(abs(axis.shift(CGSize(width:-4,height:3),snap:0)!)<1e-9)
        precondition(axis.shift(CGSize(width:-6.1,height:-8),snap:0.5) == -2)
        precondition(DragAxis(0,vector:.zero,slope:0)==nil)
        precondition(DragAxis.message("ring",[0,4.5,0]).contains("XYZ offset in mm [0.0, 4.5, 0.0]"))
        try partsList()
        readingLayout()
        try stepPictures()
        try projectTree()
        sceneRoles()
        try manufacturingChoices()
        try savedWorkResults()
        try versionFlow()
        let workspace = FileManager.default.temporaryDirectory
            .appendingPathComponent("mccad-project-chats-" + UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: workspace) }
        try collaboration(workspace.appendingPathComponent("shared"))
        try threadHistory(workspace.appendingPathComponent("threads"))
        do {
            let root = workspace.appendingPathComponent("markup")
            let desktop = root.appendingPathComponent("desktop")
            let id = String(repeating:"a", count:32)
            let handle = id + "." + String(repeating:"b", count:64)
            let ink = desktop.appendingPathComponent("sketches/" + id)
            try FileManager.default.createDirectory(at:ink, withIntermediateDirectories:true)
            let reference: JSONObject = ["project":"phone","branch":"main","base":NSNull()]
            try JSONSerialization.data(withJSONObject:reference).write(to:ink.appendingPathComponent("ink.json"))
            let drawing = CADChatMessage(role:"user", text:"Make room here", sketch:handle)
            let prior = CADChatHistory(project:"phone", messages:[drawing])
            var raw = try JSONSerialization.jsonObject(with:JSONEncoder().encode(prior)) as! JSONObject
            raw["sketch"] = handle  // Old implicit carry-over is not an intentional pin.
            try JSONSerialization.data(withJSONObject:raw).write(to:desktop.appendingPathComponent("chat-history.json"))
            let chat = CADChatState(workspace:root)
            precondition(chat.history.sketchForTurn(handle, in:"design") == handle)
            precondition(chat.history.sketchForTurn(nil, in:"design") == nil)
            precondition(chat.history.messages.first?.sketch == handle && chat.canPinSketch(drawing))
            chat.changeSketchPin(drawing)
            let next = CADChatState(workspace:root)
            precondition(next.pinnedSketch == handle)
            precondition(next.history.sketchForTurn(nil, in:"design") == handle)
            precondition(next.history.sketchForTurn("other", in:"design") == "other")
            next.selectTopic(.make)
            precondition(next.pinnedSketch == nil && !next.canPinSketch(drawing))
            next.selectTopic(.design)
            precondition(next.pinnedSketch == handle)
            var preview = next.history
            preview.viewedRun = "alternate"
            precondition(preview.sketchForTurn(nil, in:"design") == handle)
            next.changeSketchPin(nil)
            precondition(CADChatState(workspace:root).history.pinnedSketches == nil)
            next.changeSketchPin(drawing)
            next.openProject(prior.key,revision:String(repeating:"f",count:64))
            precondition(next.pinnedSketch == nil && !next.canPinSketch(drawing))
            precondition(next.history.messages.first?.sketch == handle)
            print("Verified single-use markup, legacy history, topic pins, relaunch and revision changes.")
        }
        do {
            let root=workspace.appendingPathComponent("custom")
            let shared=CADChatState(workspace:root)
            let key=shared.history.key
            shared.draft="Design draft"
            guard let grip=shared.addConversation(" Grip   comfort "),let edge=shared.addConversation("First bite")
            else {preconditionFailure("Custom chat not saved")}
            precondition(grip != edge && shared.addConversation("GRIP COMFORT") == nil)
            precondition(shared.addConversation("Design") == nil && shared.addConversation("Order Parts") == nil)
            shared.selectTopic(.design,customID:grip)
            precondition(shared.draft.isEmpty && shared.topic == grip)
            shared.draft="Grip draft"
            shared.selectTopic(.design,customID:edge)
            shared.draft="Edge draft"
            precondition(shared.saveDraft())
            let restored=CADChatState(workspace:root)
            precondition(restored.topic == edge && restored.draft == "Edge draft")
            restored.selectTopic(.design,customID:grip)
            precondition(restored.history.key == key && restored.draft == "Grip draft")
            precondition(restored.history.titleForChat(grip) == "Grip comfort")
            restored.selectTopic(.design)
            precondition(restored.draft == "Design draft")
            restored.newChat()
            restored.selectTopic(.design,customID:edge)
            precondition(restored.history.key != key && restored.topic == "design" && restored.history.conversations.isEmpty)
            print("Verified custom chats share one project and restore separate drafts without crossing projects.")
        }
        let desktop = workspace.appendingPathComponent("desktop", isDirectory: true)
        try FileManager.default.createDirectory(at: desktop, withIntermediateDirectories: true)
        let question = CADDesignQuestion(prompt: "How wide?", suggestion: "80 mm", alternatives: ["60 mm"])
        let legacy = CADChatHistory(
            project: "wallplate", title: "Wallplate", isDraft: true,
            messages: [CADChatMessage(role: "user", text: "Design a wallplate")],
            questions: [question], brief: "Match the existing wall box."
        )
        try JSONEncoder().encode(legacy).write(to: desktop.appendingPathComponent("chat-history.json"))
        let library = CADChatLibrary(workspace: workspace)
        let chat = CADChatState(workspace: workspace)
        precondition(chat.projects.map(\.id) == [legacy.key])
        precondition(library.history(legacy.key)?.messages.first?.text == "Design a wallplate")
        chat.draft = "A pending answer"

        chat.newChat()
        let new = chat.history.key
        precondition(new != legacy.key && chat.history.displayName == "New Project")
        precondition(chat.history.showsFirstMessage(WorkflowDocument()) && chat.history.goalsForReview == nil)
        precondition(chat.history.messages.isEmpty && chat.draft.isEmpty)
        precondition(Set(chat.projects.map(\.id)) == [new, legacy.key])
        chat.receive(["event": "brief", "text": "A different part."])
        chat.draft = "An unsent second request"

        chat.openProject(legacy.key)
        precondition(chat.history.brief == "Match the existing wall box.")
        precondition(chat.history.questions?.first?.prompt == "How wide?")
        precondition(chat.draft == "A pending answer")

        chat.openProject(new)
        precondition(chat.history.brief == "A different part.")
        precondition(chat.history.messages.isEmpty)
        precondition(chat.draft == "An unsent second request")

        let branch = CADProjectKey(project: legacy.project, branch: "alternate")
        chat.openProject(branch, revision: String(repeating: "a", count: 64), title: "Alternative wallplate")
        precondition(chat.history.messages.isEmpty)
        chat.receive(["event": "brief", "text": "An independent branch."])

        let reopened = CADChatState(workspace: workspace)
        precondition(reopened.history.key == branch)
        precondition(reopened.history.brief == "An independent branch.")
        precondition(Set(reopened.projects.map(\.id)) == [new, legacy.key, branch])
        reopened.openProject(legacy.key)
        precondition(reopened.history.messages.first?.text == "Design a wallplate")
        precondition(reopened.history.brief == "Match the existing wall box.")
        precondition(reopened.draft == "A pending answer")
        let head = String(repeating: "f", count: 64)
        reopened.receive(["event": "attached", "project": legacy.project, "branch": "wrong", "revision": head])
        precondition(reopened.history.revision == nil)
        reopened.receive(["event": "attached", "project": legacy.project, "branch": "main", "revision": head])
        precondition(library.history(legacy.key)?.revision == head)
        reopened.receive(["event": "tool_finish", "outcome": "completed"])
        reopened.receive(["event": "tool_finish", "outcome": "failed"])
        precondition(reopened.progress.completed == 1 && reopened.progress.failed == 1)
        let activity = WorkflowActivityRow(id: "order", text: "Older activity", kind: "agent", section: nil, run: nil)
        let timed = WorkflowActivityRow(id: "timed", text: "Updated", kind: "agent", section: nil, run: nil, recorded_at: 2)
        let early = CADChatMessage(role: "user", text: "First", recorded_at: 1)
        let late = CADChatMessage(role: "assistant", text: "Latest", recorded_at: 3)
        precondition(ChatEntry.thread([early, late], [activity, timed]).map(\.id) ==
                     ["activity-order", "chat-" + early.id, "activity-timed", "chat-" + late.id])
        // Reopen only an unapplied preview that belongs to this branch and base.
        let run = String(repeating: "e", count: 32)
        let draft = String(repeating: "b", count: 64)
        reopened.receive(["event": "option", "option": ["id": run, "label": "Lower", "revision": draft,
                                                          "mass_g": 42.0, "issues": [], "ready": false] as JSONObject])
        let folder = workspace.appendingPathComponent(run)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data().write(to: folder.appendingPathComponent("robot.glb"))
        var record: JSONObject = ["status": "preview", "project": legacy.project, "revision": draft,
                                  "base": head, "sha256": ["robot.glb": "test", "shop.pdf": "test"]]
        let file = folder.appendingPathComponent("manifest.json")
        try JSONSerialization.data(withJSONObject: record).write(to: file)
        let preview = ReviewItem.load(folder: folder, sample: false)!
        precondition(preview.subtitle.hasPrefix("Preview "))
        // The version menu includes completed previews in this project and branch only.
        func version(_ id: String, _ extra: JSONObject) throws -> ReviewItem {
            let dir = workspace.appendingPathComponent(String(repeating: id,count:32))
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            try Data().write(to:dir.appendingPathComponent("robot.glb"))
            let row = record.merging(extra) { _, value in value }
            try JSONSerialization.data(withJSONObject:row).write(to:dir.appendingPathComponent("manifest.json"))
            return ReviewItem.load(folder:dir,sample:false)!
        }
        let prototype = try version("f",["label":"Local prototype"])
        let fit = try version("a",["iteration_phase":"fit"])
        let oldStep: JSONObject = ["id":"fit","label":"Lift","phase":"fit","solids":4,"interference_count":1,
                                   "changes":[],"highlights":[],"exact_wireframe":false]
        let oldCard = try JSONDecoder().decode(CADIteration.self,from:JSONSerialization.data(withJSONObject:oldStep))
        precondition(oldCard.issues == nil)
        var newStep = oldStep
        newStep["issues"] = [["occurrences":["motor","bracket"],"volume_mm3":3,"previous_mm3":7]]
        newStep["repaired_pairs"] = [["occurrences":["axle","plate"],"previous_mm3":5,"status":"absent"]]
        let card = try JSONDecoder().decode(CADIteration.self,from:JSONSerialization.data(withJSONObject:newStep))
        precondition(card.text.contains("motor × bracket · 7 mm³ → 3 mm³"))
        precondition(card.text.contains("axle × plate · 5 mm³ → part removed · recheck"))
        let unrelated = try version("c",["project":"another"])
        let alternate = try version("d",["branch":"other"])
        precondition(ProjectPreview.design(legacy.key,visible:unrelated,selected:alternate,saved:nil) == nil)
        precondition(ProjectPreview.design(legacy.key,visible:nil,selected:prototype,saved:preview) == prototype)
        precondition(ProjectPreview.design(legacy.key,visible:preview,selected:prototype,saved:nil) == preview)
        var stagesHistory = CADChatHistory(project:legacy.project,branch:legacy.key.branch)
        let checked = try JSONDecoder().decode(CADIteration.self,from:JSONSerialization.data(
            withJSONObject:oldStep.merging(["id":fit.id]) { _, value in value }))
        stagesHistory.messages = [
            CADChatMessage(role:"assistant",text:"Printer",suggestedMachines:[],cadRun:prototype.id),
            CADChatMessage(role:"assistant",text:"Study",visual:"diagram",cadRun:prototype.id),
            CADChatMessage(role:"assistant",text:"Other",cadRun:alternate.id),
            CADChatMessage(role:"assistant",text:"Outside",cadRun:unrelated.id),
            CADChatMessage(role:"user",text:"Revise",cadRun:prototype.id),
            CADChatMessage(role:"assistant",text:"Fit",cadRun:fit.id,iteration:checked),
            CADChatMessage(role:"assistant",text:"Preview",cadRun:prototype.id),
            CADChatMessage(role:"assistant",text:"Already shown",cadRun:prototype.id)]
        let timeline = CADStage.timeline(stagesHistory, items:[prototype,alternate,fit,unrelated])
        precondition(timeline.map(\.id) == [fit.id,prototype.id])
        precondition(timeline.first?.kind == "Check fit")
        precondition(timeline.first?.entryID == ChatEntry.local(stagesHistory.messages[5]).id)
        precondition(timeline.last?.entryID == ChatEntry.local(stagesHistory.messages[6]).id)
        precondition(CADStage.timeline(stagesHistory,items:[prototype]).isEmpty)
        print("Verified live CAD stage order, restored previews, non-CAD messages and branch isolation.")
        let versions = ChatWorkspace.versions([prototype,fit,unrelated,alternate,preview],key:legacy.key)
        precondition(versions.map(\.id) == [preview.id,prototype.id])
        precondition(versions.last?.versionLabel == "Local prototype")
        print("Verified version labels, order, checkpoints and project isolation.")
        func copy(_ name:String, _ parent:CADProjectKey, _ kind:DesignLink.Kind) -> CADChatHistory {
            var child = CADChatHistory(project:name,title:name)
            child.designLink = DesignLink(kind:kind,project:parent.project,branch:parent.branch,run:run,focus:nil,parentTitle:nil)
            return child
        }
        let hinge = copy("hinge",legacy.key,.subsystem)
        let clamp = copy("clamp",legacy.key,.subsystem)
        let test = copy("test",hinge.key,.prototype)
        let final = copy("final",hinge.key,.final)
        let choices = try [("1",hinge),("2",clamp),("3",test),("4",final)].map {
            try version($0.0,["project":$0.1.project,"label":$0.1.project])
        }
        func available(_ count:Int, _ hidden:Set<String> = []) -> [AssemblyGroup] {
            let groups = AssemblyGroup.linked(parent:legacy.key,solids:count,
                projects:[legacy,hinge,clamp,test,final].map(CADChatProject.init),items:choices,hidden:hidden)
            return AssemblyGroup.forPicker(groups)
        }
        precondition(available(1).isEmpty)
        precondition(available(2,[LibraryEntry.design(clamp.key)]).isEmpty)
        precondition(available(2).map(\.title) == ["clamp","hinge"])
        precondition(available(2).last?.versions.map(\.project) == ["hinge","test"])
        print("Verified single-part bypass, hidden design filtering and prototype scoping.")
        var gated = clamp
        gated.designLink?.submittedRuns = []
        func submitted() -> [AssemblyGroup] {
            AssemblyGroup.linked(parent:legacy.key,solids:2,projects:[legacy,gated].map(CADChatProject.init),items:choices,hidden:[])
        }
        precondition(submitted().isEmpty)
        gated.designLink?.submittedRuns = [choices[1].id]
        precondition(submitted().first?.versions.first?.run == choices[1].id)
        precondition(AssemblyGroup.forPicker(submitted()).isEmpty)
        gated.designLink?.submittedRuns = [choices[0].id]
        precondition(submitted().isEmpty)
        print("Verified that only submitted subsystem revisions enter the picker.")
        let groups = available(2)
        let owner = legacy.key
        let picks = [hinge.key:groups[1].versions[1]]
        let plan = AssemblyPlan(item:preview,revision:draft,parent:owner,title:"Final",groups:groups,picks:picks)
        precondition(plan.selected.map(\.project) == ["test"] && plan.choices[0] == "clamp · As shown")
        let failed = AssemblyReport(status:"blocked",summary:"1 collision at rest",details:["base × hinge"])
        precondition(plan.candidate(failed) == nil)
        let noteFolder = workspace.appendingPathComponent("assembly-chat",isDirectory:true)
        let notes = CADChatState(workspace: noteFolder)
        notes.openProject(owner)
        notes.draft = "Keep this unsent idea"
        let ideas = [["name":"Feed","purpose":"Meter the input"],["name":"Sort","purpose":"Separate the outputs"]]
        let offer:JSONObject = ["event":"subsystem_suggestions","suggestions":ideas]
        precondition(notes.history.maySuggestSubsystems)
        notes.receive(["event":"subsystem_suggestions","suggestions":[ideas[0],ideas[0]]])
        precondition(notes.history.subsystemIdeas == nil)
        notes.receive(offer)
        let subsystemOffer = CADChatState(workspace:noteFolder)
        precondition(!subsystemOffer.history.maySuggestSubsystems && subsystemOffer.history.questions?.isEmpty != false)
        precondition(subsystemOffer.history.remainingIdeas(["FEED"]).map(\.name) == ["Sort"])
        precondition(subsystemOffer.history.messages.isEmpty && subsystemOffer.draft == notes.draft)
        // Repeated suggestions must not replace the saved choices or the draft.
        notes.receive(["event":"subsystem_suggestions","suggestions":Array(ideas.reversed())])
        precondition(notes.history.subsystemIdeas?.map(\.name) == ["Feed","Sort"])
        precondition(CADChatState(workspace:noteFolder).history.subsystemIdeas == subsystemOffer.history.subsystemIdeas)
        precondition(notes.history.remainingIdeas(["feed","sort"]).isEmpty)
        var linked = CADChatHistory()
        linked.designLink = hinge.designLink
        precondition(!linked.maySuggestSubsystems)
        print("Verified optional subsystem naming, saved choices, project scope and draft preservation.")
        try notes.recordAssemblyCheck(plan,report:failed)
        try notes.recordAssemblyCheck(plan,report:failed)
        let readback = CADChatState(workspace: noteFolder)
        precondition(readback.draft == notes.draft && readback.history.messages.count == 1)
        let receipt = readback.history.messages[0]
        precondition(receipt.isUpdate && !receipt.isDialogue && receipt.cadRun == preview.id)
        precondition(receipt.text.contains("base × hinge") && receipt.text.contains("test"))
        readback.openProject(hinge.key)
        do {
            try readback.recordAssemblyCheck(plan,report:failed)
            preconditionFailure("A late result was written into a different conversation")
        } catch { precondition(readback.history.messages.isEmpty) }
        let option = try JSONDecoder().decode(CADChatOption.self,from:JSONSerialization.data(withJSONObject:
            ["id":run,"label":"Final","revision":draft,"mass_g":1,"ready":true,"issues":[]]))
        try parallelSubsystems(preview,option)
        var seed = DesignSeed(project:"result",turn:"turn",option:option)
        seed.assembly = AssemblyRecord(parent:plan.start,selections:plan.selected,choices:plan.choices,
            summary:"Clear",details:[])
        let result = AssemblyReport(status:"checked",summary:"Clear",details:[],seed:seed)
        precondition(plan.candidate(result)?.project == "result")
        let changed = AssemblyPlan(item:preview,revision:draft,parent:owner,title:"Final",groups:groups,picks:[:])
        precondition(changed.candidate(result) == nil)
        print("Verified chat receipts, draft preservation, changed selections and late-result isolation.")
        let saved = CADChatState(workspace: workspace)
        precondition(saved.history.restoredPreview(in: [preview])?.id == run)
        precondition(saved.history.pendingOption(viewing: "accepted-run") == nil)
        var delivery = saved.history
        delivery.messages.append(CADChatMessage(role:"assistant",text:"Ready",peerDelivery:true,cadRun:run))
        precondition(delivery.awaitingSharedCAD(in:"design") == nil)
        let underway = String(repeating:"7",count:32)
        delivery.messages.append(CADChatMessage(role:"assistant",text:"Built",peerDelivery:true,cadRun:underway))
        precondition(delivery.awaitingSharedCAD(in:"design") == underway)
        precondition(delivery.awaitingSharedCAD(in:"assembly") == nil)
        delivery.messages.append(CADChatMessage(role:"assistant",text:"Local reply",cadRun:run))
        precondition(delivery.awaitingSharedCAD(in:"design") == nil)
        let completion = CADChatPresentation(id:run,iteration:nil,replacingRun:prototype.id)
        precondition(completion.completes(delivery,over:prototype))
        precondition(!CADChatPresentation(id:run,iteration:nil,replacingRun:underway).completes(delivery,over:prototype))
        delivery.branch = "different"
        precondition(!completion.completes(delivery,over:prototype))
        print("Live CAD notices and preview follow are scoped to the right conversation, branch and original run.")
        var other = saved.history
        other.branch = "other"
        precondition(other.restoredPreview(in: [preview]) == nil)
        other = saved.history
        other.applied = run
        precondition(other.restoredPreview(in: [preview]) == nil)
        record["base"] = draft
        try JSONSerialization.data(withJSONObject: record).write(to: file)
        precondition(saved.history.restoredPreview(in: [preview]) == nil)
        saved.draft = "Check the material"
        saved.enqueue(provider:.codex, model:"gpt-6.1-terra")
        saved.draft = "Compare the mass"
        saved.enqueue(provider:.codex, model:"")
        let queued = CADChatState(workspace:workspace)
        precondition(queued.queuePaused && queued.history.queue.map(\.text) == ["Check the material", "Compare the mass"])
        precondition(queued.history.queue[0].model == "gpt-6.1-terra")
        queued.openProject(branch)
        precondition(queued.history.queue.isEmpty)
        queued.openProject(legacy.key)
        precondition(queued.history.queue.count == 2)
        queued.removeQueued(queued.history.queue[0].id,edit:true)
        precondition(queued.draft == "Check the material")
        queued.removeQueued(queued.history.queue[0].id)
        precondition(queued.history.queue.isEmpty)

        queued.newChat()
        let key = queued.history.key
        let first = String(repeating: "The mounting plate needs clearance. ", count: 20) + "End."
        let second = "Which motion?\n- Fold (recommended) — compact\n- Slide — smooth"
        queued.receive(["event": "agent_update", "text": first])
        precondition(library.history(key)?.messages.last?.text == first)
        queued.receive(["event": "status", "text": "Checking the brief"])
        queued.receive(["event": "agent_update", "text": "  \n"])
        queued.receive(["event": "agent_update", "text": second])
        precondition(library.history(key)?.messages.map(\.text) == [first, second])
        precondition(ChatDecisions.parse(second) != nil)
        precondition(ChatDecisions(queued.history, WorkflowDocument()) == nil)
        queued.receive(["event": "delta", "text": "Final"])
        queued.receive(["event": "delta", "text": " answer"])
        precondition(queued.saveDraft())
        let restored = CADChatState(workspace: workspace)
        precondition(restored.history.key == key)
        precondition(restored.history.messages.map(\.text) == [first, second, "Final answer"])
        precondition(restored.history.messages.filter(\.isDialogue).map(\.text) == ["Final answer"])
        let check = WorkflowActivityRow(id:"test",text:"Fit checked",kind:"agent",section:nil,run:nil,panel:"checks")
        let transcript = restored.history.projectTranscript(activity:[check])
        precondition(transcript == "Outpace · Testing\nFit checked\n\n" +
            "Outpace · Update · Design\n\(first)\n\nOutpace · Update · Design\n\(second)\n\nOutpace · Design\nFinal answer")
        let take = CADChatMessage(role:"assistant",text:"Try an unloaded fit first.",topic:"design",
                                  progressUpdate:true,quickModel:"gpt-6-luna")
        let recovered = try JSONDecoder().decode(CADChatMessage.self,from:JSONEncoder().encode(take))
        precondition(recovered.quickModel == "gpt-6-luna" && !recovered.isDialogue)
        precondition(recovered.author.contains("Preliminary"))
        restored.receive(["event":"quick_answer", "text":take.text, "turn":"late", "model":"gpt-6-luna"])
        precondition(restored.history.messages.last?.text == "Final answer")
        print("Verified full updates, separate reply, decisions, copied transcript and relaunch.")
        let brief = "# Fixture\nKeep the mount.\nAllow 2 mm."
        restored.receive(["event":"brief","text":brief])
        restored.receive(["event":"tool_finish","tool":"read_project_workflow","outcome":"completed"])
        restored.receive(["event":"brief","text":brief])
        restored.receive(["event":"brief","text":"# Fixture\nKeep the mount.\nAllow 3 mm."])
        restored.receive(["event":"brief","text":"# Fixture\nKeep the mount."])
        restored.receive(["event":"tool_finish","tool":"set_workflow_review","outcome":"failed"])
        restored.receive(["event":"workflow_review","directions":[]])
        precondition(!restored.turnHasInlineDesign)
        restored.receive(["event":"workflow_review","directions":["Fold — compact", "Slide — smooth"]])
        precondition(restored.turnHasInlineDesign)
        restored.receive(["event":"brief_checks","labels":["Travel"]])
        restored.receive(["event":"delta","text":"Ready"])
        precondition(restored.saveDraft())
        let reloaded = CADChatState(workspace:workspace).history
        precondition(reloaded.messages.dropFirst(3).map(\.text) == [
            "Keep the mount.\nAllow 2 mm.", "Allow 3 mm.", "Allow 3 mm.",
            "Fold — compact\nSlide — smooth", "• Travel", "Ready"])
        precondition(reloaded.messages.filter(\.isDialogue).map(\.text) == ["Final answer","Ready"])
        let copyText = reloaded.projectTranscript(activity:[])
        precondition(copyText.contains("Outpace · Removed from brief · Design\nAllow 3 mm."))
        precondition(copyText.contains("Outpace · Design options · Design\nFold — compact\nSlide — smooth"))
        let post = CADChatMessage(role:"assistant",text:"# Load test\nTry [this](https://example.org).\nMore",
                                  topic:"checks",postedFrom:"design",postTurn:"abc")
        precondition(post.excerpt == "Load test\nTry this.")
        precondition(post.text.contains("More"))
        print("Verified inline brief changes, options, checks, post excerpts and separate replies after relaunch.")
        print("Project chats: legacy migration, separate drafts and branches, switch, and relaunch passed.")
    }

    private static func threadHistory(_ root:URL) throws {
        var inbox = PanelInbox()
        var feed = PanelFeed(scope:"wallplate/main",panel:"design")
        inbox.receive(feed,root:root)
        let first = "one"
        feed.add(.checks,first,"First test",run:"cad-1")
        feed.add(.options,"reply-2","New reply",inChat:true)
        inbox.receive(feed,root:root)
        precondition(inbox.counts == ["checks":1,"options":1])
        precondition(inbox.updates.count == 1 && inbox.updates.first?.run == "cad-1")
        feed = PanelFeed(scope:feed.scope,panel:"checks",events:feed.events)
        inbox.receive(feed,root:root)
        precondition(inbox.counts["checks"] == nil)
        let prior = inbox.updates
        feed = PanelFeed(scope:feed.scope,panel:"design",events:feed.events)
        feed.events = []
        inbox.receive(feed,root:root)
        precondition(inbox.updates == prior)
        var again = PanelInbox()
        again.receive(feed,root:root)
        precondition(again.updates == prior)
        feed.add(.checks,first,"First test")
        feed.add(.simulate,"new","New motion study")
        again.receive(feed,root:root)
        let rows = again.updates.map(\.activity)
        precondition(rows.count == 2 && rows[0].text == "First test")
        var design = CADChatHistory(project:"bracket", branch:"proto", turn:"turn1")
        precondition(!design.permitsTeam)
        design.parallelDesign = true
        let post: JSONObject = ["turn":"turn1", "project":"bracket", "branch":"proto",
                                "text":"Measure the opening.", "topic":"checks"]
        func posted(_ changes: JSONObject, _ origin: String = "design") -> CADChatMessage? {
            CADChatState.threadPost(post.merging(changes) { _,new in new },history:design,origin:origin,run:"v3")
        }
        precondition(WorkspacePanel.recent(messages:[],activity:[]).isEmpty)
        precondition(WorkspacePanel.destination("testing",placement:false) == .checks)
        precondition(WorkspacePanel.destination("purchasing",placement:true) == nil)
        precondition(posted(["turn":"old"]) == nil && posted(["project":"other"]) == nil)
        var phase:JSONObject = ["event":"team_post","phase":1,"topic":"custom-"+String(repeating:"a",count:32),"thread_title":"Drive review"]
        let proposal=posted(phase)!
        design.messages.append(proposal)
        precondition(posted(phase)==nil)
        phase["phase"]=2
        precondition(posted(phase.merging(["turn":"old"]) { _,new in new })==nil)
        design.messages.append(posted(phase)!)
        precondition(posted(phase)==nil)
        phase["phase"]=3
        precondition(posted(phase)==nil)
        design.messages.removeLast(2)
        precondition(posted(["branch":"main"]) == nil && posted(["text":"  "]) == nil)
        precondition(posted(["topic":"files"]) == nil && posted([:],"checks") == nil)
        precondition(posted(["topic":"design"],"checks") == nil)
        for panel in WorkspacePanel.threads.dropFirst() {
            let notice = posted(["topic":panel.id])!
            var copy = design
            copy.messages = [notice]
            precondition(copy.singleDestination(run:"v3") == panel)
            precondition(copy.singleDestination(run:"v4") == nil)
            copy.saveDraft("Leave this alone",in:panel.id)
            precondition(copy.singleDestination(run:"v3") == nil)
        }
        for (i,topic) in ["checks","purchasing","assembly"].enumerated() {
            var message = posted(["topic":topic])!
            message.recorded_at = Double(10+i)
            design.messages.append(message)
            precondition(posted(["topic":topic]) == nil)
        }
        let decoded = try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(design))
        precondition(decoded.permitsTeam)
        precondition(decoded.singleDestination(run:"v3") == nil)
        precondition(decoded.messages.allSatisfy { $0.cadRun == "v3" && $0.postedFrom == "design" && $0.postTurn == "turn1" })
        precondition(WorkspacePanel.recent(messages:decoded.messages,activity:[]) == [.assembly,.purchasing,.checks])
        var badges = PanelFeed(scope:"design/bracket/proto",panel:"design")
        badges.native(decoded.key,history:decoded,document:WorkflowDocument(),items:[],estimate:nil,checks:nil)
        precondition(badges.events.count == 3 && badges.events.allSatisfy { $0.inChat })
        let reply = CADChatMessage(role:"assistant",text:"Earlier",topic:"parts",recorded_at:10)
        let recent = WorkspacePanel.recent(messages:[reply],activity:rows)
        precondition(recent == [.simulate,.checks,.parts])
        feed = PanelFeed(scope:feed.scope,panel:"simulate",events:feed.events)
        again.receive(feed,root:root)
        precondition(again.counts["simulate"] == nil && again.updates.count == 2)
        again.receive(PanelFeed(scope:"wallplate/alternate",panel:"design"),root:root)
        precondition(again.updates.isEmpty && again.counts.isEmpty)
        again.receive(feed,root:root)
        precondition(again.updates.count == 2)

        let chat = CADChatState(workspace:root)
        chat.newChat()
        let file = ManufacturingReceipt.File(filename:"shelf.3mf",sha256:"",bytes:0)
        let archive = ManufacturingReceipt.File(filename:"packet.zip",sha256:"",bytes:0)
        let receipt = ManufacturingReceipt(run:"model",revision:"version",folder:"invalid",label:"Shelf",
            process:"print",warning:"Unsliced",part:"shelf",files:[archive,file])
        precondition(receipt.primary == file && receipt.chatLabel.contains(file.filename))
        precondition((try? receipt.checkedURL(file)) == nil)
        let plan = MakePlan(run:"model",revision:"version",process:"print",parts:[.init(name:"Bracket",copies:["a","b"])])
        let proposed = CADChatMessage(role:"assistant",text:plan.summary,makePlan:plan,cadRun:"model",topic:"make",postedFrom:"design")
        let guide = CADChatMessage(role:"assistant",text:"Assembly",guideReady:true,cadRun:"model",topic:"assembly",postedFrom:"make")
        let restored = try JSONDecoder().decode([CADChatMessage].self,from:JSONEncoder().encode([proposed,guide]))
        precondition(restored[0].makePlan == plan && restored[0].text.contains("2 × Bracket"))
        precondition(restored[1].guideReady == true && restored[1].topicID == "assembly")
        let key = chat.history.key
        chat.draft = "Preserve this"
        try chat.saveExport(receipt,for:key)
        try chat.saveExport(receipt,for:key)
        let saved = CADChatState(workspace:root)
        precondition(saved.history.messages.count == 1 && saved.history.messages.first?.topicID == "make")
        precondition(saved.history.messages.first?.manufacturing == receipt && saved.draft == chat.draft)
        precondition(saved.history.messages.first?.postedFrom == "design")
        let machine = ShopMachine(name:"Workshop router",process:"router")
        let routed = ManufacturingReceipt(run:"model",revision:"version",folder:"router-folder",label:"Shelf",
            process:"router",warning:"Check",part:"part:shelf",files:[archive,
              .init(filename:"shelf.dxf",sha256:"",bytes:0),.init(filename:"shelf.step",sha256:"",bytes:0)],
            setup:.init(equipment:machine,copies:["right"],material:"Oak"))
        let feedback = WorkflowActivityRow(id:"plate",text:receipt.summary,kind:"update",
            section:nil,run:receipt.run,manufacturing:receipt)
        let secondExport = WorkflowActivityRow(id:"router",text:routed.summary,kind:"update",
            section:nil,run:routed.run,manufacturing:routed)
        let savedRow = CADChatMessage.export(receipt,from:"make")
        let thread = ChatEntry.thread([savedRow], [feedback,secondExport])
        precondition(Set(thread.map(\.id)) == ["chat-" + savedRow.id,"activity-router"])
        precondition(ChatEntry.thread([], [feedback]).map(\.id) == ["activity-plate"])
        let guideJSON = """
        {"run":"model","revision":"version","status":"preview","stale":false,"items":[
        {"id":"part:shelf","item":"Shelf","method":"unassigned","quantity":2,"occurrences":["left","right"]}]}
        """
        let report = try JSONDecoder().decode(BuildGuideReport.self,from:Data(guideJSON.utf8))
        precondition(routed.occurrences(in:report) == ["right"])
        precondition(routed.primary?.ext == "dxf" && routed.summary.contains("CNC router") && !routed.summary.contains("ZIP"))
        var legacy = routed
        legacy.setup = nil
        precondition(legacy.occurrences(in:report) == ["left"])
        let other = try JSONDecoder().decode(BuildGuideReport.self,from:Data(guideJSON.replacingOccurrences(of:"version",with:"changed").utf8))
        precondition(routed.occurrences(in:other).isEmpty)
        let finish = chat.exportRecorder(from:"assembly")
        chat.selectTopic(.assembly)
        let position = GuidePosition(guide:"original",step:3,title:"Join the halves")
        chat.resumeGuide(position,run:"model")
        chat.resumeGuide(position,run:"model")
        let progress = CADChatState(workspace:root)
        precondition(progress.history.messages.count == 2 && progress.history.messages.last?.guidePosition == position)
        chat.newChat()
        try finish(routed,key)
        try finish(routed,key)
        let library = CADChatLibrary(workspace:root)
        let ownerHistory = library.history(key)
        precondition(library.active?.key == chat.history.key && ownerHistory?.messages.count == 3)
        precondition(ownerHistory?.messages.last?.postedFrom == "assembly" && ownerHistory?.messages.last?.manufacturing == routed)
        precondition(chat.history.messages.isEmpty && ownerHistory?.draft(in:"design") == "Preserve this")
        do {
            try chat.saveExport(receipt,for:key)
            preconditionFailure("Cross-project file")
        } catch { precondition(chat.history.messages.isEmpty) }
        print("Verified thread history, read state, recency, export persistence and branch isolation.")
    }

    private static func versionFlow() throws {
        let option: (String,String) -> WorkflowConcept = {
            WorkflowConcept(id:$0,name:$1,approach:$0 == "sliding" ? "compact" : "precise",load_path:"",benefits:[],tradeoffs:[],
                            manufacturing:[],failures:[],release_blockers:[])
        }
        var document = WorkflowDocument()
        document.review = WorkflowReviewData(summary:"",requirements:[],
            concepts:[option("sliding","Slide"), option("rotary","Turn")],questions:[])
        document.review_version = 4
        let labels = ["Slide — compact","Turn — precise"]
        let pair = ChatConcept.snapshot(document,version:4,lines:labels)
        precondition(pair?.map(\.id) == ["sliding","rotary"])
        precondition(ChatConcept.snapshot(document,version:5,lines:labels) == nil)
        precondition(ChatConcept.snapshot(document,version:4,lines:["Slide — old","Turn — precise"]) == nil)
        let message = CADChatMessage(role:"assistant",text:labels.joined(separator:"\n"),
                                     resultTitle:"Design options",comparison:pair)
        let saved = try JSONEncoder().encode(message)
        let replay = try JSONDecoder().decode(CADChatMessage.self,from:saved)
        precondition(replay.isComparison && replay.comparison == pair)
        document.review_brief_version = 0
        let question = CADDesignQuestion(prompt:"Which motion?",suggestion:"Turn — fewer parts",
            alternatives:["Slide — less effort"],concept_ids:["rotary","sliding"])
        document.decision = question
        var thread=CADChatHistory(questions:[question])
        let answers=thread.conceptAnswers(in:document)
        precondition(answers?["rotary"] == question.suggestion && answers?["sliding"] == question.alternative)
        document.brief_version += 1
        precondition(thread.conceptAnswers(in:document) == nil)
        document.brief_version = 0
        var unrelated=CADDesignQuestion(prompt:"Which material?",suggestion:"Steel",alternatives:["Brass"])
        document.decision = unrelated
        thread.questions = [unrelated]
        precondition(thread.conceptAnswers(in:document) == nil)
        unrelated.concept_ids = ["missing","rotary"]
        document.decision=unrelated
        thread.questions=[unrelated]
        precondition(thread.conceptAnswers(in:document) == nil)
        thread.messages = [CADChatMessage(role:"assistant",text:"Before",visual:"<svg/>",cadRun:"v1"),
                           CADChatMessage(role:"assistant",text:"After",visual:"<svg/>",cadRun:"v2")]
        let restored = try JSONDecoder().decode(CADChatHistory.self,from:JSONEncoder().encode(thread))
        precondition(restored.messages.map(\.cadRun)==["v1","v2"])
        precondition(restored.messages.map(\.text)==["Before","After"])
        let thin = Bounds(lo:.zero,hi:SIMD3<Float>(0.08,0.004,0.02))
        let layers = ["plate":thin,"cover":thin.translated([0,0.004,0])]
        let spread=GuideLayout.offsets(layers,separated:true)
        precondition(spread["plate"] == .zero && spread["cover"]!.y>0)
        precondition(GuideLayout.offsets(layers,separated:false).values.allSatisfy{$0 == .zero})
        precondition(GuideLayout.offsets(["plate":thin],separated:true)["plate"] == .zero)
        let seat=Bounds(lo:[0,0,0],hi:[0.12,0.01,0.02])
        let fastener=Bounds(lo:[0.01,-0.003,0.01],hi:[0.014,0.013,0.014])
        let nut=Bounds(lo:[0.009,-0.003,0.009],hi:[0.015,0.001,0.015])
        let support=["handle":seat,"bolt":fastener,"nut":nut,"loose":nut.translated([1,0,0])]
        precondition(GuideLayout.changes(support,added:["bolt"],entry:nil).isEmpty)
        let underside=GuideLayout.changes(["handle":seat,"bolt":fastener],added:["bolt"],entry:.below)["bolt"]!
        precondition(underside.offset.y < 0 && underside.edge.y < underside.rim.y)
        precondition(GuideLayout.Face.front.axis == 2 && GuideLayout.Face.front.positive)
        let changes=GuideLayout.changes(support,added:["bolt","nut","loose"],entry:.below)
        precondition(changes.count==2 && changes["loose"]==nil && changes["handle"]==nil)
        let bolt=GuideLayout.changes(support,added:["bolt","nut","loose"],entry:.above)["bolt"]!, rear=changes["nut"]!
        precondition(fastener.lo.y+bolt.offset.y>seat.hi.y && nut.hi.y+rear.offset.y<seat.lo.y)
        precondition(bolt.offset.x==0 && bolt.offset.z==0 && bolt.rim.y==seat.hi.y)
        precondition(rear.edge.y<rear.rim.y && rear.rim.y==0)
        let booklet="""
        {"run":"part","revision":"test","status":"preview","stale":false,
        "items":[{"id":"part:rail","item":"Rail","quantity":2,"method":"make","occurrences":["a","b"]},
        {"id":"part:base","item":"Base","quantity":1,"method":"stock","occurrences":["seat"]}],
        "guide":{"purpose":"Sample","instructions":[],"supplies":[],"limits":[],"steps":[
        {"title":"First","action":"Set","check":"Flat","items":["part:base","part:rail"],"occurrences":["seat","a"]},
        {"title":"Second","action":"Add","check":"Flush","items":["part:base","part:rail"],"occurrences":["seat","b","a"]},
        {"title":"Other","action":"Inspect","check":"Ready","items":["part:rail"],"occurrences":["a"]},
        {"title":"Reset","action":"Inspect","check":"Ready","items":["part:base"],"occurrences":["seat"]}
        ]}}
        """
        let book=try JSONDecoder().decode(BuildGuideReport.self,from:Data(booklet.utf8))
        precondition(book.illustration(-1)==nil && book.illustration(4)==nil)
        precondition(book.illustration(0)?.added == [] && book.illustration(0)?.items.first?.quantity==1)
        precondition(book.illustration(1)?.added == ["b"] && book.illustration(1)?.items.first?.quantity==2)
        precondition(book.illustration(2)?.added == [] && book.illustration(3)?.added == [])
        print("Verified per-copy changes, paired alignment and unrelated parts in the assembly guide.")
        print("Verified decision matching, stale and unrelated choices, version pins and assembly spacing.")
    }
}

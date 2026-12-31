import SwiftUI
import WebKit
import CryptoKit

/// A site describes its browser entry point and file exchange capabilities.
/// Site sessions live in WebKit on this Mac. They never travel through MCP.
enum CADSite: String, CaseIterable, Identifiable {
    case onshape = "Onshape"
    case fusion = "Autodesk Fusion"
    case files = "Other CAD"
    var id: String {rawValue}
    enum Access { case session, browser, file }
    var access: Access {
        switch self {
        case .onshape: return .session
        case .fusion: return .browser
        case .files: return .file
        }
    }
    var home: URL? {
        switch self {
        case .onshape: return URL(string:"https://cad.onshape.com/documents")
        case .fusion: return URL(string:"https://myhub.autodesk360.com/")
        case .files: return nil
        }
    }
    var instruction: String {
        switch self {
        case .onshape: return "Open a document. Right-click the Assembly or Part Studio tab, choose Export, then STEP and Download."
        case .fusion: return "Open your hub and download a STEP export. If you only have a native design, export a STEP from Fusion first."
        case .files: return "In your CAD app, export the assembly or part as STEP. Choose the .step or .stp file here."
        }
    }
    func owns(_ url: URL) -> Bool {
        guard url.scheme?.lowercased()=="https", url.user == nil, url.password == nil,
              url.port == nil || url.port == 443, let host=url.host?.lowercased() else {return false}
        switch self {
        case .onshape: return host.hasSuffix(".onshape.com") && !["forum.onshape.com","www.onshape.com"].contains(host)
        case .fusion: return host.hasSuffix(".autodesk360.com") || ["a360.co","fusion.online.autodesk.com","fusion.team.autodesk.com"].contains(host)
        case .files: return false
        }
    }
    static var preference: String { "cad.exchange." + AppPaths.workspace.standardizedFileURL.path }
    static var preferred: CADSite { CADSite(rawValue:UserDefaults.standard.string(forKey:preference) ?? "") ?? .onshape }
    var profileKey: String {Self.preference + "." + rawValue}
    var profile: UUID? { UserDefaults.standard.string(forKey:profileKey).flatMap(UUID.init(uuidString:)) }
    @MainActor var store: WKWebsiteDataStore {
        let id=profile ?? UUID()
        UserDefaults.standard.set(id.uuidString,forKey:profileKey)
        return .init(forIdentifier:id)
    }
    @MainActor func forget() async throws {
        if let id=profile {
            try await WKWebsiteDataStore.remove(forIdentifier:id)
            UserDefaults.standard.removeObject(forKey:profileKey)
        }
        if self == Self.preferred { UserDefaults.standard.removeObject(forKey:Self.preference) }
    }
}

struct CADExchangeRequest: Identifiable {
    enum Kind { case account, receive, give }
    let id=UUID()
    let kind: Kind
    var site: CADSite = .preferred
    var link: URL?
    var draft: String?
    var question = ""
    static func route(_ text:String) -> Self? {
        let detector=try? NSDataDetector(types:NSTextCheckingResult.CheckingType.link.rawValue)
        let links=detector?.matches(in:text,range:NSRange(text.startIndex...,in:text)) ?? []
        let lower=text.lowercased()
        let incoming=lower.range(of:#"\b(from|import|download|load|open)\b"#,options:.regularExpression) != nil
        let outgoing = !incoming && lower.range(of:#"\b(export|send|push|upload|save|take|put|bring)\b.{0,70}\b(to|into|in|back)\b"#,options:.regularExpression) != nil
        var site:CADSite?
        var link:URL?
        var question=text
        if !links.isEmpty {
            guard links.count==1,let match=links.first,let url=match.url,
                  let provider=CADSite.allCases.first(where:{$0.owns(url)}),
                  let range=Range(match.range,in:text) else {return nil}
            if provider == .onshape && url.pathComponents.dropFirst().first != "documents" {return nil}
            site=provider
            link=url
            let rest=text.replacingCharacters(in:range,with:"").trimmingCharacters(in:.whitespacesAndNewlines)
            if rest.isEmpty {question="Show me the parts in this STEP."}
            else if rest.hasSuffix("?") || rest.hasSuffix(".") {question=rest}
            else {question.replaceSubrange(range,with:"the imported STEP")}
        } else {
            guard lower.range(of:#"\b(import|bring|open|load|get|download|export|upload|connect|send|push|save|take|put|link|sign in)\b"#,options:.regularExpression) != nil else {return nil}
            if lower.range(of:#"\bonshape\b"#,options:.regularExpression) != nil {site = .onshape}
            else if lower.range(of:#"\b(autodesk fusion|fusion( 360)?)\b"#,options:.regularExpression) != nil {site = .fusion}
            else if lower.contains("my cad account") || lower.contains("my cad app") {site = .preferred}
            if lower.hasPrefix("how ") || lower.hasPrefix("what ") {return nil}
        }
        guard let site else {return nil}
        let login = lower.range(of:#"\b(connect|sign in|link my)\b"#,options:.regularExpression) != nil && link == nil
        return Self(kind: login ? .account : outgoing ? .give : .receive,site:site,link:link,draft:text,question:question)
    }
}

/// Pin the exact bytes approved for a transfer. Never infer a path from a chat message.
struct CADTransfer {
    let url: URL
    let digest: String
    let bytes: Int
    var details: String {
        ByteCountFormatter.string(fromByteCount:Int64(bytes),countStyle:.file) + " · " + digest.prefix(10)
    }
    static func pin(_ url:URL) throws -> Self {
        let scoped=url.startAccessingSecurityScopedResource()
        defer {if scoped {url.stopAccessingSecurityScopedResource()}}
        let props=try url.resourceValues(forKeys:[.isSymbolicLinkKey,.isRegularFileKey,.fileSizeKey])
        guard props.isRegularFile == true, props.isSymbolicLink != true, (props.fileSize ?? 0)>0,
              (props.fileSize ?? 0)<=512*1024*1024,
              ["step","stp"].contains(url.pathExtension.lowercased()) else {
            throw ReviewError.invalid("Choose one uncompressed STEP or STP file up to 512 MB.")
        }
        let data=try Data(contentsOf:url,options:.mappedIfSafe)
        guard String(decoding:data.prefix(256),as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines).hasPrefix("ISO-10303-21;"),
              String(decoding:data.suffix(256),as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines).hasSuffix("END-ISO-10303-21;") else {
            throw ReviewError.invalid("This download isn’t a complete STEP file. Choose STEP when exporting.")
        }
        return Self(url:url,digest:SHA256.hash(data:data).map{String(format:"%02x",$0)}.joined(),bytes:data.count)
    }
    static func savedSTEP(_ root:URL, board:String, revision:Int, sha:String) throws -> URL {
        guard board.range(of:"^[A-Za-z0-9_-]{1,64}$",options:.regularExpression) != nil else {
            throw ReviewError.invalid("Open the saved assembly first.")
        }
        let folder=root.appendingPathComponent("boards/"+board)
        let state=json(folder.appendingPathComponent("state.json"))
        guard state["revision"] as? Int == revision, state["sha"] as? String == sha else {
            throw ReviewError.invalid("The assembly changed. Open the current revision and try again.")
        }
        if let last=(state["history"] as? [JSONObject])?.last,
           let key=last["id"] as? String, key.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil {
            return folder.appendingPathComponent(key+"/assembly.step")
        }
        guard (state["history"] as? [JSONObject])?.isEmpty == true,let source=state["source"] as? String,
              source.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil else {
            throw ReviewError.invalid("Save a STEP revision before exporting.")
        }
        let original=root.appendingPathComponent("imports/"+source+".step")
        guard try pin(original).digest==sha else {
            throw ReviewError.invalid("The source changed. Open the original assembly again.")
        }
        return original
    }
}

@MainActor final class CADBrowser: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    @Published var page: WKWebView?
    @Published var host = ""
    @Published var busy = false
    @Published var problem = ""
    @Published var incoming: CADTransfer?
    @Published var upload: CADTransfer?
    @Published var pendingHost = ""
    @Published var delivered = false
    private var site: CADSite = .onshape
    private var receiving = false
    private var transfer: WKDownload?
    private var destination: URL?
    private var directory: URL?
    private var picker: (([URL]?) -> Void)?
    private var generation=UUID()

    func open(_ site:CADSite, link:URL?, kind:CADExchangeRequest.Kind) {
        close()
        guard site.access == .session,let url=link ?? site.home,site.owns(url) else {return}
        self.site=site
        receiving=kind == .receive
        let config=WKWebViewConfiguration()
        config.websiteDataStore=site.store
        let web=WKWebView(frame:.zero,configuration:config)
        web.navigationDelegate=self
        web.uiDelegate=self
        web.allowsBackForwardNavigationGestures=true
        page=web
        host=url.host ?? ""
        busy=true
        web.load(URLRequest(url:url))
    }
    func close() {
        generation=UUID()
        answer(false)
        transfer?.cancel { _ in }
        transfer=nil
        page?.stopLoading()
        page?.uiDelegate=nil
        page?.navigationDelegate=nil
        page=nil
        if let directory {try? FileManager.default.removeItem(at:directory)}
        directory=nil
        destination=nil
        incoming=nil;upload=nil;problem="";delivered=false
        host=""
        busy=false
    }
    func webView(_ webView:WKWebView, decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        guard let url=action.request.url else {decisionHandler(.cancel);return}
        guard page === webView else {decisionHandler(.cancel);return}
        let blob=url.scheme=="blob" && webView.url.map(site.owns) == true
        let safe=url.scheme=="https" && url.user==nil && url.password==nil
        guard safe || blob || url.absoluteString=="about:blank" else {decisionHandler(.cancel);return}
        if action.shouldPerformDownload {
            decisionHandler(receiving ? .download : .cancel)
        } else {decisionHandler(.allow)}
    }
    func webView(_ webView:WKWebView, createWebViewWith configuration:WKWebViewConfiguration,
                 for action:WKNavigationAction, windowFeatures:WKWindowFeatures) -> WKWebView? {
        if action.targetFrame==nil, action.request.url?.scheme=="https" {webView.load(action.request)}
        return nil
    }
    func webView(_ webView:WKWebView, decidePolicyFor response:WKNavigationResponse,
                 decisionHandler:@escaping (WKNavigationResponsePolicy)->Void) {
        let ext=(response.response.suggestedFilename as NSString?)?.pathExtension.lowercased()
        let file=["step","stp"].contains(ext ?? "") || !response.canShowMIMEType ||
            (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField:"Content-Disposition")?.lowercased().contains("attachment") == true
        if file && (response.isForMainFrame || ["step","stp"].contains(ext ?? "")) {
            if !receiving {problem="Open Import STEP from project chat to download a file."}
            decisionHandler(receiving ? .download : .cancel)
        } else {decisionHandler(.allow)}
    }
    func webView(_ webView:WKWebView, didStartProvisionalNavigation navigation:WKNavigation!) {busy=true}
    func webView(_ webView:WKWebView, didCommit navigation:WKNavigation!) {
        answer(false)
        host=webView.url?.host ?? ""
    }
    func webView(_ webView:WKWebView, didFinish navigation:WKNavigation!) {host=webView.url?.host ?? "";busy=false}
    func webView(_ webView:WKWebView, didFailProvisionalNavigation navigation:WKNavigation!, withError error:Error) {
        busy=false
        if (error as NSError).code != NSURLErrorCancelled && (error as NSError).domain != WKError.errorDomain {
            problem="Couldn’t load this page. Try the browser option and choose the exported STEP here."
        }
    }
    func webView(_ webView:WKWebView,navigationAction:WKNavigationAction,didBecome download:WKDownload) { accept(download) }
    func webView(_ webView:WKWebView,navigationResponse:WKNavigationResponse,didBecome download:WKDownload) { accept(download) }
    private func accept(_ download:WKDownload) {
        guard receiving,page != nil,transfer==nil,incoming==nil else {download.cancel {_ in};return}
        transfer=download
        download.delegate=self
    }
    func download(_ download:WKDownload, decideDestinationUsing response:URLResponse,
                  suggestedFilename:String, completionHandler:@escaping(URL?)->Void) {
        guard download === transfer else {completionHandler(nil);return}
        let name=(suggestedFilename as NSString).lastPathComponent
        guard download === transfer, ["step","stp"].contains((name as NSString).pathExtension.lowercased()),
              !name.hasPrefix("."),name.utf8.count<240,response.expectedContentLength<=512*1024*1024 else {
            problem="Choose a single, uncompressed STEP or STP export up to 512 MB."
            busy=false;transfer=nil;completionHandler(nil);return
        }
        do {
            let dir=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
            if let directory {try? FileManager.default.removeItem(at:directory)}
            directory=dir
            destination=dir.appendingPathComponent(name)
            busy=true
            completionHandler(destination)
        } catch {problem=error.localizedDescription;busy=false;transfer=nil;completionHandler(nil)}
    }
    func downloadDidFinish(_ download:WKDownload) {
        guard transfer === download,let destination else {return}
        transfer=nil
        receive(destination)
    }
    func receive(_ file:URL) {
        generation=UUID()
        let ticket=generation
        problem=""
        busy=true
        Task {
            defer {if ticket==generation {busy=false}}
            do {
                let result=try await Task.detached {try CADTransfer.pin(file)}.value
                if ticket==generation {incoming=result}
            } catch {if ticket==generation {problem=error.localizedDescription}}
        }
    }
    func download(_ download:WKDownload,didFailWithError error:Error,resumeData:Data?) {
        guard transfer === download else {return}
        transfer=nil;busy=false
        problem="The download stopped. Retry, or choose a STEP you downloaded in your browser."
    }
    func webView(_ webView:WKWebView,runOpenPanelWith parameters:WKOpenPanelParameters,
                 initiatedByFrame frame:WKFrameInfo, completionHandler:@escaping ([URL]?)->Void) {
        guard page === webView, let url=webView.url, site.owns(url), frame.isMainFrame,
              frame.securityOrigin.protocol=="https",
              frame.securityOrigin.host.lowercased()==url.host?.lowercased(), picker==nil,
              upload != nil, !delivered else {
            problem="Use Export STEP in chat to select a saved version before uploading."
            completionHandler(nil);return
        }
        pendingHost=url.host ?? ""
        picker=completionHandler
    }
    func answer(_ approve:Bool) {
        let handler=picker
        picker=nil
        defer {pendingHost=""}
        guard let handler else {return}
        guard approve, let upload, let url=page?.url,site.owns(url),url.host==pendingHost else {
            handler(nil);return
        }
        guard (try? CADTransfer.pin(upload.url).digest) == upload.digest else {
            problem="The file changed. Close and reopen Export STEP."
            handler(nil);return
        }
        delivered=true
        handler([upload.url])
    }
}

struct CADWebPage:NSViewRepresentable {
    let web:WKWebView
    func makeNSView(context:Context) -> WKWebView { web }
    func updateNSView(_ view:WKWebView,context:Context) {}
}

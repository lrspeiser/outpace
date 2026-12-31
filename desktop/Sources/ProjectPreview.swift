import SwiftUI
import SceneKit
import CryptoKit
import zlib

/// Local inputs only. A sidebar drawing is never a project edit or a sync event.
enum ProjectPreview {
    case model(ReviewItem)
    case step(root:URL,board:String,updated:TimeInterval)

    static func design(_ project:CADProjectKey, visible:ReviewItem?, selected:ReviewItem?,
                       saved:ReviewItem?) -> ReviewItem? {
        [visible,selected,saved].compactMap{$0}.first {
            !$0.sample && ($0.projectID ?? $0.editableProject) == project.project && $0.branch == project.branch
        }
    }

    var identity:String {
        switch self {
        case .model(let item): return item.viewer.path + "#" + String(item.date.timeIntervalSince1970)
        case let .step(root,board,updated): return root.path + "/boards/" + board + "#" + String(updated)
        }
    }

    func scene() throws -> ReviewScene {
        switch self {
        case .model(let item): return try ReviewScene(data:item.checkedViewer())
        case let .step(root,board,_): return try STEPPreview.scene(root:root,board:board)
        }
    }
}

/// Serialize offscreen renders so scrolling past large files cannot open several
/// assemblies at once. Only small bitmaps survive the render, never the CAD.
private actor ProjectPictures {
    static let shared=ProjectPictures()
    private let images=NSCache<NSString,NSData>()
    private lazy var renderer=MTLCreateSystemDefaultDevice().map{SCNRenderer(device:$0,options:nil)}

    init() {
        images.countLimit=100
        images.totalCostLimit=12*1024*1024
    }

    func picture(_ input:ProjectPreview) -> Data? {
        let key=input.identity as NSString
        if let image=images.object(forKey:key) {return image as Data}
        guard !Task.isCancelled,let renderer else {return nil}
        return autoreleasepool {
            guard let model=try? input.scene(), !Task.isCancelled else {return nil}
            model.setAssemblyColors(nil,muted:true)
            let extent=model.sizeMetres
            let flat = extent.y < max(extent.x,extent.z)*0.25
            let eye:SIMD3<Float>? = flat ? simd_normalize(SIMD3(0.43,1.45,0.8)) : nil
            model.camera.camera?.usesOrthographicProjection=true
            model.frameIllustration(focus:[],aspect:1.2,eye:eye,margin:0.93)
            renderer.scene=model.scene
            renderer.pointOfView=model.camera
            defer {renderer.pointOfView=nil;renderer.scene=nil}
            let size=CGSize(width:144,height:120)
            let image=renderer.snapshot(atTime:0,with:size,antialiasingMode:.multisampling2X)
            guard let bytes=image.tiffRepresentation else {return nil}
            images.setObject(bytes as NSData,forKey:key,cost:bytes.count)
            return bytes
        }
    }
}

struct ProjectPicture:View {
    let input:ProjectPreview?
    let icon:String
    let active:Bool
    @State private var rendered:(key:String,image:NSImage)?
    var body:some View {
        ZStack {
            RoundedRectangle(cornerRadius:8).fill(MiniCanvas.paper)
            if let rendered,rendered.key == input?.identity {
                Image(nsImage:rendered.image).resizable().scaledToFit()
            } else {
                Image(systemName:icon).font(.system(size:19,weight:.medium))
                    .foregroundStyle(active ? OutpacePalette.teal : Color.secondary)
            }
        }.frame(width:60,height:50).clipShape(RoundedRectangle(cornerRadius:8))
        .overlay {RoundedRectangle(cornerRadius:8).strokeBorder(active ? OutpacePalette.teal : .white.opacity(0.13),lineWidth:active ? 1.6 : 1)}
        .accessibilityHidden(true)
        .task(id:input?.identity,priority:.utility) {
            rendered=nil
            guard let input,let data=await ProjectPictures.shared.picture(input),
                  !Task.isCancelled,let image=NSImage(data:data) else {return}
            rendered=(input.identity,image)
        }
    }
}

/// Read the cached tessellation used by the STEP editor. No STEP conversion,
/// editor launch or model call is needed when the project list appears.
private enum STEPPreview {
    struct Board:Decodable {
        let source,sha:String
        let offsets:[String:[Double]]
    }
    struct Index:Decodable {
        struct Item:Decodable {
            let id:String
            let ref:Int
            let matrix:[[Double]]
        }
        let items:[Item]
        let sha256,geometry_sha256:String
    }
    struct Mesh:Decodable {
        let definitions:[String:[Int]]
        let source,sha:String
        let size:Int
    }
    static let invalid=ReviewError.invalid("Open the STEP assembly to refresh its preview.")
    static func read(_ file:URL,limit:Int=16*1024*1024) throws ->Data {
        let values=try file.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey,.isSymbolicLinkKey])
        guard values.isRegularFile == true, values.isSymbolicLink != true,
              let count=values.fileSize, count>0,count<=limit else {throw invalid}
        return try Data(contentsOf:file,options:.mappedIfSafe)
    }

    static func scene(root:URL, board:String) throws -> ReviewScene {
        guard board.range(of:"^[A-Za-z0-9_-]{1,64}$",options:.regularExpression) != nil else { throw invalid }
        let decoder=JSONDecoder()
        let state=try decoder.decode(Board.self,from:read(root.appendingPathComponent("boards/"+board+"/state.json")))
        let builtIn=state.source=="kitbot" || state.source=="sample"
        guard builtIn || state.source.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil else {throw invalid}
        let folder=root.appendingPathComponent((builtIn ? "assets/" : "imports/")+state.source)
        let index=try decoder.decode(Index.self,from:read(folder.appendingPathComponent("index.json")))
        let mesh=try decoder.decode(Mesh.self,from:read(folder.appendingPathComponent("mesh-v1.json")))
        guard index.sha256==state.sha, index.geometry_sha256==mesh.source, !index.items.isEmpty,
              index.items.count<=20000, !Task.isCancelled else {throw invalid}
        let packed=try read(folder.appendingPathComponent("mesh-v1.bin"),limit:64*1024*1024)
        guard packed.count==mesh.size, SHA256.hash(data:packed).map({String(format:"%02x",$0)}).joined()==mesh.sha else {throw invalid}
        var views=[JSONObject](),accessors=[JSONObject](),meshes=[JSONObject](),nodes=[JSONObject]()
        var references=[Int:Int](), length=0
        let limit=96*1024*1024
        for part in index.items {
            if references[part.ref]==nil {
                guard let def=mesh.definitions[String(part.ref)], def.count==3,
                      def[0]>=0, def[0]<=limit, def[1]>0, def[1]<=limit/12, def[2]>0, def[2]<=limit/4 else {throw invalid}
                let faces=def[0]+def[1]*12
                length=max(length,faces+def[2]*4)
                guard length<=limit else {throw invalid}
                let start=views.count
                views.append(["buffer":0,"byteOffset":def[0],"byteLength":def[1]*12])
                views.append(["buffer":0,"byteOffset":faces,"byteLength":def[2]*4])
                accessors.append(["componentType":5126,"count":def[1],"bufferView":start])
                accessors.append(["componentType":5125,"count":def[2],"bufferView":start+1])
                references[part.ref]=meshes.count
                let primitive:JSONObject=["attributes":["POSITION":start],"indices":start+1]
                meshes.append(["primitives":[primitive]])
            }
            let m=part.matrix, shift=state.offsets[part.id] ?? [0,0,0]
            guard m.count==4, m.allSatisfy({$0.count==4}), shift.count==3,
                  let ref=references[part.ref] else {throw invalid}
            // STEP is Z up in millimeters, the native renderer is Y up in meters.
            var transform=[Double]()
            for col in 0..<4 {
                let t=col==3 ? shift : [0,0,0]
                transform += [(m[0][col]+t[0])/1000,(m[2][col]+t[2])/1000,-(m[1][col]+t[1])/1000,col==3 ? 1:0]
            }
            nodes.append(["name":part.id,"mesh":ref,"matrix":transform])
        }
        var raw=Data(count:length),written=uLongf(length)
        let status=raw.withUnsafeMutableBytes { target in
            packed.withUnsafeBytes { source in
                uncompress(target.bindMemory(to:Bytef.self).baseAddress,&written,
                           source.bindMemory(to:Bytef.self).baseAddress,uLong(packed.count))
            }
        }
        guard status==Z_OK,written==length,!Task.isCancelled else {throw invalid}
        let document:JSONObject=["nodes":nodes,"meshes":meshes,"bufferViews":views,"accessors":accessors,
                                "scenes":[["nodes":Array(nodes.indices)]]]
        return try ReviewScene(document:document,data:raw,bin:0)
    }
}

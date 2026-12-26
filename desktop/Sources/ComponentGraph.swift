import Foundation

/// Group by authored part definitions, never by a similar name or bounding box.
struct ComponentGraph:Decodable {
    struct Frame:Decodable {let parent:String?}
    struct Part:Decodable {let density_kg_m3:Double?}
    struct Instance:Decodable {let part:String;let frame,role:String?}
    let frames:[String:Frame]?
    let parts:[String:Part]?
    let occurrences:[String:Instance]
    var product:Set<String> {Set(occurrences.compactMap { ($0.value.role ?? "product") == "product" ? $0.key:nil })}
    var outside:Set<String> {Set(occurrences.compactMap {
        ["payload","surroundings","tooling"].contains($0.value.role ?? "") ? $0.key:nil
    })}
    static func load(_ run:String?,root:URL=AppPaths.workspace.appendingPathComponent("v2")) -> Self? {
        struct Source:Decodable {let graph:ComponentGraph}
        guard let run,run.wholeMatch(of:#/[0-9a-f]{32}/#) != nil else {return nil}
        let folder=root.appendingPathComponent(run)
        let file=folder.appendingPathComponent("source.json")
        guard let len=try? file.resourceValues(forKeys:[.fileSizeKey]).fileSize,len<=8_388_608,
              let data=try? ReviewItem.checkedFile(file,manifest:json(folder.appendingPathComponent("manifest.json"))) else {return nil}
        return (try? JSONDecoder().decode(Source.self,from:data))?.graph
    }
    func path(for names:[String]) -> String {
        var path=[String]()
        for name in names {
            var frame=occurrences[name]?.frame,branch=[String]()
            while let f=frame, !branch.contains(f),branch.count<20 {
                branch.insert(f,at:0);frame=frames?[f]?.parent
            }
            for group in branch where !path.contains(group) {path.append(group)}
        }
        return path.map(SceneContents.label).joined(separator:"  ›  ")
    }
}

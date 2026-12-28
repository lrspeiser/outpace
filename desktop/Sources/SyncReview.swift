import SwiftUI

struct SyncReview:View {
    let review:JSONObject
    @State private var selected=0
    @State private var focus=Set<String>()
    private var designs:[JSONObject] {review["designs"] as? [JSONObject] ?? []}
    private func cell(_ text:String, _ color:Color)->some View {
        Text(text.isEmpty ? "—" : text).textSelection(.enabled)
            .fixedSize(horizontal:false,vertical:true).padding(9)
            .frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .background(color.opacity(0.095),in:RoundedRectangle(cornerRadius:6))
    }
    private func title(_ row:JSONObject)->String {
        let path=row["path"] as? String ?? ""
        let components=path.replacingOccurrences(of:"/source/graph/",with:"").split(separator:"/")
        if components.count>=3, ["origin","size"].contains(String(components[components.count-2])),
           let last=components.last,let index=Int(last),(0...2).contains(index) {
            return components.dropLast().joined(separator:" › ")+" · "+["X","Y","Z"][index]
        }
        return components.joined(separator:" › ")
    }
    @ViewBuilder private func compare(_ d:JSONObject)->some View {
        let rows=d["rows"] as? [JSONObject] ?? []
        let project=d["project"] as? String ?? ""
        let local=d["local"] as? String ?? ""
        let remote=d["remote"] as? String ?? ""
        HStack {
            Text(d["title"] as? String ?? project).font(.headline)
            if d["both"] as? Bool == true {
                Label("Edited on both sides",systemImage:"arrow.triangle.branch").foregroundStyle(.orange)
            }
            Spacer()
            if !focus.isEmpty {Button("Show whole model") {focus=[]}}
        }
        if !local.isEmpty || !remote.isEmpty {
            HStack {
                VersionPicture(title:"This Mac",project:project,ref:local,focus:focus)
                VersionPicture(title:"Shared copy",project:project,ref:remote,focus:focus,
                               embedded:d["shared_glb"] as? String)
            }
        }
        let counts=d["counts"] as? [Int] ?? []
        HStack {
            Text("This Mac"+(counts.count==2 ? " · \(counts[0]) messages":"")).frame(maxWidth:.infinity,alignment:.leading)
            Text("Shared copy"+(counts.count==2 ? " · \(counts[1]) messages":"")).frame(maxWidth:.infinity,alignment:.leading)
        }.font(.callout.bold())
        ScrollView {
            LazyVStack(alignment:.leading,spacing:10) {
                if rows.isEmpty {Text("The saved histories differ. No individual field differences were available.")}
                ForEach(rows.indices,id:\.self) { i in
                    let row=rows[i]
                    let keys=Set(row["focus"] as? [String] ?? [])
                    HStack {
                        Text(title(row)).font(.callout.bold())
                            .foregroundStyle(row["conflict"] as? Bool == true ? Color.orange:.secondary)
                        if !keys.isEmpty {Button("Locate in CAD") {focus=keys}.buttonStyle(.link)}
                    }
                    HStack(alignment:.top) {
                        cell(row["before"] as? String ?? "",.blue)
                        cell(row["after"] as? String ?? "",.teal)
                    }.fixedSize(horizontal:false,vertical:true)
                }
                if d["limited"] as? Bool == true {Text("Showing a summary of a large change. Both full copies will be kept.").foregroundStyle(.orange)}
            }.frame(maxWidth:.infinity,alignment:.leading)
        }.id(selected)
    }
    var body:some View {
        if designs.count>1 {
            Picker("Changed designs",selection:$selected) {
                ForEach(designs.indices,id:\.self) {i in
                    Text(designs[i]["title"] as? String ?? "Design").tag(i)
                }
            }.onChange(of:selected) {_,_ in focus=[]}
        }
        if designs.indices.contains(selected) {compare(designs[selected])}
    }
}

import SwiftUI

struct CADSubjectRequest {
    let run:String
    var keys:Set<String> = []
    var part:String?
    var text:String?
}

struct CADSubject:Equatable {
    let keys:Set<String>
    let label:String
}

extension SceneContents {
    /// Resolve a local name only when the authored CAD gives a unique answer.
    /// The agent can refine this with exact occurrence IDs for the active run.
    func subject(_ request:CADSubjectRequest) -> CADSubject? {
        var keys=request.keys
        if let part=request.part {
            keys=Set(partTypes.compactMap { $0.value==part ? $0.key : nil })
        } else if let text=request.text {
            guard text.utf8.count<=1500 else {return nil}
            let words=Self.tokens(text)
            let phrase=" "+words.joined(separator:" ")+" "
            var candidates=[String:Set<String>]()
            for key in product {
                for name in [key,partTypes[key],parentFrames[key]].compactMap({$0}) {
                    let tokens=Self.tokens(name)
                    guard !tokens.isEmpty,tokens.count>1 || tokens[0].count>=4 else {continue}
                    let id=tokens.joined(separator:" ")
                    if phrase.contains(" "+id+" ") {
                        candidates[id,default:[]].insert(key)
                    }
                }
            }
            // Prefer a precise reference inside a mentioned assembly. Two
            // unrelated matches are ambiguous and need an explicit selection.
            let matches=Set(candidates.values)
            guard let value=matches.min(by:{$0.count<$1.count}),
                  matches.allSatisfy({value.isSubset(of:$0)}) else {return nil}
            keys=value
        }
        guard !keys.isEmpty,keys.count<=32,keys.isStrictSubset(of:product) else {return nil}
        let parts=Set(keys.compactMap { partTypes[$0] })
        let frames=Set(keys.compactMap { parentFrames[$0] })
        let label:String
        if parts.count==1,let part=parts.first {
            if keys.count==1,let key=keys.first,partTypes.values.filter({$0==part}).count>1 {
                label=title(key)
            } else {
                label=Self.label(part)+(keys.count>1 ? " × \(keys.count)" : "")
            }
        } else if keys.count==1,let key=keys.first {
            label=title(key)
        } else if frames.count==1,let name=frames.first {
            label=Self.label(name)+" · \(keys.count) parts"
        } else {
            label="\(keys.count) parts in focus"
        }
        return CADSubject(keys:keys,label:label)
    }

    private static func tokens(_ text:String) -> [String] {
        text.lowercased().split(whereSeparator:{ !$0.isLetter && !$0.isNumber }).map {
            $0.count>3 && $0.hasSuffix("s") && !$0.hasSuffix("ss") ? String($0.dropLast()) : String($0)
        }
    }
}

struct CADSubjectBar:View {
    let subject:CADSubject
    let isolated:Bool
    let toggleContext:() -> Void
    let dismiss:() -> Void
    var body:some View {
        HStack(spacing:10) {
            Image(systemName:"viewfinder").foregroundStyle(OutpacePalette.teal)
            Text(subject.label).font(.callout.weight(.semibold)).lineLimit(1)
            Button(isolated ? "Show context" : "Isolate",action:toggleContext)
                .controlSize(.small).accessibilityIdentifier("cad-focus-isolate")
            Button("Whole model",action:dismiss).controlSize(.small)
                .accessibilityIdentifier("cad-clear-focus")
        }
        .padding(.horizontal,12).padding(.vertical,8)
        .background(OutpacePalette.surface,in:RoundedRectangle(cornerRadius:10))
        .overlay(RoundedRectangle(cornerRadius:10).stroke(OutpacePalette.teal.opacity(0.5)))
        .padding(.horizontal,12)
    }
}

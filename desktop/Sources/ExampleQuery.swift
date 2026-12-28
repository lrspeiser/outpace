import Foundation

/// Resolve explicit requests to browse sample projects on this Mac, before a provider turn.
/// The query is used only to rank public descriptions, never sent to GitHub.
struct ExampleQuery: Identifiable {
    let id = UUID()
    var topic = ""
    var draft: String?

    static func request(_ input: String) -> Self? {
        guard input.utf8.count <= 600 else { return nil }
        let words = input.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        guard ["example", "demo", "sample", "tutorial"].contains(where: words.contains),
              words.count <= 150, !words.contains("\n"), !words.contains("://") else { return nil }
        let text = words.replacingOccurrences(of: #"[.?!,]+$"#, with: "", options: .regularExpression)
            .replacingOccurrences(of: #"\s+"#, with: " ", options: .regularExpression)
        let browse = #"^(?:(?:can|could|would) you |(?:can|could) i )?(?:please )?(?:show|give|find|open|browse|see|view|list|load|explore|try)(?: me| us)? (?:an? |the |some |any |your |our )?"#
        let noun = #"(?:examples?|demos?|samples?|tutorials?)"#
        if text.range(of:#"^(?:what |which |do you have |are there )(?:any )?(?:outpace |project )?"# + noun +
            #"(?: projects?)?(?: do you have| are available| can i try)?$"#,options:.regularExpression) != nil {
            return Self(draft:input)
        }
        let subject = text.replacingOccurrences(of:browse,with:"",options:.regularExpression)
        let separator = #"(?:(?:an?|the|of|for|on|about|with|using) )*"#
        let pattern = #"^(?:([a-z0-9 -]+?) )?"# + noun + #"(?: "# + separator + #"([a-z0-9 -]+))?$"#
        guard let match = try? NSRegularExpression(pattern:pattern)
            .firstMatch(in:subject,range:NSRange(subject.startIndex...,in:subject)) else { return nil }
        func capture(_ i:Int) -> String {
            Range(match.range(at:i), in:subject).map { String(subject[$0]) } ?? ""
        }
        let prefix = capture(1)
        let suffix = capture(2)
        if subject == text && !["","outpace","project","outpace project"].contains(prefix) { return nil }
        if prefix.isEmpty, ["how to use outpace","how outpace works"].contains(suffix) {
            return Self(draft:input)
        }
        // Leave specific requests for a change, an explanation or an existing design in chat.
        let blocked = Set("my this that explain use build create make change edit modify generate test add do show compare then send share delete remove upload apply run replace how why from in".split(separator:" "))
        let terms = (prefix + " " + suffix).split(separator:" ")
        guard terms.count <= 10, blocked.isDisjoint(with:terms) else { return nil }
        let generic = Set("a an the of to outpace cad project projects for with about on using and".split(separator:" "))
        return Self(topic:terms.filter { !generic.contains($0) }.joined(separator:" "),draft:input)
    }

    func score(_ example: ExampleProject) -> Int {
        let terms = Set(topic.lowercased().split(whereSeparator:{ !$0.isLetter && !$0.isNumber }))
        let keywords = (example.title + " " + example.tags.joined(separator:" ")).lowercased()
        return terms.reduce(0) { score, word in
            let normalized = word.count > 4 && word.last == "s" ? String(word.dropLast()) : String(word)
            return score + (keywords.contains(normalized) ? 3 : example.description.lowercased().contains(normalized) ? 1 : 0)
        }
    }
}

struct ExampleProject: Identifiable, Decodable {
    let id, title, description, sha256, prompt: String
    let tags, lessons: [String]
    let size: Int
}

struct ExampleIndex: Decodable {
    let projects: [ExampleProject]
    let source: String

    func ranked(for query: ExampleQuery) -> [ExampleProject] {
        projects.sorted { query.score($0) > query.score($1) }
    }
}

struct ExampleCopy: Decodable {
    let folder, scene, source: String
    let project, run: String?
}

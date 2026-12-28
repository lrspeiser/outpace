import SwiftUI

/// These are editable requests. Selecting one never submits a turn or runs a tool.
enum EngineeringPrompt: String, CaseIterable, Identifiable {
    case motion, stress, temperature, power, wiring, drawing, machining, fabrication

    var id: String { rawValue }

    var title: String {
        switch self {
        case .motion: "Motion & clearance"
        case .stress: "Stress & displacement"
        case .temperature: "Temperature & heat"
        case .power: "DC power & voltage drop"
        case .wiring: "Wiring & cable routes"
        case .drawing: "Drawings & DXF"
        case .machining: "Machining & CAM simulation"
        case .fabrication: "Fabrication packet"
        }
    }

    var request: String {
        switch self {
        case .motion: "Check motion and clearance. Where is the smallest gap during travel?"
        case .stress: "Check stress and displacement under the expected load."
        case .temperature: "Run a thermal analysis. How hot will it get?"
        case .power: "Check the DC power budget and voltage drop under load."
        case .wiring: "Plan the wiring. Show the endpoints and cable routes on the model."
        case .drawing: "Prepare dimensioned drawings and DXF sections for this design."
        case .machining: "Plan machining and simulate material removal without posting code."
        case .fabrication: "Prepare a fabrication packet and flag missing inputs."
        }
    }

    private var keywords: String {
        switch self {
        case .motion: "travel gap collision"
        case .stress: "load strength deflection structural"
        case .temperature: "thermal cooling"
        case .power: "supply losses"
        case .wiring: "wire harness sensor"
        case .drawing: "pdf sheets"
        case .machining: "cnc mill stock"
        case .fabrication: "shop release package"
        }
    }

    static func matches(_ draft: String) -> [Self] {
        guard draft.first == "/", draft.utf8.count <= 40,
              draft.dropFirst().allSatisfy({ $0.isLetter || $0 == " " }) else { return [] }
        let filter = draft.dropFirst().lowercased().split(separator:" ")
        return allCases.filter { item in
            let words = (item.title.lowercased() + " " + item.keywords).split(separator:" ")
            return filter.allSatisfy { term in words.contains { $0.hasPrefix(term) } }
        }
    }

    static func suggestion(for topic: WorkspacePanel, wired: Bool, previous: [String]) -> Self? {
        let candidates: [Self]
        switch topic {
        case .simulate: candidates = [.motion, .stress, .temperature]
        case .checks: candidates = [.stress, .temperature, .motion]
        case .electrical: candidates = wired ? [.power, .wiring] : [.wiring, .power]
        case .make: candidates = [.drawing, .machining, .fabrication]
        default: return nil
        }
        return candidates.first { !previous.contains($0.request) }
    }
}

struct EngineeringMatches: View {
    let prompts: [EngineeringPrompt]
    let insert: (EngineeringPrompt) -> Void

    var body: some View {
        VStack(alignment:.leading, spacing:5) {
            Text("Type to filter · Return inserts the first request").font(.caption).foregroundStyle(.secondary)
            ScrollView {
                VStack(spacing:2) {
                    ForEach(prompts) { prompt in
                        Button { insert(prompt) } label: {
                            HStack {
                                Text(prompt.title).lineLimit(1)
                                Spacer()
                                if prompt == prompts.first { Image(systemName:"return") }
                            }
                            .padding(.horizontal,8).frame(height:26)
                            .background(OutpacePalette.teal.opacity(prompt == prompts.first ? 0.16 : 0),
                                        in:RoundedRectangle(cornerRadius:5))
                            .contentShape(Rectangle())
                        }.buttonStyle(.plain).help(prompt.request)
                            .accessibilityIdentifier("insert-engineering-" + prompt.id)
                            .accessibilityHint("Insert an editable request. " + prompt.request)
                    }
                }
            }.frame(height:CGFloat(min(5,prompts.count) * 28))
        }
    }
}

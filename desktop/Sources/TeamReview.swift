import SwiftUI

// The sheet composes a normal chat request. The same text works in a pasted
// message and in the native MCP user harness.
struct TeamReview: View {
    let telemetry: Bool
    let submit: (String) -> Void
    @State private var jobs = [SubsystemRequest(), SubsystemRequest()]
    @State private var together = ""
    @State private var limits = ""
    @State private var reserve = ""
    @State private var jitter = ""
    @State private var advanced = false
    @Environment(\.dismiss) private var dismiss

    private var message: String? {
        let reserved = ["limit", "together", "hold out", "timing"]
        guard SubsystemRequest.valid(jobs, existing: Set(reserved)),
              !together.trimmingCharacters(in:.whitespaces).isEmpty,
              together.count <= 1000, !together.contains(where:\.isNewline),
              jobs.allSatisfy({ !$0.name.contains(":") && !$0.task.contains(where:\.isNewline) }),
              reserve.isEmpty || reserve.range(of:"^[a-zA-Z0-9_-]{1,32}$",options:.regularExpression) != nil,
              jitter.isEmpty || (0...60000).contains(Int(jitter) ?? -1) else {return nil}
        var lines = ["Work in parallel"] + jobs.map { "\($0.trimmed.name): \($0.trimmed.task)" }
        lines.append("Together: " + together)
        for s in limits.split(separator:"\n") {
            let fields=s.components(separatedBy:"|").map{$0.trimmingCharacters(in:.whitespaces)}
            guard fields.count == 4, fields.allSatisfy({!$0.isEmpty}),
                  let amount=Double(fields[2]), amount.isFinite, amount >= 0,
                  ["sum","peak"].contains(fields[3]) else {return nil}
            lines.append("Limit: " + s)
        }
        if !reserve.isEmpty {lines.append("Hold out: " + reserve)}
        if !jitter.isEmpty {lines.append("Timing: " + jitter)}
        return lines.joined(separator:"\n")
    }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text("Check subsystems together").font(.title2.bold())
            Text("Each chat starts with this assembly, makes its own proposal, then reviews the others and revises once. You decide what to keep. CAD stays unchanged.")
                .fixedSize(horizontal:false,vertical:true)
            ForEach(jobs.indices,id:\.self) { i in
                HStack {
                    TextField("Subsystem \(i+1)",text:$jobs[i].name).frame(width:146)
                    TextField("What should it improve?",text:$jobs[i].task)
                }
            }
            HStack {
                Button("Add subsystem") {jobs.append(.init())}.disabled(jobs.count >= 4)
                if jobs.count > 2 {Button("Remove last") {jobs.removeLast()} }
            }
            TextField("What needs to work when they run together?",text:$together)
            DisclosureGroup("Shared limits and recorded tests",isExpanded:$advanced) {
                VStack(alignment:.leading,spacing:6) {
                    Text("Set the extra capacity available to the group. Use sum for totals or peak for simultaneous use. One limit per line.").fixedSize(horizontal:false,vertical:true)
                    TextField("Mass | kg | 2 | sum", text:$limits, axis:.vertical).lineLimit(2...5)
                    TextField("How early or late could each start? (ms)",text:$jitter)
                    if telemetry {
                        Text("For a power check, attach matching recordings first. Reserve one run to test the final proposal independently.").fixedSize(horizontal:false,vertical:true)
                        TextField("Reserved run ID (optional)",text:$reserve)
                    }
                }.padding(.top,6)
            }
            if let warning = SubsystemRequest.warning(jobs,existing:[]) {Text(warning).foregroundStyle(.orange)}
            HStack {
                Text("Uses \(jobs.count*2) model turns").foregroundStyle(.secondary)
                Spacer()
                Button("Cancel") {dismiss()}.keyboardShortcut(.cancelAction)
                Button("Start review") {if let message {dismiss(); submit(message)}}
                    .keyboardShortcut(.defaultAction).disabled(message == nil)
            }
        }.padding(22).frame(width:556).textFieldStyle(.roundedBorder)
    }
}

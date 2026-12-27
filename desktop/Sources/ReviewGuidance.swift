import SwiftUI

struct ReviewHint:View {
    let text:String
    init(_ text:String){ self.text=text }
    var body:some View {
        Text(text).font(.callout).foregroundStyle(.secondary)
            .fixedSize(horizontal:false,vertical:true).frame(maxWidth:.infinity,alignment:.leading)
    }
}

extension Inspector {
    var guidance:String {
        switch self {
        case .issues: "Which checks still need work? Start with failures and missing measurements before accepting the model."
        case .features: "See how the shape was built. Find the operation that sets the size you want to change."
        case .mates: "These relationships hold the assembly together. Check which parts must stay fixed and which should slide or turn."
        case .motion: "Watch the moving parts at both ends of travel. Pause near the smallest gap to inspect possible contact."
        case .joint: "Look for fasteners that might loosen or overload. Confirm the load and material before choosing hardware."
        case .analysis: "See how the design responds to load. Check where it was held and where the force was applied before trusting the result."
        case .thermal: "Find the hottest area. Compare its temperature with the part’s operating limit and check the cooling assumptions."
        case .mass: "Check what contributes to weight. Assign missing materials before relying on the total or balance point."
        case .delivery: "Review what the shop will receive. Check units, revision and any missing files before sending."
        case .electronics: "Check the board against the enclosure. Confirm connector access and mounting points before ordering."
        case .harness: "Trace the proposed cables. Check bend clearance and room to disconnect each end as the assembly moves."
        case .order: "Review quantities and specifications for the selected design. Confirm unresolved items before ordering."
        }
    }
}

extension WorkResult {
    func field(_ key:String)->String? {fields.first{$0.label==key}?.value}
    var noCandidate:Bool { tool=="assembly_review_status" && field("Candidates")=="None" }
    var takeaway:String {
        if noCandidate {return "No subsystem changes are waiting for review. You can still plan how to put this version together."}
        if tool=="check_environment",let line=field("Summary") {return line}
        if tool=="feature_plan",field("Status")=="compiled" {
            let count=field("Usage · Occurrences").map{" for \($0) instances"} ?? ""
            return "The modeling steps are in order" + count + ". Fit still needs a separate check."
        }
        if tool=="drawing_inspect",fields.first?.label.hasPrefix("Features · ")==true {
            return "Dimensions are available to compare with the drawing. Start with the features that have to fit another part."
        }
        if summary.hasSuffix(" · None") {return "No entries were reported for " + summary.dropLast(7).lowercased() + "."}
        return summary
    }

    func guidance(_ panel:WorkspacePanel)->String {
        if let tab=inspector.flatMap(Inspector.init(rawValue:)) {return tab.guidance}
        switch tool {
        case "assembly_review_status","assembly_review":
            return noCandidate ? "Ask for an assembly guide when you’re ready to build." : "Check the proposed subsystem changes against the other parts before accepting them."
        case "assembly_verify","assembly_solve","assembly_tree":
            return "Separate groups may be intentional. Check what locates each group and whether any supports or fasteners are missing."
        case "feature_plan","model_tree":
            return "These are the model’s build steps. Resolve any missing references before checking the resulting shape."
        case "check_environment":
            return "This checks one position. Confirm that contact is intentional, then try another position to look for interference."
        case "inspect_design_goals" where field("Access · Status") != nil:
            return "A virtual tool tried to reach one spot in a straight line. Check whether the tool should touch anything along that path."
        case "inspect_design_goals","engineering_review","revision_recheck","release_preflight":
            return "Compare the measurements with the requirements. Check what was left unverified before relying on this version."
        case "tolerance_evaluate":return "Compare the tightest fit with the allowed variation. Check whether parts at opposite size limits can still assemble."
        case "material_lookup":return "Check the grade and operating conditions before using these properties to size the part."
        case "mass_properties":return Inspector.mass.guidance
        case "drawing_inspect","drawing_plan","drawing_generate":
            return "Check dimensions against the intended part and units. Resolve missing tolerances before sending the drawing to a shop."
        case "motion_case_plan","motion_run","four_bar_solve","four_bar_travel","preview_sweep","project_chat_motion":
            return "Check which parts move, what stays fixed and where they come closest. Confirm the full travel before changing clearance."
        case "analysis_case_plan","analysis_run","analysis_result":return Inspector.analysis.guidance
        case "thermal_case_plan","thermal_run","thermal_result":return Inspector.thermal.guidance
        case "joint_check","joint_compare":return Inspector.joint.guidance
        case "circuit_power_budget":return "Check peak demand and voltage at the farthest device. Confirm supply limits before choosing wire sizes."
        case "wire_assembly","placement_wiring","harness_tree_solve","harness_assembly","harness_plan":return Inspector.harness.guidance
        case "eda_design_read","eda_export","eda_import","eda_plan","eda_route","eda_validate","mcad_ecad_check":return Inspector.electronics.guidance
        case "catalog_search","catalog_part_get","bom_generate":return Inspector.order.guidance
        case "estimate_viewed_parts","slicer":return "Check the batch size and material. Compare the cost per piece and look for charges that aren’t included."
        case "cam_setup_plan","cam_sequence","cam_simulate":return "Review stock, tool access and clamps for each setup. Confirm clearance on the intended machine before cutting."
        case "exports","cad_export","fabrication_packet","manufacturing_review","simulation_export":return Inspector.delivery.guidance
        case "geometry_measure","geometry_query","cad_import":return "Confirm the units and which bodies were inspected before using these dimensions for a mating part."
        case "study_define","study_submit","study_results":return "Check which goal the study optimized and what each alternative gives up. Try another assumption if the ranking is close."
        default:return panel.attention
        }
    }

    var evidenceTitle:String {
        switch tool {
        case "inspect_design_goals":return "Check the measured path and limits"
        case "assembly_verify":return "Find a part or unresolved fit"
        case "feature_plan":return "Inspect model steps and limits"
        case "drawing_inspect":return "Find dimensions by feature"
        case "check_environment":return "Inspect contacts and clearances"
        default:return "Inspect the evidence for " + title.lowercased()
        }
    }
}

/// Preserve the individual receipts and version boundaries. Summarize only
/// repeated checks of the same kind from a single turn.
struct ReviewBatch: Identifiable {
    let messages:[CADChatMessage]
    var id:String {messages.last?.id ?? ""}
    var results:[WorkResult] {messages.compactMap(\.work)}
    var summary:String {
        let values=results
        guard let last=values.last else {return ""}
        if last.isSweep {return WorkResult.sweepSummary(values)}
        if values.count==1 {return last.takeaway}
        switch last.tool {
        case "feature_plan":
            let compiled=values.filter{$0.field("Status")=="compiled"}.count
            return "\(compiled) of \(values.count) model plans compiled. Latest check · " + last.takeaway
        case "inspect_design_goals":
            let blocked=values.filter{$0.field("Access · Status")=="blocked"}.count
            let clear=values.filter{$0.field("Access · Status")=="clear"}.count
            if clear+blocked>0 {
                let other=values.count-blocked-clear
                return "\(clear) clear paths · \(blocked) touched a part" + (other>0 ? " · \(other) other checks":"") +
                    ". " + (blocked>0 ? "Start with the contacts. Check whether a tool can reach each location." : "Confirm the tool dimensions and any other flags.")
            }
        case "assembly_verify":
            let incomplete=values.filter{$0.field("Assembly check · Status")=="incomplete"}.count
            return "\(values.count) assembly checks · \(incomplete) incomplete. Latest check · " + last.takeaway
        default:break
        }
        return "\(values.count) checks. Latest · " + last.takeaway
    }
    static func grouped(_ messages:[CADChatMessage])->[Self] {
        var batches=[[CADChatMessage]](),lookup=[[String]:Int]()
        for row in messages {
            guard let work=row.work else {continue}
            if let turn=row.workTurn,work.isSweep || ["inspect_design_goals","feature_plan","assembly_verify"].contains(work.tool) {
                let key=[row.topicID,turn,row.cadRun ?? "",work.isSweep ? "sweep":work.tool]
                if let i=lookup[key] {batches[i].append(row);continue}
                lookup[key]=batches.count
            }
            batches.append([row])
        }
        return batches.map(Self.init)
    }
}

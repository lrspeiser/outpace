"""Hints for everyday engineering requests. Only the scoped tools can run a job."""

# Match requests, not incidental references to a part, a material or a file.
# The model can also identify the intended check without one of these English signals.
TASKS = {
    "motion": (
        "simulation",
        (
            r"motion (?:study|check|analysis|and clearance)|(?:check|simulate|measure) (?:the )?(?:clearance|travel)|"
            r"(?:will|does|do|can|would) (?!you\b|i\b|we\b)[^?!.]{1,70} (?:hit|collide|interfere|bind|clear|rub)|"
            r"(?:smallest|tightest|minimum) gap (?:during|as|through)"
        ),
        (
            "Identify the moving and fixed parts, limits and required gap. Report minimum clearance, "
            "the limiting position and any blocked travel. A static gap cannot establish full travel."
        ),
        "Use motion_case_plan then motion_run on the accepted assembly.",
    ),
    "stress": (
        "simulation",
        (
            r"stress (?:analysis|check|and displacement)|(?:check|calculate|estimate|show|simulate) "
            r"(?:me )?(?:the )?(?:stress|deflection|displacement)|structural (?:analysis|check)|"
            r"(?:will|can|would) [^?!.]{1,60} (?:support|hold|withstand|carry|handle) (?:a )?\d+(?:\.\d+)?(?:kg|lb|n)?"
        ),
        (
            "For one solid confirm material, planar supports, load magnitude, direction and application "
            "area. Report stress, displacement and mesh sensitivity. Label failed convergence unresolved."
        ),
        "Use analysis_case_plan, analysis_run and analysis_result.",
    ),
    "temperature": (
        "simulation",
        (
            r"thermal (?:analysis|check|study|simulation)|how hot (?:will|does|would|can)|"
            r"(?:overheat|peak temperature)|(?:check|simulate|estimate) (?:the )?temperature"
        ),
        (
            "Confirm one solid, material, heat sources, ambient temperature and cooling boundaries. "
            "Report peak temperature, boundary conditions, heat balance and mesh limits."
        ),
        "Use thermal_case_plan, thermal_run and thermal_result.",
    ),
    "power": (
        "electrical",
        (
            r"(?:dc )?power (?:budget|check)|voltage (?:drop|loss)|enough voltage|"
            r"(?:check|review|calculate) (?:the )?(?:dc power|supply voltage)"
        ),
        (
            "Use the supply, branch currents and shared and branch resistances to check DC voltage "
            "drop and losses at the loads. Use circuit_power_budget only with explicit inputs. "
            "On a supported wired model use engineering_review for the scenario. Record only when requested."
        ),
        "",
    ),
    "wiring": (
        "electrical",
        (
            r"(?:plan|route|show|lay out|trace) (?:me )?(?:the |a )?(?:wiring|wires|cables?|harness)|"
            r"cable (?:plan|routing|routes?)|wire routing|where .{0,48}(?:sensor|encoder|motor|led) connects"
        ),
        (
            "Use named endpoints, assembly coordinates and cable types. Link known device IDs to the "
            "view, show a conceptual diagram when necessary and label unknowns. Distinguish connections "
            "from actual 3D routes. Do not invent pins, lengths, part IDs or installed devices. "
            "Confirm missing routing inputs before saving."
        ),
        "",
    ),
    "drawing": (
        "make",
        (
            r"dimensioned (?:pdf|drawings?|sheets?)|(?:drawing|pdf)s? (?:and|&) dxf|"
            r"(?:create|make|generate|export|prepare|draw) (?:a |the )?(?:shop drawings?|dxf)|dxf sections?"
        ),
        (
            "Identify the part, units and required views. Show dimensioned PDF sheets and supported "
            "DXF sections, link the files and explain missing dimensions or unsupported sections."
        ),
        "Use drawing_plan before drawing_generate.",
    ),
    "machining": (
        "make",
        (
            r"(?:plan|simulate|review) (?:the )?(?:machining|milling|cam|toolpaths?)|"
            r"(?:machining|milling) (?:plan|simulation)|"
            r"cam (?:request|simulation|setup|plan)|(?:can|could) (?:i|we) machine|"
            r"(?:simulate|check) (?:the )?(?:material removal|stock removal)"
        ),
        (
            "Confirm the part, stock, machine, workholding and tools before simulation. Report clearance, "
            "gouges and residual stock. Do not post code, operate a machine or authorize production."
        ),
        "Use cam_setup_plan and cam_simulate only after setup confirmation.",
    ),
    "fabrication": (
        "make",
        r"(?:fabrication|shop|fab|manufacturing) (?:packet|package|release)|prepare (?:it |this )?for fabrication",
        (
            "Check the bill of materials, drawings and manufacturing evidence for the same revision. "
            "Separate ready files from omissions and release blockers. Do not order, publish or release."
        ),
        "Use fabrication_packet and release_preflight with matching signed inputs.",
    ),
}


def guidance(request, selected: list[str]) -> str:
    context = request.context
    if (
        not selected
        or context.goal_task
        or context.placement
        or getattr(request, "workflow_review", False)
        or context.source_review
    ):
        return ""
    lines = [
        (
            "Engineering request. Respect explicit exclusions and the user's scope. Reuse verified "
            "inputs for the visible project, branch, part and revision. Check support and missing inputs "
            "before solving. Ask only the next necessary question. Never assume the selected preview "
            "is the accepted revision. Distinguish existing evidence from new results and link the view "
            "or files. Keep a missing-input question in the current chat. For explanations or reviews "
            "only, answer from evidence without starting a job."
        )
    ]
    if context.example_reference:
        lines.append(
            "For this example, call project_sources to list, browse and read relevant kit files "
            "before answering. Cite the files actually read. Report what the example demonstrates "
            "and the next concrete step for this request. Do not recreate the example. "
            "Listings only include supported files. Check manifest.json when available for print, "
            "firmware and fabrication files. Distinguish listed but uninspected from missing. "
            "Read documents and text, stage CAD or KiCad only when an import is needed."
        )
    for task in selected:
        _, _, purpose, native = TASKS[task]
        lines.append(purpose)
        if native and context.base:
            lines.append(native)
    if not context.base and any(TASKS[task][3] for task in selected):
        lines.append(
            "There is no accepted native revision. Do not call native planning, solving or export "
            "tools. Explain this limitation and review available evidence instead."
        )
    if "wiring" in selected:
        lines.append(
            "When the design has wiring and the user allows topic updates, call post_design_update("
            'topic="electrical", text=..., diagram=...) once before replying. Supply structured '
            "blocks and links for the documented endpoints even when 3D routes are unresolved. "
            "Omit unavailable occurrence IDs. Skip this for mechanical designs without wiring."
        )
        lines.append(
            "Use the example's wiring records for a conceptual diagram. The preview is a reference. "
            "Do not attempt a scenario or wire_assembly without confirmed terminals and cable data."
            if context.example_reference
            else "Use engineering_review for supported model wiring or wire_assembly on a verified import."
        )
    return "\n" + "\n".join(lines) + "\n"

# Pin schematics, CAD and motion on imported assemblies

[Try the robot walkthrough](https://outpace.is/#wiring) with the [original STEP](https://outpace.is/assets/REBUILT.step), [proposed routing](https://outpace.is/assets/REBUILT-routed.step) and [connection list](https://outpace.is/assets/REBUILT-connections.csv). For another example, try the [desk lamp](https://outpace.is/assets/Desk-lamp.step).

Open a STEP file and ask **Sensors & wiring** to draw a pin schematic, model the conductors and check moving parts. The result includes a searchable diagram. A question mark indicates an inferred endpoint. Select **Open routed CAD** to inspect the derivative. Original STEP data and manual placement notes stay intact. First export and reopen a placement with unsaved or saved offsets.

## Follow one connection on Mac

Open a new pin-level harness result and select a connection. **Before** hides the additions. **Together** shows them in place. **Additions** leaves just the proposed wires and tie bases. Older saved results keep their previous evidence. Rerun the harness to include the installation checks.

* **In assembly** locates the selected run on the complete model. **Route** keeps nearby supports, endpoints and obstacles. **Ends** removes the surrounding stock. The cable is teal and the proposed tie bases are gold.
* **Show shortcut obstacles** compares the routed solid with a dotted straight path. A red point marks an overlap of that shortcut with another solid. This comparison excludes the two terminal hosts and uses the bare wire diameter. The bounded search reports incomplete results explicitly. Prefer a detour when possible. A new hole needs review of stock strength, protected edges, connector size and access. The tool never cuts the source geometry.
* **Fit and slack** distinguishes modeled loop length from an allowance on the list. Each slot that passes the strip probe is treated as a possible fixed anchor. For each joint pose, the test compares the distance between consecutive anchors with the sampled length available in that span. A reported shortfall is a lower bound. A detour around a part cannot be counted as spare cable. Test unplugging and motion on the actual assembly.
* **Show tie points** locates candidate pads. Select a pad to see its slot, wire and host. The slot probe only checks passage of a straight strip. Choose the attachment and verify finger access, strength, abrasion, bend radius and release clearance before building.

The MCP harness result includes `routes[].direct`, `routes[].restraints`, `routes[].trace_mm`, `mounts` and `service.paths`. A projected trace is illustrative. Use the actual STEP and measured checks for engineering review.

## The Diagram tab

Open **Sensors & wiring** in a design or STEP project to see its diagram. A conceptual diagram shows the intended flow of signals or power. The pin schematic appears when a wiring study provides pin data. A wired product can have a schematic without sensors. An empty discovery survey leaves a mechanical project alone.

Select a numbered block to highlight its part on the model. Teal markers show the centers of linked parts. Orange markers identify the centers of proposed host parts. Confirm the mounting position and orientation before building. If the location is unresolved, identify the part in chat and ask for an updated diagram. In older plans, matches based on part names need confirmation.

**Shared CAD** returns to the regular viewer. The diagram never changes the assembly.

## MCP

Call `wire_assembly` with the digest from `cad_import` as `source` or a saved assembly handle as `base`. The STEP chat tool `placement_wiring` supplies the pinned input automatically. Use the occurrence IDs in the survey or assembly review. For an unchanged STEP, a component ID from the viewer also works if it contains exactly one body. For multi-body parts, select the individual body that holds the terminal. For any product, supply connector data and actual electrical net order separately from the cable routing.

| Action | Result |
|---|---|
| survey | Candidate components, suspected duplicates, references and unknowns |
| route | Automatic bundle search, static screening and possible tie pads |
| build | Publish a separate bundle layout |
| schematic | Generate a pin schedule, individual swept paths and motion diagnostics in memory |
| harness | Also publish STEP, GLB, wire-schematic.svg, wire-schedule.csv, wire-review.json and reopened.json through artifact_read when there are additions |

Run a complete example without importing a file by sending `{"request":{"action":"harness","example":"hinged-lamp"}}`. This creates an isolated inspection lamp design with two defined pin pairs and a hinged lid. Compare the initial 39 mm spans at 0° and 90°. To try a design change, reuse the returned source, pins, nets and motions. Set the terminal points to the hinge-facing contact centers at y=75 and z=15 (J1) or z=60 (J2), keep the original x coordinates, use [0,-1,0] for all exit directions, set extra_mm=115 on each net and disable supports for this free loop. No route points are supplied.

### Custom schedules

The example below illustrates the fields inside a request. Replace the occurrence IDs, points, assignments and travel limits with data for the selected revision.

```json
{
  "action": "harness",
  "pins": [
    {"name":"J1.1","occurrence":"1.10:0","point_mm":[-15,78,18],"exit_axis":[0,0,1],"evidence":"Socket drawing","confirmed":true},
    {"name":"J2.1","occurrence":"1.11:0","point_mm":[-15,78,57],"exit_axis":[0,0,-1],"evidence":"Panel drawing","confirmed":true}
  ],
  "nets":[{"name":"Light","pins":["J1.1","J2.1"],"od_mm":2,"evidence":"Circuit schedule","confirmed":true}],
  "motions":[{"name":"Lid","moving":["1.11:0"],"axis":[1,0,0],"pivot_mm":[0,0,70],"lower":0,"upper":90,"samples":10,"basis":"Hinge drawing"}]
}
```

- Coordinates are in the assembly frame, mm. Exit axes point away from each contact. Pin positions must lie within the named occurrence bounds. Ordered pins form adjacent links. Use one net per terminal. An unassigned terminal stays visible as an issue. Declared means the caller supplied confirmation for both ends and the net. The tool cannot authenticate the evidence.
- A rotating group's range is measured in degrees from the imported pose. For a slide use `kind="slide"` and limits in mm. Supply all moving groups or individual occurrences, including pins. Every study samples zero and the stated bounds. Studies run independently. Additional motion requires additional inputs.
- For transverse parallel exits with adequate span, extra length forms a U-loop with two tangent quarter turns. Otherwise extra length remains a reach allowance without modeled geometry. The reach test compares available length with the straight-line distance between transformed terminal points. A deficit is a necessary failure for those assumed inputs. An adequate length does not establish clearance.
- The moving-wire proxy interpolates the endpoint transforms along the reference path. Surface samples and centerline proximity flag possible interference, excluding the first 5 mm near the wire’s own terminal host. The output separates contact candidates, proximity, reach deficits and elongation of the proxy. Wire-to-wire sampling excludes shared terminal neighborhoods. It does not simulate slack dynamics, attachment constraints, friction, flex fatigue, continuous sweeps or simultaneous joint motion. Check unresolved bodies, physical installation, connector access and electrical ratings separately.
- Small harnesses use additional static B-rep checks. Large harnesses use sampled proximity and mark this in `fit.sampled`. An empty overlap list on a sampled result is not proof of clearance. A blocked route remains in the schedule. Tight bends, estimated exits and candidate tie pads require review. Pads use a footprint witness on a host surface and remain separate solids.

## Import without a schedule

The initial automatic catalog covers Kraken X44/X60 motors and a single CTR PDP 2.0. The optional public lookup checks fixed vendor documents and a public NX board BOM. It sends no model data. Set `refresh_catalog=false` to stay offline after installing the numerical components. Unsupported assemblies can use explicit pins and nets.

The motor planner looks for paired annuli and holes and estimates panel outlet pairs. A and B are position indices only. A feed number is a proposed path identifier. Pass `networks` with a name, disjoint groups, evidence and optionally expected_nodes to isolate different buses. No physical channel, polarity, bus address or termination follows from geometric proximity. The application chooses routing paths itself. Set diameters, bend and clearance targets from the intended design. Never use the schedule as a cut list. A separate native `harness_assembly` review accepts explicit pins, conductor ratings and loads.

## Mark and recheck one bend

On the Mac, open a routed pin harness, select a wire and click **Circle a problem**. Circle the teal path at the tight turn, then choose **Fix and recheck**. The circle selects the nearest trace point inside it. Its diameter does not specify an offset. Use **Overlay previous path** to compare the original dotted line with the new solid route. Review tie locations as well as the change in length.

The MCP tool `reroute_wire` takes the original run ID, the SHA-256 of its signed `wire-review.json` as `report_sha256`, a `wire` name and a zero-based `trace_index` into that wire’s `trace_mm`. It checks the source and keeps the pin locations, exit directions, bend and clearance targets. It searches nearby elbow changes on a fully routed, pin-defined harness with up to 16 wires, 100 original occurrences and no modeled service loops. It can decline if no candidate passes. On success it creates a separate review and STEP, recalculates supports for the harness and repeats the fit and configured motion checks. The original review stays available.

Read the returned `repair` for the selected conductor and inspect the other runs in the new report. A clear geometry result covers the modeled checks for that wire only. Verify actual pin assignments, attachment and removal space, combined motion and flex on the hardware. Neither the length estimate nor the support proposal is a fabrication release.

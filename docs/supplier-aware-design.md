# From a short request to a checked design

Start in Design with an ordinary description of what the object should do. The agent can retrieve documents, choose compatible components, link supplier geometry, check a draft and create a local review ZIP. The user still controls approval and any external action.

## How choices work

1. **User intent.** Each turn stores the recent user requests separately from design notes. The agent reads the current CAD, frozen checks and saved decisions. A short correction targets the affected subsystem.
2. **Dates.** The operating task, environment, dimensional targets, sourcing date and eligibility are separate. The default is available, current, compatible hardware. A request for period eligibility or a reproduction changes this default. Eligibility requires its own evidence.
3. **Documents.** With research enabled, `attach_reference` retrieves a direct public HTTPS PDF and uses the normal workflow attachment, page extraction and OCR paths. The record includes URL, title, revision, date, digest, printed page offset and text coverage. A repeat uses the saved bytes unless refreshed. Pages returned by a search are recorded as consulted. A search hit alone is insufficient evidence for a claim.
4. **Reference geometry.** In `audit_preview`, compare named occurrences with cited counts, centers, edge coordinates, spans and pitch. Pitch uses sorted bounding-box centers. Values can be in mm or inches. A drawing tolerance and an uncertain source range have different meanings. A match inside an unresolved range stays open. Test alternate positions explicitly to assess sensitivity.
5. **Architecture.** Use an explicit preference. When a consequential choice is open, give the tradeoffs with `offer_direction` or one sourced comparison. Continue with the first option as an assumption. Native chat sends a chosen option through the usual live reply or queue. Silence never authorizes a purchase, publication or release.
6. **Hardware.** Record variants, functional compatibility, relevant power and control interfaces, evidence dates and stock uncertainty. The audit compares declared interface labels and flags uncertain supply. It cannot certify electrical or software compatibility.

## Working with real components

7. **Sources.** `supplier_cad` lists pinned catalog entries. Use `fetch` with an asset ID or a direct public supplier STEP and identity. The catalog adapter reuses the existing pinned installer. Generic downloads have a separate 128 MiB ceiling. An unpinned download establishes a local identity only. Pin a known digest when available. Cached byte changes block use. Private URLs and unverified redirects are rejected.
8. **Import.** The isolated geometry worker keeps the source intact, uses the document unit, and records the product path, body index, definition, transform, finish, bounds and complete cylinder axes. It records non-solid products separately. A narrowly bounded exterior-shell repair requires matching extents, limited volume change and a valid result. Inspect repair records before making any fit or mass claim.
9. **Editable placement.** Add `links` beside `graph` in a custom source. Each instance has a digest, an optional native frame and a local axis, angle and origin. The linked solids are read-only. Explicit `replaces` IDs occur only in the simplified scene. The detail scene loads the supplier solids exactly once per instance. The simplified scene remains the source for native editing, native mass and basic motion checks.
10. **Mounting.** Use the measured cylinder indices returned for a body to drive through holes on an individually defined stock part. The `drill` specification takes host occurrence, body, cylinders and clearance diameter. Its transform is recomputed when the host or mount moves. Check wall thickness, available material, tolerance, head access and strength separately.
11. **Fit.** The detailed scene checks candidate pairs with exact intersections, including the host and neighboring components. Failure reports contain occurrence names, volume, overlap bounds and the host part where available. The agent can change an editable part and re-run. Internal pairs within one supplier assembly remain outside the static fit check.
12. **Contact.** A declared thread must match actual coaxial cylindrical faces. Engagement uses the common axial interval. Overlap must be confined to the annulus and agree with its volume. Off-axis hardware, extra penetration or missing engagement cannot pass by naming the pair.
13. **Operation.** `preview_sweep` checks a native motion. The `cycle` input of `audit_preview` checks sequential signed strokes on the saved scene, with named supplier groups, obstacles and declared contacts. Each stroke starts at the previous endpoint. A failed stage stops the sequence and records unreached stages. Open the audit result and choose Inspect saved positions to view the starting position and each reached endpoint on the matching model. The local review includes each endpoint’s transforms and bounds. For a slide that departs a stop or arrives at one, declare a plane normal and an `endpoint` of `start` or `end`. The measured gap and intersection at the endpoint and monotone separation across the entire signed interval must agree. Endpoint contact is only a geometric observation.
14. **Evidence.** Revision, pose, STEP, plan, geometry digests, input cases, motion direction and clearance identify each check. An old motion run cannot substantiate a changed revision. An interval shorter than requested is partial even if clear.
15. **Service.** Use measured or explicitly estimated cylindrical access corridors for tools, plugs and installation. Keep cooling, wire bends, loads, electrical capacity and physical access open wherever evidence is absent.

## Revising and reviewing

16. **Corrections.** For a changed brief, provide a reason, preserve the previous contract and freeze updated checks. The existing option remains tied to its original brief version. Identical same-turn preview requests reuse the receipt. A viewer acknowledgement is distinct from an applied revision.
17. **Inventory.** Parts and cost groups linked instances by digest and counts sales units. It excludes replaced proxies, declared included hardware and nonproduct references. For each linked mount, use `included` for verified host hardware in a kit. Use `separate` for separately sold components with vendor, SKU, item, quantity per instance, body indices, supplier URL and observation date. A body can only be assigned to one sales unit per instance. Body IDs remain inspectable. Bundle contents and checkout availability require verification. An estimate never places an order.
18. **Electrical.** Use one diagram with stable function IDs, occurrences, bus addresses, branch assignments and terminal names. The diagram and CSV share the connections. Duplicate identities and branches are rejected. Unknown endpoints and missing terminals stay open. Mechanical designs do not require a diagram.
19. **Project sections.** Pin results, diagrams, tests and updates to the run they describe. Review status separates other versions and flags brief drift. Keep project decisions and assumptions separate from tool measurements.
20. **Inspection.** The viewer switches between simplified and static supplier detail. Focus, selection and environment visibility use that scene's occurrence map. Local product and scene STEP exports are reopened to compare identities, counts, positions, validity and volume. A named motion remains scoped to its tested geometry.
21. **Review.** Ask for an offline review in chat. `export_review` creates a local ZIP with an HTML index, simplified model, proposed purchases, sources, applicable wiring, linked fit, signed audits and matching motion records. Read the receipt in History to reveal the file. The ZIP omits raw supplier geometry and contains retrieval records. Every indexed entry is read back and hashed. Conversation excerpts can contain private information.
22. **Readiness.** A geometric pass remains a draft. Report sources, assumptions, measurements, omitted cases and the next practical test. Fabrication release and physical qualification require additional evidence.
23. **Replay.** The Mac replay below exercises the same native chat state, tool server, provider and viewer parser in an isolated directory. It sends one message and never chooses an option. Inspect the trace for tool failures and repairs, the saved chat for user input, and the signed output for what the model actually produced.

## Testing on a Mac

Run the Python suite with the project's development, vision and motion dependencies and the release model compiler. For a live run, use an Apple silicon Mac, the matching packaged engine and a signed-in Codex account. Live runs use the account and can download large CAD libraries. Use a new output directory for each run. The script builds a local ad hoc test copy and leaves the installed application alone.

```sh
desktop/test-unattended.sh /Applications/Outpace.app "$HOME/Desktop/Outpace-control" "Design a small mechanical bracket to hold a shelf."
```

The recorded prompt is passed as one argument. The runner does not add dimensions, attachments, scripts or answer keys. The test directory contains the app, a truncated progress log, the original conversation in the isolated workspace, and `replay-report.json`. The report reads saved artifacts after the session. It counts requests, steering, failures, previews and current review files, then verifies the ZIP index. A completed turn can still leave the design unfinished. To repeat on a populated cache, retain the original workspace, create a new project and use the same prompt through native chat. Keep development fixtures outside the workspace used for autonomous tests.

Use the focused regression suite before testing a release.

```sh
python -m pytest tests/test_design_evidence.py tests/test_design_review_regressions.py tests/test_chat_iterations.py tests/test_chat_routing.py tests/test_design_research.py tests/test_sensor_diagram.py tests/test_project_parts.py
```

### Reading the saved run

The Geometry selector in Design switches static supplier detail and the simplified model. Search the component list by supplier label or stable occurrence. The STEP menu reveals the local, hash-checked product, scene and simplified files. A draft remains a draft. Before distributing files check the supplier's terms. The portable review uses a simplified STEP with retrieval information by default.

To exercise the same scene controls on a separate saved fixture, use the test copy's executable with `--check-linked-view <run-id>` and point `MCCAD_OUT` at that fixture's workspace. It opens the named result, focuses and selects a supplier component, changes representation twice in both directions, then checks that labels, identities and controls survive. This diagnostic does not build CAD or post to chat.

Report the number of actual user messages, any accepted steering, tool errors and invalid preflights separately. An intermediate model is a checkpoint until the agent stages a selectable option. A saved STEP is evidence of static geometry. A motion result needs the matching run ID, revision and interval. Where applicable also compare the final version to the selected review, exported purchases and any electrical diagram. Record corrections made after the test separately from that test's results.

# Returning to work from chat

A conversation is a way to organize work on one design. **Shared CAD** shows the same model across conversations. The version label tells you which model you are viewing. Changing tabs does not apply a revision.

When there is something different to see, use the tabs above the right pane. In **Testing**, **Test results** shows saved checks from a design session. Select a check to see its evidence, then switch back to the model without leaving the conversation. Earlier experiments can use other positions or interim models. The gap illustration explains contact. The orange band shows the measured interval where two parts first lose their required clearance. A software check alone cannot establish that a physical build works.

Open the conversation where you asked for the work. Select a result to see it on the right. A saved report opens without starting a new model call. The action at the bottom opens the corresponding workspace for further work. Settings and prices in the live tools may have changed since the report.

## Ask for an engineering check

Select a part if the request is about one component. Ask in your own words, or type `/` at the start of an empty chat message. Type a few letters to narrow the list. Click a request or press Return to insert the first match. Edit the text and press Return again to send it. A light gray suggestion in a project conversation also works with Right Arrow.

| Try asking | Search | Where to look for a detailed result |
| --- | --- | --- |
| Will the shade hit the arm as it tilts? | `/motion` | Simulate, with a replay when supported |
| Will this arm hold 2 kg at the tip? | `/stress` | Simulate, with supports, load, displacement and mesh limits |
| How hot will this shade get in a 40 °C room? | `/thermal` | Simulate, with heat sources and cooling assumptions |
| Will the LED get enough voltage at full brightness? | `/power` | Sensors & wiring, with the supply and voltage drop |
| Show where the light sensor connects and how the wire gets there. | `/wiring` | Sensors & wiring, with a connection diagram and any verified routes |
| Make dimensioned drawings and a DXF of this plate. | `/drawing` | Make, with available sheets and sections |
| Can I machine this bracket on my mill? Show a simulation. | `/cam` | Make, with setup assumptions and material removal |
| Prepare the fabrication packet and tell me what is missing. | `/fabrication` | Make, with available files and release blockers |

Short replies and requests for missing information can stay in the original conversation. You can also ask to keep a response inline. Use the viewer to inspect geometry, diagrams, replays and saved checks. Machining simulation does not authorize machine code or production.

### Try the examples

Ask **Show me an example of a project**. Open **Daylight desk lamp** and try `/wiring`. Compare the planned connections with `wires.csv`. Then try `/stress` on **Cargo robot** and **Stiffer robot platform** and compare the saved deck deflections in each copy of `payload-check.json`. Both examples use the same load. These are saved estimates. A new solve needs an accepted editable revision and the inputs for that analysis. Connections alone cannot establish physical wire paths.

For regression testing, run `python -m pytest -q tests/test_engineering_chat.py` with the project dependencies. On Mac, `desktop/verify-examples.sh /Applications/Outpace.app "$(mktemp -d)/check"` opens all three examples in an isolated workspace and checks that Return inserts each of the eight requests without sending. To exercise a live provider, send each request unchanged in a fresh copy of each sample. Check the cited files, destination and limitations. Inspect the wiring diagram in each copy and confirm that the app never describes a saved check as a new calculation.

## Follow a new update

A number followed by **new** counts unread updates for this conversation. Open it to jump to a teal highlight. Use **Go to new update** to return after scrolling or **Next new** to move through several. The highlight lasts for the visit. The original message stays in chat. The badge counts reports and replies, so it does not tell you how many checks failed.

Open **Results** to find an older report by action and excerpt. In **Testing**, choose **Test session** when there is more than one. Repeated checks in one turn can cover different pieces or positions. Use **Compare checks** to choose one and search the saved evidence by part or dimension. A partial report can leave questions open.

## Look inside a moving assembly

1. In **Simulation**, choose a motion review in chat or use **Test session** and **Replay**. Read the setup above the model. A saved experiment may use fewer parts or a different position from Shared CAD.
2. **See through** fades the surrounding parts and frames the travel. Teal marks the moving part or group. Blue marks the other member of a measured pair.
3. Press **Play** or drag the slider. **Isolate** removes surrounding parts from the view. Choose **Test assembly** to see the original setup. You can also click a part, choose **Hide**, then **Restore** it. **Refit** resets the viewing angle.
4. For a measured overlap, the red area in the end section shows where the two solids intersect. The drawing represents the measured end position, even while the replay is running.

These controls change the replay view only. The player supports matched, saved single-axis slides and hinges. Contact at the starting position can stop a check before any motion exists to replay. Clearance in a model cannot predict real speed, forces or reliable operation.

| What you want to revisit | Where to look |
| --- | --- |
| A design or an inspector result | Use the version on the button. The inspector opens the original report tab. Viewing another version does not apply it. |
| A comparison, drawing or checkpoint | Select its inline preview or checkpoint. Saved CAD comparisons require both original signed models. |
| Goals, environment, checks, simulation, electrical, materials and costs | Choose the matching conversation or the result in the original thread. Reports use the values saved at the time. |
| A separate component proposal | Look under its parent topic. Completed component results and recent detailed work can appear as shortcuts. Older entries remain in the conversation. |
| A shop file | Use **Generated files** or **Open in Make**. Choose the timestamp, process and part you want. Opening a result never starts a machine. |
| A print layout | Reopen the plate in Make. Centered footprints are a preview. A sliced first layer is identified separately. |
| Assembly | Use **Resume step** for that CAD version. |
| Imported STEP work | Reopen that file's placement chat to see moves, placement studies and wiring. |

If the source CAD has been removed, a saved report can still be read. Older entries with no saved detail may only have a label. The original viewport camera, scroll offset, unsaved edits and temporary selections are outside the saved result. Use the copy icon on a result for its text.

## Read an assembly guide

In **Assembly**, select a numbered picture to jump to that step. The strip sits under the illustration on narrower windows. Drag the large view to rotate it. Use **Detail** to see small hardware, or select a pictured part to isolate one copy. **All parts** brings the step back. The quantity on each picture is for this step.

**In place** uses saved CAD positions. **Exploded** adds spacing for visibility. Gold arrows show alignment with the model. They don't establish a safe insertion path, tool clearance or a successful fit. Teal highlights pieces to fit when the guide identifies them. On older guides **New in view** is inferred from which copies appear together. Read the action and check before proceeding.

Use **Parts** for the full inventory. Select a part to see its 3D view, sourcing notes and the illustrated steps that use it. Choose a step to jump back. Open **Checks** for limitations. Step selection is remembered for that version and guide.

## Adding a tool

The tool registration tests check the chat profiles and desktop inventory separately. Some tools appear in both.

1. Give the tool a destination in the chat routing table. Use an existing native card, a readable result title or the context-only list in [chat_results.py](../mccad/chat_results.py). Context reads and polling do not create new conversations. Component results arrive when the design team returns its proposals.
2. For the separate desktop MCP server, check the policy in [desktop_results.py](../mccad/desktop_results.py). A result must belong to a local conversation via an explicit project and branch, native source or verified bundle. Unscoped work remains with its caller. Never select a project by foreground window. Headless calls do not add desktop activity.
3. For a new native view, add its immutable identity and destination in [PanelUpdates.swift](../desktop/Sources/PanelUpdates.swift). A result can use a saved read-only report, a verified run and inspector tab or a dedicated visual. Keep routing data separate from generated text. Do not put arbitrary URLs, scripts, credentials or binary payloads in result fields. Generic reports have a 100-field limit and shorten long fields. Use a dedicated visual for more detail.
4. Check the user path with a separate workspace through desktop MCP. Generate a result, select a different version, reopen the result, restart and try it again. Use project_chat_read with include_activity enabled to see desktop activity and cross-posts in transcript order. Use viewer_context to inspect the visible report and its run. The default transcript reader retains its original pagination.

The Python coverage checks are in [test_chat_routing.py](../tests/test_chat_routing.py). Native persistence and branch checks are in [ProjectChats.swift](../desktop/tests/ProjectChats.swift).

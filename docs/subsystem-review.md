# Subsystem drafts and assembly approval

## Check a plan before editing the assembly

Open **Design → Check subsystems together…** with an editable assembly or a STEP assembly. Give two to four chats separate goals and describe the situation they share. For example, a pump and a heater might have to start together on a limited supply.

The sheet writes a message you can also paste into Design or submit with the native MCP test user's `user_message` action.

```text
Work in parallel
Pump: I'd like the water to reach the top shelf sooner.
Heater: I'd like the water to heat up more quickly.
Together: Can I start both at the same time?
Limit: Draw | W | 500 | peak
Limit: Mass | kg | 2 | sum
Timing: 50
```

The numbers here are illustrative. Limits describe **extra** capacity above the existing design. Use `sum` for totals and `peak` for simultaneous use. Each timing allowance expands both ends of every claimed interval in milliseconds. This conservative check can overstate the peak. Without a quantified limit or a space reservation the review stays open.

Each chat inspects the same revision using its own fresh model turn. The first round shows only its own task and the shared goal and constraints. The next turn gets every proposal and the first combined check. Outpace checks the revised proposals together. Read the individual chats for their reasoning, concessions and suggested tests. This uses two model turns per subsystem and leaves the assembly unchanged.

For a recorded power check on a STEP assembly, attach 4–16 compatible recordings. Set the reserved run ID under shared limits or add a line such as `Hold out: 12`. The chats see only development-run parameters. Outpace estimates additional voltage drop from their proposed current pulses with a first-order supply model. It compares the worst added drop with the lowest recorded voltage. This is a stress screen. It does not predict the exact event time, motor speed or throughput. Use **Review power study** for separate recorded evidence.

A hold means a declared limit, evidence gap or potential performance regression remains. Even when the estimates fit, review the tradeoffs before requesting a preview. To check solid geometry or commit a revision, use the editable assembly workflow below.

## In Design chat on one Mac

1. Open an editable assembly. Create a subsystem from the design tree or the **Subsystem** action. Each copy gets its own CAD, chat and model session. A single part needs no setup.
2. Work on the copy. Choose **Submit version** in Design chat. State the outcome to preserve. Optionally choose a part, a second part and a minimum service gap. A position target refers to the part origin in assembly coordinates. This form uses millimeters.
3. Choose **Submit for review**. Only the submitted version of this new draft enters the parent picker. Another submission replaces it. **Withdraw** removes it. Previously linked copies retain their old visibility until you submit them. These are local conversations in one account. The draft control does not hide files from someone using the same Mac account or send files to a server.
4. In the parent’s Design chat, pick the submitted versions, choose **Check fit & motion**, then **Open review candidate**. Select a subsystem in the candidate chat. Review the goal, changed interfaces and position differences. Record a reason with **Hold** or **Accept change**. These are local decisions on this Mac.
5. When all selected changes are accepted, choose **Approve assembly**. The parent has **Open approved assembly** for returning to this snapshot while drafts continue. The original CAD stays intact. A new review starts with fresh decisions.

A hold stays with that candidate. Revise a submission and recheck, or document why the same change can now be accepted. A changed source revision, replaced submission, changed goal or newer approval invalidates an open review. The chat agent can read the current review. Decisions are user actions.

## With independent team identities

Use the [private team service](team-review.md) and authenticated team MCP connector for distinct accounts. The service and connector must include these tools. Local desktop submissions do not automatically become team submissions. Start with a shared, accepted native assembly. An imported STEP can serve as context after creating an editable design.

| Tool | Action |
| --- | --- |
| `subsystem_draft` | An editor saves a private, immutable CAD proposal against a specific main revision. Supply a complete native source or typed changes. Supply the previous draft ID to edit your own proposal. |
| `subsystem_versions` | Inspect your drafts and the submitted versions for this project. Supply a draft ID to retrieve its source. |
| `subsystem_submit` | Share a draft explicitly with `action=submit`. Pin the current submission with `replaces` for a replacement. Only its owner can withdraw a submission. |
| `assembly_integrate` | Check the exact list of current submissions for this base. Optional positions adjust placements in the candidate alone. A passing check creates a review branch. |
| `assembly_candidates` | List recent candidates and the approved snapshot. Supply a candidate ID to inspect a particular review, decision history and revision pins. Use the revision with `revision_build` or `team_checkout` to inspect its CAD. |
| `assembly_decide` | Each owner supplies project, candidate, revision, review version, subsystem, decision and reason. Use `accept` or `hold`. Read the latest version before each decision. |
| `assembly_promote` | A release approver advances main to the reviewed revision atomically once all owners accept. The approver supplies project, candidate, revision and review version. Shop authorization remains separate. |

While submissions are active for the current head, ordinary commits cannot advance main. Other branches remain editable. A stale vote, changed submission set or moved head requires a refresh or new check. A private version is stored on the team host and excluded from the public revision graph and peer queries. Administrators with filesystem access can still access server data. Withdrawal cannot recall a copy someone already downloaded.

### Example private draft

Replace the project, part IDs and revision with values from the assembly. Coordinates and gaps in this API use millimeters. Send this object as the MCP request.

```json
{
  "project": "sensor-fixture",
  "subsystem": "detector",
  "title": "Detector carrier",
  "goals": {
    "goal": "Keep the sensor on its sight line and leave room to disconnect it.",
    "interfaces": ["rear"],
    "targets": [{"occurrence":"rear","axis":"x","target_mm":75,"tolerance_mm":1}],
    "clearances": [{"first":"front","second":"rear","minimum_mm":8}]
  },
  "change": {
    "project": "sensor-fixture",
    "base": "<main revision>",
    "key": "detector-1",
    "operations": [{"op":"occurrence.place","id":"rear","origin_mm":[75,0,0]}]
  }
}
```

### What the checks mean

A field conflict, disconnected assembly, solid collision, missing required component, undersized specified gap or incomplete declared joint sweep prevents a passing review. Multiple gap requirements on the same pair use the largest minimum. No gap is assumed for mating surfaces. Each moving joint is sampled separately. Reviews report static-only checks when there is no joint travel. A position target is flagged for judgment. Free text is shown to the owner for review. Neither result proves dynamic clearance, electrical behavior, strength or real-world operation.

For a reproducible integration test, use the [blind design experiment](blind-team.md) results. The command below uses disposable editor accounts and a separate approver on loopback. It replays the original recorded decisions before exercising a synthetic positive approval. It sends no model prompts.

```sh
uv run --locked python -m examples.subsystem_review "$RUN/results.json" "$RUN/team-check"
```

This regression expects the recorded ten-mount case with eight overlaps and the 1 mm service gap. A fresh model run may choose different geometry.

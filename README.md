<img align="right" src="website/assets/outpace-icon.png" width="80" alt="Outpace app icon">

# Outpace

**Describe a design, change it on the model, and get a file you can make.** Outpace is a Mac app for working on mechanical parts and assemblies in conversation. The chat and the 3D view share a project, so you can point to a feature, ask for a change and inspect the next version.

**[Download Outpace for Mac ↓](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.135/Outpace.zip)** · **0.19.135** · Apple silicon · macOS 14 or later

[Release notes](https://github.com/lrspeiser/outpace/releases/tag/mac-v0.19.135) · [SHA-256](https://github.com/lrspeiser/outpace/releases/download/mac-v0.19.135/Outpace.zip.sha256) · Apple notarized · 166 MiB

[Watch the tutorial](#watch-the-tutorial) · [Connect your agent](docs/connect-agent.md) · [Connect CAD](docs/cad-connections.md) · [Try a sample design](examples/sensor-fixture.mccad) · [Browse the examples](EXAMPLES.md) · [Build from source](#run-the-engine-from-source)

## Watch the tutorial

**[Design a phone lift from scratch](https://outpace.is/#tutorials)**. Follow a real Outpace session, starting with a charging problem and no measurements. See the sources, switch the proposed lift on and off, check contact in 3D and circle a change. Use Bambu Studio to slice the plate locally and review the result in Outpace.

[![The folded phone and its lift in Outpace](website/assets/phone-lift.jpg)](https://outpace.is/#lift)

Choose **Pause after each step** to follow along. The player shows the words to copy into Outpace. This recording uses ChatGPT with Outpace 0.19.98. Waits are shortened. Your results may vary.

### Try another walkthrough

| Skill and example | What to look for |
| --- | --- |
| [Sensors and KiCad · Daylight lamp](https://outpace.is/#daylight) | [Rebuild it in three chat prompts](examples/daylight/README.md#rebuild-it-in-design-chat) in Design chat. To explore the finished sample, choose **File → Auto-dimming Lamp Example…**. [Try the lamp](https://outpace.is/assets/daylight.html) or [build a 5 V prototype](examples/daylight/BUILD.md). |
| [Assembly fit · Robot battery](https://outpace.is/#chassis) | Check the straps against the chassis braces. |
| [CAD conflicts · Sensor mount](https://outpace.is/#fixture) | Compare the interfering plates and the corrected model. |
| [Motion studies · Pickup arm](https://outpace.is/#motion) | Watch the roller approach the tube and identify what still needs testing. |
| [Electrical wiring · Desk lamp](https://outpace.is/#wiring) | [Open the unwired STEP file](https://outpace.is/assets/Desk-lamp.step). Ask for both leads and see what gets in the way of the book. |
| [Simulation tools · Foot pedal](https://outpace.is/#sim) | Try pressing harder, then lower the stop. See which change gives the pedal more travel and check the Pymunk inputs. |
| [Purchasing · Bill of materials](https://outpace.is/#bom) | Locate a washer in CAD, compare one press with ten and find the one-press CSV. |
| [Assembly instructions · Flower press](https://outpace.is/#assembly) | Check the bolt entry side, tool choice, washer and seated wing nut. |
| [Multi-user projects · Written guide](https://outpace.is/#team) | Share a design, invite a teammate and review changes. |

[Rebuild all homepage videos](docs/homepage-videos.md) · [Watch the MP4](https://outpace.is/assets/phone-lift.mp4) · [English captions](https://outpace.is/assets/phone-lift.vtt) · [Robot assembly](https://outpace.is/#chassis) · [Clearance check](https://outpace.is/#fixture) · [Motion study](https://outpace.is/#motion)

<img align="right" width="40%" src="website/assets/robot-assembly.png" alt="Example robot chassis showing the frame, wheel modules, battery and electronics">

## Start with a part

1. Unzip **Outpace.zip**, drag **Outpace.app** into **Applications** and open it. The app downloads engineering libraries as needed, so the first solid may take longer.
2. Choose **ChatGPT**, **Claude** or **Gemini**. If Outpace offers **Install**, use it to add the provider's client. Sign in with your own account and click **Check connection and start**. [Setup guide](docs/connect-agent.md#start-inside-outpace)
3. Try this request.

> My folding iPhone sits too low to charge in my Model Y. I don't know the measurements. Can you look up how they fit and help me make a little lift I can print?

<br clear="right">

For a personal subscription, try **Optimize for plan** in the chat quality menu. It uses lighter models for routine work and higher effort for design checks. [How usage and model choices work](docs/connect-agent.md#choose-the-effort-for-a-design)

## Change the design in context

| In the workspace | What to look for |
| --- | --- |
| Read the first research findings. | Check that Outpace identified your phone, case and charging tray correctly. A maker’s example can suggest a trial height. The coil position in your own car still needs checking. |
| Tell Outpace “Let's try one removable bar. I don't have a ruler. Pick a sensible first size for a test print and show me the model.” | Try the two positions in the sketch, then check how the supports touch the phone in the model. |
| If a contact check fails, ask “Is that gap real or just rounding? Can you check it without changing the shape again?” | Read the rerun and check what is still unverified. |
| Once chat is idle, choose **Drawing → Mark up view**, circle the dip, then type “Make this scoop a little deeper for my finger. Keep the phone at the same height.” | Click **Generate with chat**. The sketch stays on that message. Use **Pin** only if you want to keep sending it. |
| Say “Print it.” | Open **Make** from the reply. Inspect the selected version, printer, filament and plate layout before slicing. Sending a job to a printer is a separate step. |

A printed sample still needs fit, retention, temperature and charging checks. A CAD preview alone cannot establish that it will work in the car.

## Use the agent you already have

Chat in Outpace with your own [Codex](https://developers.openai.com/codex/cli/), [Claude Code](https://code.claude.com/docs/en/quickstart) or [Antigravity CLI](https://antigravity.google/cli) account. Your provider’s usage limits and charges apply. [Using an API key](docs/connect-agent.md#use-your-own-api-key)

To work from another app too, choose **Projects → … → Connect agent…**, expand **Also work from** and follow the [MCP setup steps](docs/connect-agent.md#continue-in-your-other-app). In chat settings choose **Copy project for another chat** to continue the current design. Outpace shares project updates and tool results. Private conversations in other apps stay there unless posted to the project.

The agent can request access to read or change your designs. Review its tool requests. The app ships without provider credentials or personal projects. [How we tested installation and key handling](docs/installation-checks.md)

## Print from a Mac

Open **Outpace → Settings → Equipment**, choose Bambu Lab or Formlabs, check the setup and select **Test & save**. The test prepares a sample locally. Bambu Studio handles physical pairing. For shared equipment, use **My equipment → Import workshop** to preview a GitHub or local profile. [Printer setup and team workshops](docs/workshop.md)

### Formlabs from chat

Install [PreForm](https://formlabs.com/software/preform/) and the matching [PreForm Server](https://developer.formlabs.com/guides/headless-preform-server/). Put PreFormServer.app in Applications. Open the CAD you want and type “Print it on my Form Studio 1” or “Print it on our Formlabs machine.” With PreForm selected in Equipment you can also type “Print it.”

Outpace looks for one matching physical printer over USB or the local network, checks its tank and cartridge, and selects a compatible default resin profile near 0.1 mm. It compares PreForm’s automatic orientation with the original at the same scale. Print checks take priority, then resin and time. It reopens the supported build, checks it, and offers the local .form file in chat. **Review & send** shows the supported build and printer. Open a copy in PreForm to inspect it. If the saved file passes, you can confirm **Send to queue** in Outpace and start at the printer. Changes you make to a separate copy must be sent from PreForm. If there are open checks, use **Review issues** and resolve them in PreForm first. Nothing is sent automatically. For an MCP handoff, use `viewer_print_chat` with the open project, branch, user’s print request and confirmation.

### Bambu Studio and manual export

Make uses Bambu Studio’s auto-orientation and arrangement with your saved presets. If Studio cannot slice, Outpace tries a flat contact face and flags the fallback. Review the saved slice in Studio before printing.

With a mesh preview selected, say “Print it on my Bambu.” Review the sliced plate or edit the 3MF and reslice. This chat path tries automatic tree supports when the stock process disables supports. The saved Studio preset stays unchanged.

On a mesh preview, select the stage you want, then choose **Print / Export → Open in PreForm** for STL or **Open in Bambu Studio** for 3MF. Review scale, placement, material and supports in the printer app. Choose the printer and send the job there. Outpace does not pair with your printer or start a print.

**Advanced** links to the [Formlabs developer kit](https://developer.formlabs.com/getting-started/install/) and [Bambu Lab developer mode](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode) for custom integrations. Neither is required to open a model.

## Go further

- **[Design from a photo](docs/mesh-library.md#design-from-a-photo).** Attach a reference and describe the job. Outpace can compare real 3D parts from four angles and try a correction before repeating a part across the design.
- **Use a real model.** Ask Design chat to find a downloadable model, paste a Thingiverse link or give it a direct STL, OBJ, 3MF or ZIP link. Review the imported shapes in the viewer, then use **Print / Export** above the model for the STL, 3MF or source list. [Working with downloaded meshes](docs/mesh-library.md).
- **Bring an assembly.** Inspect an imported STEP, measure clearances and review [possible mechanisms](docs/mechanisms.md). [Watch a collision check](examples/milestones/54-fixture-study.mp4).
- **Compare alternatives.** [Run a design study](docs/agent-studies.md) or [compare a prototype with measured motion](docs/prototype-studies.md). Check the assumptions and unresolved issues before building.
- **Prepare to build.** Open [Parts & cost](docs/vendor-bom.md) under Design to compare making and buying. Check supplier listings, prepare a custom quote request or export your list and all alternatives. Review [tolerances](docs/tolerance.md) and [manufacturing packet](docs/shop-release.md). Verify tooling, materials and supplier information with your shop.
- **Share a design.** In 0.19.106 and later, invite a teammate to [review chats, previews and unresolved checks](docs/distribution-sharing.md#share-an-editable-project-between-macs) before approving a design. You can also send a [portable CAD project](docs/portable-projects.md).

[Mac guide](docs/mac-app.md) · [MCP tool reference](docs/mcp-hooks.md) · [Engineering walkthroughs](WALKTHROUGHS.md) · [Current limitations](docs/primary-cad-gaps.md)

## Run the engine from source

Install [uv](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/). From the repository root, run this small lab fixture study. The first run installs dependencies and compiles the model engine.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

request = Synthesize.model_validate_json(Path("examples/synthesis/lab.json").read_bytes())
result = synthesize(request)
print(result["outcome"], result["screen"]["screen_passed"])
if result["bundle"]:
    print("out/v2/" + result["bundle"]["run"])
PY
```

For a local MCP server, run `uv run --locked python -m mccad.mcp`. For local HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. [API and revision guide](docs/revisions.md) · [Architecture](docs/architecture.md) · [Engineering models](docs/engineering.md) · [Roadmap](docs/roadmap.md)

## Local assembly checks

Install [uv](https://docs.astral.sh/uv/) and run these commands in each development clone.

```sh
./tools/check-assembly --install
./tools/check-assembly
```

The first command installs the pre-push hook for the clone and its linked worktrees.
Run it again after updating the hook. The second tests your current working tree.
Before a Git push, the hook tests each distinct outgoing commit in a temporary
directory with locked dependencies. A failed check blocks the push. Deleting a
branch or tag skips testing. The hook leaves open edits and project sync alone.
GitHub's Assembly qualification workflow is also available for a manual Linux check.

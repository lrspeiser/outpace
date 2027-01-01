# Connect equipment on a Mac

Open **Outpace → Settings → Equipment**. Choose the app that should prepare your model. Setup runs a small local sample. It never queues a print. You can also save a file without connecting.

## Bambu Lab

1. Install [Bambu Studio](https://bambulab.com/en/download/studio). Select a compatible stock printer, nozzle, filament, process and build plate. Save them. Open **Device** in Studio to check the physical printer.
2. In Outpace choose **Bambu Lab → Check Studio settings → Test & save**. This verifies local slicing. Studio owns printer pairing and delivery.
3. Select a mesh preview and say “Print it on my Bambu.” Outpace asks Studio to orient, arrange and slice. If supports are off, this chat path tries automatic tree supports for this plate. It leaves saved presets unchanged. Make still uses your saved choices for selected assembly parts.
4. Review the sliced plate in Studio. Check the actual printer, nozzle, material, supports and toolpath before sending there. Use the editable 3MF to change the layout and slice again. An existing slice only applies to the setup that produced it.

## Formlabs

1. Install [PreForm](https://formlabs.com/software/preform/) and [PreForm Server](https://developer.formlabs.com/guides/headless-preform-server/). Select a connected printer in PreForm. Check the tank and cartridge.
2. Choose **Formlabs → Find printer → Test & save**. Outpace needs one matching physical printer. It remembers a local fingerprint and checks the printer and resin again for each job.
3. Open the part and say “Print it on my Formlabs.” Review the supported FORM file. If any check remains open, use **Review issues → Open in PreForm**. Look for unsupported regions, low points and support contacts. Edits made in PreForm belong to that copy. Send those edits from PreForm.
4. If all checks pass, review the build and printer. **Send to queue** requires confirmation. Start the job separately at the printer.

**Test & save** sets the default for “Print it”. Repeat setup after changing printer or nozzle. **Forget setup** clears that preference in Outpace. It leaves the vendor account alone.

## Share a workshop

Put [this example](../examples/workshop/workshop.json) at `.outpace/workshop.json` on the default branch of your team's GitHub repository. Rename the router to match the shop. Keep API keys, printer serials, passwords, G-code, scripts and network addresses out of this file.

Choose **Settings → Equipment → My equipment → Import workshop**. Paste a repository URL or a GitHub link to the JSON file and choose **Preview from GitHub**. Use your signed-in GitHub connection with read access. Or choose a local JSON file. Review the machines and revision, select **Add to My equipment**, then **Save equipment**. Reimport to review later changes. Existing machines are preserved. Identical entries are skipped. The selected default stays local.

Version 1 accepts up to 16 machines and 16 KiB of JSON. Each entry has a name and process. Choose `router`, `print`, `laser`, `waterjet`, `mill`, `lathe`, `sheet`, `mold` or `supplier`. For `print`, give numeric `width` and `depth` in millimeters for a centered, unsliced 3MF. Imported entries cannot pair or operate a machine.

The optional router setting `"handoff": "step"` selects a single solid STEP export. In **Make → CNC & fabrication** select the imported router and one modeled part. Attach its STEP to the shop's CAM request. Confirm material, stock, thickness, quantity, workholding, tooling and program simulation there. A plate, a tube and a freeform mesh need different workflows. This export does not produce controller code, submit a shop request or claim machinability.

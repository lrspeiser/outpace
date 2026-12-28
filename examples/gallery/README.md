# Outpace example projects

[Browse the catalog](catalog.json) or download a complete example.

| Project | What to explore |
| --- | --- |
| [Daylight desk lamp](../../website/assets/daylight-kit.zip) | Sensor wiring, KiCad board, firmware, print files and bench instructions |
| [Cargo robot](../robot-trial/results/first-design.zip) | Assembly, drawings, sourcing and the first payload check |
| [Stiffer robot platform](../robot-trial/results/stiffer-platform.zip) | A revised deck and evidence for the design change |

## Publish another example

1. Commit a self-contained ZIP to this public repository. Include an assembly.step and a self-contained assembly.glb or robot.glb at the root or together inside one enclosing folder. Include the actual evidence, parts lists and build notes that support the lesson. Exclude secrets, private conversations, account data and material without redistribution rights.
2. Add a project to [catalog.json](catalog.json) using the existing format. Use a permanent lowercase, hyphenated ID, concise title and summary, topic tags, short lessons and one editable follow-up question. Use a repository-relative ZIP path. Calculate its exact byte count and SHA-256 with `wc -c < file.zip` and `shasum -a 256 file.zip`.
3. Test the catalog and every archive with `python -m pytest -q tests/test_example_gallery.py`. Publish the ZIP and entry together on main. For an update, change the archive digest and byte count too. Give a new download path to a materially different edition.

The Mac client reads the [public index](https://raw.githubusercontent.com/lrspeiser/outpace/main/examples/gallery/catalog.json) when someone requests examples. The order here sets the default order. Catalog text is displayed as data. A suggested question should be useful with the regular project tools, without a sample-specific model command. Downloaded projects should state which results are recorded, simulated or physically measured.

## How the Mac app uses the catalog

In Design chat, try **Show me an example of a project**, **Show me a wiring example** or **Can I see a sample robot project?** You can also use **File → Example Projects…** or **Browse examples…** on first launch. The example browser ranks the catalog locally by topic and keeps the other projects available. Refresh checks GitHub again. No prompt text, AI session or GitHub sign-in is required for the public lookup.

Choose **Open a local copy** to create an independent project with a 3D reference assembly, short lessons, a suggested question and a read-only connection to the downloaded project files. **Show example files** reveals the kit in Finder. Opening the same example again gives you another copy. The first-run **Download & explore** path saves the kit and previews the model without starting a chat project. The downloaded copy lives in **Outpace Examples** beside the workspace. Removing a project or disconnecting files leaves that copy on disk.

The desktop stores a verified ZIP by digest and a last known catalog. The three original examples are also bundled for offline use. A new project needs a connection on its first download. Existing copies keep their files when a catalog entry changes.

The viewer uses reference geometry from the package. An example does not install revision history, chat logs or tool instructions. Saved checks are evidence about the supplied design. Recheck after making changes. The older named Daylight template is retained for the recorded walkthrough in a fresh project. A gallery copy uses the normal connected-file tools instead.

## Package checks

- Keep the JSON index within 256 KiB and 200 entries. Use lowercase alphanumeric IDs with optional hyphens, up to 48 characters. Include one to six lessons. The archive path must begin with `examples/` or `website/assets/`. Use letters, numbers, underscores and hyphens for directory names and ZIP stems.
- Limit a ZIP to 32 MiB, 512 entries and 128 MiB unpacked. Use plain files and directories with relative paths. Avoid hidden files, absolute paths, symlinks, duplicate names and executable content. Nothing in a package should require execution to display the example.
- Run `desktop/verify-examples.sh /Applications/Outpace.app /tmp/outpace-example-check` with an unused scratch path to check the native composer, loaded geometry, first-run preview, saved history and project connections with the Mac runtime. The script compiles the checkout into an isolated test app and uses a separate workspace.

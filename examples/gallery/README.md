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

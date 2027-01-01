# Build with downloaded geometry

In Design chat, describe what you need and how the parts should fit. For example, “Use the two knobs in this ZIP. Put them side by side on a small base and show me how they look before making the print file.” Include the direct download URL. For a design you have already previewed, ask to reuse one of its parts.

Outpace can search the public Internet Archive collection of Thingiverse files by title or follow a Thingiverse model link to its archived copy. Some items have no archive. For other sites supply a direct public HTTPS URL that ends in STL, OBJ, 3MF or ZIP. A listing page, image or link requiring sign-in is insufficient. Outpace does not purchase models. You are responsible for the rights to use the files.

## Review the result

- Check the size. STL and OBJ do not record reliable units. Ask for a known overall height or longest dimension. A self-contained 3MF records units and placements. Materials, textures and slicer settings are ignored.
- A mesh preview keeps the triangle geometry. Outpace can resize, rotate and place instances and join them with rings, boxes, cylinders or spheres. The agent can also use those shapes to cut openings. A damaged scan may need surface reconstruction. Ask what changed and compare the source at high magnification if small details matter.
- Click the arrows above the model to compare stages. Choose **Export** to save the current STL, 3MF or source and placement JSON. The model stays in chat as a mesh preview. These exports have no native feature tree, STEP solids, printer profile or generated supports.
- A closed mesh can still have fragile joints, thin walls or trapped cavities. Inspect the slicer preview and test the part. When you ask for a revision, the saved recipe and exact source files let the agent move or replace an instance without downloading it again.

## Use over MCP

The desktop server and scoped Design chat expose four tools. The desktop calls take a project identifier for imports, reuse and composition. Use the existing project and branch. Chat pins them automatically.

| Tool | What it returns |
| --- | --- |
| `mesh_search` | Public item identifiers, titles and links. Only send generic keywords. |
| `mesh_import` | Use an item identifier or direct URL. List ZIP members, then pass exact names in members. Get content hashes, source sizes, dimensions and asset IDs. |
| `mesh_reuse` | Recover the recipe of a saved project chat run. For native designs, list part STLs and specify file to get an asset ID. |
| `mesh_compose` | Use an asset ID for each instance. Rotations are XYZ degrees. The position field specifies the XY center and bottom Z in mm. Optional spin turns the whole placement around world Z. Use overlapping supports and request a single piece to reject disconnected results. |

The desktop response includes a signed artifact handle. Use the artifact reader for `model.stl`, `model.3mf`, `assembly.glb` or `source.json`. In-app previews also support `project_chat_preview` and `project_chat_artifact`. Source records include the archive and member digests, the assembly recipe and per-instance surface counts. Repair can resample a scan, remove small fragments and separate coincident surface vertices. A visible triangle count means that an instance contributed to the surface after Boolean operations. It does not check visibility from any particular angle.

Public downloads are limited to 128 MiB. Select up to 12 files from a ZIP, at most 96 MiB each and 150 MiB together. Archives are read in memory. Outpace never runs downloaded code or fetches linked textures. For multi-file 3MF projects, export a self-contained mesh first.

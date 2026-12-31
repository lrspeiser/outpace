# Move a design between Outpace and your CAD program

You can bring an assembly into Outpace to check the fit, keep the original in your CAD program, then take a revised copy back. STEP transfers the shape at a moment in time. Keep your native document for its feature history, constraints and mates.

## Start where you are

| In Outpace for Mac | What to do | What changes |
| --- | --- | --- |
| Setting up your AI | Select **Connect CAD** or skip it | Remember a preferred CAD program on this Mac |
| Already in a project | Use **+ → Import STEP from CAD** beside the composer | Review a file for the current branch |
| Working in chat | Paste one Onshape document link and ask “Will these parts fit?” | Open the transfer window before sending a message |
| Looking at a saved design | Ask “Send this back to Onshape” or choose **+ → Export STEP to CAD** | Prepare a copy of the displayed saved version |
| Managing access | Open **Connections** from Settings or **+ → Connect project files** | Manage the CAD session and each project file separately |

## Choose the path that matches your software

- **Onshape.** Sign in on Onshape’s own page in Outpace. Choose **Use Onshape** to set the preference. If you started in setup, open a project before importing. In the transfer window open your document and right-click the Assembly or Part Studio tab. Choose **Export**, **STEP**, and **Download**. Pick one uncompressed file. If your organization requires a separate browser, use **Open in browser**, download there, then **Choose STEP**. [Onshape’s export guide](https://cad.onshape.com/help/Content/File/exporting_files.htm)
- **Autodesk Fusion.** Choose **Open Fusion in browser**. Use your hub for a stored STEP or export one in Fusion, then **Choose STEP**. The browser handles sign-in. Outpace remembers your choice of program. [Autodesk’s Fusion export guide](https://help.autodesk.com/view/fusion360/ENU/?caas=caas%2Fsfdcarticles%2Fsfdcarticles%2FHow-to-export-a-design-in-Fusion-360.html)
- **Other CAD.** Export a STEP or STP from the desktop or web application. Use **Choose STEP** for the file, including one downloaded to a synced folder. A native format such as F3D needs conversion first.

## Bring a part into the conversation

1. Check the **project and branch** before adding anything. The review shows the file name, size and a shortened fingerprint. Close to cancel and keep your draft.
2. Choose **Add to project** to make just that snapshot available to the project’s chats and MCP tools on this Mac. If you started with a message, **Add and ask Outpace** also sends the request to your selected AI, replacing the CAD link with a reference to the copy. An example is “Where do the bracket and sensor touch?”
3. To work separately, choose **Open as separate assembly**. This opens a separate STEP workspace. Use this path for files over the 32 MiB chat limit, up to 512 MiB.
4. A new export is a new snapshot. To retire an older one, use **Disconnect** next to that file. Previous chats, imported models and results remain.

## Take a revision back

Open the saved CAD version, then choose **Export STEP to CAD**. The window shows the saved version and file fingerprint. If a placement preview is pending, finish or discard it first.

For Onshape, open the destination and use the site’s **Import** or **Upload** control. Outpace asks before providing the copy to the named host. Finish and verify the import on the site. If the site uses a separate window or blocks file selection, use **Save a copy** and import it from your browser. For Fusion and other CAD apps use the same saved file route. [Onshape’s import guide](https://cad.onshape.com/help/Content/Document/importing_files.htm)

A transfer receipt records the local action. The destination decides when an import is complete. There is no background write-back or automatic update of a native document.

## What access did I give?

The CAD window keeps its own WebKit profile for this Outpace workspace. A preferred provider is a shortcut, and a site may ask you to sign in again. **Forget session** clears the local site session. Signing out of Outpace clears its CAD web session too. A separate browser keeps its own login.

The model has no tool to browse the logged-in site or approve a transfer. A file added to a project can be processed by the selected AI. Account cookies and a grant to read the rest of the account never travel with it. The local connection stays on this Mac. Normal project sharing can include chats, derived CAD and results, so review them before sharing.

## For developers

The Mac app ships built-in CAD adapters. Each one declares a trusted URL policy, a transfer path (embedded session, external browser or file), and provider instructions in `CADSite`. Keep sign-in and picker callbacks in the native UI. The public MCP path is `project_sources` → `stage` → `cad_import` → `geometry_query` and `geometry_measure`. Only the local workflow can grant a snapshot. Recheck the digest on approval and again at read time.

A future in-app document picker would need registered provider clients and a separate access and revocation flow. Onshape offers [OAuth](https://onshape-public.github.io/docs/auth/oauth/) and [translation jobs](https://onshape-public.github.io/docs/api-adv/translation/). Autodesk offers [desktop authorization](https://aps.autodesk.com/blog/getting-token-pkce-desktop-app-0) and [file downloads](https://aps.autodesk.com/en/docs/data/v2/tutorials/download-file). A stored file download and a native design translation are separate capabilities. Keep each added provider explicit about which it can do.

For a repeatable local test run `pytest -q tests/test_project_sources.py` and `bash desktop/test-connections.sh /absolute/path/to/Engine /new/test/directory` with an Engine containing this checkout. The native user MCP runner accepts `--cad-fixture` in an isolated test workspace. This makes the system picker return the public fixture in website/assets while retaining the real approval, branch and import flow. It requires no private account.

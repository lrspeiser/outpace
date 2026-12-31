# Local projects, app downloads and sharing

## What ships in Outpace 0.19.32

The Mac app runs locally. It starts the viewer, chat interface, desktop MCP and local API without downloading the entire CAD toolchain. A feature can need more than one library. For example, a simulation can use geometry and physics. Open **••• → Engineering Libraries** to download ahead of a trip. Online chat services, fetching new catalog data and app updates still need their respective connections. You can use the current [portable project format](portable-projects.md) and [branch workflow](branch-merge.md) for handoffs.

Each release pins an exact set of Apple silicon libraries. The signed app contains a manifest with the archive sizes and SHA-256 hashes, allowed paths, file sizes and per-file checksums. The loader fetches from a fixed HTTPS GitHub release, checks contents in a temporary directory, then renames into place. Processes coordinate through a per-library file lock. Subsequent processes verify installed files before using them. A failed download leaves the feature unavailable until retry. A different release can reuse identical archives. Different versions can occupy additional disk space.

| Library | Compressed MiB | Example use |
| --- | ---: | --- |
| CAD geometry | 212.0 | CAD solids, STEP exchange and assembly constraints |
| Apple GPU | 44.2 | MLX acceleration |
| Computer vision | 44.0 | OpenCV image and motion analysis |
| Finite element meshing | 29.2 | Gmsh |
| Numerical analysis | 19.8 | SciPy solvers |
| Physics simulation | 18.7 | MuJoCo |
| All six together | 367.9 | Downloaded once per cache for these versions |

The default cache lives in `~/Library/Application Support/McCAD/Components`. It is separate from project data. Empty Trash keeps this cache. Downloading every library brings disk usage close to the previous full installation. The primary savings come from leaving unused libraries off the Mac and reusing identical archives. Some spline helpers run in Python because the optional Numba compiler uses executable memory that the hardened runtime rejects.

Desktop MCP exposes `viewer_libraries` with `{"request":{}}` to list sizes and cache state, or `{"request":{"install":"geometry"}}` to prefetch by ID. For HTTP POST to `/v2/viewer/libraries` with the inner object. Only the six pinned names are accepted. A cached entry indicates presence on disk. The loader checks integrity at use. See [Files and Trash](design-studio.md#start-fresh-and-restore-projects) for the separate project lifecycle.

### Publishing a Mac build

Use a fresh release tag and an unused output directory. Set `MCCAD_COMPONENT_TAG` for `desktop/build-mac.sh` to package the libraries after native code signing and before sealing the outer app. Without that variable, the build is self-contained. A rebuild can produce different hashes because signing timestamps are part of the native libraries. Keep the original assets available for older installed apps.

1. Compare the generated archives with the signed app's `Contents/Resources/Engine/components.json`. Include the dependency license and distribution metadata in the app.
2. Upload the ZIPs as assets of a GitHub release in this repository using the exact tag in the manifest. Verify each asset digest. Publish the library release before publishing the app. Never replace existing assets.
3. In isolated `MCCAD_OUT`, `MCCAD_STUDIO_DIR` and `OUTPACE_COMPONENT_CACHE` directories, start MCP, run a STEP round trip and exercise each optional library. Repeat offline with the same cache. Run the app's `--engine-check` and `--viewer-check`, then the Mac workspace test. Notarize the application and sign its update feed.

## Costs of distributing these binaries

As checked December 16, 2026, [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) allows up to 1,000 assets under 2 GiB each per release and lists no aggregate size or bandwidth limit. Public release downloads incur no separate per-user or per-GiB GitHub charge. This is suitable for public software distribution. Store code and small fixtures in ordinary Git. [GitHub blocks regular files larger than 100 MiB](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github).

[Git LFS](https://docs.github.com/en/billing/concepts/product-billing/git-lfs) meters usage against the repository owner. Free and Pro include 10 GiB each of storage and monthly download bandwidth. Team and Enterprise Cloud include 250 GiB each. [The calculator](https://github.com/pricing/calculator?feature=lfs) lists $0.07 per additional GiB-month stored and $0.0875 per additional GiB downloaded. Every new version of a binary adds the full file size. A zero spending limit may block usage. With no other LFS usage, 1,000 downloads of all six libraries in one month would transfer about 359.24 GiB. LFS bandwidth overage would be about $30.56 on Free or Pro, or $9.56 on Team or Enterprise Cloud. The same downloads of release assets cost $0. This calculation excludes the app ZIP, private project sharing and internet provider fees.

<a id="share-a-native-project-in-outpace-01933"></a>

<a id="share-a-native-project-in-outpace-01935"></a>

## Share an editable project between Macs

In 0.19.107, connect GitHub on both Macs to sync new projects. Outpace uses a separate private repository for each design. A source repository in **Settings → Connections** supplies reference material and keeps its own permissions.

### Before you share

- In Outpace 0.19.106 or later, **Whole project** lets teammates start with the first saved message. It also works when a preview has open checks. Choose this when you want help diagnosing a problem. Everyone should use a compatible build. Sharing leaves every approval and requirement in place.
- Open **Projects → … → Share project…** from the project chat. If the project is local, review the conversation, linked designs and document choice. Choose **Create private project** and confirm. Under **Access**, look up a GitHub username, confirm the identity and choose **Invite**. Recipients can edit.
- For a smaller handoff on a saved main design, open **Advanced** and turn off **Include chats, previews and linked designs** before creating the share. Existing shares retain their original scope. Upgrading the app never starts sending their conversations.
- Share only material that everyone in the project may receive. Review the design history and brief, and decide whether to include original attachments and future uploads. Recipients need their own authorization for connected sources.

### Your second Mac

Open **GitHub projects** in the sidebar and choose **Continue with GitHub**. The list includes your private Outpace repositories and invitations. If GitHub Mobile times out, use a passkey or password on GitHub. You can also work locally by choosing **Done**.

In Mac 0.19.119 and Windows Preview 14, sign in with the same GitHub account on each computer. On Mac open **GitHub projects**. On Windows open **Shared projects**. Turn on **Sync all my projects across Mac and Windows** on each computer. Your AI provider login is separate.

Outpace checks for existing and new saved projects in the background while the app runs. The first pass can take several minutes for a large library. Keep the original device running to approve your other devices automatically. This grants devices signed in as you access to your private Outpace projects. Other people still need separate approval.

Saved conversations, previews, CAD, illustrated build guides and imported STEP assemblies travel with the project. Outpace rebuilds the STEP view on first open. Trash, disconnected projects, unsent drafts, logins and optional reference uploads stay local. Existing links retain their scope and pause settings. Review conflicting edits before replacing a copy. Switching off whole-library sync stops backfilling projects and approving devices through this setting. Pause individual links separately.

On Mac, **Sync new projects privately** starts on by default when whole-library sync is off. When you send the first message in a new design, Outpace queues a private project for the next idle period. Your other Mac can request access automatically. Older local chats stay local until you choose **Share project**. Existing links keep their scope and pause settings. Original uploads are optional when linking a local project. If you need to choose a different scope, turn off new project sync before sending your first message and link the design manually.

**For manual approval, approve the other device once per project.** Review the device request on the original Mac. If you prefer automatic approval, open **GitHub projects → Advanced → Trust my other devices automatically** there. This includes pending requests from devices signed in as you. Anyone with access to your GitHub account could then receive the design. Teammates still need approval. Turning off new project sync stops automatic enrollment. To pause a linked project, open **Share project → Advanced** and turn off automatic sync there.

For manual setup, select your repository in **GitHub projects**. Compare full fingerprints under **Verify device fingerprints** on the new Mac and **Share project** on the original. Approve the matching request. The receiving Mac checks for approval automatically. Choose **Sync now** for a manual link. You never need to invite yourself.

Project sharing is optional and experimental. It uses your GitHub identity and the signed Grotto Link helper on your Mac. Neither person needs to host a server or enable compute. Each Mac works on a local copy.

### People with different AI plans

An owner invites GitHub accounts individually. Each person connects their own AI provider and can choose their own plan. A collaborator can open a preview, see its original checks, ask for another version and sync the new results back. A failed or unverified required check still blocks applying that preview.

Assign someone to integrate changes. Sync before editing and review conflicting revisions together. Automatic sync does not combine competing geometry. For independent long-running changes, use local branches and integrate reviewed work on main, or share individual subsystems as separate projects.

### Invite someone

1. Choose **GitHub projects → Continue with GitHub**. Enter the one-time code on GitHub and review its permissions. Both the official GitHub CLI and Grotto Link ship in the Mac app. The browser approval is for GitHub CLI and can cover all private repositories, organization reads and gists. Existing CLI users may select **Use existing GitHub CLI sign-in**. [GitHub login documentation](https://cli.github.com/manual/gh_auth_login) and [permissions](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps).
2. Open the project chat. Choose **Projects → … → Share project…**. Select the sharing scope and decide whether to include current and future brief attachments. **Create private project** creates a separate private repository in your personal GitHub account.
3. Enter a GitHub username, click **Look up** and check the account name and numeric ID. Choose **Invite** to grant that account write access to this project's repository. Only invite people you trust to edit it.
4. On the receiving Mac, choose **GitHub projects**. Confirm the sender and repository before accepting. If you already have access, including on another Mac signed into the same account, choose it in the list or paste the full repository name and choose **Request access**.
5. Compare the full device fingerprint with the other person using a separate trusted channel. Also compare the owner fingerprint with the original Mac. On the owner's original Mac, open **Share project**, check the request and choose **Approve device**. Each device has its own keys.
6. On the receiving Mac, wait for the download or choose **Sync now** if automatic sync is disabled. A whole project opens in chat even if it has no CAD yet. Saved previews retain their original files. The accepted-CAD option rebuilds the geometry locally.

### Merge competing CAD edits

For **Accepted CAD and notes**, open the conflict in **Share project**. Both heads remain in history. Choose **Preview merge** to combine independent changes and choose a side for overlapping fields. Review the changes and CAD checks before **Apply merge**. If either side changes, sync and review again. A failed check prevents applying the merge. The reviewed result stays local until the next automatic or manual sync.

When notes or included attachments differ, reconcile those separately. Whole-project conflicts retain separate copies for review and selection. Field merging applies only to accepted CAD shares.

### Exchange changes

**Sync now** publishes saved edits to the encrypted GitHub master or receives a newer version. For projects up to 32 MiB, sync the sender, choose **Offer via WireGuard**, then sync the other Mac during the 90-second offer. The sender reports success only after a signed receipt for the complete encrypted object. The receiver checks the digest and decrypts and rebuilds the project separately. A receipt alone does not verify a successful CAD rebuild.

Automatic sync checks saved changes while Outpace is running and idle. You can close a project, open a different one and receive updates without switching your view. The app checks the open project about once a minute and takes turns checking closed projects. Lots of projects or large transfers can take longer. If Outpace is closed or the Mac is offline, changes stay local until the next successful sync. **Sync now** checks immediately. Use **Advanced** for manual transfer, device access or shared computing. The MCP and HTTP servers can request a sync explicitly.

With Outpace 0.19.110 or later on each approved Mac, enable automatic sync for the whole project and keep Outpace running. Recent plain messages can arrive while someone is typing or working in a different project. Each device publishes a bounded, encrypted and signed batch in the existing private project repository. File transfers, rich results, offline catch-up and CAD use the full snapshot cycle. Delivery time depends on connectivity and GitHub limits.

For local MCP clients, use `project_chat_post` for an explicitly requested note. Set `confirm` to true and reuse a 32-character lowercase hexadecimal `message_id` for retries. This posts to the existing conversation without asking a model to respond. Use `project_chat_read` to check arrival. Drafts and queued prompts stay on the originating Mac.

Concurrent additions to the same chat and edits to separate linked designs can sync independently from a shared baseline. Competing edits to the same design create a conflict. Open the incoming review copy in **Projects**, then return to the project and choose **Share project…**. **Keep local** publishes your edits. **Use incoming** preserves a copy of the outgoing work. Whole-project conflicts retain the complete snapshot locally and expose a separate review conversation. Integrate any wanted edits before choosing a copy. A rewritten or deleted message, or incompatible design changes, may still require review.

### Scope and access

- **Whole project** includes the selected conversation and all its sent threads, sent sketches, decisions, previews, project-owned result files, test evidence and saved native revision history. Sharing a main project includes linked subsystems, prototypes, [Versions variations](branch-merge.md#use-versions-on-a-mac) and final designs. Separate branches, detached STEP boards, machine inventories, active agent sessions, unsent text, provider logins and connected-source grants stay local. Share the main design to sync its children. Share a branch or an independent project separately.
- **Accepted CAD and notes** keeps chat and previews private. With either scope, review the attachment toggle and sent content. A message, drawing, revision or report may itself contain private information. Pause automatic sync before making private edits. Disconnect before resuming unrelated work.
- Whole projects support up to 512 MiB compressed and 3 GiB expanded. The existing brief and native history limits also apply. Duplicate file contents are stored once per transfer. GitHub receives a fresh encrypted snapshot for each publication. Transfers over 32 MiB use a signed list of verified pieces through GitHub. Direct WireGuard delivery and accepted-CAD shares support up to 32 MiB.
- GitHub stores encrypted snapshots, a signed index and device roster, public keys, GitHub identity metadata and encrypted offer messages. Commit timing and sizes are visible. Outpace uses the local CLI credential with GitHub, never as the peer credential. It signs the index with Ed25519, wraps a fresh AES-GCM snapshot key for each approved device using X25519 and HKDF, and pins the first owner fingerprint locally. Verify it on first join. A GitHub collaborator can still damage repository history or interrupt service.
- Grotto Link serves only encrypted chunks from a temporary transfer directory. Project access grants no Grotto compute, shell, machine rental or general filesystem access. The transfer uses the bundled macOS helper. No changes to Grotto cloud or Render are required.
- **Remove Mac** removes one device from future encryption. **Look up → Revoke** removes a user's GitHub access and associated devices. Verify the result with **Refresh**. Previously downloaded data and historical ciphertext cannot be recalled. **Disconnect** removes the local binding and cached snapshot. Empty Trash also removes those two files for purged projects. Neither operation revokes an account or deletes the remote repository.
- Keys live in the local workspace's `sharing` directory in owner-only files. The original owner device is the approval authority. Secure its backup. There is no recovery service for a lost owner key. If needed, a still-authorized editor can export the readable design and start a new private share. Keep your own backups.

### MCP and API

Use `project_share` on the desktop or local stdio server. The authenticated local endpoint is `POST /v2/projects/share` with only the inner request object. The multi-tenant and hosted team services reject sharing operations. These commands never require pasting a GitHub token into chat.

| Action | Inputs or result |
| --- | --- |
| `list`, `identity`, `inbox` | Local bindings, signed-in GitHub user, or filtered invitations |
| `lookup` | `username` returns canonical login and numeric account ID |
| `create` | With explicit consent for chat sharing use `scope: "workspace"`, `project` and optional `branch`. The default API scope of `cad` requires the saved main `revision`. Either supports `include_attachments` and `auto_sync`. Returns `repo` |
| `invite`, `revoke` | `repo`, `username`, confirmed `github_id` |
| `join` | `repo` and optional numeric `invitation` and `auto_sync`. Returns the device fingerprint when pending |
| `status` | `repo` returns devices, approval requests on the owner Mac, changes and conflicts |
| `approve`, `revoke_device` | `repo` and the full verified `device` fingerprint |
| `automatic` | `repo` and `enabled`. Controls the Mac app's idle sync |
| `offer` | `repo`, optional `seconds` from 15 to 240. Run on the sender concurrently with receiver sync |
| `sync` | `repo`. Choose `transport` of `auto`, `github` or `wireguard`. The last requires direct delivery for an incoming revision |
| `resolve` | `repo`, `choice` of `local` or `remote`, and the current `local_marker` from status for whole projects or local `revision` for accepted CAD |
| `disconnect` | `repo`. Removes this workspace's binding and ciphertext cache |

Mutations require explicit `confirm: true` after reviewing the scope. For an incoming model include `render: true` to request STEP and viewer assets. Inspect `state`, `transport`, `run` and any `render_error`. An offline state is a retry, not a published change.

```json
{"request":{"action":"lookup","username":"octocat"}}
```

```json
{"request":{"action":"sync","repo":"owner/outpace-0123456789abcdef","transport":"auto","confirm":true,"render":true}}
```

### Account, project activity and optional compute

Choose **Share** to see recent devices, saved edits, the last sync time and the most recent transport. Automatic sync, sharing activity manually or enabling compute publishes a signed, encrypted device update in the private repository. A device shows as away after 165 seconds without an update. Each revision uses a new key, so peers appear again when they sync. Activity reflects saved local changes and recent publication, without live keystrokes, chat content or a cursor feed.

**Distributed compute on this Mac** starts off. Confirm it separately on at least two approved Macs for that project. Keep the design open, sync local edits and select **Run distributed study**. Use **Share activity now** on the other idle Mac to handle work immediately. Choose **Check results** on the initiating Mac. The two studies use the computers you approved. The SDK does not sign users up for paid jobs or enroll computers in the general Grotto worker fleet.

* **Sketch mass** rebuilds a saved custom design at 2–24 different dimensions without changing its revision. Enter the sketch and dimension IDs defined in the model. For a native plate with the outline sketch, try `outline`, `width`, and `80, 90, 100, 108`. A mass result uses volume and assigned density. Evaluate strength and fit separately.
* **Carrier benchmark** splits a separate design space across Macs using the stock carrier model. The screening assumptions and synthetic materials apply to the benchmark alone.

Turn off compute on the project to stop new jobs, including while offline. Signing out clears the local compute permissions and detaches the app from GitHub. It leaves the external CLI account intact. Revoke the CLI authorization on GitHub if needed. An already running calculation can finish. Project revisions invalidate outstanding jobs. A job can use up to eight approved devices and expires after 15 minutes. Results come from trusted peers. Confirm important decisions independently.

Use MCP `grotto_project` or authenticated local HTTP `POST /v2/projects/grotto`. HTTP takes the inner request object. All writes require `confirm: true` following user approval. Automatic sync is off by default for API requests. The helper never needs a GitHub password, personal access token or SSH key in chat.

| Action | Operation |
| --- | --- |
| `account`, `sign_in`, `sign_out` | Start sign-in, poll account status or disconnect. For an existing authorized CLI session, send `use_existing: true` with sign-in. Keep pending browser codes private. |
| `shared` | Review pending invitations, accessible private Outpace repositories and local links. Accept via `project_share` with `join`. |
| `presence`, `pulse` | Read activity or publish this device's status. An opted-in idle pulse can process one bounded calculation. |
| `compute_permission` | Set `enabled` on this Mac for this repository only. This requires a separate explicit user decision. |
| `compute_start`, `compute_status`, `compute_cancel` | Send a fixed recipe, inspect progress and output, or withdraw the job. Supply `repo` for every project-specific action. |

```json
{"request":{"action":"compute_start","repo":"owner/outpace-0123456789abcdef","recipe":{"kind":"sketch_mass.v1","sweep":{"feature":"outline","dimension":"width","values_mm":[80,90,100,108]}},"confirm":true}}
```

### SDK and release builds

The [Python SDK](../grotto_sdk) is vendored from Grotto project SDK 0.1.0, commit `5d1a4a1`. It handles sign-in, device keys, Grotto Link, signed project activity and work distribution. [Outpace's adapter](../mccad/sharing) supplies GitHub access checks, the private repository transport, CAD revisions and numerical recipes. The app creates a sharing identity per project and GitHub account on this device when creating or joining a project. This is a GitHub-backed project network. No separate grotto.is dashboard account or Render service is provisioned.

For a signed build set `GROTTO_LINK_DIR` to Grotto's `releases/link/0.3.5` directory and optionally supply the official 2.107.0 arm64 macOS ZIP as `GH_CLI_ARCHIVE`. The installer checks the hashes before copying the helpers and their license notices. Review the pins in [install-sharing.sh](../desktop/install-sharing.sh) before upgrading either helper.

### Validation limits

Two isolated workspaces with different device keys on one Mac exercised a private GitHub repository, enrollment, direct Grotto WireGuard transport, catch-up with the sender stopped and conflicting edits. The automated suite exercises separate users and invitations with a simulated GitHub service. Cross-Mac networking and live invitations to another account remain unverified.

To repeat the hardware check, use a disposable design on Mac A and an unrelated private design on Mac B. Follow the invitation steps. Before normal sync, start an offer on A and use `wireguard` on B. Match both SHA-256 receipts, the CAD revision, the reopened STEP volume and the attached brief. Verify that the unrelated project remains private. Stop A, publish a change from B and reopen A to check GitHub catch-up. Edit on both Macs before publishing and verify both branches. Finally remove B and verify that a new snapshot cannot be opened on that device.

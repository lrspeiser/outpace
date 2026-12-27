# Combine independent CAD edits

## Use Versions on a Mac

The chat header shows your active version. Open **Versions** to see **You’re here**, the purpose of each variation and a summary of changes from the version you have open. **Switch** opens its own chat and CAD. Switching leaves the other version intact. A past merge may have been followed by edits or a restore.

When making a variation, describe the outcome you want and what should stay the same. For instance, “Try a wider grip so it’s easier to turn. Keep the mounting holes in place.” Outpace keeps this goal separate from the changes it can verify in the CAD.

Open a design chat, choose **Versions** in its header or **Projects → … → Versions…**. Use a variation when two people want to explore different approaches or when you want to protect the starting point. A variation is a linked design with its own conversation. You can start with a chat, a working CAD preview or an accepted native revision.

1. Name the idea and choose **Create variation**. If several options are on screen, choose the one to copy. The original discussion stays with the parent. The variation starts a separate conversation and copies the brief and available CAD.
2. Edit the variation in its own chat. Choose **Versions → Request review** and explain what to look for. The original project lists the request under **Versions**.
3. Go back to the original and select **Compare**. Select a change to see the affected parts in orange when Outpace can map them to the model. For each overlapping edit, keep the current value, the variation’s value or the starting value.
4. Choose **Check combined design**. Inspect the result and any issues. Outpace blocks a result with solid interference. A passing fit check does not verify motion or operating requirements. Choose **Merge as working preview** for unfinished CAD or **Merge into original** for a checked native merge. Confirm the change. When there is only a discussion, **Link discussion** records the review note and keeps both chats.
5. In **Earlier versions**, select **Compare & restore**, then **Preview restore**. Confirm **Restore as a new version**. You can restore the merged version again later. Chat messages and branch history survive rollback.

### Working together

Use whole-project sharing on the parent project. Update participating Macs to 0.19.110 or later first. Sync carries each linked variation, its sent messages and its CAD. CAD-only sharing and standalone engineering branches have different scopes. A review request is a status in Versions, without an email or a GitHub pull request.

Two people can post to the same conversation. A repeated delivery of the same send appears once. Two separate sends with identical wording both appear. For competing changes to geometry, create separate variations first and compare them before merging. The original and variation chats stay separate after a merge. Restoring CAD does not rewind chats, external source files, notes or associated accounts. Imported files without editable native CAD can be discussed in a variation. Editable field merging requires a native model.

### Desktop MCP

Use `project_versions` with a request containing `project` and an `action`. The default `list` returns variations, their state, working history and saved revisions. Use `create` with a name and, for multiple previews, a run ID. Use `save` with a signed local preview’s run ID and explicit confirmation to attach a working version. Use `request_review` on the child with a note. In the original use `compare` with the child’s `source` project ID or with `restore` set to an earlier reference. For `review`, pass the comparison digest and any path choices (`target`, `source` or `base`). Only a successful review returns a local ticket. Call `apply` with the ticket and `confirm: true` after approval. Tickets expire in one hour and are rejected if either design or conversation has changed.

## Engineering branches


[Review private subsystem drafts and approve a combined assembly](subsystem-review.md)

[Watch the merge replay](../examples/milestones/24-branch-merge.mp4) · [Download the merged project and checked STEP](../examples/merged-fixture.zip) · [Replay script](../examples/branch_merge.py)

Two collaborators can work from a pinned native revision, exchange .mccad files and bring their work into one project as separate branches. Outpace compares the two branch heads against their common ancestor. Independent source and metadata changes are combined. Overlapping fields return their exact paths and the values from the base, target and source.

The merged model goes through the ordinary exact preview and approval flow. Independent edits can still conflict in the assembly. The fixture demo widens both plates on one branch and moves the rear plate on another. The first combined model overlaps by 576 mm³. A corrected placement leaves an 8 mm gap. The accepted revision records both parents and reopens with that ancestry in a fresh workspace.

For a larger example, [run the ten private design sessions](blind-team.md) and compare collision checks with subsystem owners’ feedback.

## Work by branch

| Operation | MCP | HTTP |
|---|---|---|
| Inspect or create branches | `revision_branch_list`, `revision_branch` | `POST /v2/revisions/branches`, `POST /v2/revisions/branch` |
| Edit a named branch | `change_preview`, `change_commit` | `POST /v2/changes/preview`, `POST /v2/changes/commit` |
| Exchange a branch snapshot | `project_bundle`, `artifact_register`, `project_import` | [Native archive endpoints](portable-projects.md#use-mcp-or-http) |
| Preview a merge | `revision_merge_preview` | `POST /v2/revisions/merge/preview` |
| Preview older content as a new revision | `revision_restore` | `POST /v2/revisions/restore` |
| Page a branch's first-parent history | `revision_list` | `POST /v2/revisions/list` |

Use `project`, `branch`, the expected `base` and a command `key` to edit. Omitting the branch retains the previous main-branch behavior. To receive another workspace's snapshot, open the common project first, register the incoming file and supply a fresh `branch` to `project_import`. The importer verifies common ancestry before attaching the branch. Repeating an import preserves edits made afterward.

For a merge, send the target `branch`, its `base`, the `source_branch` and its expected `source_head`. A field conflict can be resolved by passing `resolutions` with exact paths and a choice of `base`, `target` or `source`. For example, `"/source/graph/features/outline/size/0": "target"` keeps the target width. Missing common ancestry or several equally recent common ancestors returns a conflict. An old merge preview expires when either branch head changes.

Apply a passing merge or restore with `change_commit`. Restoring older content creates a new revision with a reference to the selected original. History stays available, so a user can restore the previous head again. A merge revision incorporates the source head as a second parent. The first-parent history shows the target's sequence, and either parent can be reopened by exact revision ID.

## View or transfer the result

Use `desktop_present` to inspect a signed preview in the Mac viewer. When building a named branch for the Mac, pass that branch to `revision_build` to label the result and attach subsequent edits to the correct branch. The app executable accepts `--project open FILE --branch NEW_BRANCH` for an offline snapshot of a project already open in the workspace.

Linear project exports use the existing v1 format. Archives with merge or restore ancestry use v2 and retain the selected revision's reachable parents and restore references. Branch names are local to each workspace. The recipient names the branch when importing. For automatic cross-Mac sync use a linked variation under whole-project sharing as described above.

```sh
uv run --locked python -m examples.branch_merge out/fixture-merge
.tools/film/bin/python -m examples.film.branch_merge \
  out/fixture-merge out/fixture-merge/replay.mp4
```

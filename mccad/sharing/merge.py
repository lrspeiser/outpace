"""Review two saved CAD heads without replacing either side on a failed check."""

from ..change import Accept, accept, preview_merge
from ..design_workflow import WorkflowProject, workflow_read
from ..packages import verified_manifest
from ..revisions import Merge
from . import snapshot
from .github import Changed


def review(sync, request):
    sync.key()
    local = sync.local
    conflict = local.get("conflict")
    if not conflict or conflict["remote"] != sync.header["marker"]:
        raise Changed("The incoming design changed. Sync again before merging.")
    project, branch, include = local["project"], local["branch"], local["include"]
    source = conflict["branch"]
    if snapshot.current(project, branch, include) != (
        request.revision,
        conflict["local"],
    ) or snapshot.current(project, source, include) != (conflict["revision"], conflict["remote"]):
        raise Changed("One of the designs changed. Sync and review both versions again.")

    def brief(name):
        return snapshot.brief(workflow_read(WorkflowProject(project=project, branch=name)), include)

    if brief(source) != brief(branch):
        raise Changed("The briefs differ. Reconcile notes and attachments before merging CAD.")
    if request.action == "merge_preview":
        result = preview_merge(
            Merge(
                project=project,
                branch=branch,
                base=request.revision,
                key="share-" + request.revision[:16] + "-" + conflict["remote"][:16],
                source_branch=source,
                source_head=conflict["revision"],
                resolutions=request.resolutions,
            )
        )
        return {
            "state": "preview",
            **{
                key: result[key]
                for key in (
                    "revision",
                    "handle",
                    "changed",
                    "conflicts",
                    "issues",
                    "can_commit",
                    "run",
                )
                if key in result
            },
        }

    _, manifest, _, _ = verified_manifest(request.preview)
    if (
        manifest.get("base") != request.revision
        or manifest.get("merge_parent") != conflict["revision"]
        or manifest.get("branch", "main") != branch
        or manifest.get("revision") != request.merged_revision
    ):
        raise Changed("Preview no longer matches these versions.")
    # accept verifies the signed command, both heads and the kernel checks.
    result = accept(
        Accept(project=project, preview=request.preview, revision=request.merged_revision)
    )
    # Only advance the local baseline to the reviewed remote. A concurrent remote
    # write or interrupted upload will be handled by the ordinary sync protocol.
    sync.save(
        base=conflict["remote"],
        state="synced",
        conflict=None,
        revision=result["revision"],
        pending_render=result["revision"],
    )
    return {
        "state": "received",
        "revision": result["revision"],
        "project": project,
        "branch": branch,
        "message": "Merged locally. Sync to publish the reviewed design.",
    }

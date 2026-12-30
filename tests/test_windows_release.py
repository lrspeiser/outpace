from mccad import windows_release as updates


def test_release_channel_and_provenance():
    def release(v):
        tag = "windows-v" + v
        return {
            "tag_name": tag,
            "assets": [
                {
                    "name": updates.ASSET,
                    "browser_download_url": f"https://github.com/{updates.REPO}/releases/download/{tag}/{updates.ASSET}",
                    "digest": "sha256:" + "b" * 64,
                }
            ],
        }

    wrong = release("1.0.0")
    wrong["assets"][0]["browser_download_url"] = "https://example.org/"
    bad = release("2.0.0")
    bad["assets"][0]["digest"] = ""
    items = [wrong, bad, release("3.0.0") | {"draft": True}, {"tag_name": "mac-v6.0.0"}]
    current = "0.19.116-preview.6"
    assert updates.latest(current, items)["sha256"] is None
    items += [release("0.19.116-preview.10"), release("0.19.116-preview.8")]
    assert updates.latest(current, items)["latest"] == "0.19.116-preview.10"
    assert updates.latest(current, items + [release("0.19.116")])["latest"] == "0.19.116"


def test_sync_saved_scope(monkeypatch):
    from mccad.sharing import network, service
    from mccad.windows_workbench import sync_saved

    requests = []
    account = {"state": "signed_out"}
    link = {"project": "panel", "state": "synced", "repo": "me/outpace-1234567890abcdef", "uid": 71}
    projects = [link, link | {"auto_sync": False}]
    monkeypatch.setattr(service, "listed", lambda: {"projects": projects})
    monkeypatch.setattr(network, "grotto_project", lambda req: account)

    def share(req):
        requests.append(req)
        return {"state": "received"}

    monkeypatch.setattr(service, "project_share", share)
    assert sync_saved() == []
    active = link | {"auto_sync": True}
    projects.extend([active, active | {"state": "conflict"}, active | {"uid": 139}])
    assert sync_saved() == []
    account.update(state="signed_in", id=71)
    assert sync_saved() == [{"project": "panel", "branch": "main", "state": "received"}]
    (req,) = requests
    assert (
        req.account_id == 71
        and req.repo == "me/outpace-1234567890abcdef"
        and req.confirm
        and req.action == "sync"
    )

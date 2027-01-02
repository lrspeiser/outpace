"""Build the Windows payload on macOS. Compile the WebView2 shell in Windows."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ASSETS = {
    "gh.zip": (
        "https://github.com/cli/cli/releases/download/v2.107.0/gh_2.107.0_windows_amd64.zip",
        "c3614688f33174151507c695fecdcf6cb66455106a6c6bcd765d6b1ef71c2135",
    ),
    "python.zip": (
        "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
        "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    ),
    "webview.zip": (
        "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3650.58/microsoft.web.webview2.1.0.3650.58.nupkg",
        "911a472128c82ac8baa0c486c23342cc9dd6e7dc50d754e676726642ca065c60",
    ),
    "three.tgz": (
        "https://registry.npmjs.org/three/-/three-0.180.0.tgz",
        "ad66d724565ee29a2467277fa84daa5ed0211d6b8d446e9ef29f6bae0cd14144",
    ),
}


def asset(folder, name):
    url, digest = ASSETS[name]
    path = folder / name
    if not path.is_file():
        subprocess.run(["curl", "-fsSL", url, "-o", path], check=True)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected download checksum for " + name)
    return path


def archive(src, dst):
    subprocess.run(
        ["tar", "-czf", dst, "-C", src, *sorted(f.name for f in src.iterdir())],
        env={**os.environ, "COPYFILE_DISABLE": "1"},
        check=True,
    )


def runtime(folder):
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp)
        python = out / "Python"
        with zipfile.ZipFile(asset(folder, "python.zip")) as z:
            z.extractall(python)
        (python / "python312._pth").write_text(
            "python312.zip\n.\n..\nLib/site-packages\nimport site\n"
        )
        pins = folder / "windows-requirements.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--no-dev",
                "--no-emit-project",
                "--frozen",
                "--no-header",
                "--no-annotate",
                "--extra",
                "motion",
                "--extra",
                "vision",
                "--extra",
                "fea",
                "--extra",
                "tracking",
                "--extra",
                "arena",
                "-o",
                pins,
            ],
            cwd=ROOT,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python-platform",
                "windows",
                "--python-version",
                "3.12",
                "--target",
                python / "Lib/site-packages",
                "--only-binary",
                ":all:",
                "--require-hashes",
                "-r",
                pins,
            ],
            check=True,
        )
        with zipfile.ZipFile(asset(folder, "webview.zip")) as z:
            for name in [
                "lib/net462/Microsoft.Web.WebView2.Core.dll",
                "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
                "runtimes/win-x64/native/WebView2Loader.dll",
            ]:
                (out / Path(name).name).write_bytes(z.read(name))
        archive(out, folder / "runtime.tar.gz")


def copy(src, dst):
    dst.parent.mkdir(exist_ok=True, parents=True)
    if src.is_dir():
        shutil.copytree(
            src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".*")
        )
    else:
        shutil.copyfile(src, dst)


def stage(folder, out):
    sys.path.insert(0, str(ROOT))
    from mccad.simulator_modules import MODULES, WINDOWS_PYMUNK

    for module in (WINDOWS_PYMUNK, MODULES["simpy"]):
        name = module.sha256 + ".whl"
        ASSETS[name] = (module.url, module.sha256)
        copy(asset(folder, name), out / "solver-wheels" / name)
    for name in [
        "mccad",
        "grotto_sdk",
        "contracts",
        "crates/model/src",
        "Cargo.lock",
        "uv.lock",
        "examples/gallery/catalog.json",
        "examples/block.json",
        "examples/sensor-fixture.mccad",
        "website/assets/daylight-kit.zip",
        "examples/sheet-fold-guard.zip",
        "examples/stand/studio.json",
    ]:
        copy(ROOT / name, out / name)
    for path in (ROOT / "examples/robot-trial/results").glob("*.zip"):
        copy(path, out / path.relative_to(ROOT))
    for name in [
        "project_transfer",
        "project_setup",
        "branch_merge",
        "sheet_fold_demo",
        "mechanical_gate",
        "formed_fixture",
        "viewer_review",
        "study_search",
        "thermal_bench",
    ]:
        copy(ROOT / "examples" / (name + ".py"), out / "examples" / (name + ".py"))
    copy(
        ROOT / "target/x86_64-pc-windows-gnu/release/mccad-model.exe",
        out / "target/release/mccad-model.exe",
    )
    with zipfile.ZipFile(asset(folder, "gh.zip")) as github:
        github.extract("bin/gh.exe", out)
        (out / "bin/gh-LICENSE").write_bytes(github.read("LICENSE"))
    copy(HERE / "fcntl.py", out / "Python/fcntl.py")
    copy(HERE / "sitecustomize.py", out / "Python/sitecustomize.py")
    portable = out / "Python/baseline/mujoco"
    copy(HERE / "motion.py", portable / "__init__.py")
    for dll in ("fields.dll", "libmujoco.dll"):
        copy(folder / "portable" / dll, portable / dll)
    copy(folder / "mujoco-4.1.0/LICENSE", portable / "LICENSE")
    for name in ["qualify.py", "check.py", "sources_check.py"]:
        copy(HERE / name, out / "desktop/windows" / name)
    copy(HERE / "update.pub", out / "windows-update.pub")
    copy(HERE / "Outpace-MCP.cmd", out / "Outpace-MCP.cmd")
    ui = out / "ui"
    for name in ["icon.ico", "index.html", "style.css", "app.js", "view.js", "guide.js", "workflows.js"]:
        copy(HERE / name, ui / name)
    for name in ["study.css", "study.js"]:
        copy(HERE.parent / "Simulation" / name, ui / name)
    studies = {
        p.stem: json.loads(p.read_bytes())
        for p in sorted((ROOT / "mccad/simulators/studies").glob("*.json"))
    }
    (ui / "models.js").write_text("const models = " + json.dumps(studies))
    (ui / "starter.js").write_text("const starter = " + (ROOT / "examples/block.json").read_text())
    with zipfile.ZipFile(asset(folder, "webview.zip")) as z:
        for name in ("LICENSE.txt", "NOTICE.txt"):
            (out / ("WebView2-" + name)).write_bytes(z.read(name))
    with tarfile.open(asset(folder, "three.tgz")) as z:
        for name in [
            "LICENSE",
            "build/three.module.min.js",
            "build/three.core.min.js",
            "examples/jsm/controls/OrbitControls.js",
            "examples/jsm/loaders/GLTFLoader.js",
            "examples/jsm/utils/BufferGeometryUtils.js",
        ]:
            target = ui / "three" / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(z.extractfile("package/" + name).read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--runtime", action="store_true")
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--version", default="0.19.116-preview.18")
    args = parser.parse_args()
    import re

    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-preview\.[0-9]+)?", args.version):
        parser.error("Use a numeric release version or numbered preview.")
    folder = args.folder.resolve()
    folder.mkdir(exist_ok=True, parents=True)
    if args.runtime:
        runtime(folder)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp)
        stage(folder, out)
        (out / "windows-version.txt").write_text(args.version, encoding="ascii")
        if not args.exe:
            copy(HERE / "Outpace.cs", out / "ui/Outpace.cs")
            copy(HERE / "build.cmd", out / "build.cmd")
            archive(out, folder / "source.tar.gz")
            return
        copy(args.exe, out / "Outpace.exe")
        archive(out, folder / "app.tar.gz")
    installer = folder / "Outpace-Setup-x64.exe"
    subprocess.run(
        [
            "makensis",
            "-V2",
            "-DOUTPUT=" + str(installer),
            "-DAPP=" + str(folder / "app.tar.gz"),
            "-DRUNTIME=" + str(folder / "runtime.tar.gz"),
            "-DVERSION=" + args.version,
            "setup.nsi",
        ],
        cwd=HERE,
        check=True,
    )
    with installer.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    installer.with_suffix(".sha256").write_text(digest + "  " + installer.name + "\n")
    print(installer, digest)


if __name__ == "__main__":
    main()

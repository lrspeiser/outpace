#!/bin/bash
# Open the public catalog and exercise native chat editing without sending model requests.
# Uses a throwaway signed copy and a fresh workspace. Never replaces the installed app.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:?Pass an Outpace.app built from this checkout}"
dest="${2:?Pass an unused output directory}"
mkdir "$dest"
dest=$(cd "$dest" && pwd)
copy="$dest/Check.app"
cp -cR "$app" "$copy"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier com.mccad.examples-qa' "$copy/Contents/Info.plist"
engine="$copy/Contents/Resources/Engine"
rsync -a --exclude '__pycache__' mccad/ "$engine/mccad/"
mkdir -p "$engine/examples/gallery" "$engine/examples/robot-trial/results" "$engine/website/assets"
cp examples/gallery/catalog.json "$engine/examples/gallery/"
cp examples/robot-trial/results/{first-design,stiffer-platform}.zip "$engine/examples/robot-trial/results/"
cp website/assets/daylight-kit.zip "$engine/website/assets/"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift; do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
exe="$copy/Contents/MacOS/McCAD"
swiftc -j 5 -swift-version 5 -parse-as-library "${sources[@]}" desktop/tests/ExampleGalleryCheck.swift "$dest/Entry.swift" -o "$exe"
codesign --force --sign - "$copy"
mkdir -p "$dest/workspace/desktop" "$dest/studio"
cd "$dest"
env -u PYTHONPATH -u OPENAI_API_KEY -u CODEX_API_KEY -u CARGO_TARGET_DIR \
    MCCAD_STUDIO_DIR="$dest/studio" MCCAD_OUT="$dest/workspace" "$exe" --verify-examples

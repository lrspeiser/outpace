#!/bin/bash
# Exercise a single ordinary chat turn in a disposable copy of a local Mac build.
set -euo pipefail
if [[ $# != 3 || ! -d "$1/Contents/Resources/Engine" || -e "$2" || -z "$3" ]]; then
    echo 'Usage: desktop/test-unattended.sh <local Outpace.app> <new directory> "<single prompt>"' >&2
    exit 2
fi
app=$(cd "$1" && pwd)
mkdir -m 700 "$2"
root=$(cd "$2" && pwd)
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
testApp="$root/Outpace.app"
cp -cR "$app" "$testApp"
rsync -a --exclude '__pycache__' mccad/ "$testApp/Contents/Resources/Engine/mccad/"
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$root/Entry.swift"
sources=()
for file in desktop/Sources/*.swift; do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -sdk "$(xcrun --sdk macosx --show-sdk-path)" -j 6 -swift-version 5 \
    -target arm64-apple-macos14.0 -parse-as-library desktop/tests/UnattendedChat.swift \
    "$root/Entry.swift" "${sources[@]}" -o "$testApp/Contents/MacOS/McCAD"
codesign --force --sign - --timestamp=none "$testApp"
codesign --verify --strict "$testApp"
mkdir -m 700 "$root/clean"
cd "$root/clean"
export MCCAD_OUT="$PWD/Workspace"
export MCCAD_WCP_DIR="$PWD/vendor"
export OUTPACE_COMPONENT_CACHE="$PWD/components"
# Preserve evidence from incomplete turns, including the original failure status.
status=0
"$testApp/Contents/MacOS/McCAD" --unattended "$3" | tee "$root/unattended.log" || status=$?
python3 "$repo/desktop/tests/unattended_report.py" "$MCCAD_OUT" > "$root/replay-report.json" || {
    report_status=$?
    if [[ $status == 0 ]]; then status=$report_status; fi
}
exit "$status"

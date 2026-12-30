#!/bin/bash
# Run in the project Python environment. Supply a fresh directory for snapshots.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dest=${1:?Supply a new output directory}
mkdir "$dest"
dest=$(cd "$dest" && pwd)
python examples/daylight/package.py "$dest"
OUTPACE_DIAGRAM_TEST_DIR="$dest" python -m pytest -q tests/test_sensor_diagram.py tests/test_interactive.py
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift; do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 4 -swift-version 5 -parse-as-library desktop/tests/SensorDiagramCheck.swift \
    "$dest/Entry.swift" "${sources[@]}" -o "$dest/test"
MCCAD_OUT="$dest/workspace" "$dest/test" "$dest"

#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
dest=$(mktemp -d)
trap 'rm -rf "$dest"' EXIT
sed 's/^@main enum Main/enum Main/' desktop/Sources/Main.swift > "$dest/Entry.swift"
sources=()
for file in desktop/Sources/*.swift; do
    [[ "$file" == desktop/Sources/Main.swift ]] || sources+=("$file")
done
swiftc -j 4 -swift-version 5 -parse-as-library "${sources[@]}" desktop/tests/PrinterAppsCheck.swift "$dest/Entry.swift" -o "$dest/check"
"$dest/check" "$@"

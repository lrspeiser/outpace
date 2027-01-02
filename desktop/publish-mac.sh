#!/bin/bash
# Run from a clean checkout on the signing Mac. Publishing is always explicit.
set -euo pipefail
umask 077
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH:/Applications/Outpace.app/Contents/Resources/Engine/bin"
export PYTHONDONTWRITEBYTECODE=1
stop() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# -eq 2 && ( $1 == --check || $1 == --publish ) ]] || stop 'Use --check VERSION or --publish VERSION.'
cd "$(dirname "$0")/.."
version=$(plutil -extract CFBundleShortVersionString raw desktop/Info.plist)
build=$(plutil -extract CFBundleVersion raw desktop/Info.plist)
[[ $version == "$2" && $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $build =~ ^[0-9]+$ ]] || stop 'Check the version and build before releasing.'
notes="$PWD/desktop/updates/$version.md"
[[ -s $notes ]] || stop "Missing release notes for $version."
[[ $(uname -m) == arm64 ]] || stop 'Use an Apple silicon signing Mac.'
identity=$(security find-identity -v -p codesigning | awk '/Developer ID Application: .*\(F25JD2C29Z\)/ && !found {print $2; found=1}')
[[ -n $identity ]] || stop 'This Mac has no usable Outpace Developer ID Application identity.'
export MCCAD_MAC_SIGN_ID="$identity"
for tool in gh git uv cargo xcrun; do command -v "$tool" >/dev/null || stop "Missing $tool."; done
repo=lrspeiser/outpace
case $(git remote get-url origin) in
    "https://github.com/$repo"|"https://github.com/$repo.git"|"git@github.com:$repo.git") ;;
    *) stop 'Check the GitHub repository.' ;;
esac
source_sha=$(git rev-parse HEAD)
check_main() {
    [[ -z $(git status --porcelain) ]] || stop 'Use a clean checkout.'
    [[ $(git ls-remote origin refs/heads/main | cut -f1) == "$source_sha" ]] || stop 'Main has moved. Review the new source before releasing.'
}
check_main
git var GIT_AUTHOR_IDENT >/dev/null
case $(gh repo view "$repo" --json viewerPermission --jq .viewerPermission) in
    ADMIN|MAINTAIN|WRITE) ;;
    *) stop 'Sign in to GitHub CLI with release access.' ;;
esac
publisher="$HOME/Library/Application Support/Outpace Publisher"
[[ -s "$publisher/project.json" ]] || stop 'Link outpace-cad as described in docs/mac-app.md.'
work="$publisher/releases/$version-$source_sha"
mkdir -p "$work"
printf 'Outpace %s (%s) at %s\nRelease files in %s\n' "$version" "$build" "$source_sha" "$work"
bash desktop/notarize-mac.sh --check
sparkle=$(bash desktop/sparkle-release.sh)
[[ $("$sparkle/bin/generate_keys" --account com.mccad.desktop -p) == "$(plutil -extract SUPublicEDKey raw desktop/Info.plist)" ]] || stop 'The Sparkle key does not match the app.'
if [[ -z ${GROTTO_LINK_DIR:-} ]]; then
    export GROTTO_LINK_DIR="$work/grotto-link"
    mkdir -p "$GROTTO_LINK_DIR"
    for file in grotto-link-darwin-arm64.gz NOTICE.txt; do
        gh api -H 'Accept: application/vnd.github.raw+json' "repos/lrspeiser/grotto/contents/releases/link/0.3.5/$file" > "$GROTTO_LINK_DIR/$file"
    done
fi
[[ -s "$GROTTO_LINK_DIR/NOTICE.txt" ]] || stop 'Missing Grotto license notice.'
expected=$(awk '/^verify .*grotto-link-darwin-arm64.gz/ {print $NF}' desktop/install-sharing.sh)
[[ -n "$expected" && $(shasum -a 256 "$GROTTO_LINK_DIR/grotto-link-darwin-arm64.gz" | cut -f1 -d' ') == "$expected" ]] || stop 'Grotto helper verification failed.'
python=(uv run --no-project --python 3.12 python)
"${python[@]}" - <<'PY'
from desktop import mac_release
print("Production site", mac_release.inspect(mac_release.ROOT, mac_release.SITE))
PY
if [[ $1 == --check ]]; then
    printf 'Release prerequisites passed. Nothing published.\n'
    exit 0
fi
existing=$(git ls-remote origin "refs/tags/mac-v$version" | cut -f1)
[[ -z $existing || $existing == "$source_sha" ]] || stop 'Version already tagged at another revision.'
app="$work/Outpace.app"
if [[ ! -d $app ]]; then
    [[ -z $existing ]] || stop 'Resume with the original signed build.'
    bash desktop/build-mac.sh "$app"
fi
codesign --verify --deep --strict "$app"
check_main
args=("$work/distribution" --source "$source_sha" --notes "$notes" --publish)
if [[ ! -f "$work/distribution/Outpace.zip" || ! -f "$work/distribution/Outpace.zip.sha256" ]]; then
    args+=(--app "$app")
fi
"${python[@]}" desktop/mac_release.py "${args[@]}"

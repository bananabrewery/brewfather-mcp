#!/usr/bin/env bash
# Publish only missing assets. A retry must never replace a downloaded wheel.
set -euo pipefail

tag=${1:?Provide a version tag}
version=${tag#v}
repo=${GITHUB_REPOSITORY:?Run in the release workflow}
if ! gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then
  gh release create "$tag" --repo "$repo" --draft --verify-tag --generate-notes \
    --title "Brewfather MCP $tag · Banana Brewery edition" \
    --notes "For Docker, download docker-compose.yaml and env.example into a new directory. Copy env.example to .env and configure your API credentials. See the [setup guide](https://github.com/$repo/blob/$tag/README.md#docker-compose)."
fi
details=$(gh release view "$tag" --repo "$repo" --json isDraft,isPrerelease,assets)
jq -e '.isPrerelease == false' <<< "$details" >/dev/null
exists() {
  jq -e --arg name "$1" 'any(.assets[]; .name == $name)' <<< "$details" >/dev/null
}

files=("brewfather_mcp-$version-py3-none-any.whl" "brewfather_mcp-$version.tar.gz" docker-compose.yaml env.example)
for name in "${files[@]}" SHA256SUMS; do
  if exists "$name"; then
    gh release download "$tag" --repo "$repo" --pattern "$name" --dir dist --clobber
  fi
done
python3 scripts/release.py checksums "$tag"
files+=(SHA256SUMS)
if [[ -f dist/SHA256SUMS.docker ]]; then
  files+=(SHA256SUMS.docker)
fi
for name in "${files[@]}"; do
  test -s "dist/$name"
  if ! exists "$name"; then
    if [[ "$name" == env.example ]]; then
      gh release upload "$tag" --repo "$repo" "dist/$name#.env.example"
    else
      gh release upload "$tag" --repo "$repo" "dist/$name"
    fi
  fi
done
if jq -e '.isDraft' <<< "$details" >/dev/null; then
  gh release edit "$tag" --repo "$repo" --draft=false
fi

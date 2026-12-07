#!/usr/bin/env bash
# Local macOS build and remote Windows preview. Compatible with macOS Bash 3.2.
set -euo pipefail
cd "$(dirname "$0")"
desktop=frontend/ocean-desktop
workflow=desktop-windows-preview.yml
usage() {
  cat <<'HELP'
./package.sh                  Build the macOS DMG from this checkout
./package.sh dmg --ui-only    Rebuild the UI with the previously built Python and backend
./package.sh exe              Build the pushed commit on GitHub Windows and download the preview
./package.sh all              Build both from the same pushed commit
Installers and SHA-256 checksums are saved in ./dist/. No commit, push or release is made.
HELP
}
fail() { echo "OceanX: $*" >&2; exit 1; }
target=${1:-dmg}
case "$target" in
  -h|--help) usage; exit 0 ;;
  dmg|exe|all) ;;
  *) usage >&2; exit 2 ;;
esac
if (( $# > 1 )) && [[ $# != 2 || $target != dmg || $2 != --ui-only ]]; then
  usage >&2; exit 2
fi

build_mac() {
  [[ $(uname -s) == Darwin ]] || fail 'DMG builds require macOS.'
  # Finder and login shells may have a different Node than the oceanx environment.
  for bin in "$HOME/miniconda3/envs/oceanx/bin" "$HOME/miniforge3/envs/oceanx/bin" "$HOME/anaconda3/envs/oceanx/bin"; do
    if [[ $(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || true) == 24 ]]; then break; fi
    if [[ -x "$bin/node" && -x "$bin/npm" ]]; then export PATH="$bin:$PATH"; fi
  done
  [[ $(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || true) == 24 ]] ||
    fail 'Activate the oceanx environment or install Node.js 24.'
  command -v npm >/dev/null || fail 'npm is required.'
  unset PYTHONHOME PYTHONPATH
  if [[ $1 == --ui-only ]]; then
    export OCEAN_PYTHON="$PWD/$desktop/sidecar/python/bin/python3.11"
    [[ -x $OCEAN_PYTHON && -x $desktop/sidecar/ocean-backend/ocean-backend ]] ||
      fail 'Run ./package.sh dmg once to build Python and the backend.'
    [[ -x $desktop/node_modules/.bin/vite ]] || npm --prefix "$desktop" ci
    npm --prefix "$desktop" run package:release:mac
  else
    export OCEAN_PYTHON="$PWD/.build-env/bin/python"
    if [[ ! -x $OCEAN_PYTHON ]]; then
      if command -v uv >/dev/null; then
        uv venv --python 3.11 .build-env
      elif command -v python3.11 >/dev/null; then
        python3.11 -m venv .build-env
      else
        fail 'Install uv or activate the oceanx Python 3.11 environment.'
      fi
    fi
    "$OCEAN_PYTHON" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' ||
      fail 'The .build-env interpreter must be Python 3.11.'
    export PATH="$PWD/.build-env/bin:$PATH"
    command -v uv >/dev/null || "$OCEAN_PYTHON" -m pip install uv
    uv pip install --python "$OCEAN_PYTHON" '.[ocean-runtime,desktop-build]'
    npm --prefix "$desktop" ci
    npm --prefix "$desktop" run installer:mac
  fi
  local version arch image
  version=$(node -p "require('./$desktop/package.json').version")
  arch=$(node -p 'process.arch')
  image="OceanX-$version.dmg"
  if [[ $arch == arm64 ]]; then image="OceanX-$version-arm64.dmg"; fi
  hdiutil verify "$desktop/dist/$image" >/dev/null
  cp -p "$desktop/dist/$image" "$stage/$image"
  save_installer "$image"
}

save_installer() {
  (cd "$stage" && shasum -a 256 "$1" > "$1.sha256")
  mv -f "$stage/$1" "$stage/$1.sha256" dist/
  echo "Ready: $PWD/dist/$1"
}

start_windows() {
  local changes
  changes=$(git status --porcelain)
  [[ -z $changes ]] || fail 'Windows builds use GitHub. Commit and push your changes first.'
  branch=$(git symbolic-ref --short HEAD) || fail 'Check out the pushed branch first.'
  sha=$(git rev-parse HEAD)
  command -v gh >/dev/null || fail 'Install GitHub CLI and run gh auth login.'
  repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
  [[ $(gh api "repos/$repo/commits/$branch" --jq .sha) == "$sha" ]] ||
    fail "GitHub $repo/$branch and the local commit differ. Sync them before building."
  local token attempt
  token="oceanx-$(date +%s)-$$"
  gh workflow run "$workflow" -R "$repo" --ref "$branch" -f "build_id=$token"
  for attempt in {1..30}; do
    run_id=$(gh run list -R "$repo" --workflow "$workflow" --branch "$branch" \
      --json databaseId,displayTitle,headSha --jq ".[] | select(.displayTitle == \"$token\" and .headSha == \"$sha\") | .databaseId")
    if [[ $run_id =~ ^[0-9]+$ ]]; then
      echo "Windows preview: https://github.com/$repo/actions/runs/$run_id"
      return
    fi
    sleep 3
  done
  fail "Could not identify $token at $sha. Check GitHub Actions."
}

finish_windows() {
  gh run watch "$run_id" -R "$repo" --exit-status --interval 15
  gh run download "$run_id" -R "$repo" -n OceanX-Windows-x64-preview -D "$stage"
  local files=("$stage"/*.exe)
  [[ ${#files[@]} == 1 && -f ${files[0]} ]] || fail 'Expected one Windows installer.'
  local name=${files[0]##*/}
  [[ $(cd "$stage" && shasum -a 256 "$name") == "$(tr -d '\r' < "$stage/SHA256SUMS.txt")" ]] ||
    fail 'Windows checksum mismatch.'
  save_installer "$name"
  echo 'Windows preview only. Scientific code execution is disabled.'
}

mkdir -p dist
stage=$(mktemp -d "$PWD/dist/.package.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
if [[ $target != dmg ]]; then start_windows; fi
if [[ $target != exe ]]; then build_mac "${2:-}"; fi
if [[ $target != dmg ]]; then finish_windows; fi

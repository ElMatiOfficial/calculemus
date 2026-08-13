#!/usr/bin/env bash
# Build the verifier: elan -> Lean -> a Lake project with Mathlib.
#
# The workspace is created OUTSIDE this repository on purpose. A built Mathlib
# is several gigabytes of .olean files, and repos often live in a synced folder
# (OneDrive, Dropbox, iCloud) that would try to replicate every one of them.
set -euo pipefail

WORKSPACE="${CALCULEMUS_WORKSPACE:-${XDG_DATA_HOME:-$HOME/.local/share}/calculemus/workspace}"
PARENT="$(dirname "$WORKSPACE")"
NAME="$(basename "$WORKSPACE")"

echo "Workspace: $WORKSPACE"

if ! command -v elan >/dev/null 2>&1; then
  echo "==> Installing elan (the Lean version manager)"
  curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y
  # shellcheck disable=SC1090
  source "${ELAN_HOME:-$HOME/.elan}/env"
fi

if ! command -v lake >/dev/null 2>&1; then
  echo "elan is installed but 'lake' is not on PATH."
  echo "Open a new shell, or: source \"\${ELAN_HOME:-\$HOME/.elan}/env\""
  exit 1
fi

if [ -d "$WORKSPACE" ]; then
  echo "==> Workspace already exists, skipping creation"
else
  echo "==> Creating a Lake project with Mathlib"
  mkdir -p "$PARENT"
  cd "$PARENT"
  # The `math` template wires up the Mathlib dependency and pins a matching
  # toolchain. Prefer Mathlib's LTS channel; fall back if that spec is not
  # recognised by the installed elan.
  lake "+leanprover-community/mathlib4:lts" new "$NAME" math \
    || { echo "==> LTS channel unavailable, using the default toolchain"; lake new "$NAME" math; }
fi

cd "$WORKSPACE"

echo "==> Downloading prebuilt Mathlib (this is the multi-gigabyte step)"
lake exe cache get

echo "==> Building"
lake build

echo
echo "==> Done. Checking:"
if command -v calculemus >/dev/null 2>&1; then
  CALCULEMUS_WORKSPACE="$WORKSPACE" calculemus doctor
else
  echo "calculemus is not installed; run 'pip install -e .' then 'calculemus doctor'"
fi

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
YOINK="${YOINK:-yoink}"
RECIPE_BASE_URL="https://raw.githubusercontent.com/slick-os/slick-packages/main/packages"

ARGS=(
  --out-dir "$ROOT_DIR/out/pkgs"
  --repo "$ROOT_DIR/repo.json"
  repo-gen
  --packages-dir "$ROOT_DIR/packages"
  --recipe-base-url "$RECIPE_BASE_URL"
)

if [[ -n "${BINARY_BASE_URL:-}" ]]; then
  ARGS+=(--binary-base-url "$BINARY_BASE_URL")
fi

exec "$YOINK" "${ARGS[@]}"

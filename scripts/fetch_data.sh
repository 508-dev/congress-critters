#!/usr/bin/env bash
# Downloads processed/ (the small app-data subset, not the full raw dump) from
# object storage and extracts it into the repo root. Used for local dev setup
# and mirrors what the Dockerfile does at build time.
#
# Usage: DATA_URL=https://.../processed-app.tar.gz ./scripts/fetch_data.sh
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ -f .env ] && { set -a; source .env; set +a; }

: "${DATA_URL:?Set DATA_URL to the processed-app.tar.gz URL (see readme.md 'Data' section)}"

echo "Fetching data from $DATA_URL ..."
curl -fsSL "$DATA_URL" | tar -xz

echo "Done. processed/ now contains:"
find processed -maxdepth 1 -mindepth 1 -exec basename {} \;

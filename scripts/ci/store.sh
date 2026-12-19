#!/usr/bin/env bash
# Keep the DuckDB store between CI runs as a release asset: `store.sh restore|save`.
#
# Why not actions/cache: GitHub drops cache entries that go unused for a week, so a
# pause in the schedule silently lost all collected history.
# Needs GH_TOKEN and GH_REPO, and `contents: write` to save.
set -euo pipefail

TAG="${LOGJAM_STORE_TAG:-data-store}"
DB="${LOGJAM_DB_PATH:-data/logjam.duckdb}"
# Stored compressed: the file is over 4 GB and a release asset is limited to 2 GB.
PACKED="$DB.zst"

# A failed API call stops the job here, so an outage can't be mistaken for "no
# store yet" and end with history overwritten by an empty database.
found=$(gh release list --limit 100 --json tagName --jq "[.[] | select(.tagName == \"$TAG\")] | length")

case "${1:-}" in
  restore)
    if [ "$found" = "0" ]; then
      echo "No saved store yet: the refresh will backfill."
    else
      gh release download "$TAG" --pattern "$(basename "$PACKED")" --dir "$(dirname "$PACKED")" --clobber
      zstd -d -f --rm "$PACKED" -o "$DB"
    fi
    ;;
  save)
    if [ "$found" = "0" ]; then
      gh release create "$TAG" --latest=false --title "Data store" \
        --notes "DuckDB state file kept between scheduled runs. Updated automatically."
    fi
    zstd -3 -T0 -f "$DB" -o "$PACKED"
    gh release upload "$TAG" "$PACKED" --clobber
    ;;
  *)
    echo "usage: $0 restore|save" >&2
    exit 2
    ;;
esac

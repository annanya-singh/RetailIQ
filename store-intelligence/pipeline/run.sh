#!/usr/bin/env bash
# run.sh — One command to process all clips and emit events
# Usage:
#   ./pipeline/run.sh                              # uses default paths
#   ./pipeline/run.sh /path/to/clips /path/to/output.jsonl

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
CLIPS_DIR="${1:-${PROJECT_DIR}/../CCTV Footage}"
OUTPUT="${2:-${PROJECT_DIR}/data/events/events.jsonl}"
LAYOUT="${PROJECT_DIR}/data/store_layout.json"

echo "=== Store Intelligence Pipeline ==="
echo "Input:  ${CLIPS_DIR}"
echo "Output: ${OUTPUT}"
echo "Layout: ${LAYOUT}"
echo ""

# Run via Docker
docker compose --project-directory "${PROJECT_DIR}" \
    --profile run-pipeline \
    run --rm pipeline \
    --input /app/clips \
    --output /app/data/events/events.jsonl \
    --fps 3

echo ""
echo "Done. Events written to ${OUTPUT}"
echo "Total events: $(wc -l < "${OUTPUT}")"

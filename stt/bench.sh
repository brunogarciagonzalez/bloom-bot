#!/usr/bin/env bash
# Quick latency benchmark for the stt service.
# Assumes a WAV file path as $1 and an optional URL as $2 (default: http://127.0.0.1:8000/).
# Runs 5 POSTs back-to-back and prints wall-clock time per request + the transcript.

set -euo pipefail

WAV="${1:-/tmp/test_sample.wav}"
URL="${2:-http://127.0.0.1:8000/}"
N="${N:-5}"

if [[ ! -f "$WAV" ]]; then
    echo "WAV not found: $WAV" >&2
    exit 1
fi

DURATION_S=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$WAV" 2>/dev/null || echo "?")
echo "Bench: $WAV (~${DURATION_S}s) -> $URL  ($N runs)"
echo

for i in $(seq 1 "$N"); do
    START=$(python3 -c 'import time; print(time.monotonic())')
    BODY=$(curl -fsS -X POST --data-binary "@$WAV" \
        -H "Content-Type: application/octet-stream" "$URL")
    END=$(python3 -c 'import time; print(time.monotonic())')
    ELAPSED=$(python3 -c "print(f'{($END)-($START):.3f}')")
    printf 'run %d: %5ss   "%s"\n' "$i" "$ELAPSED" "$BODY"
done

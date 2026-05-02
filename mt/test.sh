#!/bin/sh
# Smoke test for the mt/ service. Curls /health then /translate for each
# launch language. Exits non-zero on any unexpected response.
#
# Usage:
#   mt/test.sh                  # tests against http://localhost:8080
#   MT_URL=... mt/test.sh       # override base URL

set -eu

URL="${MT_URL:-http://localhost:8080}"

echo "=== /health ==="
curl -fsS "${URL}/health" | python3 -m json.tool

echo
echo "=== /translate -> Spanish ==="
curl -fsS -X POST "${URL}/translate" \
     -H "Content-Type: application/json" \
     -d '{"text": "Hello, how are you?", "target": "spa_Latn"}' \
     | python3 -m json.tool

echo
echo "=== /translate -> Sorani Kurdish ==="
curl -fsS -X POST "${URL}/translate" \
     -H "Content-Type: application/json" \
     -d '{"text": "Hello, how are you?", "target": "ckb_Arab"}' \
     | python3 -m json.tool

echo
echo "=== /translate -> Kurmanji Kurdish ==="
curl -fsS -X POST "${URL}/translate" \
     -H "Content-Type: application/json" \
     -d '{"text": "Hello, how are you?", "target": "kmr_Latn"}' \
     | python3 -m json.tool

echo
echo "All checks passed."

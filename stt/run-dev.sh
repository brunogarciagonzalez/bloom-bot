#!/usr/bin/env bash
# Run the native stt binary against the local whisper model. For dev
# only — the bot in docker-compose.dev.yml reaches it via
# host.docker.internal:8000.
#
# Usage:
#   ./stt/run-dev.sh

set -euo pipefail

# Resolve repo root from this script's location, so it works no matter
# what cwd you launch from.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

BIN="$REPO_ROOT/stt/target/release/stt"
MODEL="$REPO_ROOT/.venv/whisper-models/ggml-large-v3-turbo.bin"

if [[ ! -x "$BIN" ]]; then
    echo "stt binary missing or not executable: $BIN" >&2
    echo "Build it first:  (cd $REPO_ROOT/stt && cargo build --release)" >&2
    exit 1
fi

if [[ ! -f "$MODEL" ]]; then
    echo "whisper model missing: $MODEL" >&2
    echo "Download it: see documentations/11-handoff.md §6.6" >&2
    exit 1
fi

export MODEL_PATH="$MODEL"
export RUST_LOG="${RUST_LOG:-info}"

echo "stt: binary  = $BIN"
echo "stt: model   = $MODEL"
echo "stt: listen  = http://0.0.0.0:8000"
echo

exec "$BIN"

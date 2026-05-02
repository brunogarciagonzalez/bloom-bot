"""
Phase 1.4 — End-to-end vertical slice (host-only).

Takes a finalized utterance WAV and runs the post-receive pipeline:
    WAV → whisper-cli (English) → NLLB-200 (target language)

Times each stage and reports total wall-clock from "WAV ready" to
"translation string ready". This is the measurement that anchors the
3-second latency budget in documentations/04 §7.

Discord-side latency (DAVE decode + py-cord buffering + silence
detection) is measured separately by Phase 1.1's smoke_dave.py and
is additive on top of these numbers.

Usage:
    .venv/bin/python scripts/vertical_slice.py
        [--wav /tmp/test_sample.wav]
        [--target sorani|kurmanji|spanish]
        [--mt-model 600M|1.3B]
        [--whisper-model .venv/whisper-models/ggml-large-v3-turbo.bin]

Pass criterion (per documentations/09 Phase 1.4):
    Total wall-clock <= 3 s for a typical (~3-5 s) utterance.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

TARGETS: dict[str, str] = {
    "sorani":   "ckb_Arab",
    "kurmanji": "kmr_Latn",
    "spanish":  "spa_Latn",
}

MODEL_IDS: dict[str, str] = {
    "600M": "facebook/nllb-200-distilled-600M",
    "1.3B": "facebook/nllb-200-distilled-1.3B",
}


def run_whisper(wav: Path, whisper_model: Path) -> tuple[str, float]:
    """Returns (transcript, wall_clock_seconds). Uses whisper-cli."""
    if not shutil.which("whisper-cli"):
        sys.exit("whisper-cli not found on PATH (`brew install whisper-cpp`)")
    if not whisper_model.exists():
        sys.exit(f"whisper model not found: {whisper_model}")

    t0 = time.monotonic()
    proc = subprocess.run(
        [
            "whisper-cli",
            "-m", str(whisper_model),
            "-f", str(wav),
            "-nt",          # no timestamps; just text
            "-l", "en",     # force English
            "--output-txt", # write txt sidecar
            "-of", str(wav.with_suffix("")),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    elapsed = time.monotonic() - t0
    txt_path = wav.with_suffix(".txt")
    transcript = txt_path.read_text(encoding="utf-8").strip() if txt_path.exists() else ""
    if not transcript:
        # Fall back: extract "PASS:" line or text from stdout.
        transcript = "\n".join(
            line.strip() for line in proc.stdout.splitlines()
            if line.strip() and not line.startswith("[") and not line.startswith("whisper")
        )
    return transcript, elapsed


def run_nllb(text: str, target: str, mt_model_label: str) -> tuple[str, float, float]:
    """Returns (translation, load_time, infer_time)."""
    print(f"[mt] loading {mt_model_label} ...", flush=True)
    t0 = time.monotonic()
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    import torch

    model_id = MODEL_IDS[mt_model_label]
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForSeq2SeqLM.from_pretrained(model_id)
    model.eval()
    load_s = time.monotonic() - t0

    tokenizer.src_lang = "eng_Latn"
    target_token_id = tokenizer.convert_tokens_to_ids(TARGETS[target])

    t0 = time.monotonic()
    inputs = tokenizer(text, return_tensors="pt")
    with torch.no_grad():
        out = model.generate(
            **inputs,
            forced_bos_token_id=target_token_id,
            max_new_tokens=128,
            num_beams=4,
        )
    translation = tokenizer.batch_decode(out, skip_special_tokens=True)[0]
    infer_s = time.monotonic() - t0
    return translation, load_s, infer_s


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wav", default="/tmp/test_sample.wav", type=Path)
    parser.add_argument("--target", default="sorani", choices=list(TARGETS))
    parser.add_argument("--mt-model", default="600M", choices=list(MODEL_IDS))
    parser.add_argument(
        "--whisper-model",
        default=".venv/whisper-models/ggml-large-v3-turbo.bin",
        type=Path,
    )
    args = parser.parse_args()

    print(f"[input] {args.wav}")
    print(f"[target] {args.target} ({TARGETS[args.target]})")
    print(f"[whisper] {args.whisper_model}")
    print(f"[mt-model] {args.mt_model}\n")

    pipeline_t0 = time.monotonic()

    # --- Stage 1: STT ---
    transcript, stt_s = run_whisper(args.wav, args.whisper_model)
    print(f"[stt] {stt_s*1000:.0f} ms")
    print(f"[stt] -> {transcript!r}\n")

    # --- Stage 2: MT ---
    # Note: load time is excluded from the production-relevant metric since
    # the production MT service keeps the model warm.
    translation, mt_load_s, mt_infer_s = run_nllb(
        transcript, args.target, args.mt_model
    )
    print(f"[mt-load]  {mt_load_s*1000:.0f} ms (cold; production loads once at startup)")
    print(f"[mt-infer] {mt_infer_s*1000:.0f} ms")
    print(f"[mt] -> {translation!r}\n")

    pipeline_total_s = time.monotonic() - pipeline_t0
    pipeline_warm_s = stt_s + mt_infer_s

    print("=" * 60)
    print(f"Pipeline TOTAL (cold load):  {pipeline_total_s*1000:>6.0f} ms")
    print(f"Pipeline WARM  (production): {pipeline_warm_s*1000:>6.0f} ms  "
          f"= STT({stt_s*1000:.0f}) + MT({mt_infer_s*1000:.0f})")
    print("=" * 60)
    if pipeline_warm_s <= 3.0:
        print("PASS: warm pipeline within 3 s budget.")
    else:
        print(f"FAIL: warm pipeline exceeds 3 s budget by {(pipeline_warm_s-3)*1000:.0f} ms.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

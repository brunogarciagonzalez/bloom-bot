"""
Phase 1.2 — NLLB-200 quality spot-check.

Translates 20 representative English sentences into Sorani Kurdish,
Kurmanji Kurdish, and Spanish using two NLLB-200 distilled variants
(600M and 1.3B). Outputs a CSV for side-by-side reviewer rating.

Usage:
    .venv/bin/python mt/scratch/spot_check.py
        [--out mt/scratch/output/spot_check.csv]
        [--models 600M,1.3B]

First run downloads ~7 GB of model weights to ~/.cache/huggingface.
Subsequent runs use the cache. Models are loaded sequentially to fit
in <8 GB RAM (one at a time).

Pass criterion (per documentations/09 Phase 1.2):
    >=80% of Kurdish translations rated correct/understandable
    by a native-speaking reviewer. If the 600M variant fails but
    1.3B passes, the production deploy upgrades to the 1.3B box
    (16 GB RAM, +EUR12/mo).
"""

from __future__ import annotations

import argparse
import csv
import gc
import sys
import time
from pathlib import Path

# 20 representative English sentences spanning casual chat, religious
# phrasing, technical terms, proper nouns, numbers, and modal forms.
SENTENCES: list[str] = [
    "Hello, how are you?",
    "Where are you from?",
    "I'm going to the store.",
    "The meeting starts at 3 PM.",
    "Did you finish your homework?",
    "May God grant us peace.",
    "Please install Docker on your laptop.",
    "The bot translates English speech in real time.",
    "Bruno is from California.",
    "I think it's going to rain tomorrow.",
    "Can you send me the file?",
    "The server has 16 gigabytes of memory.",
    "Two plus two equals four.",
    "Welcome back, friend.",
    "We're meeting Sarah at the cafe.",
    "The function returns null when the input is empty.",
    "Inshallah, we will succeed.",
    "Could you repeat that more slowly?",
    "The price went up by ten percent.",
    "Good night, sleep well.",
]

TARGETS: dict[str, str] = {
    "sorani":   "ckb_Arab",
    "kurmanji": "kmr_Latn",
    "spanish":  "spa_Latn",
}

MODEL_IDS: dict[str, str] = {
    "600M": "facebook/nllb-200-distilled-600M",
    "1.3B": "facebook/nllb-200-distilled-1.3B",
}


def translate_with(model_label: str, model_id: str) -> dict[str, list[str]]:
    """Load a model, translate every sentence into every target, free, return."""
    print(f"\n[{model_label}] Loading {model_id} ...", flush=True)
    t0 = time.monotonic()
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    import torch

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForSeq2SeqLM.from_pretrained(model_id)
    model.eval()
    load_s = time.monotonic() - t0
    print(f"[{model_label}] Loaded in {load_s:.1f}s", flush=True)

    results: dict[str, list[str]] = {label: [] for label in TARGETS}
    tokenizer.src_lang = "eng_Latn"

    for label, flores_code in TARGETS.items():
        target_token_id = tokenizer.convert_tokens_to_ids(flores_code)
        print(f"[{model_label}] -> {label} ({flores_code})", flush=True)
        t0 = time.monotonic()
        for i, sentence in enumerate(SENTENCES, 1):
            inputs = tokenizer(sentence, return_tensors="pt")
            with torch.no_grad():
                out = model.generate(
                    **inputs,
                    forced_bos_token_id=target_token_id,
                    max_new_tokens=128,
                    num_beams=4,
                )
            text = tokenizer.batch_decode(out, skip_special_tokens=True)[0]
            results[label].append(text)
            print(f"  [{i:2d}/{len(SENTENCES)}] {text}", flush=True)
        elapsed = time.monotonic() - t0
        per = elapsed / len(SENTENCES)
        print(f"[{model_label}/{label}] {elapsed:.1f}s total, {per*1000:.0f}ms/sentence",
              flush=True)

    # Free the model before loading the next one
    del model
    del tokenizer
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default="mt/scratch/output/spot_check.csv",
        help="Output CSV path (relative to repo root).",
    )
    parser.add_argument(
        "--models",
        default="600M,1.3B",
        help="Comma-separated model labels: 600M, 1.3B. Default: both.",
    )
    args = parser.parse_args()

    labels = [m.strip() for m in args.models.split(",") if m.strip()]
    for label in labels:
        if label not in MODEL_IDS:
            print(f"Unknown model label: {label}. Valid: {list(MODEL_IDS)}",
                  file=sys.stderr)
            return 2

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # results: { model_label -> { target_label -> [translations] } }
    all_results: dict[str, dict[str, list[str]]] = {}
    total_t0 = time.monotonic()
    for label in labels:
        all_results[label] = translate_with(label, MODEL_IDS[label])

    # Write a wide CSV: english + (target * model) columns
    header = ["id", "english"]
    for target in TARGETS:
        for label in labels:
            header.append(f"{target}_{label}")

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for i, sentence in enumerate(SENTENCES, 1):
            row = [i, sentence]
            for target in TARGETS:
                for label in labels:
                    row.append(all_results[label][target][i - 1])
            writer.writerow(row)

    total_s = time.monotonic() - total_t0
    print(f"\nWrote {out_path} ({len(SENTENCES)} rows × {len(header)} cols)")
    print(f"Total wall-clock: {total_s:.1f}s")
    print(f"\nNext step: have a Sorani-speaking reviewer rate each cell")
    print(f"in the *_sorani_* columns as 'correct' / 'understandable' / 'wrong'.")
    print(f"Same for Kurmanji if a Kurmanji-speaking reviewer is available.")
    print(f"Spanish is a baseline sanity check.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

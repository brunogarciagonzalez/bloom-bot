"""
Download an NLLB-200 distilled checkpoint from HuggingFace and convert
it to ctranslate2 format with int8 quantization.

The output goes to mt/model/. Idempotent: skips conversion if the
target dir already contains a model.bin.

Usage (locally):
    .venv/bin/python mt/convert.py
        [--model-id facebook/nllb-200-distilled-600M]
        [--output mt/model]
        [--quantization int8]

Used inside mt/Dockerfile at build time so the image ships with the
converted model baked in (no runtime download).

Env vars (override CLI defaults):
    MT_MODEL_ID    HuggingFace model id; default facebook/nllb-200-distilled-600M
    MT_MODEL_DIR   ctranslate2 output dir;  default mt/model
    MT_QUANT       Quantization;            default int8
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model-id",
        # Default bumped 600M -> 1.3B (~2x VRAM/disk, noticeably better
        # translation quality especially on shorter idiomatic input).
        # Override via --model-id or MT_MODEL_ID env if you want the
        # smaller variant; the 600M version is preserved at
        # mt/model-600M/ on dev boxes that already had it converted.
        default=os.environ.get("MT_MODEL_ID", "facebook/nllb-200-distilled-1.3B"),
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("MT_MODEL_DIR", "mt/model"),
        type=Path,
    )
    parser.add_argument(
        "--quantization",
        default=os.environ.get("MT_QUANT", "int8"),
        choices=["int8", "int8_float16", "int8_float32", "int16", "float16", "float32"],
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-convert even if the output dir already contains model.bin.",
    )
    args = parser.parse_args()

    out: Path = args.output

    if (out / "model.bin").exists() and not args.force:
        print(f"[convert] {out}/model.bin already exists; skipping (use --force to override)")
        return 0

    if out.exists():
        print(f"[convert] cleaning {out}")
        shutil.rmtree(out)

    out.parent.mkdir(parents=True, exist_ok=True)

    print(f"[convert] model_id={args.model_id}")
    print(f"[convert] output={out}")
    print(f"[convert] quantization={args.quantization}")

    t0 = time.monotonic()
    # Import lazily so the script is importable for --help without installing
    # the heavy converter dependency tree.
    from ctranslate2.converters import TransformersConverter

    converter = TransformersConverter(
        args.model_id,
        copy_files=["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model"],
        load_as_float16=False,
    )
    converter.convert(str(out), quantization=args.quantization, force=True)
    elapsed = time.monotonic() - t0

    print(f"[convert] done in {elapsed:.0f}s")
    print(f"[convert] output: {out}")
    for f in sorted(out.iterdir()):
        size = f.stat().st_size
        print(f"  {f.name}  {size/1_000_000:.1f} MB" if size > 1_000_000 else f"  {f.name}  {size:,} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())

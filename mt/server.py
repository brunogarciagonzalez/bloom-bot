"""
mt/ — NLLB-200 translation service.

FastAPI HTTP wrapper around a ctranslate2.Translator running an NLLB
distilled model. The bot calls this with English transcripts and a
target FLORES-200 language code; gets back the translated text.

Endpoints
---------

GET  /health
    {
      "ok": true,
      "model": "facebook/nllb-200-distilled-600M",
      "quantization": "int8",
      "warm": true,
      "uptime_s": 12.4
    }

    `warm` is False until the model is loaded into memory. The bot's
    startup gate should poll until `warm: true` before announcing
    ready.

POST /translate
    body:     {"text": "Hello, how are you?", "source": "eng_Latn", "target": "ckb_Arab"}
    response: {"translation": "سڵاو، چۆنی؟"}

    Source defaults to "eng_Latn" if omitted. Target is required.
    Codes are FLORES-200 (the bot's languages.ts holds the mapping).

Env vars
--------
    MT_MODEL_ID   HuggingFace id used for the tokenizer (must match
                  the converted model).  Default: facebook/nllb-200-distilled-600M
    MT_MODEL_DIR  Path to the ctranslate2 model dir.  Default: model
    MT_QUANT      compute_type for ctranslate2.  Default: int8
    MT_BEAM       Beam search width.  Default: 4
    MT_MAX_TOKENS Max new tokens per request.  Default: 256
    MT_HOST       Bind address.  Default: 0.0.0.0
    MT_PORT       Bind port.  Default: 8080
    MT_INTRA_THREADS  ctranslate2 intra_threads (per-request CPU).
                      Default: 0 (= use all cores)
    MT_INTER_THREADS  ctranslate2 inter_threads (parallel requests).
                      Default: 1 (= serial). Bumping to 2+ allows
                      multiple translations in flight at once at the
                      cost of N× memory.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Optional

import ctranslate2
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from transformers import AutoTokenizer

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("mt.server")

MODEL_ID = os.environ.get("MT_MODEL_ID", "facebook/nllb-200-distilled-600M")
MODEL_DIR = os.environ.get("MT_MODEL_DIR", "model")
QUANT = os.environ.get("MT_QUANT", "int8")
BEAM = int(os.environ.get("MT_BEAM", "4"))
MAX_TOKENS = int(os.environ.get("MT_MAX_TOKENS", "256"))
INTRA_THREADS = int(os.environ.get("MT_INTRA_THREADS", "0"))
INTER_THREADS = int(os.environ.get("MT_INTER_THREADS", "1"))

# Module-level state populated by the lifespan handler
_state: dict = {
    "translator": None,
    "tokenizer": None,
    "warm": False,
    "started_at": time.monotonic(),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("loading tokenizer (%s) ...", MODEL_ID)
    t0 = time.monotonic()
    _state["tokenizer"] = AutoTokenizer.from_pretrained(MODEL_ID)

    log.info("loading ctranslate2 translator (%s, quant=%s, intra=%s, inter=%d) ...",
             MODEL_DIR, QUANT, INTRA_THREADS or "all", INTER_THREADS)
    _state["translator"] = ctranslate2.Translator(
        MODEL_DIR,
        compute_type=QUANT,
        intra_threads=INTRA_THREADS,
        inter_threads=INTER_THREADS,
    )
    _state["warm"] = True
    log.info("model warm in %.1fs; ready", time.monotonic() - t0)
    yield
    log.info("shutting down")


app = FastAPI(title="mt — NLLB translation", lifespan=lifespan)


class TranslateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8_000)
    source: str = Field("eng_Latn", min_length=8, max_length=8)
    target: str = Field(..., min_length=8, max_length=8)


class TranslateResponse(BaseModel):
    translation: str


class HealthResponse(BaseModel):
    ok: bool
    model: str
    quantization: str
    warm: bool
    uptime_s: float


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        ok=True,
        model=MODEL_ID,
        quantization=QUANT,
        warm=_state["warm"],
        uptime_s=round(time.monotonic() - _state["started_at"], 1),
    )


@app.post("/translate", response_model=TranslateResponse)
async def translate(req: TranslateRequest) -> TranslateResponse:
    if not _state["warm"]:
        raise HTTPException(status_code=503, detail="model not yet warm")

    tokenizer: AutoTokenizer = _state["tokenizer"]
    translator: ctranslate2.Translator = _state["translator"]

    # NLLB protocol:
    #   1. Set the source language so the tokenizer prepends <eng_Latn>.
    #   2. Tokenize input -> source token ids -> source tokens (strings).
    #   3. Pass target_prefix=[<target_code>] so the model conditions on
    #      it; ctranslate2 returns hypotheses including the prefix.
    #   4. Skip the first output token (the target code itself) when
    #      detokenizing.
    tokenizer.src_lang = req.source

    try:
        encoded = tokenizer(req.text, return_tensors=None)
        source_ids = encoded["input_ids"]
        if isinstance(source_ids[0], list):
            source_ids = source_ids[0]
        source_tokens = tokenizer.convert_ids_to_tokens(source_ids)

        results = translator.translate_batch(
            [source_tokens],
            target_prefix=[[req.target]],
            beam_size=BEAM,
            max_decoding_length=MAX_TOKENS,
        )
        out_tokens = results[0].hypotheses[0]
        # Drop the target language token at position 0
        out_ids = tokenizer.convert_tokens_to_ids(out_tokens[1:])
        translation = tokenizer.decode(out_ids, skip_special_tokens=True)
    except Exception as exc:
        log.exception("translate failed for target=%s text=%r", req.target, req.text)
        raise HTTPException(status_code=500, detail=f"translate failed: {exc}") from exc

    return TranslateResponse(translation=translation)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "mt.server:app",
        host=os.environ.get("MT_HOST", "0.0.0.0"),
        port=int(os.environ.get("MT_PORT", "8080")),
        log_level=os.environ.get("UVICORN_LOG_LEVEL", "info"),
    )

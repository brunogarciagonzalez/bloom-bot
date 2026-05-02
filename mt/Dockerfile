# Multi-stage build for the mt/ NLLB translation service.
#
# Stage 1 downloads NLLB-200 from HuggingFace and converts it to
# ctranslate2 int8. The heavy deps (torch, full transformers) are
# discarded from the final image.
#
# Stage 2 ships only the ctranslate2 runtime + tokenizer + FastAPI.
# Final image is roughly 1.2-1.4 GB depending on model size:
#   - 600M model bin ~600 MB
#   - 1.3B model bin ~1.3 GB
#
# Build args (override at build time):
#   MT_MODEL_ID  HuggingFace id      (default facebook/nllb-200-distilled-600M)
#   MT_QUANT     ctranslate2 quant   (default int8)

# ─── Stage 1: convert ──────────────────────────────────────────────
FROM python:3.12-slim AS converter

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# CPU-only torch keeps the converter stage ~600 MB lighter than the
# default GPU wheels, and we don't need GPU at conversion time.
RUN pip install --no-cache-dir \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        "torch>=2.4" \
        "transformers>=4.45" \
        "sentencepiece>=0.2" \
        "ctranslate2>=4.4" \
        "huggingface_hub>=0.24"

COPY convert.py .

ARG MT_MODEL_ID=facebook/nllb-200-distilled-600M
ARG MT_QUANT=int8
ENV MT_MODEL_ID=${MT_MODEL_ID}
ENV MT_QUANT=${MT_QUANT}

RUN python convert.py --output /build/model

# ─── Stage 2: runtime ──────────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=converter /build/model ./model
COPY server.py .

# Carry the model id forward so /health reports correctly. Must match
# whatever the converter stage actually pulled.
ARG MT_MODEL_ID=facebook/nllb-200-distilled-600M
ARG MT_QUANT=int8
ENV MT_MODEL_ID=${MT_MODEL_ID}
ENV MT_MODEL_DIR=/app/model
ENV MT_QUANT=${MT_QUANT}

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request, json, sys; \
                   r=json.load(urllib.request.urlopen('http://localhost:8080/health')); \
                   sys.exit(0 if r.get('warm') else 1)"

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]

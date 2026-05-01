# mt

Machine-translation service.

This service is **not yet implemented**. It is built in Phase 2 of the
MVP plan — see `documentations/09-mvp-implementation-plan.md`.

## What it runs

`facebook/nllb-200-distilled-600M`, converted to ctranslate2 with int8
quantization. ~2.4 GB resident, ~1 vCPU under load. Supports all 200
NLLB target languages from a single model.

If the Phase 1.2 Kurdish quality spot-check fails on the 600M variant,
this is upgraded to `nllb-200-distilled-1.3B` (+3 GB RAM, +1 vCPU,
~2× latency).

## API

```
POST /translate
  body:     { text: string, source: "eng_Latn", target: "<FLORES-200 code>" }
  response: { translation: string }

GET /health
  response: { ok: boolean, model: string, warm: boolean }
```

`/health` reports `warm: false` until the model is loaded into memory.
The Node bot's startup gate waits for `warm: true` before announcing ready.

## Why self-hosted

Cloud translation APIs at the projected guild count would cost orders
of magnitude more than a small VPS — see `documentations/06-infra-and-cost.md`
for the math. The translator interface is the boundary, so a future
swap to a cloud API is a single config change in the bot.

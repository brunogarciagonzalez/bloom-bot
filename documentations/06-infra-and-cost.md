# 06 — Infra & Cost

A sizing and cost exercise. Numbers are 2026-04 ballpark and meant to inform decisions, not to be spent against.

## What runs where

For the Kurdish-text product the runtime services are:

| Service | RAM (resident) | CPU | Disk | GPU? |
|---------|---------------:|----:|-----:|:---:|
| Bot (Node) | ~250 MB | 0.5 vCPU idle, 1 vCPU peak | small | — |
| STT (Rust + whisper-large-v3-turbo) | ~1.6 GB | 2–3 vCPU under load | 1 GB image | optional, big speedup |
| NLLB-200 distilled-600M (ctranslate2 int8) | ~2.4 GB | 1–2 vCPU | 1 GB image | optional |
| Redis | ~50 MB | <0.1 vCPU | tiny | — |
| (Receive sidecar, py-cord, if needed) | ~250 MB | 0.5 vCPU | small | — |
| **Total CPU-only** | **~5 GB** | **~4 vCPU peak** | ~3 GB | — |

If we drop NLLB to 1.3B for better quality: +3 GB RAM, +1 vCPU, latency roughly 2×.

## Suggested host shapes (CPU-only)

| Shape | Provider example | Approx monthly | Fits |
|-------|------------------|---------------:|------|
| 4 vCPU / 8 GB | Hetzner CPX31 | €13 | distilled-600M comfortably |
| 4 vCPU / 16 GB | Hetzner CPX41 | €25 | distilled-1.3B comfortably |
| 8 vCPU / 16 GB | DO Premium AMD | $84 | 1.3B + concurrent guilds |
| 8 vCPU / 16 GB + L4 GPU | RunPod L4 24 GB | ~$0.40/hr ≈ $290 if always on | large-v3 STT + 3.3B NLLB live |

For the hosted-bot product (`livetranslator.xyz`) the workload pattern is bursty — a small VPS with autoscaling Whisper would be plenty until ~50 concurrent active guilds.

## When to go to GPU

GPU is worth it if any of:
- We want sub-second captions consistently.
- We want NLLB-200 3.3B for genuinely better Kurdish quality.
- We add Kurdish ASR (the reverse direction) at any point — Whisper-large + Kurdish fine-tune is uncomfortable on CPU.

A single L4 (24 GB) handles Whisper-large-v3 + NLLB-3.3B simultaneously and gives ~5× lower wall-clock latency.

## Cloud-API alternative cost model

If we choose **Option B** in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) (cloud translation API):

Assumptions:
- Average Kurdish output: ~80 characters per utterance.
- Active guild: 10 speakers, 4 utterances/min, 2 hours/day = 4,800 utterances/day ≈ 384,000 chars/day.
- 30 active guilds: ~11.5 M characters/day ≈ 350 M characters/month.

Cloud costs at typical 2026 list prices:
- **Google Translate Advanced**: $20 / M chars → ~$7,000/month at 30 guilds. Eye-watering.
- **Azure Translator S1**: $10 / M chars → ~$3,500/month.
- **OpenAI gpt-4o-mini** (with the right prompt): ~$0.15/M input + $0.60/M output tokens. Tokens ≈ chars/3 for English/Kurdish; ~$80/month per active guild → $2,400/month.

Self-hosted NLLB on a $25/mo VPS does the same work for **two orders of magnitude less money** at the cost of needing to operate the infra. For a hobby/community deployment, self-host is the only sensible answer. For a managed SaaS at scale, the calculus depends on whether quality differential justifies the bill.

## Whisper model size ↔ cost trade-off

| Model | RAM | CPU latency (3-s clip) | Quality (English voice chat) |
|-------|----:|-----------------------:|------------------------------|
| `tiny.en` | 75 MB | 0.2 s | poor; misses most names |
| `base.en` | 142 MB | 0.4 s | acceptable for clear audio |
| `small.en` (current) | 466 MB | 1.0 s | OK; struggles with crosstalk |
| `medium.en` | 1.5 GB | 2.5 s | good |
| `large-v3-turbo` | 1.6 GB | 1.2 s | very good; **recommended** |
| `large-v3` | 3.1 GB | 3.5 s | best; CPU-too-slow |

Bumping `small` → `large-v3-turbo` is roughly the same memory footprint as the existing TTS subsystem we're removing — we don't really pay for it, we just rebalance.

## Discord-side limits

- **Voice receive bandwidth**: Discord sends 20 ms Opus frames at 48 kHz / 2 ch / 64 kbps per speaker. At 10 simultaneous speakers that's 640 kbps inbound — trivial.
- **Slash command rate limit**: 200 invocations / 10 s per guild. We'll never hit this.
- **Channel send rate limit**: 5 messages / 5 s per channel. At realistic caption pace (≤ 1 caption/sec) we have headroom; bursty multi-speaker scenarios may need batching ([`05-implementation-plan.md`](./05-implementation-plan.md) §3.4).

## Operational concerns

- **Cold start time**: NLLB-distilled-600M on ctranslate2 takes ~5–10 s to load. The bot should `await` the translator's `/health` endpoint at startup and not announce ready until it's loaded.
- **Container restart loops**: The `Dockerfile` for the bot pre-downloads all five Coqui TTS models during build, making the image **~5 GB**. If we drop TTS for the Kurdish-text product, the image goes back to ~600 MB and rebuilds get much faster.
- **Memory pressure**: NLLB int8 + Whisper-turbo together fit comfortably in 8 GB but leave little headroom; run with `--memory=6g` per service to surface OOM early.
- **Logging**: PostHog event volume scales with command usage, not voice activity. Good. Voice logs go through `writeToLog` which writes to file and stdout — fine for a single-host deploy but noisy at scale; route via journald or a log shipper.

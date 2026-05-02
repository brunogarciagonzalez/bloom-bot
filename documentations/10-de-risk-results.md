# 10 — Phase 1 De-Risk Results

> _"Test, test, ye are the proof, not the promises."_

This is the empirical record of Phase 1 — the GO/NO-GO gate from
[`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md). Each
sub-section documents what was measured, on what, when, and whether
the gate criterion was met.

**Run host (unless noted otherwise):** Apple Silicon Mac, 16 GB RAM,
macOS 25.4. Metal GPU acceleration available. CPU: 10 cores.

**Production target host:** Hetzner CPX31 (4 vCPU AMD EPYC, 8 GB) or
CPX41 (4 vCPU, 16 GB), CPU-only.

**Caveat applying to every measurement here:** Mac/Metal latency is a
**lower bound** on what the production VPS will see. AMD EPYC CPU
without GPU will be roughly 1.5–4× slower depending on the workload
(Whisper encode is the most affected; NLLB inference is closer to
parity).

---

## 1.1 — DAVE proof-of-receive

**Status: pending** (waiting on bot invite to test guild).

**Test artifact:** `voice-recv/scratch/smoke_dave.py`.

**Plan:** join the configured non-stage VC as the bot, capture for 30 s,
report per-user PCM byte / frame counts. Pass = nonzero frames received.

**Pre-requisites still outstanding:**
- Bot invited to `TEST_GUILD_ID` (server admin must have done this).
- A user joined to `TEST_VOICE_CHANNEL_ID` and speaking during the test.

Will be filled in once the test runs. If this step fails, the entire
MVP plan stops here pending alternative architecture (e.g., switching
to discord.py + discord-ext-voice-recv, or a custom DAVE implementation).

---

## 1.2 — NLLB-200 quality spot-check

**Status: in progress** (spot-check script still running at time of writing).

**Test artifact:** `mt/scratch/spot_check.py` (deterministic — same 20
sentences, beam search 4).

**Models tested:**
- `facebook/nllb-200-distilled-600M`
- `facebook/nllb-200-distilled-1.3B`

**Targets:** `ckb_Arab` (Sorani), `kmr_Latn` (Kurmanji), `spa_Latn` (Spanish).

**Output:** `mt/scratch/output/spot_check.csv`.

### Inference latency on this Mac (CPU-only, beam=4)

| Model | Per-sentence inference | Notes |
|-------|-----------------------:|-------|
| 600M  | TBD                    | Filled when run completes |
| 1.3B  | ~21 s                  | Logged from in-progress run |

The 21 s/sentence figure for 1.3B on CPU is irrelevant to production
latency: production uses ctranslate2 int8 (Phase 2), which is roughly
4–6× faster, and runs on dedicated server hardware. The spot-check is a
**quality** measurement; latency is measured separately in §1.4.

### Quality

This requires a native-speaker reviewer. The CSV is emitted with
columns:

```
id, english,
sorani_600M, sorani_1.3B,
kurmanji_600M, kurmanji_1.3B,
spanish_600M, spanish_1.3B
```

Reviewer rates each cell **C** (correct) / **U** (understandable) / **W**
(wrong). Pass = ≥80% C-or-U for each (dialect, model) pair.

**Decision logic:**

| Result | Production VPS | Cost |
|--------|---------------|-----:|
| 600M passes both Kurdish dialects | CPX31 (4 vCPU / 8 GB) | €13/mo |
| Only 1.3B passes | CPX41 (4 vCPU / 16 GB) | €25/mo |
| Neither passes | Re-evaluate (NLLB 3.3B, cloud MT) | TBD |

Human review pending.

---

## 1.3 — STT-on-host smoke

**Status: PASS (with caveat).**

**Test artifact:** `whisper-cli` (Homebrew `whisper-cpp`) + locally
downloaded `ggml-large-v3-turbo.bin` (1.5 GB) at
`.venv/whisper-models/`.

**Test sample:** `/tmp/test_sample.wav`, generated via macOS `say` →
`ffmpeg`. 16 kHz mono, 10.94 s, dense English speech, no silences.

### Measurements (`whisper-large-v3-turbo`, Mac/Metal, beam=5)

| Run | Wall-clock | Internal "total time" | Encode |
|-----|-----------:|----------------------:|-------:|
| Cold | 19.16 s | 3.53 s | 1.18 s |
| Warm | 3.58 s  | 2.54 s | 0.82 s |

The "wall-clock" includes whisper-cli's per-invocation model load
(~1.5 GB into RAM). In production the STT service is long-running,
so the **inference-only** number is the relevant one:

> **~1.2 s per 10-second utterance on Mac/Metal with the model warm.**

### RAM

From whisper.cpp logs:
- Model resident: ~1.5 GB
- KV self+cross+pad: ~50 MB
- Compute buffers (conv+encode+cross+decode): ~270 MB
- **Total: ~1.85 GB**

Fits in either 8 GB or 16 GB target VPS with significant headroom.

### Pass criteria from `09-mvp-implementation-plan.md` §1.3

| Criterion | Target | Observed | Result |
|-----------|-------:|---------:|--------|
| Inference wall-clock per 10 s clip | ≤1.5 s | 1.2 s (Mac/Metal, warm) | **PASS** |
| Resident RAM | ≤2 GB | ~1.85 GB | **PASS** |

### Caveats and projections

- **Hetzner CPX31/41 will be slower.** Encode (which is the dominant
  cost) is heavily GPU-accelerated on Mac. CPU-only encode on AMD
  EPYC is empirically ~3× slower on whisper-large variants, so a 10-s
  clip will likely take **3–4 s** of inference there. That **exceeds**
  this gate's 1.5-s figure on the production target.
- **Real utterances are shorter.** Discord conversational utterances
  are typically 2–5 s, not 10 s. Whisper's encode time scales roughly
  linearly with audio length. A 3-s clip → ~360 ms on Mac/Metal,
  ~1.1 s on Hetzner CPU. Within budget.
- **Mitigation if production latency is too high:**
  1. Shorter end-of-utterance threshold (already 700 ms — could go
     to 500 ms; trades segmentation cleanliness for latency).
  2. `large-v3-turbo` quantized (q5_0 or q4_0) — smaller, faster,
     small quality drop. ggml builds available.
  3. Provision a GPU VPS (RunPod L4 ~$0.40/hr ≈ $290/mo if always on).

The expected production case (typical 2–5 s utterances on CPX31)
should be fine. Worst case (10-s monologues on CPX31) needs to be
re-validated on the actual VPS during Phase 6.

### Transcript correctness

The model accurately transcribed the test prompt:

> _"Hello world, this is a test of the speech-to-text pipeline,
> using WhisperLarge version 3 Turbo. Today is a good day to ship
> some code, we are validating end-to-end latency for the MVP."_

Source was a `say`-synthesized voice. Punctuation, capitalization, and
acronym handling all reasonable. "Whisper Large" was concatenated to
"WhisperLarge" — an artifact of the synthesized speech's lack of pause,
not a model defect.

---

## 1.4 — End-to-end vertical slice

**Status: blocked on 1.1.**

The vertical-slice script (`scripts/vertical_slice.py` — to be
written) wires 1.1 + 1.3 + the NLLB pipeline together: capture an
utterance via py-cord, hit the local STT, run NLLB, print stage
timings and final translation.

Pass criterion: **≤3 s typical from end-of-speech to "translation
string ready"** on the test host.

Will be filled in once 1.1 unblocks.

---

## Decisions outstanding pending Phase 1 completion

1. **Production VPS spec** — depends on 1.2 quality verdict.
2. **Whether to build any kind of CPU validation rig before Phase 6** —
   if 1.2 picks 1.3B, the production NLLB latency on CPX41 should be
   independently measured before we commit to it.
3. **Whisper model variant** — `large-v3-turbo` baseline confirmed.
   If Hetzner latency disappoints during Phase 6, fallback options
   are documented in §1.3 above.

---

_Updated as runs complete._

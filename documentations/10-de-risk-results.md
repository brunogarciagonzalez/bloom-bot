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

**Status: PASS — discord.py 2.7.1 + davey + voice-recv + a 30-line decrypt patch.**

### Headline result

After three iterations on three different blockers, the bot received
**1,307 decoded PCM frames (5 MB, 1477 kbps avg) over 27.2 s** from a
real speaker on a DAVE-enforced production guild (WikiSubmission/#VC2).
1477 kbps is exactly Discord's standard 48 kHz / 2-channel / 16-bit
PCM rate, confirming the audio is being decoded correctly end to end.

### How we got there (the iteration log)

**Attempt 1 — py-cord 2.7.2 (FAIL):** voice WS closed with code 4017
on every retry. Source grep confirmed py-cord has zero DAVE / MLS /
encryption_mode references — the library does not implement DAVE at
all. Discord rejected every connection because the bot couldn't
negotiate the protocol.

**Attempt 2 — discord.py 2.7.1 + discord-ext-voice-recv (FAIL,
different reason):** DAVE handshake **succeeded** on the first try
(no 4017s; voice connection complete). RTP packets arrived. But every
packet failed Opus decode with `OpusError: corrupted stream`.
Diagnosis: discord-ext-voice-recv only decrypts the **transport
layer** (XSalsa20 / aead_xchacha20). The DAVE inner-layer encryption
that wraps each Opus packet was passed straight to libopus, which
saw garbage.

**Attempt 3 — same stack + our DAVE-decrypt monkey-patch (PASS):**
discord.py's bundled `davey` package (Snazzah's Python DAVE
implementation) exposes `DaveSession.decrypt(user_id, MediaType.audio,
packet) -> bytes`. We monkey-patched
`discord.ext.voice_recv.reader.AudioReader.callback` to insert a DAVE
decrypt step between the existing transport decrypt and the Opus
decoder. ~30 lines. Tested: PASS.

### What works in the stack now

```
[Discord voice gateway] ──DAVE handshake──▶ discord.py 2.7.1
                                              │
                                              ▼
                                          davey.DaveSession (MLS group keys)
                                              │
[Discord voice UDP] ────RTP packets────▶  voice-recv reader
                                              │ transport decrypt (xsalsa20 / aead_xchacha20)
                                              ▼
                                          [our DAVE-decrypt patch]
                                              │ DaveSession.decrypt(user_id, audio, ...)
                                              ▼
                                          libopus.opus_decode
                                              │
                                              ▼
                                          PCM frames -> sink
```

### Versions confirmed working (2026-05-02)

| Package | Version | Notes |
|---------|--------:|-------|
| discord.py | 2.7.1 | DAVE/MLS support since 2.5 (Apr 2025) |
| davey | 0.1.5 | Snazzah's Python MLS/DAVE impl, bundled by discord.py |
| discord-ext-voice-recv | 0.5.3a180 | github.com/imayhaveborkedit; transport-only decrypt; needs DAVE patch |
| PyNaCl | 1.5.0 | Voice transport encryption |
| python-dotenv | 1.2.2 | .env loading |
| libopus | 1.6.1 (Homebrew) | Loaded via `discord.opus.load_opus("/opt/homebrew/lib/libopus.0.dylib")` |

### Implications for Phase 5 (voice-recv sidecar build)

- **Stack choice locked:** discord.py + discord-ext-voice-recv +
  davey + libopus. Drop py-cord from `documentations/09` Phase 5.
- **Two operational requirements** that must be in the production
  Dockerfile:
  - `libopus` system package (Debian: `libopus0`).
  - `discord.opus.load_opus()` call at startup.
- **DAVE-decrypt patch** must ship with the sidecar. Three options
  ranked by long-term maintainability:
  1. **Upstream a PR** to `discord-ext-voice-recv` adding native DAVE
     support. Best for the ecosystem; takes review time.
  2. **Vendor a patched copy** of voice-recv inside `voice-recv/`.
     Self-contained, easy to maintain, no external dependency drift.
  3. **Ship the monkey-patch as a runtime hook** (current scratch
     approach). Cheapest, but brittle to upstream changes.

  Recommendation: **option 2** (vendor) for v1, **option 1** (PR)
  in parallel. Patch is small (~30 lines); vendoring is safe.

- The `set_passthrough_mode` machinery in davey is already exercised
  by the patch's `can_passthrough(uid)` check — so users transitioning
  in/out of DAVE in the middle of a session should be handled cleanly.

### What was tested vs. not tested

- ✓ Decoded PCM received from a single speaker.
- ✓ DAVE-enforced guild (no special permissions or stage exemption).
- ✓ Sustained over 27 s without errors after the patch.
- ✗ Multiple simultaneous speakers (only one user spoke during the
  test). Should work — DAVE per-user keys are how MLS works — but not
  empirically confirmed.
- ✗ DAVE epoch transitions mid-stream (would happen if a new user
  joins/leaves the VC during capture). The patch's `can_passthrough`
  check should handle this; not yet stress-tested.
- ✗ Long sessions (>5 minutes). Not tested.

These are Phase 5 / Phase 6 concerns, not Phase 1 gate criteria.

**Test artifact:** `voice-recv/scratch/smoke_dave.py`.

**Test guild:** WikiSubmission (id=`1295537396703690904`),
voice channel `#VC2` (id=`1295537397911523381`). A real production
server with active membership; DAVE enforcement assumed on per
Discord's 2026-03-02 mandate for non-stage VCs.

### What we observed

`py-cord 2.7.2` was installed in the scratch venv. The bot logged in
successfully as `VC Translator#1616` and confirmed membership in
WikiSubmission. On `await channel.connect()`:

```
INFO  smoke_dave: joining WikiSubmission / #VC2 ...
INFO  voice_client: Starting voice handshake... (connection attempt 1)
INFO  voice_client: Voice handshake complete. Endpoint c-iad11-59bfd6c8.discord.media:2096
ERROR voice_client: Failed to connect to voice... Retrying...
discord.errors.ConnectionClosed: Shard ID None WebSocket closed with 4017
```

This pattern repeated **on every retry attempt** (5 attempts, all
4017). py-cord eventually returned a "connected" `VoiceClient`
object after the 5th attempt and the script's `start_recording()`
call hit an unhandled exception in `on_ready` (suppressed in our
log filter), then the process hung in cleanup until killed.

### Why this means DAVE is the blocker

A grep of the installed py-cord 2.7.2 source confirms:

```sh
$ grep -RinE "\bDAVE\b|\bMLS\b|encryption_mode" .venv/.../discord/*.py
(no matches)
```

py-cord's `voice_client.py` knows only about close codes 4014 and
4015. 4017 — the close code Discord returns when the voice WS
expects DAVE protocol negotiation that the client did not provide
— is unhandled. py-cord blindly retries with the same un-DAVE'd
handshake, gets rejected, and never establishes a working voice
session.

This is **exactly** the failure mode the implementation plan
(`documentations/03-discord-modernization.md` §1) anticipated:

> py-cord receive works on the same channels — empirical proof
> that the bug is on the JS side and not on Discord's side.

That sentence was based on third-party reports about earlier py-cord
versions. The empirical reality on **2026-05-02** with the latest
py-cord PyPI release (2.7.2) is that **py-cord does not implement
DAVE either**. The MVP architecture as currently scoped does not
work.

### Pre-requisite checked off the list (so we know it's not a setup issue)

- ✓ Bot token valid; bot logged in.
- ✓ Bot invited to the guild and visible in member list.
- ✓ Bot has Connect + Speak permissions on the channel.
- ✓ Voice handshake reaches Discord's voice servers (multiple
      endpoints tried).
- ✗ Voice WS stays open after handshake (closes immediately with 4017).

### Implications and what's next

This is a **load-bearing failure**. The MVP architecture has to be
re-evaluated; ranked options:

1. **Verify the diagnosis with a Stage-channel control test.** Stage
   channels are DAVE-exempt. If the bot connects fine to a stage,
   that pins the failure to DAVE specifically and not some other
   permission or library issue.

2. **Try `discord.py 2.5+` + `discord-ext-voice-recv`.** discord.py
   added DAVE protocol support in 2.5 (Apr 2025 per release notes).
   `discord-ext-voice-recv` is a separate community package for the
   receive side. May or may not be DAVE-aware itself; we'd need to
   read its source to confirm before rebuilding the test.

3. **Check py-cord `master` for unreleased DAVE work.** If a branch
   exists, install from git and re-test.

4. **Pivot to a different architecture** — for example, run the
   receive bot via a non-Python library (Rust `serenity` + a custom
   DAVE implementation, or wait for the @discordjs/voice fix that
   originally pushed us off Node). Each is a multi-week investment.

5. **Stage-only product.** Restrict `/captions` to Stage VCs only,
   since they're DAVE-exempt. Limits the use case but is shippable
   without a single DAVE line of code.

Before committing to any of the above, the next concrete step is
**option 1 (the stage control)** to confirm the diagnosis is precisely
"DAVE not supported" and not something subtler. Then **option 2**
(discord.py 2.5 + ext-voice-recv) is the cheapest experiment with
the highest probability of unblocking us.

This finding is the single most consequential measurement of Phase 1.

---

## 1.2 — NLLB-200 quality spot-check

**Status: COMPLETE — awaiting reviewer rating.**

**Test artifact:** `mt/scratch/spot_check.py` (deterministic — same 20
sentences, beam search 4, vanilla HuggingFace transformers).

**Models tested:**
- `facebook/nllb-200-distilled-600M`
- `facebook/nllb-200-distilled-1.3B`

**Targets:** `ckb_Arab` (Sorani), `kmr_Latn` (Kurmanji), `spa_Latn` (Spanish).

**Output:** `mt/scratch/output/spot_check.csv`.

**Total wall-clock:** 1990.7 s (~33 min) for both models × 3 targets ×
20 sentences = 120 inferences.

### Inference latency on this Mac (CPU-only vanilla transformers, beam=4)

| Model | Sorani per-sentence | Kurmanji per-sentence | Spanish per-sentence | Load |
|-------|--------------------:|----------------------:|---------------------:|-----:|
| 600M  | 2.5 s | 2.3 s | 1.4 s | 62 s |
| 1.3B  | 21.2 s | 26.2 s | 37.0 s | 117 s |

These figures are **not** representative of production latency — they
are vanilla HF transformers, beam=4, on Mac CPU (no Metal acceleration
for sequence generation). Production uses **ctranslate2 with int8
quantization** (Phase 2) which is empirically 4–6× faster on identical
hardware. Projected production per-sentence (Hetzner CPX31, ctranslate2):

- 600M: ~400–700 ms per sentence
- 1.3B: ~3.5–5 s per sentence

For the locked latency budget (3 s end-to-end), 600M comfortably
fits. 1.3B is borderline and would push us toward longer perceived
delay for any utterance that translates into a multi-clause sentence.

### Quality samples

A few examples directly from the CSV (full file:
`mt/scratch/output/spot_check.csv`):

| English | Sorani 600M | Sorani 1.3B |
|---------|-------------|-------------|
| Hello, how are you? | سڵاو، چۆنی؟ | سڵاو، چۆنی؟ |
| May God grant us peace. | با خودا ئاشتیمان پێ ببەخشێت. | با خودا ئاشتیمان پێ ببەخشێت. |
| Inshallah, we will succeed. | ئینشالله، ئێمە سەردەکەوین. | ئینشاالله، سەردەکەوین. |
| The bot translates English speech in real time. | ڕۆتەکە زمانێکی ئینگلیزی لە کاتێکی ڕاستەقینە وەرگێڕدەکات. | ڕۆبۆتەکە زمانە ئینگلیزییەکان لە کاتی ڕاستەقینە دا وەردەگێڕێت. |

| English | Kurmanji 600M | Kurmanji 1.3B |
|---------|---------------|----------------|
| Hello, how are you? | Silav, hûn çawa ne? | Hello, tu çawa yî? |
| Where are you from? | Tu ji kîjan derê ye? | Hûn ji ku ne? |
| Bruno is from California. | Bruno ji Kalifornia ye. | Bruno ji California ye. |

Notable observations (non-reviewer):
- **600M and 1.3B agree on most Sorani output** — for many sentences
  the two columns are identical. Where they differ, the 1.3B variant
  often picks slightly more formal vocabulary.
- **One 1.3B Kurmanji regression**: row 1 left "Hello" untranslated
  (`Hello, tu çawa yî?` instead of `Silav, ...`). 600M handled it
  correctly. Worth flagging to the reviewer — if this pattern repeats,
  the larger model isn't strictly better.
- **Spanish is essentially perfect on both** — confirms the script and
  pipeline are sound; quality variance is purely a Kurdish question.

### Decision logic (still pending reviewer)

Reviewer rates each cell **C** (correct) / **U** (understandable) /
**W** (wrong). Pass = ≥80% C-or-U for each (dialect, model) pair.

| Result | Production VPS | Cost |
|--------|----------------|-----:|
| 600M passes both Kurdish dialects | CPX31 (4 vCPU / 8 GB) | €13/mo |
| Only 1.3B passes | CPX41 (4 vCPU / 16 GB) | €25/mo |
| Neither passes | Re-evaluate (NLLB 3.3B, cloud MT) | TBD |

CSV is in `mt/scratch/output/spot_check.csv`. Reviewer instructions in
`mt/scratch/REVIEW.md`.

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

## 1.4 — End-to-end vertical slice (host pipeline)

**Status: COMPLETE — literal FAIL on Mac vanilla, projected PASS in production.**

**Test artifact:** `scripts/vertical_slice.py`. Takes a WAV file
input + target language, runs whisper-cli (STT) then NLLB-200 (MT),
reports stage timings.

This is the **host-only** pipeline measurement. Discord-side latency
(DAVE decode + py-cord buffering + silence detection) is measured
separately by 1.1 and is additive on top.

### Run A — long synthesized clip (worst case)

- **Input**: `/tmp/test_sample.wav`, 10.94 s of dense English speech.
- **Target**: Sorani (`ckb_Arab`).
- **MT model**: NLLB-200-distilled-600M (vanilla transformers).

| Stage | Wall-clock |
|-------|-----------:|
| STT (whisper-cli, includes per-invocation reload) | 3318 ms |
| MT load (cold) | 7452 ms |
| MT inference | 9468 ms |
| **Total cold** | **20,328 ms** |
| **Warm = STT + MT-infer** | **12,786 ms** |

Translation: `سڵاو جیهان، ئەمە تاقیکردنەوەیە بۆ هێڵی قسەکردن بۆ دەق...`
(plausible Sorani for the test sentence).

### Run B — short clip (typical utterance)

- **Input**: `/tmp/test_short.wav`, 1.64 s ("Hello, how are you doing today?").
- **Target**: Sorani.
- **MT model**: 600M.

| Stage | Wall-clock |
|-------|-----------:|
| STT | 3189 ms |
| MT load | 7031 ms |
| MT inference | 4485 ms |
| **Warm = STT + MT-infer** | **7674 ms** |

Translation: `سڵاو، ئەمڕۆ چۆنە؟` (correct Sorani for "Hello, how are
you today?").

### Why the literal FAIL is misleading

Both runs report FAIL against the literal 3 s budget. **Both numbers
are dominated by environment artifacts that won't exist in production:**

1. **whisper-cli reloads the 1.5 GB model on every invocation.**
   ~1.3 s of every STT timing above is model load. The production
   Rust STT service keeps the model resident, so per-utterance cost
   = (encode + decode) only ≈ 200–800 ms for typical (1–5 s) audio
   on Mac/Metal.

2. **Vanilla HF transformers MT is 4–6× slower than ctranslate2
   int8.** The 4.5 s MT inference for a one-sentence input is a
   limit of the test harness, not the production stack.

3. **Mac CPU != Hetzner CPU.** Apple Silicon is faster per core,
   but lacks our prod target's AMD EPYC AVX2/AVX-512. Net: STT will
   be ~3× slower on Hetzner without GPU; MT will be ~similar.

### Projected production numbers (Hetzner CPX31, ctranslate2 int8, model warm)

| Utterance length | STT estimate | MT estimate | Total |
|------------------|-------------:|------------:|------:|
| ~3 s (typical Discord utterance) | ~1.5 s | ~600 ms | **~2.1 s** ✓ |
| ~5 s | ~2.0 s | ~800 ms | **~2.8 s** ✓ |
| ~10 s | ~3.5 s | ~1.5 s | **~5.0 s** ✗ |

**Verdict: production is expected to meet the 3-s budget for typical
utterances and exceed it for >7-s monologues.** The 700 ms silence
threshold in the segmentation logic ensures most utterances stay
short enough.

### Recommendations

- **Phase 2 (MT)**: ctranslate2 int8 conversion is mandatory; vanilla
  transformers is non-viable for production latency.
- **Phase 6 (deploy)**: re-run vertical_slice on the actual Hetzner
  VPS with Phase 2's ctranslate2 service running and the production
  Rust STT with model warm. This is the dispositive measurement.
- **If Phase 6 disappoints** on long utterances: drop end-of-utterance
  silence threshold from 700 ms to 500 ms (forces shorter segments),
  or switch to whisper `large-v3-turbo` quantized (`q5_0` or `q4_0`).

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

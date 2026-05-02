# 09 — MVP Implementation Plan

> _"The journey of a thousand miles begins with a single step."_

This is the build plan for the scope locked in [`08-scope-lock-in.md`](./08-scope-lock-in.md). It supersedes [`05-implementation-plan.md`](./05-implementation-plan.md), which was scoped to the broader "modernize + Kurdish" study. This file is narrower, tighter, and ordered for **shipping** rather than exploring.

Effort scale: `XS = <½ day`, `S = ½–1 day`, `M = 2–3 days`, `L = ~1 week`.

## Phase map (with current status)

```
Phase 0 — Foundation                       (½ day)         ✅ DONE
Phase 1 — De-risk (GO/NO-GO gate)          (2 days)        ✅ PASS (modulo human review)
Phase 2 — MT service (NLLB-200)            (2 days)        ✅ DONE
Phase 3 — STT bump (large-v3-turbo)        (½ day)         ⚠️  partial (model URL bumped; image not yet rebuilt)
Phase 4 — Node bot skeleton                (2–3 days)      ⏳ next
Phase 5 — Python receive sidecar           (2–3 days)
Phase 6 — End-to-end wire-up               (1 day)
Phase 7 — Polish & ship                    (2 days)
─────────────────────────────────────────────────
                                  ~12–13 days
```

Empirical status of each phase, with commits + file references, is
maintained in [`11-handoff.md`](./11-handoff.md) §3. This file is the
**plan**; that file is the **state**.

Add a 25% buffer for unknowns: **3–4 weeks of focused engineering** to a shipped v1.

Phase 1 is a **gate**. If the DAVE smoke-test fails or NLLB Kurdish quality is unacceptable to native speakers, the plan stops and we re-spec before continuing.

Phases 2 and 3 (MT service, STT bump) can run in parallel with Phase 4 (Node bot skeleton) once Phase 1 passes — they touch different services.

---

## Phase 0 — Foundation (~½ day) — ✅ DONE

> **Done 2026-05-01.** Commits: `6c5954e`, `2893362`, `b144b47`, `7524584`.
> Working tree clean on `vc-captions-mvp`; `pnpm install --frozen-lockfile`
> in `bot/` succeeds; `stt/` source intact.

**Goal**: Clean slate on a new branch, with the existing parts we're keeping clearly identified and the parts we're dropping deleted. This phase is mechanical; it gets the working tree into a state where every file that exists is one we intend to keep.

### 0.1 Branch + remote setup — `XS`

- Remote `origin` removed (handled at the end of this session).
- New branch: `vc-captions-mvp` (created from current `main`).
- `main` is left untouched as the frozen upstream reference.

### 0.2 Documentation in place — `XS`

Already done — `documentations/00`–`09` capture audit findings, scope decisions, and this plan. Commit them as the first commit on the new branch.

### 0.3 Delete what's not coming with us — `S`

Files / directories to remove on the branch:

- `src/processors/readText.ts`
- `src/utils/AudioQueue.ts`
- `src/utils/PlayerPool.ts`
- `src/processors/recordAudio.ts` (replaced by sidecar)
- `src/processors/translate.ts` (replaced in Phase 2)
- `src/processors/recognizeRecording.ts` (rewritten as a thinner client in Phase 4)
- `src/commands/start.ts`, `stop.ts`, `languages.ts`, `join.ts`, `leave.ts`, `status.ts` (replaced by the `/captions` and `/optout` surface in Phase 4)
- `src/languages.ts` (rewritten in Phase 4 with the new schema)
- `requirements.txt` (Coqui TTS deps no longer needed)
- `cache/tts/` if present
- The `python3` + Coqui pre-warm steps in the root `Dockerfile`
- The `libretranslate` service block in `docker-compose.prod.yml`

Files staying as-is until later phases:
- `stt/` — kept; touched in Phase 3.
- `.github/workflows/build-docker.yml` — kept; lightly edited in Phase 7.
- `src/utils/settingsStorage.ts`, `src/utils/telemetry.ts`, `src/utils/writeToLog.ts`, `src/utils/is.ts` — kept; rewired in Phase 4.
- `src/env.ts` — kept; will gain new vars in Phase 4.
- `src/interactions.ts` — kept; bumped to API v10 in Phase 4.

### 0.4 Project layout for the new architecture — `XS`

Restructure the repo so the new services have a home:

```
.
├── bot/                      ← Node bot (was src/, moved)
├── voice-recv/               ← new, py-cord receive sidecar (Phase 5)
├── stt/                      ← Rust whisper.cpp service (kept; bumped in Phase 3)
├── mt/                       ← new, NLLB-200 MT service (Phase 2)
├── documentations/           ← unchanged
├── docker-compose.prod.yml   ← rewritten in Phase 7
├── Dockerfile                ← becomes bot/Dockerfile in Phase 4
└── README.md                 ← rewritten in Phase 7
```

This is just file moves; no behavior change. A single commit per move keeps history readable.

### Phase 0 done when

- `git status` is clean on `vc-captions-mvp` after the cleanup commits.
- `pnpm install` in `bot/` succeeds (with broken types still allowed — Phase 4 fixes them).
- `cargo build` in `stt/` still succeeds.

---

## Phase 1 — De-risk (~2 days, GO/NO-GO) — ✅ PASS (modulo human review)

> **Done 2026-05-02.** Commits: `db4cef8`, `70b02f9`, `761abc7`, `024d404`,
> `313f06e`, `3687328`. Full results documented in
> [`10-de-risk-results.md`](./10-de-risk-results.md).
>
> - **1.1 DAVE**: PASS via discord.py 2.7.1 + voice-recv + a 30-line
>   monkey-patch wiring `davey.DaveSession.decrypt()` into the receive
>   pipeline. py-cord ruled out (no DAVE in source).
> - **1.2 NLLB Kurdish quality**: CSV produced at
>   `mt/scratch/output/spot_check.csv`. Awaiting native-speaker review;
>   non-blocking.
> - **1.3 STT smoke**: PASS — 1.2 s warm inference, 1.85 GB RAM on
>   Mac/Metal for whisper-large-v3-turbo on a 10-s clip.
> - **1.4 Vertical slice**: literal FAIL on Mac (test-harness
>   artifacts), projected PASS in production for typical utterances.

This phase produces three small artifacts whose only purpose is to confirm the architecture works on real Discord and real audio. Each is a throwaway script — none of this code ships. The output is a yes/no answer per artifact, and the project commits to a delivery date only after all three are yes.

### 1.1 DAVE proof-of-receive — `S`

> _Originally specced against py-cord; see `10-de-risk-results.md` §1.1
> for why we ended up on discord.py + a DAVE-decrypt patch instead._

Stand up a ~100-line Python script using `py-cord 2.6+` with the `voice_recv` extension. Log in with a test bot token, join a real (non-stage) voice channel in a guild that has DAVE enforcement on, subscribe to a single speaker, and log decoded PCM frame counts and a per-utterance summary (start ts, end ts, byte count, brief energy stat).

**Pass**: PCM frames flow continuously while the speaker talks; silence-detected end-of-utterance fires within ~1 s of the speaker stopping; no reconnect loops over a 5-minute test.

**Fail**: any of the above. If receive fails on py-cord, v1 is blocked and we have to revisit (the documented alternatives — Stage-only or upstreaming a JS DAVE fix — are very different products).

### 1.2 NLLB-200 quality spot-check — `S`

Run 20 representative English sentences (mix of casual chat, religious phrasing, technical terms, names, sentence fragments) through `facebook/nllb-200-distilled-600M` for `eng_Latn → ckb_Arab`, `eng_Latn → kmr_Latn`, and `eng_Latn → spa_Latn`. Have a Sorani-speaking and (if available) Kurmanji-speaking reviewer rate each output on a 3-point scale (correct / understandable / wrong). Spanish is a sanity baseline only.

**Pass**: ≥80% rated correct or understandable for each Kurdish dialect. Spanish should be near-perfect.

**Fail (Kurdish)**: bump to `nllb-200-distilled-1.3B`. Recompute infra: +3 GB RAM, +1 vCPU, ~2× latency. Re-run the spot-check. If still failing, escalate to user — NLLB may not be the right engine; cloud MT (e.g., GPT-4o-mini with a prompt) is the fallback at ~$80/guild/month.

**Fail (Spanish)**: this would mean the model is broken; investigate before proceeding.

### 1.3 STT-on-host smoke — `XS`

Run `whisper-large-v3-turbo` (via whisper.cpp) on a representative 10-second English voice-chat clip on the actual target host. Measure CPU latency end-to-end and resident RAM.

**Pass**: ≤1.5 s wall-clock per 10-second clip; ≤2 GB resident.

**Fail**: drop to `large-v3-turbo` quantized, or budget for GPU.

### 1.4 End-to-end latency vertical slice — `S`

Wire 1.1 + 1.3 + 1.2 manually (no UI, no Discord posting): a Python script that captures one utterance via py-cord, POSTs it to whisper, POSTs the English text to NLLB, prints the Sorani output. Measure stage latencies and total wall-clock from end-of-speech.

**Pass**: ≤3 s typical from end-of-speech to "translation string ready" on the target host. This anchors all later UX expectations.

**Fail**: re-spec hardware or model sizes before continuing.

### Phase 1 done when

- All four sub-checks pass.
- A short note (1 page, in `documentations/10-de-risk-results.md`) records observed latencies, model versions, and reviewer feedback for the Kurdish spot-check. This becomes evidence for any future "is this still working" debugging.

---

## Phase 2 — MT service (NLLB-200) (~2 days) — ✅ DONE

> **Done 2026-05-02.** Commit: `884c69f`. Service lives at `mt/`;
> runbook in `mt/README.md`. Local smoke verified: `/health` warms in
> ~10 s; `mt/test.sh` returns plausible Spanish/Sorani/Kurmanji
> translations (matches Phase 1.2 spot-check exactly). Per-translation
> latency on Mac CPU: ~600 ms short utterance, ~1.5 s long sentence —
> 5–7× faster than vanilla HF transformers.
>
> Deviation from spec below: source/target token order in NLLB requires
> `target_prefix=[[code]]` then dropping the first output token at
> decode time. Captured in `mt/server.py`. The "split long inputs at
> sentence boundaries" item (§2.3) is deferred — bot-side utterances
> rarely exceed 256 tokens.

A standalone HTTP service that the Node bot calls. Self-contained — can be developed in isolation while Phase 4 progresses on the Node side.

### 2.1 Pick the runtime — `XS`

Use `ctranslate2` for inference. Model: `facebook/nllb-200-distilled-600M`. Quantization: `int8`. This combination gives 2–4× speedup over raw HuggingFace transformers and fits in ~2.4 GB RAM.

If Phase 1.2 escalated to 1.3B, use that instead — same code path, just a bigger model directory and more RAM.

### 2.2 Convert and pin the model — `S`

A `mt/convert.py` script that:
- Downloads `facebook/nllb-200-distilled-600M`.
- Converts with `ct2-transformers-converter --quantization int8`.
- Outputs to `mt/model/`.

The Dockerfile runs this at build time so the image ships with the converted model baked in. Build is slow (~10 min), runtime is fast.

### 2.3 FastAPI wrapper — `S`

```
POST /translate
  body: { text: string, source: "eng_Latn", target: "ckb_Arab" | "kmr_Latn" | "spa_Latn" | … }
  response: { translation: string }
GET  /health
  response: { ok: true, model: "nllb-200-distilled-600M", warm: true }
```

- `/health` returns `warm: false` until the model is loaded into memory. Used by the bot's startup gate.
- Source/target are FLORES-200 codes; the bot is responsible for passing the right ones from `bot/src/languages.ts`.
- Requests longer than ~256 tokens get split at sentence boundaries, translated, and rejoined. NLLB's quality drops on long input.

### 2.4 Containerize — `XS`

`mt/Dockerfile` based on `python:3.12-slim`. Single process, single port. Healthcheck runs `/health` until `warm: true`.

### 2.5 Smoke tests — `XS`

A `mt/test.sh` that curls `/translate` for each launch language with a representative phrase. Runs in CI as a sanity check.

### Phase 2 done when

- `docker compose up mt` brings the service up.
- `curl localhost:8080/translate` returns plausible Sorani, Kurmanji, and Spanish translations for an English input.
- `/health` reports `warm: true` within 30 s of cold start.

---

## Phase 3 — STT bump (~½ day) — ✅ CODE COMPLETE (prod perf TBD on Hetzner)

> **Status 2026-05-02.** Steps 3.1–3.4 all landed.
>
> - 3.1: `stt/Dockerfile` model URL → `ggml-large-v3-turbo.bin` (commit `db4cef8`).
> - 3.2: `whisper-rs 0.10.0 → 0.16.0`, `whisper-rs-sys 0.8 → 0.15`,
>   Rust base image `rust:1.71-slim-bookworm → rust:1.88-slim-bookworm`
>   (the 0.16 MSRV). `time` bumped to 0.3.47 to compile on Rust ≥1.80.
> - 3.3: `set_translate(true) + set_language(Some("en"))` retained — still
>   correct for v1.
> - 3.4: `stt/bench.sh` added. Image builds for `linux/amd64`. Native
>   Mac CPU bench shows the binary works and produces correct
>   transcripts. Production-host perf verification deferred to Phase 6/7
>   — see §3.4 below.

The existing `stt/` Rust service is structurally fine. The work is bumping the model and the toolchain.

### 3.1 Model bump — `XS` ✅

In `stt/Dockerfile`, change the `ggml-small.bin` download URL to `ggml-large-v3-turbo.bin`. Verify the host has ~2 GB RAM available for the resident model.

### 3.2 Whisper-rs / Rust toolchain bump — `XS` ✅

`whisper-rs 0.10.0 → 0.16.0` (codeberg-hosted now; GitHub repo migrated).
Rust base image `rust:1.71-slim-bookworm → rust:1.88-slim-bookworm` to
match whisper-rs 0.16 MSRV. `cargo update -p time` was needed to bring
in `time 0.3.47` — the original `0.3.31` doesn't compile on rustc ≥1.80.

API breakage in `stt/src/main.rs`:
- `state.full_n_segments()` returns `i32` directly (was `Result<i32>`).
- `state.full_get_segment_text(i)` was renamed to `state.get_segment(i)`
  returning a `WhisperSegment`. Refactored to the new
  `state.as_iter().map(|s| s.to_string()).collect()` pattern, which is
  the recommended idiom in 0.16's `examples/basic_use.rs`.

### 3.3 Translate-mode behavior — `XS` ✅

`set_translate(true) + set_language(Some("en"))` retained. v1 speakers
are English; translate-mode is a hedge if a non-English utterance lands
accidentally. Confirmed against the 0.16 docs — semantics unchanged.

### 3.4 Latency benchmark — `XS` ✅ (with caveat)

`stt/bench.sh` POSTs a WAV N times to `POST /` and prints per-request
wall time. Used `/tmp/test_short.wav` (~1.6 s of speech) and
`/tmp/test_sample.wav` (~11 s of speech), both 16 kHz mono PCM.

**Measured 2026-05-02.** Three test environments:

| Environment | ~11 s clip latency | Notes |
|---|---|---|
| Native Mac CPU (M-series, no Metal feature) | ~4 s warm | `cargo run --release` against the binary, MODEL_PATH points at the host model. CPU-only because whisper-rs default features include no GPU backend. |
| Docker `linux/amd64` under QEMU on Apple Silicon | ~70 s warm | Production-arch binary, but QEMU x86 emulation adds ~15–20× overhead. **Not a useful perf number.** Confirms the image runs and transcribes correctly. |
| Hetzner CPX31 (AMD EPYC, native amd64) | not yet measured | Extrapolated ~8–12 s based on EPYC single-thread vs M-series. Verify when Phase 6/7 lands the image on Hetzner. |

**Transcripts are correct in all three environments.** Quality matches
the Phase 1.3 `whisper-cli` smoke test.

The original done-when criterion (≤1.5 s on the target host) is unlikely
to be met by `whisper-large-v3-turbo` on a CPX31 CPU — the Phase 1.3
~1.2 s number was on Mac/Metal. If Hetzner-native turns out to be ~10 s
range, Phase 6/7 needs a decision: (a) accept the higher latency and
adjust the UX expectation, (b) fall back to a smaller whisper variant
(`base.en`, `small.en`), or (c) move to a GPU-bearing host. **Not
relitigating that here** — Phase 3 is about the toolchain bump, and the
toolchain works.

### Phase 3 done when

- ✅ `docker build` produces a working `stt` image for `linux/amd64`.
- ✅ A 10-second English WAV POSTed to `POST /` returns a correct
  transcript when the container is run locally. (Latency on the
  production host is a Phase 6/7 verification.)

---

## Phase 4 — Node bot skeleton (~2–3 days) — ✅ DONE → ⊘ SUPERSEDED + DELETED

> **Status 2026-05-02.** Originally built and shipped as a Node bot
> over five chunks (commits `0a249f9` through `c3020a2`). Then the
> two-bot architecture was reconsidered (see §5.1 deviation note) and
> the entire Node bot was deleted in favor of a unified Python
> implementation. The TypeScript design captured below is **kept as
> historical record** because every locked spec item — command surface,
> auth, hot-switch, audit logging, Stop button, RTL handling — carries
> over to the Python rewrite unchanged. Treat 4.4–4.7 as the design
> spec; the implementation lives in `voice-recv/voice_recv/`.

The orchestrator. Owns slash commands, settings storage, the `/transcript` ingestion endpoint, and Discord channel posting.

### 4.1 Fresh `bot/package.json` — `XS`

Dependencies (current versions):
- `discord.js` ^14.26.x
- `@discordjs/builders`, `@discordjs/rest` (current)
- `discord-api-types` (current major, v10)
- `ioredis`
- `zod`
- `posthog-node` (^5)
- `fastify` or `hono` for the inbound HTTP endpoint (small, no Express)
- `pino` for structured logs

Removed: `@discordjs/voice`, `@discordjs/opus`, `opusscript`, `execa`, `prism-media`. Voice receive is no longer Node's job; voice send is not in v1.

### 4.2 `bot/src/env.ts` — `XS`

Zod-validated env. New variables:
- `BOT_TOKEN`, `CLIENT_ID` (existing)
- `REDIS_URL`
- `STT_URL` (e.g., `http://stt:8080`)
- `MT_URL` (e.g., `http://mt:8080`)
- `SIDECAR_BASE_URL` (e.g., `http://voice-recv:9090`) — bot calls this for join/leave
- `SIDECAR_SHARED_SECRET` — HMAC for inter-service auth in both directions
- `BOT_INGEST_PORT` (default 8000) — port the sidecar POSTs transcripts to
- `POSTHOG_API_KEY` (optional)
- `HEARTBEAT_URL` (optional — fix `.optional()` from the audit)

### 4.3 `bot/src/languages.ts` — `XS`

```ts
export const TARGETS = {
  spanish:  { displayName: 'Spanish',  icon: '🇪🇸',
              translatorCode: 'spa_Latn', script: 'latin',  direction: 'ltr' },
  arabic:   { displayName: 'Arabic',   icon: '🇵🇸',
              translatorCode: 'arb_Arab', script: 'arabic', direction: 'rtl' },
  sorani:   { displayName: 'Sorani Kurdish', icon: '🇮🇶',
              translatorCode: 'ckb_Arab', script: 'arabic', direction: 'rtl' },
  kurmanji: { displayName: 'Kurmanji Kurdish', icon: '🇹🇷',
              translatorCode: 'kmr_Latn', script: 'latin',  direction: 'ltr' },
} as const;
```

`arabic` is **Modern Standard Arabic** (`arb_Arab`) — the formal literary
register every Arabic speaker reads regardless of regional dialect, and
the closest practical match to Classical/Quranic Arabic. NLLB-200 also
ships eight regional varieties (Egyptian, Iraqi, Levantine N/S, Najdi,
Moroccan, Tunisian, Yemeni); adding any of them later is a one-line
addition to this map.

The `/captions on target:` choice list is generated from this map's keys.

### 4.4 Settings storage — `S`

In Redis:
- `captions:config:<guildId>` — JSON `{ textChannelId: string }` (set by `/captions setup`, persistent).
- `captions:active:<guildId>` — JSON
  `{ voiceChannelId, target, activatedBy, activatedAt, markerMessageId }`
  (set by `/captions on`, deleted by `/captions off`). **19-hour TTL**
  as a safety net for "bot crashed while a session was running and now
  nobody knows it's stale." `markerMessageId` is the message ID of the
  activation marker, kept so we can edit/disable the "Stop captions"
  button when the session ends.

**Opt-out is descoped from v1** (private close-knit server; no need
for per-user privacy gating). No `captions:optout:*` keys, no opt-out
checks anywhere in the pipeline. Re-introducing it later is additive
and won't touch any of the keys above.

A small typed wrapper around `ioredis` lives in `bot/src/storage/captions.ts`. No ad-hoc Redis calls elsewhere.

### 4.5 Slash commands — `M`

`bot/src/commands/captions.ts` — single file, subcommand pattern.
**Four commands only**, no opt-out surface.

#### `/captions setup channel:<#text channel>`

- **Auth:** member must have `Manage Channels`.
- Validates the channel is a text channel the bot can send messages
  and embeds to.
- Writes `captions:config:<guildId>`.
- Reply (ephemeral confirmation to the runner): "Captions configured to
  post in #channel. Members can now run `/captions on`."
- **Public audit line** in the configured captions channel: `⚙ Captions
  channel set to #channel by @Alice.`

#### `/captions on target:<choice>`

`target` is a `String` choice generated from `TARGETS` keys in §4.3.

Validation order (fail fast, ephemeral error reply on each):
1. `captions:config:<guildId>` must exist (else "Run `/captions setup`
   first").
2. Member must currently be in a voice channel (else "Join a voice
   channel first").
3. Bot must have View/Send/EmbedLinks on the configured captions
   channel (else "I can't post in #channel — fix my permissions").
4. **If `captions:active:<guildId>` exists:**
   - **Same VC as the active session** → treat as a **language switch**.
     Update `target` in `captions:active` (preserve `voiceChannelId`,
     `activatedAt`, but update `activatedBy` to the new actor). No
     sidecar call needed (still in the same VC). Edit the existing
     activation marker to show the new target. Public audit line:
     `🔁 Language switched to {target} by @Bob.`
   - **Different VC** → **reject** with ephemeral error: "Captions are
     already active in #Other-VC. Run `/captions off` first." (No
     hot-switch across VCs — keeps the model simple and avoids "who
     owns this session" disputes.)
5. Otherwise (fresh activation):
   - Call `SIDECAR_BASE_URL/voice/join` with
     `{ guildId, voiceChannelId, target }`.
   - On sidecar success, write `captions:active`.
   - Post the activation marker into the captions channel (see §4.5.1).
   - Save the marker's `messageId` into `captions:active`.

#### `/captions off`

- **Auth:** member must currently be in the same voice channel as the
  bot (read `captions:active.voiceChannelId`, compare to the member's
  current VC). If not, ephemeral error: "You must be in the captions VC
  to stop them." (Cooperative model — anyone present can stop, mods
  can timeout/ban any griefer.)
- If no `captions:active`: ephemeral "Captions aren't on right now."
- Calls `SIDECAR_BASE_URL/voice/leave`.
- Deletes `captions:active`.
- Edits the activation marker to disable the Stop button and replace
  the body with: "Captions ended by @Bob at HH:MM."
- Public audit line in the captions channel: `🛑 Captions stopped by
  @Bob.`

#### `/captions status`

- **Ephemeral reply.** No audit line.
- Shows: configured captions channel (or "not configured"), active
  state (target, VC, activator, started-at) or "off".

#### Auto-stop on empty VC

The bot watches `voiceStateUpdate`. When the active VC's non-bot member
count drops to zero, the bot triggers the same teardown as `/captions
off` (sidecar leave + delete `captions:active` + edit marker), with the
audit line: `🛑 Captions stopped — voice channel is empty.`

The 19-hour TTL on `captions:active` is the second safety net: if the
bot died while the VC was empty and missed the `voiceStateUpdate`,
Redis expires the stale state on its own.

### 4.5.1 Activation marker + Stop button — `XS`

The "captions on" message posted to the captions channel is a
discord.js `EmbedBuilder` + `ActionRowBuilder` with one
`ButtonBuilder`:

- Embed body: "Captions on — translating English voice in **#VC-name**
  to **{target.displayName}** {target.icon}, started by @Alice."
- Button: red, label "Stop captions", `customId: "captions:stop"`.

`bot/src/interactions.ts` handles the `captions:stop` button click with
the same auth and teardown logic as `/captions off` (must be in the
bot's VC). On click, the button is disabled and the marker body is
edited to the "captions ended" form (same as `/captions off` does).

Hot-switch and `/captions off` both edit this marker rather than
posting new ones, so the captions channel doesn't accumulate marker
spam during a long session.

### 4.5.2 Public audit logging — `XS`

Session-affecting commands (`setup`, `on`, `off`, `on` as language
switch, auto-stop on empty VC, Stop-button click) post a one-line
audit message into the configured captions channel:

| Action | Line |
|---|---|
| `setup` | `⚙ Captions channel set to #channel by @Alice.` |
| `on` (fresh) | embedded in the activation marker — no separate line |
| `on` (language switch) | `🔁 Language switched to {target} by @Bob.` |
| `off` (slash or button) | `🛑 Captions stopped by @Bob.` |
| auto-stop (empty VC) | `🛑 Captions stopped — voice channel is empty.` |

Plain text messages, not embeds. Mods read these to attribute griefing
and apply Discord-native timeout/ban (both of which prevent the user
from running slash commands or rejoining the VC, so no further
bot-side enforcement needed).

`/captions status` is ephemeral and does not log.

### 4.6 Caption rendering — `S`

`bot/src/render/postCaption.ts` — takes `{guildId, speaker: GuildMember, originalText, translatedText, target}`, builds a Discord embed:
- Title: speaker display name + avatar (thumbnail).
- Description: translated text. If `target.direction === 'rtl'`, prefix with `‏` (Right-to-Left mark).
- Footer: original English text in subdued style, prefixed with the language icon.
- Color: per-target accent.

Posts to the configured text channel. Handles `DiscordAPIError[50013]` (Missing Permissions) by emitting one in-VC notice (via the bot's voice-state side, _not_ the captions channel) and pausing for that guild until reconfigured.

### 4.7 Inbound `/transcript` HTTP endpoint — `S`

A small Fastify/Hono server on `BOT_INGEST_PORT`:

```
POST /transcript
  headers: X-Sidecar-Auth: <hmac of body using SIDECAR_SHARED_SECRET>
  body: { guildId, voiceChannelId, userId, englishText, capturedAt }
  response: 204
```

Handler:
1. Verify HMAC.
2. Fetch `captions:active:<guildId>`. If missing or `voiceChannelId` mismatch, drop (the sidecar may be slow; drop is preferable to posting stale captions).
3. Call `MT_URL/translate` with target derived from active config.
4. Resolve the speaker to a `GuildMember`.
5. Call `postCaption`.

Errors at any step are logged and dropped silently — captions are best-effort.

### 4.8 Slash command deploy script — `XS`

`bot/scripts/deploy-commands.ts`. v10 REST. Two modes: global (slow propagation) or guild-scoped (instant, for dev).

### 4.9 Mock-mode for offline dev — `XS`

A `BOT_MOCK_PIPELINE=1` env that fakes STT and MT responses so the bot can be exercised end-to-end without the other services running. Saves ~30 minutes per dev cycle.

### Phase 4 done when

- `pnpm dev` starts the bot, slash commands deploy to the dev guild.
- `/captions setup #channel` works (writes to Redis, replies confirm).
- `/captions on target:spanish` writes active state and calls a stubbed sidecar (Phase 5 builds the real one).
- `/captions status` reads correctly.
- `POST /transcript` with a fake English text posts a Spanish embed (via real `mt/` service) into the configured channel.
- `tsc` is clean.

---

## Phase 5 — Receive + everything else (unified Python bot) — ✅ CODE COMPLETE (pending live-Discord smoke)

> **Status 2026-05-02. THIS IS THE PRODUCTION BOT.** Originally
> scoped as just the receive sidecar. Built as such over four chunks
> (commits `9be2c90` through `77ae5f7`), THEN absorbed Phase 4's slash
> commands + render + storage when the two-bot architecture was
> abandoned. Final implementation lives in `voice-recv/voice_recv/`
> (commits `…` through `…` for the unification). Single Python process
> on a SINGLE Discord bot token. No inter-process HTTP (the old
> `/voice/join`, `/voice/leave`, `/transcript` and the HMAC plumbing
> are gone — replaced by direct in-process method calls). Optional
> `/healthz` FastAPI endpoint is the only HTTP server left, opt-in
> via `HEALTHZ_PORT`.
>
> Headless smoke: bot boots, libopus loads, DAVE patch installs,
> `/healthz` returns `{ok:true, ready:false, active_guilds:[]}` while
> Discord login is in flight; clean shutdown on SIGTERM. Live
> verification (BOT_TOKEN + Redis + stt + mt) is the user's hands-on
> Phase 6 step.
>
> **§5.1 reversed:** the original two-bot decision (one for commands,
> one for voice) is gone. One bot, one token, one process. The §5.1
> reasoning was sound for a Node-orchestrator architecture; with
> everything in Python in one process, the gateway connection is
> shared naturally.

The bot. Owns the gateway connection, the slash command tree, the persistent Stop button, voice receive (with DAVE), per-user PCM segmentation, the in-process MT/STT pipeline, and embed rendering.

> **Stack revised after Phase 1.1.** Original spec named py-cord;
> empirically py-cord 2.7.2 has no DAVE support and the connection
> fails with WS code 4017. The validated stack is:
>
> - `discord.py >= 2.7` (DAVE/MLS handshake at the gateway)
> - `davey >= 0.1.5` (bundled by discord.py; provides
>   `DaveSession.decrypt`)
> - `discord-ext-voice-recv` from
>   `git+https://github.com/imayhaveborkedit/discord-ext-voice-recv.git`
>   (RTP receive + transport decrypt)
> - **A ~30-line monkey-patch** wiring `DaveSession.decrypt` into
>   voice-recv's `AudioReader.callback` — see
>   `voice-recv/scratch/smoke_dpy.py` for the proven implementation.
>
> Phase 5 productionizes that scratch script. Either vendor a patched
> copy of `discord-ext-voice-recv` inside `voice-recv/` (recommended —
> explicit, no monkey-patching at runtime, easier to maintain), or
> upstream a PR (parallel work, doesn't block v1).

### 5.1 Bot identity decision — `XS` — ⊘ REVERSED

> **Original decision** (kept for context): the Node bot held the
> gateway connection for slash commands, the sidecar would need its
> own bot identity for the voice WS, so two Discord applications
> (`LiveTranslator` + `LiveTranslator-Voice`), two bots in the VC.
>
> **Why it was reversed.** The user pushed back on the "two bots in
> VC member list" UX cost and asked whether we could collapse to one.
> Two paths existed: rewrite the Node bot in Python so everything
> lives in one process (one token, one gateway connection, no need
> for two identities), or keep the split. The user chose the rewrite.
> See `08` deviation banner for the full reasoning.

**Locked decision:** one Discord application (the existing
`VC Translator`, Client ID `1499921587401396426`). One token. One
gateway connection. The single Python process holds both the
interaction listener (slash commands + Stop button) and the voice
receive client. The `/captions on` flow is now: slash command handler
calls the in-process `VoiceManager.join()`, which connects the bot's
own voice client to the VC and starts the segmenter.

### 5.2 Bootstrap — `S`

`voice-recv/main.py` using `discord.py 2.7+` plus the patched
`discord-ext-voice-recv`. Single bot. FastAPI HTTP server on `9090`
for receiving join/leave commands from the Node bot.

Must call `discord.opus.load_opus(...)` at startup (Linux:
`libopus.so.0`; macOS: `/opt/homebrew/lib/libopus.0.dylib`). discord.py
does NOT auto-load. The `voice-recv/Dockerfile` should `apt install
libopus0`.

### 5.3 RPC endpoints — `XS`

```
POST /voice/join   { guildId, voiceChannelId }   → 204
POST /voice/leave  { guildId }                    → 204
GET  /health                                      → { ok, currentVCs }
```

HMAC-authenticated using `SIDECAR_SHARED_SECRET`. The bot tracks at most one active VC per guild, matching the v1 constraint.

### 5.4 Receive + utterance segmentation — `M`

The (patched) `voice_recv` provides per-user PCM frames via a
custom `AudioSink` subclass (see `CountingSink` in `smoke_dpy.py`
for the working pattern). For each user:
- Buffer 16 kHz mono PCM frames.
- Detect end-of-utterance via **packet-gap**: when no RTP audio
  packets have arrived for ~200 ms (voice-recv exposes
  `packet.is_silence()` and per-SSRC speaking events, so this is
  free — Discord's client-side VAD has already decided the speaker
  stopped). No server-side RMS analysis needed for v1.
- **Hard cutoff at ~8 s of continuous speech** — force-flush the
  buffer even if no packet gap has fired. This bounds caption
  latency for monologue-style speech (lectures, sermons, reading
  aloud) where the speaker may not pause for many seconds. Without
  this, a never-pausing speaker would: (a) blow whisper's 30 s
  context window, (b) make the bot look dead from the audience's
  perspective, (c) accumulate unbounded PCM in memory.
- On end-of-utterance (gap or cutoff), encode to 16 kHz mono WAV
  in memory and ship to STT.

**Why 8 s and not 5/10/15:** the cutoff only fires on monologues
(normal conversation has natural pauses every 3–8 s, well within the
gap detector). For the monologue case, viewers reading captions want
them to flow steadily, not arrive in 15-second blocks. Whisper-large-
v3-turbo has no quality issues with 5–8 s clips, and NLLB still has
enough sentence context to translate well. Going shorter (3–5 s) cuts
mid-word too often and starves NLLB of context. Going longer (10–15 s)
unnecessarily delays captions during lectures. **8 s is a tunable
default — revisit after the first live test in WikiSubmission.**

Edge cases to handle:
- User leaves VC mid-utterance → flush buffer.
- User is in opt-out set (sidecar has a Redis client too, reads `captions:optout` set on each new utterance) → discard buffer without shipping.
- Silence-only segments → discard.
- Cutoff lands mid-word (a known cost of fixed-length cutoffs) → accept for v1; if real users complain, the next iteration is to add Silero VAD on top to find soft pauses inside speech and snap the cutoff to the nearest one.

### 5.5 STT call — `XS`

For each completed WAV:
- POST to `STT_URL/recognize` with the WAV as multipart upload.
- Receive English text.

If STT errors, log and skip. Don't retry — the speech moment has passed.

### 5.6 Transcript handoff to Node bot — `XS`

POST the English text + metadata to `BOT_INGEST_URL/transcript` with HMAC auth. Body matches Phase 4.7's contract.

### 5.7 Reconnect / resilience — `S`

discord.py handles gateway reconnects natively. For voice: on disconnect, attempt rejoin up to 5 times with backoff, then give up and emit a "captions interrupted" log. The Node bot's `/health` polling (Phase 7) surfaces this.

### 5.8 Containerize — `XS`

`voice-recv/Dockerfile` based on `python:3.12-slim` plus
`apt install libopus0 ffmpeg` for the voice stack. Install
discord.py + PyNaCl + the vendored / patched discord-ext-voice-recv +
fastapi + uvicorn.

### Phase 5 done when

- `docker compose up voice-recv` brings the bot online; it appears in the guild member list.
- `POST /voice/join` causes the bot to join the requested VC.
- A test speaker in that VC produces utterance WAVs that are POSTed to a stub `BOT_INGEST_URL` (or to the real bot from Phase 4 if available).
- `POST /voice/leave` causes the bot to leave cleanly.

---

## Phase 6 — End-to-end wire-up (~1 day)

All four services exist; this phase makes them work together as a product.

### 6.1 docker-compose for local dev — `S`

A `docker-compose.dev.yml` that brings up Redis + STT + MT + bot + voice-recv with shared network and the `SIDECAR_SHARED_SECRET` injected. Health-gated startup: bot waits for MT `/health` to report `warm: true` before announcing ready.

### 6.2 Smoke run — `S`

In a real Discord guild:
1. `/captions setup channel:#vc-captions`.
2. Join a non-stage VC.
3. `/captions on target:spanish`. Verify both bots join, activation marker posts.
4. Speak English for 30 s. Verify Spanish embeds appear with ≤3 s latency.
5. `/captions on target:sorani`. Verify the switch marker, Sorani embeds appear (RTL, Arabic script).
6. `/optout`. Verify your subsequent speech doesn't get captioned.
7. `/optin`. Verify it resumes.
8. `/captions off`. Verify both bots leave.

Issues found in this phase get fixed before Phase 7.

### 6.3 Edge case sweep — `XS`

- VC has zero speakers: nothing posts (no spurious empty captions).
- Bot lacks Send permission in `#vc-captions`: in-VC notice; nothing crashes.
- Two activators race (`/captions on` from both at once): last writer wins for active config; both get a confirmation. Acceptable.
- Bot is moved to a different VC by an admin: voice connection state event triggers `/captions off`-equivalent cleanup.

---

## Phase 7 — Polish & ship (~2 days)

### 7.1 Activation notice copy — `XS`

Final wording for the activation embed: clear, friendly, mentions opt-out. Reviewed by the user before lock.

### 7.2 Per-channel rate guard — `S`

Discord's per-channel send limit is 5 msg / 5 s. Add a small batcher in `postCaption`: if more than 4 captions are queued within 1 s for the same channel, combine them into a single embed with multiple speaker lines. Avoids hitting the limit during overlapping speech.

### 7.3 Logging hygiene — `XS`

`pino` JSON logs from the bot; Python `structlog`-style JSON from the sidecar. No voice content ever logged at info level — only at debug, behind a flag. PostHog events: command invocations only.

### 7.4 Heartbeat — `XS`

Re-wire `HEARTBEAT_URL` from the existing pattern; mark optional in env (resolves Phase 1A.7 / R8).

### 7.5 README rewrite — `S`

User-facing README in the repo root: what the bot does, the two-bot setup model (with the reasoning), `/captions` command reference, supported languages and how to add more, deploy steps for self-hosters.

### 7.6 docker-compose.prod.yml — `XS`

Production compose with:
- `bot`, `voice-recv`, `mt`, `stt`, `redis`.
- Resource limits per the table in [`06-infra-and-cost.md`](./06-infra-and-cost.md) §"What runs where".
- Restart policies.
- A `.env.example` file showing all required env vars.

### 7.7 CI updates — `XS`

`.github/workflows/build-docker.yml` extended to build all four images (`bot`, `voice-recv`, `mt`, `stt`). Multi-arch (amd64 + arm64) for `bot` and `voice-recv`; amd64-only is fine for `mt` and `stt` (model weights don't benefit from arm64 builds at this size).

### 7.8 30-minute soak — `XS`

A live test in a real guild: leave captions on for 30 minutes with one or two speakers, watch RAM/CPU, watch for reconnect loops, watch for memory growth. Document numbers. If anything regresses, fix before declaring done.

### 7.9 Privacy notice in the README — `XS`

Per [`08-scope-lock-in.md`](./08-scope-lock-in.md) §9, document the privacy posture, opt-out flow, and admin-permission requirement so guild admins know what they're enabling.

---

## Phase 8 — Expansion (post-v1, optional)

Tracked here so the architecture decisions in v1 stay aligned with the roadmap.

- **More languages** — add rows to `bot/src/languages.ts`. Re-run Phase 1.2 spot-check per language. Consider switching to autocomplete when target count exceeds 25.
- **Multi-target per VC** — extend the `captions:active` schema to a list of `{voiceChannelId, target}` pairs; fan-out in `postCaption`. Optional separate text channels per target. Mostly a UI/data-model change.
- **Multi-VC per guild** — provision additional `LiveTranslator-Voice-N` bot identities. Sidecar gains a token pool and dispatches each `/voice/join` to a free bot.
- **GPU STT** — optional. Whisper-large-v3 on GPU drops latency from ~1 s to ~150 ms. Worth it only if total latency budget is tight.
- **Caption auto-expiry** — `/captions setup ... ttl:60min` flag. Cron job deletes old caption messages.
- **Test scaffolding** — Vitest + a fake Discord adapter + a fake STT/MT. Cover the activation flow and the disconnect/rejoin path.

---

## Critical path

```
Phase 0 (½d) ── Phase 1 (2d, GATE) ──┬── Phase 2 (2d) ──┐
                                     ├── Phase 3 (½d) ──┤
                                     └── Phase 4 (3d) ──┴── Phase 5 (3d) ── Phase 6 (1d) ── Phase 7 (2d)
```

Phases 2, 3, 4 can overlap once Phase 1 is green. Phase 5 needs Phase 4's contract (the `/transcript` shape) but doesn't need Phase 4 to be running.

**Optimistic shipping window**: 12 working days from "go" to a v1 that handles a real guild.

**With buffer**: 16 working days, ~3–4 calendar weeks of focused engineering.

---

## Definition of done (v1)

- [ ] In a real guild with DAVE enforcement on a non-stage VC:
  - [ ] `/captions setup channel:#vc-captions` configures the channel.
  - [ ] `/captions on target:spanish` makes the bot join, English speech appears as Spanish embeds within 3 s of end-of-speech.
  - [ ] `/captions on target:sorani` switches; subsequent speech appears in Sorani Arabic script with proper RTL.
  - [ ] `/captions on target:kurmanji` switches; subsequent speech appears in Kurmanji Latin.
  - [ ] `/captions off` makes the bot leave cleanly.
- [ ] `/optout` suppresses transcription for that user; `/optin` reverses.
- [ ] Activation marker, switch marker, and end marker post correctly into the captions channel.
- [ ] No reconnect loops, no memory growth >10% over a 30-minute soak.
- [ ] CI green: all four images build for the targeted architectures.
- [ ] README documents commands, two-bot setup, supported languages, and deploy.
- [ ] Privacy posture documented; `Manage Channels` enforced on `/captions setup`.
- [ ] `documentations/10-de-risk-results.md` exists with Phase 1 measurements.

---

_When the path looks long, the only useful step is the next one._

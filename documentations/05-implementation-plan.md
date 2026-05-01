# 05 — Implementation Plan

This file turns the findings into a concrete, ordered task list with effort estimates.

Effort uses `S = ½–1 day`, `M = 2–3 days`, `L = 1 week`, `XL = >1 week`.

## Phasing

```
Phase 0 — De-risk     (must finish before committing schedule)
Phase 1 — Modernize    (Goal 1)
Phase 2 — Kurdish path (Goal 2)
Phase 3 — Polish & ops (productionization)
```

Phase 1 and Phase 2 are largely independent and can run in parallel **if** Phase 0 confirms the receive path works under DAVE. If it doesn't, Phase 1 grows substantially and Phase 2 should wait.

---

## Phase 0 — De-risk (must run first, ~2 days)

### 0.1 DAVE proof-of-receive — `S`

Stand up a 100-line scratch project using `@discordjs/voice` 0.19.2 + `discord.js` 14.26.3 + `@snazzah/davey`. Join a real non-stage guild voice channel; subscribe to one user; log decoded PCM frame counts.

**Outcomes & branching**:
- ✅ Audio flows: continue with **Phase 1A — straight upgrade**.
- ❌ Reconnect loop / no audio: switch to **Phase 1B — Python receive sidecar**.

### 0.2 NLLB `en → ckb_Arab` quality spot-check — `S`

Run 20 representative sentences through `facebook/nllb-200-distilled-600M` and `nllb-200-distilled-1.3B` locally; have a Kurdish-speaking reviewer rate the output. If 600M is unacceptable, upgrade the spec to 1.3B and recompute the cost/RAM/latency table.

### 0.3 Latency budget end-to-end smoke — `S`

Wire a Whisper-large-v3-turbo + NLLB-distilled-600M pipeline on a representative host. Measure stage latencies. Confirm <3 s typical from end-of-speech to "translation string ready". This anchors all later tuning decisions.

---

## Phase 1A — Straight upgrade (only if Phase 0.1 ✅)

### 1A.1 Bump core deps — `S`

- `discord.js` 14.14.1 → 14.26.3
- `@discordjs/voice` 0.16.1 → 0.19.2
- `@discordjs/builders` to current
- `@discordjs/rest` to current
- `discord-api-types` to current major
- `posthog-node` 4 → 5

`pnpm up` + run `tsc` + fix any breakage. Expect ~30 minutes of type adjustments.

### 1A.2 Replace `ephemeral: true` with `flags: MessageFlags.Ephemeral` — `S`

Six commands. Mechanical.

### 1A.3 v9 → v10 in `src/interactions.ts` — `S`

Two `REST({ version })` calls and one `discord-api-types/v9` import.

### 1A.4 Voice connection resilience — `S`

Add the `Disconnected` handler in `/join` per [`03-discord-modernization.md`](./03-discord-modernization.md) §3. Move the `receiver.speaking` listener so it's idempotent (don't double-attach on rejoin).

### 1A.5 `opusscript` → `@discordjs/opus` — `S`

Native module. Test under Docker for both arm64 and amd64 paths. Confirm CI passes.

### 1A.6 Drop `// @ts-ignore` on `voiceAdapterCreator` — XS

Likely removable after the discord.js bump.

### 1A.7 Misc audit fixes — `S`

- Make `HEARTBEAT_URL` `.optional()`.
- Add `EX` TTL or `/leave-on-guild-leave` cleanup to settings keys.
- Unlink TTS files after playback.
- Tighten `is.ts` to `instanceof GuildMember`.

**Phase 1A total**: ~3 days.

---

## Phase 1B — Python receive sidecar (only if Phase 0.1 ❌)

### 1B.1 Stand up py-cord receive service — `M`

A small Python service using `py-cord 2.6+` with `voice_recv` extension. Logs in with the same `BOT_TOKEN`. Receives `/voice-attach` REST calls from the Node bot ("please join channel X in guild Y for receive"). Per-user audio frames are accumulated, end-of-utterance detected, and shipped as a multipart upload to a new endpoint on the Node bot — `POST /audio` with `userId`, `guildId`, and the .wav body.

This keeps the Node bot as the single point of truth for user/guild state and Redis settings; Python is a thin "ear".

### 1B.2 Adapt the existing pipeline — `S`

The Node `/audio` handler runs the existing `recognizeRecording → translate → postCaption / readText` chain. Removes the `connection.receiver.speaking.on('start')` block from `/join` and replaces it with the REST-driven path.

### 1B.3 Coordinate single-bot login — `S`

A bot token can only have one gateway connection. Two solutions:
- **Two separate bot applications** ("Translator" for slash commands & sending; "Translator-Receive" for voice receive). Cleaner but doubles the per-guild add work.
- **One application, two tokens via per-shard split**. Not actually possible — one token per gateway.

The **two-application approach is recommended**. Make the receive app a "no slash commands" bot that auto-joins on REST trigger from the main bot.

### 1B.4 Cross-process auth — `S`

A shared HMAC secret in env (`SIDECAR_SECRET`) so the Python sidecar and Node bot can authenticate REST calls between each other.

### 1B.5 Compose & deploy — `S`

Add the `voice-recv` service to `docker-compose.prod.yml` and to the Docker build pipeline.

**Phase 1B total**: ~7–10 days.

---

## Phase 2 — Kurdish path (parallelizable with Phase 1A)

### 2.1 Add NLLB translation backend — `M`

- New `src/translators/nllb.ts` — implements the same interface as the existing `translate.ts`, calls the NLLB-API HTTP shape.
- Refactor `translate.ts` to dispatch on `TRANSLATION_BACKEND` env var.
- Add `nllb` service to `docker-compose.prod.yml` (`ghcr.io/winstxnhdw/nllb-api` or our own thin wrapper).
- Smoke-test `en → ckb_Arab` and `en → kmr_Latn`.

### 2.2 Extend `src/languages.ts` — `S`

Add `ckb` and `kmr` entries with `translatorCode`, `script`, `direction`. Update the slash-command target choices automatically (`/start` reads from this map).

### 2.3 New `/captions` command — `M`

- Slash command takes `channel: GuildChannel` + optional `variant: 'sorani'|'kurmanji'`.
- Persists to Redis under `captions.<guildId>`.
- Replies with confirmation including how to remove (`/captions-off`).

### 2.4 New `postCaption` processor — `M`

As designed in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) §6. EmbedBuilder, RTL handling, original English in footer. Permission-fail path produces a single in-voice-channel notice and stops trying for that channel until reconfigured.

### 2.5 Wire postCaption into `/join` — `S`

Replace (or run alongside) the `readText(...)` call in `src/commands/join.ts`. Decision per guild: if `/captions` is set, post a caption; if `/start` is also active for the user, do TTS too (multi-modal). Keeping both is cheap and lets a single deployment serve both products.

### 2.6 Bump Whisper model size — `S`

`stt/Dockerfile`: download `ggml-large-v3-turbo.bin` instead of `ggml-small.bin`. Bump `whisper-rs` and Rust toolchain. Verify host has the RAM (~1.6 GB resident).

### 2.7 Tune end-of-utterance silence — XS

`src/processors/recordAudio.ts` — `duration: 100` → `duration: 700`. Single-line change with material UX impact.

### 2.8 Strip filler before translation — `S`

In `recognizeRecording`'s post-processing, strip leading/trailing punctuation and a small list of English fillers (`um`, `uh`, `you know`, `like`). Reduces hallucinated Kurdish noise.

### 2.9 `/optout` per-user — `S`

A user can opt out of being captioned. Stored in Redis as `captions.optout.<guildId>.<userId>`. The `postCaption` flow checks this before sending.

### 2.10 Documentation — `S`

Update README with the new commands, the new MT backend, and the Kurdish dialect distinction. Important — users will not discover this without documentation.

**Phase 2 total**: ~6–8 days.

---

## Phase 3 — Polish & ops (post-launch)

### 3.1 Persistent TTS sidecar — `M`

If we keep TTS for the multilingual product, replace the `execa python3` per-utterance pattern with a long-lived Python service with the model resident in memory. Cuts TTS latency 5–10×.

### 3.2 Test scaffolding — `M`

Vitest + a fake Discord adapter + a fake STT/translator. Cover the `/join → recognize → translate → postCaption` happy path and the disconnect/rejoin path. Even a small suite catches the next round of regressions.

### 3.3 Cache cleanup job — `S`

Cron-style cleanup of `cache/rec` and `cache/tts` to bound disk.

### 3.4 Per-guild rate limiting — `S`

Discord's per-channel send limit is 5 msg / 5 s. Add a guard in `postCaption` that batches if N captions arrive within 1 s.

### 3.5 Caption permanence toggle — `S`

A `/captions` flag for "delete captions after N minutes" so privacy-conscious communities can have ephemeral captions.

### 3.6 Whisper-on-GPU optional — `M`

If a host has a GPU, swap the Rust whisper.cpp build for `whisper.cpp` with CUDA/Metal, or use `whisper-large-v3-turbo` via faster-whisper (Python). Latency drops from ~1 s to ~150 ms.

**Phase 3 total**: optional, ~1 week.

---

## Critical path

If everything goes well (Phase 0.1 ✅):

```
Phase 0 ── 2 d ──┬── Phase 1A ── 3 d ──┐
                 │                      ├── ship ── 1 d burn-in
                 └── Phase 2  ── 8 d ──┘
```

**~12 working days from "go" to "shipped"** in the optimistic branch.

If Phase 0.1 fails:

```
Phase 0 ── 2 d ── Phase 1B ── 10 d ── Phase 2 ── 8 d ── ship ── 1 d burn-in
```

**~21 working days** in the pessimistic branch (no parallelism because Phase 2 depends on a working receive path).

## Effort summary

| Phase | Optimistic | Pessimistic |
|-------|-----------:|------------:|
| 0 — De-risk | 2 d | 2 d |
| 1 — Modernize | 3 d (1A) | 10 d (1B) |
| 2 — Kurdish | 8 d | 8 d |
| 3 — Polish | optional | optional |
| **Total to launch** | **~13 d** | **~20 d** |

Add 25% schedule buffer for "you're going to be wrong about something" — reasonable target dates: **3 weeks (best case) to 5 weeks (worst case)** of focused engineering time.

## Definition of done

- [ ] Bot runs against Discord and reliably joins/leaves voice on a non-stage DAVE-enforced channel.
- [ ] `/captions #channel sorani` registered and persisted.
- [ ] An English speaker on voice produces a Sorani Kurdish embed in `#channel` within 3 s of finishing a phrase.
- [ ] Same with Kurmanji, Latin script.
- [ ] No reconnect loops or memory growth > 10% over a 30-minute soak.
- [ ] CI green (Docker images build for amd64 + arm64).
- [ ] README updated with new commands.
- [ ] `/captions-off` removes config cleanly.
- [ ] Per-user `/optout` works.

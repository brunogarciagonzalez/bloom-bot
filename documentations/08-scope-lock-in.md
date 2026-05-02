# 08 — Scope Lock-In

> _"And consult them in the matter; then when you have decided, place your trust in God."_

This document captures the product, architecture, and UX decisions made after the original study. Earlier docs (`01`–`07`) were exploration and recommendations; this one is **commitment**. Where this file disagrees with an earlier file, this one wins.

If you only read one document in this folder before writing code, it should be this one.

> **2026-05-02 deviation: opt-out descoped from v1.** The `/optout` and
> `/optin` commands and the `captions:optout:*` Redis keys described
> below (§2 "Privacy guards", §5 "/optout" command, §9 "Privacy
> posture", §10 row 6, etc.) are **not** being built in v1. The deploy
> target is a single close-knit private guild (WikiSubmission); per-user
> privacy gating is unnecessary there. The data model and pipeline are
> additive — re-introducing opt-out later is one Redis SET + one check
> in the in-process pipeline, no schema changes.

> **2026-05-02 deviation: `/captions setup` no longer requires Manage
> Channels.** The original §2 "Privacy guards" line called for the
> setup command to be admin-only. For a close-knit private guild
> where there isn't always an admin around, the gate was an active
> bottleneck. Anyone in the guild can now run `/captions setup`. The
> public `⚙ Captions channel set to #channel by @user.` audit line
> still posts, so accountability + Discord-native timeout/ban remain
> the anti-griefing tools. Same reasoning thread as the opt-out
> descope above.

> **2026-05-02 deviation: single Python bot, not Node + Python.** The
> §6 / §7 architecture below describes a Node orchestrator (slash
> commands) plus a Python sidecar (voice receive) talking over loopback
> HTTP. Both were implemented (Phase 4 in TypeScript, Phase 5 in
> Python), then thrown out and re-implemented as a single Python
> process living in `voice-recv/voice_recv/`. The motivation was the
> "two bots in the VC member list" UX cost vs. the rework cost — the
> user picked one-bot. Discord's "one gateway connection per token"
> constraint is satisfied because the gateway client and the voice
> receive both run in the same process. The §10 row 1 "two bot
> identities" decision is reversed. See `09 §Phase 5` for the unified
> spec.

---

## 1. The product, in one paragraph

A Discord bot that listens in **one voice channel at a time**, transcribes the English speech happening there, translates it into a target language chosen by whoever activated the bot, and posts the translation as **text captions** into a single configured Discord text channel. Activator-driven, single-target, single-VC-per-guild, text-only. No TTS, no spoken output, no reverse direction, no multi-VC concurrency in v1.

---

## 2. In v1 (the build)

- **Input**: English speech from any speaker in the bot's current voice channel.
- **Output**: Text captions posted as Discord embeds in a single text channel that the guild has configured up front.
- **Languages at launch**: Spanish (`spa_Latn`), Modern Standard Arabic (`arb_Arab`, RTL), Sorani Kurdish (`ckb_Arab`, RTL), Kurmanji Kurdish (`kmr_Latn`).
- **Activation model**: any guild member can run `/captions on target:<language>`; the bot joins their current VC and starts captioning into the configured text channel.
- **One bot, one guild, one VC, one target at a time.** That constraint is product-side, not technical — the architecture supports more (see §6) but the v1 surface does not expose it.
- **Privacy guards**: `/captions setup` requires `Manage Channels`; `/optout` is per-user and persistent across sessions.

## 3. Out of v1 — deferred, schema-compatible

These are intentionally _not_ shipped on day one but the data model and architecture leave room for them without rework:

- **Multi-target simultaneously per VC** (Spanish + Kurdish in parallel into the same or different channels).
- **Multi-VC simultaneously per guild** (would require additional bot identities — see §6).
- **Per-user TTS playback** (speaking the translation aloud back into the VC). Out of v1; the whole TTS subsystem is being deleted (§5) but the architecture allows reintroducing it as a separate renderer.
- **Caption auto-deletion / ephemeral channels** for privacy-conscious guilds.
- **Speaker diarization beyond the embed's "speaker name + avatar" affordance.**
- **Caption editing / corrections UI.**

## 4. Permanently dropped

These have no roadmap entry — they're cut, not deferred:

- **Reverse direction** (Kurdish/Spanish speech → English text). A different project; needs Kurdish ASR with non-trivial fine-tuning.
- **The original 5-language TTS product** (`/start`, `/stop`, `/languages` as currently implemented).

## 5. Permanently dropped from the existing codebase

This is what gets deleted from `src/` (and around it) on the new branch:

- The Coqui TTS pipeline (`requirements.txt` and the 137 pinned Python deps it pulls in, `src/processors/readText.ts`, `src/utils/AudioQueue.ts`, `src/utils/PlayerPool.ts`, the `cache/tts` directory, the TTS pre-warm in the `Dockerfile`).
- LibreTranslate as the MT engine (it doesn't support Kurdish; the `libretranslate` service in `docker-compose.prod.yml` goes too).
- `opusscript` voice receive in Node (`src/processors/recordAudio.ts` and the `connection.receiver.speaking.on('start', …)` block in `src/commands/join.ts`). Receive moves to Python.
- The `/start`, `/stop`, `/languages` slash commands as currently shaped. Replaced by the `/captions` surface in §7.

What survives the cut:
- `stt/` (the Rust whisper.cpp Actix server). Model gets bumped, otherwise unchanged.
- `.github/workflows/build-docker.yml` (multi-arch CI, useful as a starting template).
- The Redis `settingsStorage.ts` pattern (gets repurposed for caption state).
- The `env.ts` Zod env-validation pattern.
- `src/utils/telemetry.ts` (PostHog) and `src/utils/writeToLog.ts`.
- The `Dockerfile` skeleton and `docker-compose.prod.yml` shape (heavy edits, but the file shape carries).

## 6. Architectural decisions

### 6.1 Two-process architecture (Node + Python)

The Node bot owns slash commands, settings/state, and channel posting. A separate Python process using `py-cord 2.6+` with `voice_recv` owns voice receive. Forced by the DAVE blocker described in [`03-discord-modernization.md`](./03-discord-modernization.md) §1: `@discordjs/voice` 0.19.x audio receive is broken under DAVE; py-cord's receive works on the same channels. This is not a preference — Node-only is not an option as of 2026-03-02.

### 6.2 One bot identity, one VC per guild (Discord limit)

Discord enforces one voice connection per bot user per guild. v1 honors that limit rather than fighting it. If a guild later needs simultaneous captions for two VCs, the upgrade path is **a second bot identity** ("LiveTranslator-2" registered as a separate Discord application sharing the same backend), not a code change. This is documented as the upgrade path so the v1 design doesn't paint itself into a corner.

### 6.3 Single configured text channel per guild

`/captions setup channel:#vc-captions` is run once by an admin. From then on, every caption from every captioned VC in that guild lands in `#vc-captions`. The activator picks the **target language**, never the destination channel. This keeps the v1 mental model trivial: "the captions channel."

### 6.4 Activator picks the language

`/captions on target:spanish | sorani | kurmanji`. When the active language changes (someone runs `/captions off` then `/captions on target:sorani`, or the same activator switches with `/captions on target:sorani` while it's already on Spanish), the bot emits a system marker into the captions channel:

```
*— captions switched to Sorani Kurdish —*
```

This makes the channel readable as a transcript later, when scrollback contains multiple language stretches.

### 6.5 Stack

| Layer | Tech | Role |
|-------|------|------|
| Bot | Node 22 + TypeScript + discord.js 14.26.x | Slash commands, channel posting, orchestration |
| Receive sidecar | Python 3.12 + py-cord 2.6+ + voice_recv | DAVE-capable voice receive, end-of-utterance segmentation |
| STT | Rust + Actix + whisper-rs (whisper.cpp), `large-v3-turbo` | English speech → English text (translate-mode for non-English fallback) |
| MT | Python + FastAPI + ctranslate2, NLLB-200-distilled-600M (int8) | English text → target language text |
| State | Redis | Caption config per guild, opt-out set per user, transient runtime state |
| Telemetry | PostHog | Command usage; not voice content |

### 6.6 Data flow per utterance

```
speaker → DAVE-encrypted Opus → py-cord sidecar
                                     │ (decoded PCM, accumulate to end-of-utterance)
                                     ▼
                                STT service (returns English text)
                                     │
                                     ▼
                                Node bot /transcript endpoint
                                     │ (looks up active target, opt-out check)
                                     ▼
                                MT service (returns target-language text)
                                     │
                                     ▼
                                Discord embed in #vc-captions
```

Audio is shipped once (sidecar → STT). The transcript travels as plain text after that. End-to-end latency budget is in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) §7 and validated in Phase 1.4 of [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md).

## 7. Command surface (v1)

```
/captions setup channel:<text channel>          ← admin-only (Manage Channels), one-time per guild
/captions on target:spanish|sorani|kurmanji     ← activator's current VC becomes the captioned VC
/captions off                                   ← bot leaves the VC; captions stop
/captions status                                ← shows: configured channel, active VC (if any), active target
/optout                                         ← per-user, persistent; bot will not transcribe this user
/optin                                          ← reverses /optout
```

Implementation notes:
- `/captions on` with no target = error ("specify target:..."), don't fall back to a previous target — language is too consequential to default silently.
- `/captions on` while already on:
  - Same VC, different target → swap target, post the switch marker, no rejoin.
  - Different VC → leave old VC, join new one, post a "captions ended in #old, now active in #new with target Spanish" marker.
- `/captions setup` is required before `/captions on` will work; if not configured, `/captions on` returns a guided error pointing at `/captions setup`.

## 8. Adding more languages later

NLLB-200 supports 200 target languages from one model. Adding a language is a single row in `src/languages.ts`:

```ts
{ code: 'fr', displayName: 'French', icon: '🇫🇷',
  translatorCode: 'fra_Latn', script: 'latin', direction: 'ltr' }
```

The slash command's `target` choice list is generated from this map. No infra change, no model swap, no extra RAM, no extra latency budget. Discord's 25-choice cap is well past v1's needs.

Caveats worth knowing when adding languages:
- **Quality varies across NLLB's 200 languages.** High-resource (es, fr, de, pt, it, ja, zh, ar, ru, hi) is genuinely good. Low-resource ranges from rough to embarrassing. Spot-check before announcing.
- **RTL languages** (Arabic, Hebrew, Persian, Urdu, Sorani) all use the Kurdish RTL path — adding them is free.
- **Bidirectional text** in embeds (e.g., Arabic alongside an English speaker name) requires the Unicode RTL marker `‏` — already in the Kurdish renderer.

## 9. Privacy posture

- The activation reply to `/captions on` includes a one-line notice: _"Voice in this channel is now being transcribed and translated. Members can run /optout to exclude themselves."_
- `/optout` is per-user, per-guild. Persisted in Redis as `captions:optout:<guildId>:<userId>`. The receive sidecar drops frames from opted-out users; the Node bot also re-checks before posting (defense in depth).
- `/captions setup` requires `Manage Channels`. v1 does **not** require special permission for `/captions on`; this is a tradeoff against accessibility. If a guild wants tighter control they can role-gate the command via Discord's native command permissions UI.

## 10. Codebase decision (where this work happens)

**Same checkout, new branch, no remote.** The original remote (`git@github.com:wotschofsky/discord-live-translator.git`) is removed from this clone. A new branch (`vc-captions-mvp`) becomes the line of development. Main is left intact as a frozen reference of the upstream codebase at audit time.

This is pragmatically a **fork-and-gut** rather than a classic reuse: roughly 60% of `src/` is deleted on the new branch (TTS, opusscript, audio queue, player pool, libre adapter, old commands), and what remains is rewritten on top of the surviving Rust STT service, the CI workflow, and the Redis/env patterns. The doc folder we built is the most durable deliverable of the audit phase and carries forward unchanged.

## 11. Open questions resolved here

This section closes out [`07-risks-and-open-questions.md`](./07-risks-and-open-questions.md) §"Open questions to bring to the user":

| # | Question | Decision |
|---|----------|----------|
| 1 | Sorani vs. Kurmanji default | Both supported at launch; activator picks per session; no default needed |
| 2 | Self-host vs. cloud MT | Self-host NLLB-200-distilled-600M; translator adapter is the boundary so swap is one config change |
| 3 | GPU available | No (CPU-only target host); plan for `large-v3-turbo` Whisper on CPU |
| 4 | Multilingual TTS retention | Dropped. v1 is text-only. TTS subsystem deleted. |
| 5 | Stage-only fallback | Rejected. Python receive sidecar handles non-stage VCs under DAVE. |
| 6 | Permission model for `/captions on` | Open to all members; `/captions setup` (admin-only) is the privacy gate. Guilds can role-gate via Discord-native command permissions. |
| 7 | Caption persistence | v1: captions are persistent like any other channel message. Auto-expiry deferred. |
| 8 | Hosted product (`livetranslator.xyz`) impact | Out of scope. Remote is removed; this is a fresh build line. |

Open questions that **remain**:

- **NLLB-600M Kurdish quality with native speakers**. Risk R2 from `07`. Spot-check is Phase 1.2 in `09`. If unacceptable, we upgrade to `distilled-1.3B` (+3 GB RAM, +1 vCPU) before launch.
- **End-to-end latency on the actual target host**. Risk R3 / `06`. Validation is Phase 1.4 in `09`.
- **DAVE receive smoke-test outcome on py-cord 2.6+**. Believed to work based on community reports; Phase 1.1 in `09` is the empirical confirmation. If it fails, all of v1 is blocked and we revisit.

---

_Decisions in this document supersede any conflicting recommendations in earlier files. The phased delivery plan is in [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md)._

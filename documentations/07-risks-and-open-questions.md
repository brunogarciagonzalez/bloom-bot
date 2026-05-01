# 07 — Risks & Open Questions

The honest "what could go wrong, what do we not yet know" list. Tracked here so they get answered explicitly before commitments.

## High-impact risks

### R1 — DAVE receive remains broken on Node side

**Likelihood**: Medium. Active issue ([discord.js #11419](https://github.com/discordjs/discord.js/issues/11419)) with PR open but unmerged.

**Impact**: Schedule slips by ~7 days (Phase 1B cost) and we maintain a Python sidecar long-term.

**Mitigation**: Phase 0.1 proof-of-receive smoke test. If the upstream fix lands during work, drop the sidecar and revert.

### R2 — NLLB-600M Kurdish quality is unacceptable to native speakers

**Likelihood**: Medium. NLLB Kurdish coverage is real but not stellar; subjective satisfaction may be low for technical or religious topics.

**Impact**: We spend more (1.3B model needs more RAM, or a cloud API budget) or the product is "captions but bad."

**Mitigation**: Phase 0.2 spot-check with Kurdish-speaking reviewers _before_ committing infra. Have an upgrade path in the translator adapter so swapping engines is a one-line config change.

### R3 — Whisper still produces enough hallucinations to make captions noisy

**Likelihood**: Medium-low at `large-v3-turbo`, higher at `small`.

**Impact**: Captions look unprofessional even when MT is correct. "Trust" damage.

**Mitigation**: Bump model size, raise the silence threshold for cleaner segments, strip filler words, and as a Phase 3 task add a confidence threshold (whisper.cpp exposes `no_speech_prob`).

### R4 — Discord changes the rules again

DAVE was a major shift; future ones (mandatory bot SDK changes, deprecation of receive entirely, new gateway version) are plausible.

**Mitigation**: Keep the Python sidecar option warm even if we don't use it day-1. Subscribe to Discord developer changelog. Keep dependencies on a quarterly bump cadence rather than letting them rot to 14+ months again.

### R5 — Privacy / consent

A bot that automatically transcribes every voice utterance into a public text channel is a privacy event.

**Mitigation**: Make `/captions` opt-in per guild. Add `/optout` per user. Display a notice in the bot's response to `/captions` that voice will be transcribed. Possibly require a moderator-level permission on `/captions` so any guild member can't silently start logging others.

## Medium-impact risks

### R6 — Coqui TTS abandonment bites the multilingual product

If we keep the existing 5-language TTS paths, `TTS==0.22.0` is on borrowed time. The community fork `coqui-tts` is maintained but slower-moving. New PyTorch versions may stop being compatible.

**Mitigation**: Migrate to `coqui-tts` fork during Phase 3. Or, more strategically, replace Coqui with a smaller hosted neural TTS (Piper, MeloTTS). Out of scope for the immediate Kurdish goal.

### R7 — `opusscript` lock-in on macOS dev

The original justification for `opusscript` was macOS arm64 incompatibility. That has since been fixed in `@discordjs/opus` (native prebuilds for darwin-arm64 are published). If the team is still on a stale Node or installs without rebuilding, devs may hit native-module errors.

**Mitigation**: Document `pnpm rebuild @discordjs/opus` in the dev README; pin a Node version (`.nvmrc`).

### R8 — Heartbeat URL is required-by-zod, optional-by-code

Currently `z.string().url()` (no `.optional()`) but read inside an `if (env.HEARTBEAT_URL)`. Means the bot can't boot without a value, even though it doesn't need one. Trivial to fix; included in 1A.7.

### R9 — Container image is 5 GB

That's a lot of pull bandwidth for every CI build. With TTS removed for the Kurdish product, image goes back under 1 GB.

**Mitigation**: Build two image variants — `bot-with-tts` and `bot-text-only` — driven by a build-arg. Phase 3 nice-to-have.

## Open questions to bring to the user

These are the ones I can't decide alone:

1. **Sorani vs. Kurmanji default**: which is the user's primary audience? (See [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) §2 for the trade-off.)
2. **Self-host vs. cloud API for translation**: is there a budget for cloud, or do we treat this as community/hobby infrastructure where every dollar counts?
3. **GPU available**: yes/no? Determines whether we plan for `large-v3-turbo` on CPU or `large-v3` on GPU.
4. **Multilingual product retention**: do we keep the existing 5-language TTS paths working, or is this becoming a Kurdish-text-only bot? Removing TTS simplifies the build dramatically.
5. **Stage-only fallback acceptable?** If DAVE remains broken on Node and we decide not to build a Python sidecar, is restricting the bot to Stage channels viable for the user's use case?
6. **Permission model for `/captions`**: should it require `Manage Channels` (so only mods can enable transcription)? Default would be yes, for privacy reasons.
7. **Caption persistence**: should captions be deletable/auto-expire? Some communities will want ephemeral captions for privacy.
8. **Existing hosted product (`livetranslator.xyz`) impact**: are these changes for a self-host fork, or will they ship to the hosted bot too? The latter is a much larger surface and needs a graduated rollout.

## What I'd want to validate next

In rough priority order:

1. **DAVE receive** working end-to-end with `@discordjs/voice` 0.19.2 against a live channel. If yes, the project is straightforward. If no, we're committing to a multi-process architecture.
2. **NLLB-600M en→ckb_Arab quality** on representative voice-chat sentences. A single afternoon of human review prevents a wasted week of plumbing.
3. **End-to-end latency** with the simplest possible vertical slice — Whisper-turbo + NLLB-600M on the actual target host. Numbers should match the budget in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) §7. If they don't, we re-spec hardware before continuing.
4. **Translator hot-swap**: confirm the NLLB-API HTTP shape is stable enough that we can swap to a cloud API later without touching the bot code, by pushing the dispatch into a single adapter module.

These four answers are the minimum to commit to a delivery date.

## Things explicitly out of scope (for now)

- **Kurdish voice → English text** (reverse direction). Requires Kurdish ASR with non-trivial fine-tuning. Different project.
- **Kurdish TTS** (saying the Kurdish translation aloud). The community has open-source options (Sorani Kurdish TTS models on Hugging Face) but quality is uneven and the user's stated goal is text, not voice.
- **Multi-target captions in one guild** (e.g., simultaneous Sorani + Kurmanji + Spanish embeds). Possible but requires fan-out logic in `postCaption`. Phase 3+ if requested.
- **Caption editing / corrections UI**. Nice for accessibility products; out of scope.
- **Speaker diarization** (keeping different speakers' captions visually distinct). The embed already shows the speaker's name and avatar; that's enough.

---

_"And say: My Lord, increase me in knowledge."_ — anything in this study that turns out wrong on contact with reality should be treated as an invitation to revise the plan, not as a finished judgment._

# 04 — Kurdish Output Design

This file is about Goal 2: when an English speaker is on voice, the bot writes Kurdish text in real time into a Discord text channel.

It is the more interesting of the two goals because it is open-ended — there are real choices about dialect, script, where the text appears, how it's styled, and which model produces it.

## 1. Reframing the goal

The user's words: _"allow for realtime kurdish text to be written when people are speaking english in the voice chat."_

That sentence implies four design constraints:
1. **Direction**: source = English voice; target = Kurdish text. Reverse direction (Kurdish voice → English text) is **not** in scope and will require ASR for Kurdish — a separate, larger investment.
2. **Modality**: text out, not voice. The TTS subsystem becomes optional/removable.
3. **Realtime**: must feel like captions. Subjectively that's <2 s end-to-end after the speaker stops a phrase, ideally <1 s.
4. **Channel**: Discord text channel — not voice, not DM, not external app.

This shape is _easier_ than the existing voice-to-voice flow. Three of the four expensive stages collapse: TTS removed; audio playback removed; audio queue removed.

## 2. Which Kurdish?

There is no single Kurdish. The two practical choices for written output are:

| Variant | ISO | Speakers (rough) | Script | Direction |
|---------|-----|------------------|--------|-----------|
| **Sorani / Central Kurdish** | `ckb` | ~9–10 M (Iraq, Iran) | Arabic-derived | RTL |
| **Kurmanji / Northern Kurdish** | `kmr` | ~16–20 M (Turkey, Syria, Armenia) | Latin (post-1932 reform) | LTR |

There are also Pehlewani (`hac`) and Zazaki (`zza`), which most translation models do not support. Ignore those.

**Recommendation**: support _both_ `ckb_Arab` and `kmr_Latn` from day one and let the user pick at `/start` time. Reasons:
- The community is split; defaulting to one alienates the other half.
- The MT model we want (NLLB-200) handles both natively at no extra cost.
- The change vs. supporting only one variant is a single map entry plus a single dropdown choice.

If we _must_ pick one default, **Sorani (`ckb`)** is the more common choice for "Kurdish text on the internet" — it's the one Google Translate gives you when you say "Kurdish" without further qualification, and it's the dialect with more digital tooling. Kurmanji has more L1 speakers globally but writes in Latin, which feels less like "Kurdish text" to many users.

## 3. Translation engine — the core decision

We need `en → ckb_Arab` and `en → kmr_Latn`. Options:

### Option A — Self-hosted **NLLB-200** (recommended)

Meta's _No Language Left Behind_ ([paper](https://research.facebook.com/publications/no-language-left-behind/), [model card](https://huggingface.co/facebook/nllb-200-distilled-600M)) supports 200 languages including both Kurdish variants out of the box. Language codes:
- `ckb_Arab` — Central Kurdish, Arabic script
- `kmr_Latn` — Kurmanji, Latin script

Variants:
- `nllb-200-distilled-600M` — fits comfortably on CPU (~2.4 GB), translates a short sentence in ~200–600 ms with `ctranslate2` int8 quantization.
- `nllb-200-distilled-1.3B` — better quality, ~5 GB, ~500 ms–1.2 s.
- `nllb-200-3.3B` — best, needs GPU or beefy CPU; ~12 GB.

For realtime captions on short utterances, **distilled-600M with `ctranslate2` int8** is the right starting point. Quality is "good enough to follow the conversation"; latency is well under our budget.

Productionized via [`winstxnhdw/nllb-api`](https://github.com/winstxnhdw/nllb-api) — small FastAPI wrapper, drop-in replacement for the LibreTranslate HTTP shape, ships a Docker image. Or we run our own minimal Python service following the same pattern.

**Pros**: free, offline, predictable latency, both Kurdish variants supported, swap-in for the existing `TRANSLATION_HOST` HTTP contract.

**Cons**: Kurdish is mid-tail in NLLB's training mix; quality is good for everyday dialogue and weaker on technical/religious vocabulary. Bigger models close that gap.

### Option B — Cloud APIs

**Google Cloud Translation v3** supports Kurdish (Sorani) as `ckb`. Quality is generally the strongest of the cloud options for Kurdish.

**Azure Translator** supports Kurdish (Northern, Latin) as `ku` and Kurdish (Central) as `kmr`. (The codes are confusing — Azure uses `ku` for what NLLB calls `kmr_Latn`.)

**DeepL** does **not** support Kurdish as of April 2026.

**OpenAI / Anthropic / Gemini LLMs** all handle conversational English-to-Kurdish well, especially when you give them a system prompt with the dialect spelled out. Latency 600 ms–2 s. Good fluency, occasional drift on proper nouns. Not free.

Pros of cloud: best quality on rare vocabulary, no infrastructure.
Cons: per-character or per-token cost (a busy guild can rack up real money fast — a back-of-envelope for ten active speakers averaging 4 utterances/minute over a 2-hour session is ~3,500 short translations per session), data leaves the host's environment, and you inherit upstream rate limits.

### Option C — Argos/LibreTranslate community Kurdish models

[community.libretranslate.com](https://community.libretranslate.com/t/language-support/59) has standing requests for `ckb` but no first-party model in the LibreTranslate-Models repo as of April 2026. There are a few community-trained `ckb` models on Hugging Face but quality is uneven and they're not maintained. Not recommended unless the team has bandwidth to fine-tune one.

### Decision

Default to **Option A (self-hosted NLLB-200 distilled-600M, int8 via ctranslate2)**. Make `TRANSLATION_HOST` swappable so a host can opt into Option B if quality is critical and budget exists. The bot's translate.ts shouldn't care _which_ engine answers — it only cares about the JSON contract.

The engine swap is the single most important architectural change for this goal.

## 4. Source-side ASR — leave it alone

The Rust STT service is already configured with `set_translate(true) + set_language("en")`. That means whatever the speaker says, Whisper produces English. For the stated goal (English speakers → Kurdish text), this is exactly correct: the only thing that ever reaches the translator is English.

What changes for English-only input:
- **Bump model size**: `ggml-small` → `ggml-large-v3-turbo` if the host has the RAM (~1.6 GB) and CPU. Small Whisper has a noticeable WER on short, noisy voice-chat utterances. `large-v3-turbo` is the sweet spot — close to v3 quality at 2× the speed.
- **Loosen the silence end-of-utterance**: 100 ms → 700 ms. Translators benefit from full sentences. See [`02-current-state-audit.md`](./02-current-state-audit.md) §5.

These are independent of the Kurdish change but materially affect output quality.

## 5. Where does the Kurdish text appear?

Three options, in order of effort:

### A. Bot replies in a designated text channel (recommended)

Add a new slash command:

```ts
/captions <channel> [variant]
```
- `channel`: a `#text-channel` mention. Bot stores it per-guild in Redis under `captions.<guildId>` → `{ channelId, variant }`.
- `variant`: `sorani` (default) or `kurmanji`.

When a translation is produced, the bot sends a styled embed:

```
[🇺🇸 → 🟨🔴🟢] @speaker (originalEnglish)
کوردی: ئەمە نموونەیە
```

The embed has the original English in a smaller field beneath the Kurdish translation. RTL is handled by Discord automatically when the string starts with a strong-RTL character — Sorani text does. To make it bulletproof, prepend `‏` (right-to-left mark) to the Kurdish field.

This is the right choice because:
- It's the lowest friction for users — no extra apps, no overlay.
- It's discoverable — anyone in the guild can scroll back through the captions.
- It scales — Discord text-channel rate limit is 5 messages/5 seconds per channel, which is comfortable for caption traffic.

### B. Per-user DMs

Each user gets translations DMed. Not recommended — DM channels open and rate-limit per-target, and people receiving captions in DMs is socially weird.

### C. Live overlay via a separate web app

A web page subscribes to a websocket and renders captions on a stream overlay. Much more work; only worth it if there's a streaming use case.

**Recommendation: build A first.** It's small and useful. C can be layered on later.

## 6. New & changed code surface

A complete map of what gets added/changed for Goal 2 (assumes Goal 1 is unblocked):

### `src/languages.ts`

```ts
ckb: {
  icon: '🟨🔴🟢',
  displayName: 'Kurdish (Sorani)',
  translatorCode: 'ckb_Arab',  // NLLB FLORES-200 code
  script: 'arab',
  direction: 'rtl'
},
kmr: {
  icon: '🟨🔴🟢',
  displayName: 'Kurdish (Kurmanji)',
  translatorCode: 'kmr_Latn',
  script: 'latn',
  direction: 'ltr'
}
```

The `translatorCode` field already exists; the `script`/`direction` fields are new and consumed only by the embed renderer.

### `src/processors/translate.ts`

Today the request body is `{ q, source: 'en', target }`. NLLB-API uses the same FLORES-200 codes natively if we use `winstxnhdw/nllb-api`; LibreTranslate uses its own short codes. The translator selection is governed by `TRANSLATION_HOST`. Two options:

1. **Adapter approach**: introduce `src/translators/{libretranslate,nllb}.ts` with a common interface; pick at boot via `TRANSLATION_BACKEND=nllb|libretranslate` env var. Cleanest. ~50 lines.
2. **Stick to LibreTranslate API**: run [LibreTranslate with a community Kurdish model](https://community.libretranslate.com/t/language-support/59) (uneven quality) or run [`libretranslate-init`](https://github.com/LibreTranslate/argos-translate-cli) with Argos + a custom Kurdish model. More fragile; not recommended.

Choose option 1.

### New: `src/processors/postCaption.ts`

```ts
export async function postCaption(
  client: Client,
  guildId: string,
  speaker: GuildMember,
  englishText: string,
  translation: { text: string; variant: 'ckb'|'kmr'; direction: 'rtl'|'ltr' }
) {
  const config = await captionsStorage.get(guildId);
  if (!config) return;

  const channel = await client.channels.fetch(config.channelId);
  if (!channel?.isTextBased()) return;

  const rtlMark = translation.direction === 'rtl' ? '‏' : '';

  await channel.send({
    embeds: [
      new EmbedBuilder()
        .setAuthor({
          name: speaker.displayName,
          iconURL: speaker.displayAvatarURL()
        })
        .setDescription(rtlMark + translation.text)
        .setFooter({ text: englishText })
        .setColor(0xCE1126)  // Kurdistan flag red
    ]
  });
}
```

Wired into `src/commands/join.ts` in place of (or alongside) the existing `readText(...)` call.

### New: `/captions` command

`src/commands/captions.ts` — sets the per-guild caption channel and default variant. ~40 lines mirroring the shape of `/start`.

### New: storage helper for caption config

Either extend `settingsStorage.ts` or add `captionsStorage.ts`. Single Redis key per guild: `captions.<guildId>` → `{ channelId, variant }`.

### Compose / env updates

```yaml
nllb:
  image: ghcr.io/winstxnhdw/nllb-api:latest
  restart: always
  environment:
    - APP_PORT=7860
    - WORKER_COUNT=2
```

Bot `TRANSLATION_HOST=http://nllb:7860`, `TRANSLATION_BACKEND=nllb`.

LibreTranslate can be removed from the prod compose for the Kurdish-only product, or kept for the multilingual product behind a feature flag.

## 7. Latency budget — Kurdish path

Stage-by-stage on a CPU-only host:

| Stage | Min | Realistic | Worst |
|-------|-----|-----------|-------|
| Voice end-of-utterance silence (700 ms cfg) | 700 ms | 700 ms | 700 ms |
| WAV write | 5 ms | 10 ms | 30 ms |
| HTTP to STT, Whisper-large-v3-turbo, 3 s clip | 600 ms | 1100 ms | 2500 ms |
| HTTP to NLLB, distilled-600M int8 | 150 ms | 350 ms | 800 ms |
| Discord `channel.send` round trip | 80 ms | 150 ms | 400 ms |
| **Total wall-clock from "stops talking" to "caption visible"** | **~1.5 s** | **~2.3 s** | **~4.5 s** |

Three knobs to tighten this if we need to:
1. Cut silence threshold back to 400–500 ms (live-captioning bots typically use 400 ms).
2. Move STT to GPU (Whisper-large goes 5–10× faster on a 4 GB+ GPU).
3. Move NLLB to GPU or replace with a smaller model.

For a hobby host, 2.3 s feels like captions. For broadcast quality, GPU is the answer.

## 8. Quality — what we will and won't get

What NLLB-200 distilled-600M does well on `en → ckb_Arab`:
- Everyday conversational English.
- Common nouns, verbs, places, basic numbers.

What it does poorly:
- Religious/ritual vocabulary may not match the register a Kurdish-speaking community expects.
- Proper nouns transliterated inconsistently between sentences.
- English filler ("um", "you know") sometimes hallucinated as real Kurdish words.
- Slang and idioms are weak.

Mitigations:
- Strip Whisper's punctuation noise + filler ("uh", "um", "you know") before translation.
- Add a small post-processing dictionary for proper nouns commonly used in the user's community.
- For higher quality, upgrade to `nllb-200-distilled-1.3B` (RAM permitting) or call a cloud API.

## 9. Edge cases & operational notes

- **Multiple simultaneous speakers**: each user fires their own `speaking start`. Captions interleave in the text channel by arrival order, which is fine; users can prefix the speaker name (the embed already does this).
- **Speaker not in `/start` flow**: today the bot drops audio with no preferences. For captions, the right behavior is _opposite_ — caption everything that comes through voice into the configured channel as long as `/captions` has been set, regardless of the speaker's individual settings. This is a meaningful semantic shift; document it in the `/captions` help text.
- **Privacy**: voice transcripts will appear in plain text in the channel. Communities should consent. Consider an `/optout` per-user that suppresses captions for that user's speech.
- **Profanity / safety**: NLLB will translate slurs faithfully. If the bot is to be deployed publicly, plan a content-moderation pass on the English before translation.
- **Long utterances**: cap at ~30 s of audio per chunk. Whisper.cpp will happily process more, but a single stuck chunk delays the visible caption substantially. The existing 100 ms-silence config already prevents this in practice but should be made explicit.

## 10. Acceptance criteria for "Kurdish text works"

A change is "done" when, on a non-stage voice channel:

1. `/captions #my-channel sorani` registers and replies with success.
2. An English-speaking user joins voice and says "Hello, my name is Bruno."
3. Within 3 s, the configured text channel receives an embed showing the Sorani translation in Arabic script with the original English in a footer.
4. Switching `/captions #my-channel kurmanji` and repeating produces a Latin-script Kurmanji caption.
5. The bot remains in voice for >30 minutes without reconnect-loops or memory growth >10%.
6. With three speakers talking concurrently, captions for all three appear in the text channel within the same 3 s window each.

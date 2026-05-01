# 01 — Architecture (As-Built)

This is a faithful, line-level description of the system as it lives in the repo today. No prescription, no opinions — just what's there.

## High-level shape

```
                          ┌──────────────────────────────────────┐
                          │              Discord                 │
                          │   (Gateway + Voice WebSocket + UDP)  │
                          └────────────────┬─────────────────────┘
                                           │
                                           ▼
                          ┌──────────────────────────────────────┐
                          │          Bot container               │
                          │   Node 20 + discord.js 14.14.1       │
                          │   @discordjs/voice 0.16.1            │
                          │   ┌──────────────────────────────┐   │
                          │   │ slash-cmd handlers (TS)      │   │
                          │   │ voice receive → opusscript   │   │
                          │   │ wav writer → /app/cache/rec  │   │
                          │   │ AudioQueue + PlayerPool      │   │
                          │   │ python3 child process for TTS│   │
                          │   └──────────────────────────────┘   │
                          └─────┬───────────┬───────────┬────────┘
                                │           │           │
                  HTTP POST .wav│           │JSON       │spawn python3
                                ▼           ▼           ▼
                         ┌──────────┐  ┌──────────┐  ┌────────────┐
                         │  STT     │  │  Libre   │  │ Coqui TTS  │
                         │ (Rust /  │  │Translate │  │ (in bot    │
                         │ Actix +  │  │ (Python  │  │ container) │
                         │ whisper- │  │ Argos /  │  │ writes wav │
                         │ rs)      │  │ OpenNMT) │  │ to cache   │
                         └──────────┘  └──────────┘  └────────────┘
                                │
                                │ (Redis stores per-user target lang)
                                ▼
                            ┌────────┐
                            │ Redis  │
                            └────────┘
```

## Container/process inventory (`docker-compose.prod.yml`)

| Service | Image | Purpose |
|---------|-------|---------|
| `bot` | `ghcr.io/wotschofsky/discord-live-translator` | Discord client, voice send/receive, orchestration, **TTS executes inside this container** |
| `stt` | `ghcr.io/wotschofsky/discord-live-translator/stt` | HTTP server wrapping whisper.cpp |
| `libretranslate` | `libretranslate/libretranslate:v1.3.11` | Argos-based NMT, loaded with `de,en,es,fr,it` |
| `redis` | `redis:alpine` | Per-user target language preference |

Note: there is **no Kurdish anywhere** in this list. The Argos models loaded at boot are hard-coded.

## Bot container (Node)

### Entry point — `src/app.ts`

```ts
const client = new Discord.Client({
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
  shards: 'auto'
});
```
- Two intents only. No `MessageContent`, no `GuildMessages` — the bot is fully slash-command driven and never reads messages.
- `shards: 'auto'` (added in commit 14adee5) — fine for now; only matters once the bot is in 2,500+ guilds.
- `interactionCreate` dispatches to six handlers: `/join`, `/leave`, `/start`, `/stop`, `/status`, `/languages`.
- `client.on('error', console.error)` — there is no other top-level resilience.
- Heartbeat: a 60-second `setInterval` POSTs to `HEARTBEAT_URL` if set. Added in commit 6c8a78a.
- Telemetry: `posthog-node` v4.4.1 captures every command invocation with `userId` + guild group.

### Slash commands — `src/commands/*.ts`

All six commands are built with `@discordjs/builders` `SlashCommandBuilder`. Registration happens in `src/interactions.ts`.

- **`/join`** ([`src/commands/join.ts:24-114`](../src/commands/join.ts)) — the heart of the bot. Joins voice channel, plays `audio/connect.mp3`, then attaches a single `connection.receiver.speaking.on('start', userId => ...)` listener. For each `start` event:
  1. `recordAudio(receiver, userId)` writes `cache/rec/<userId>_<ts>.wav`.
  2. Looks up the user's target language in Redis (`settingsStorage.get`). If none → drop.
  3. `recognizeRecording(fileName)` POSTs the .wav to STT, gets back text.
  4. `translate(originalText, languages[target].translatorCode)` if target ≠ en.
  5. `readText(connection, translatedText, target)` runs Coqui TTS and queues the resulting wav into `audioQueue`.
- **`/start <target>`** ([`src/commands/start.ts`](../src/commands/start.ts)) — writes `{target}` to Redis under key `settings.<guildId>.<userId>`.
- **`/stop`** ([`src/commands/stop.ts`](../src/commands/stop.ts)) — deletes the Redis key.
- **`/status`** — reads it back.
- **`/leave`** — plays `audio/disconnect.mp3`, then `connection.destroy()`.
- **`/languages`** — static list rendered from `src/languages.ts`.

### Slash command registration — `src/interactions.ts`

```ts
const rest = new REST({ version: '9' }).setToken(token);   // initGuildCommands
const rest = new REST({ version: '10' }).setToken(token);  // initGlobalCommands
```
The two functions disagree on REST API version — `v9` for guild commands, `v10` for global. v9 is deprecated. Tracked in [`02-current-state-audit.md`](./02-current-state-audit.md).

### Voice receive — `src/processors/recordAudio.ts`

```ts
const encoder = new OpusScript(16000, 1);   // pure-JS opus, slow
const opusStream = receiver.subscribe(userId, {
  end: { behavior: EndBehaviorType.AfterSilence, duration: 100 }
});
const decodingStream = new OpusDecodingStream({}, encoder);
const fileWriter = new FileWriter(fileName, { channels: 1, sampleRate: 16000 });
await pipeline(opusStream, decodingStream, fileWriter);
```
- 16 kHz mono — exactly what Whisper wants, so no resample later.
- `AfterSilence: 100ms` — VAD threshold. Aggressively short; produces short clips at the cost of fragmenting natural sentences.
- `opusscript` is pure-JS. The comment says "due to lack of support for macOS arm64" but that was the 2023 state of `@discordjs/opus`; that constraint no longer holds.

### STT call — `src/processors/recognizeRecording.ts`

A trivial `fetch(env.STT_HOST, { method: 'POST', body: audio })`, then `fs.unlink(fileName)`. The STT service returns plain text.

### Translation call — `src/processors/translate.ts`

```ts
fetch(`${env.TRANSLATION_HOST}/translate`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ q: text, source: 'en', target })
});
```
- Source is **hardcoded `'en'`**. The pipeline assumes everything that reaches the translator is already English. (Whisper is doing that conversion — see STT section below.)

### TTS — `src/processors/readText.ts` + `src/lib/tts/read_text.py`

- Bot spawns `python3 src/lib/tts/read_text.py --model <coqui-model> --text "<msg>" --output <wav>` per utterance.
- Uses `execa` dynamically imported (`const { execa } = await import('execa')`) because `execa` is ESM-only.
- The Coqui model is selected per language via `languages[lang].ttsModel`.
- After the .wav is written, `audioQueue.play(connection, fileName)` queues it; the `AudioQueue` plays files sequentially per voice channel via a guild-scoped `AudioPlayer` from `PlayerPool`.

### Persistence — `src/utils/settingsStorage.ts`

```ts
private redis = env.REDIS_URL ? new Redis(env.REDIS_URL) : new Redis();
```
- ioredis 5.3.2.
- Single key shape: `settings.<guildId>.<userId>` → `{ target: <lang code> }`.
- No TTL. Stale entries persist forever.

### Languages — `src/languages.ts`

```ts
const languages = {
  en: { icon: ':flag_us:', displayName: 'English', translatorCode: 'en', ttsModel: 'tts_models/en/ljspeech/vits' },
  de: { ... thorsten/vits },
  fr: { ... mai/tacotron2-DDC },
  es: { ... mai/tacotron2-DDC },
  it: { ... mai_female/vits }
} as const;
```
Adding Kurdish requires extending this map and the LibreTranslate `LT_LOAD_ONLY` env var.

### Env — `src/env.ts`

```ts
BOT_TOKEN: z.string(),
CLIENT_ID: z.string().optional(),
GUILD_ID: z.string().optional(),
LOG_PATH: z.string().optional(),
POSTHOG_API_KEY: z.string().optional(),
POSTHOG_HOST: ... default('https://app.posthog.com'),
REDIS_URL: z.string().optional(),
STT_HOST: z.string(),
TRANSLATION_HOST: z.string(),
HEARTBEAT_URL: z.string().url()
```

`HEARTBEAT_URL` is declared as required `.url()` but `app.ts` reads it inside `if (env.HEARTBEAT_URL)` — it is required at boot but optional in behavior. Mild inconsistency.

## STT container (Rust)

### `stt/src/main.rs`

```rust
lazy_static! {
    static ref WHISPER: WhisperContext = WhisperContext::new_with_params(
        env::var("MODEL_PATH").expect(...).as_str(),
        WhisperContextParameters::default()
    ).expect("failed to load model");
}
```
- One global Whisper context loaded at boot from `MODEL_PATH=models/ggml-small.bin` (set in `stt/Dockerfile`).
- `whisper-rs 0.10.0` — bindings to whisper.cpp.

```rust
let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
params.set_n_threads(cmp::min(4, num_cpus::get() as i32));
params.set_translate(true);          // <-- key
params.set_language(Some("en"));     // <-- key
```

**This is the most consequential pair of lines in the entire repo for the Kurdish goal.**

- `set_translate(true)` tells whisper.cpp: "regardless of source language, output English."
- `set_language(Some("en"))` claims the source is English. With `translate=true` the language hint is mostly used as a constraint on the decoder.
- The combination means the STT step always emits English. The "translation" the bot does at the next step (`LibreTranslate`) is therefore strictly **English → other**.

For the Kurdish use case where _all input is English speakers_, this is exactly the right shape — Whisper transcribes English and the next step has to ship the English string off to a translator that can produce Kurdish.

### `stt/Dockerfile`

- Builds against `rust:1.71-slim-bookworm` (June 2023 toolchain; current Rust stable is several major releases later).
- Downloads `ggml-small.bin` from `huggingface.co/ggerganov/whisper.cpp`. Small is ~466 MB and gives reasonable English ASR quality but is a clear weak link on noisy voice-chat audio.
- HTTP server on `0.0.0.0:8000`, single endpoint `POST /`.

## TTS subsystem

- Lives **inside the bot container**, not its own service. The `Dockerfile` installs Python 3.11 alongside Node and pip-installs `requirements.txt` (137 deps including `torch==2.1.2`, `TTS==0.22.0`, `transformers==4.38.0`).
- `src/lib/tts/preload_models.py` is run during `docker build` to download all five Coqui models into the image. This makes the image large.
- For the Kurdish-text-only goal, **the entire TTS subsystem can be removed** — see [`04-kurdish-output-design.md`](./04-kurdish-output-design.md).

## Build & deploy

- `package.json` engines: Node 20.
- `build.sh` copies `src/lib` to `dist/` and runs `tsc`.
- CI: `.github/workflows/build-docker.yml` builds amd64 + arm64 images for both `bot` and `stt`, pushes to GHCR, merges into a multi-arch manifest. Recently moved to `ubuntu-24.04-arm` GitHub-hosted ARM runners (commit fe9935a).
- CodeQL scan on push.

## Secrets & config

`.env.example` exposes the surface: `BOT_TOKEN`, `CLIENT_ID`, `GUILD_ID`, `LOG_PATH`, PostHog, `REDIS_URL`, `STT_HOST`, `TRANSLATION_HOST`, `HEARTBEAT_URL`. No other external services.

## Latency budget (theoretical, today)

A round trip — user finishes speaking → bot speaks translation back — has these stages:
1. Voice receive ends after **100 ms** silence (configured).
2. WAV write — milliseconds.
3. STT roundtrip — Whisper-small on CPU is ~0.3–1.0× realtime. For a 3-second clip: ~1–3 s.
4. LibreTranslate — typically 50–300 ms per request on CPU.
5. Coqui TTS — 1–4 s on CPU for a short sentence.
6. Audio queue + playback start — ~100 ms.

End-to-end: **~3–8 seconds** for a short utterance. For a Kurdish-text-only flow, stages 5 and 6 disappear and stage 4 is the only network call beyond STT — realistic budget **1.5–4 seconds**.

## What this section deliberately does _not_ do

This file does not say what's wrong, what's risky, or what to change. Those judgments live in the next four files.

# 02 — Current-State Audit

A map of every notable smell, latent bug, version drift, and unstated assumption found while reading the repo. Items are ordered by severity for the two stated goals: (a) restoring Discord compatibility, (b) producing realtime Kurdish text.

## Severity scale

- **🔴 Blocker** — bot does not function or will fail soon.
- **🟠 Important** — should be fixed before shipping; user-visible or operationally fragile.
- **🟡 Cleanup** — opportunity to improve clarity, maintainability, or perf, but not load-bearing.

---

## 🔴 1. DAVE / E2EE breaks audio receive

- Discord enforces the DAVE end-to-end-encryption protocol on **every non-stage voice channel** as of **2026-03-02** ([Discord support](https://support.discord.com/hc/en-us/articles/38749827197591-A-V-E2EE-Enforcement-for-Non-Stage-Voice-Calls)).
- The currently-pinned `@discordjs/voice ^0.16.1` predates DAVE entirely — the receiver path simply fails to decrypt.
- Even the latest `@discordjs/voice` 0.19.2 has known, open bugs on the receive side under DAVE: reconnect loops, `speaking` events never firing, `DecryptionFailed(UnencryptedWhenPassthroughDisabled)` ([discord.js #11419](https://github.com/discordjs/discord.js/issues/11419)).
- **Net effect:** the entire `connection.receiver.speaking.on('start', ...)` callback in `src/commands/join.ts` is dead in production today. The bot connects, plays the connect chime, and never hears anyone.
- Treated in detail in [`03-discord-modernization.md`](./03-discord-modernization.md).

## 🔴 2. No Kurdish path anywhere

For the second user goal, there is currently:
- no `ckb` / `kmr` entry in `src/languages.ts`,
- no Kurdish model loaded in LibreTranslate (`LT_LOAD_ONLY=de,en,es,fr,it`),
- no text-channel-output processor (the bot only ever produces voice),
- no script-direction handling (Sorani is RTL, written in Arabic script — embeds need to be set up to render that correctly),
- no place to specify which text channel to post into.

Designed in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md).

## 🟠 3. REST API version mismatch in slash command registration

[`src/interactions.ts:21`](../src/interactions.ts):
```ts
const rest = new REST({ version: '9' }).setToken(token);
```
[`src/interactions.ts:35`](../src/interactions.ts):
```ts
const rest = new REST({ version: '10' }).setToken(token);
```
Discord API v9 is deprecated. Both calls should be v10. Currently this only affects `initGuildCommands` (auto-registration when `GUILD_ID` is set on boot).

Also the import is from `discord-api-types/v9`:
```ts
import { Routes } from 'discord-api-types/v9';
```
should be `discord-api-types/v10`.

## 🟠 4. Whisper small + greedy decoding = high WER on noisy voice chat

[`stt/src/main.rs:36-44`](../stt/src/main.rs):
```rust
let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
params.set_n_threads(cmp::min(4, num_cpus::get() as i32));
params.set_translate(true);
params.set_language(Some("en"));
```
- `ggml-small.bin` is the smallest model that gives _passable_ English ASR. Voice-chat audio is compressed Opus over UDP and often noisy; users will see frequent misrecognitions which then produce nonsense Kurdish.
- For an English-only input, `large-v3-turbo` (~809M, faster than v3) gives a meaningful WER reduction at modest extra cost. Spelled out in [`05-implementation-plan.md`](./05-implementation-plan.md).

## 🟠 5. 100 ms silence endpoint is too aggressive

[`src/processors/recordAudio.ts:34-37`](../src/processors/recordAudio.ts):
```ts
const opusStream = receiver.subscribe(userId, {
  end: { behavior: EndBehaviorType.AfterSilence, duration: 100 }
});
```
At 100 ms, mid-sentence pauses (commas, breath, "uh") trigger a flush. The result is short, fragmented clips that:
- waste an STT round-trip per fragment,
- give the translator no context, lowering quality especially for languages with different word-order (English SVO → Kurdish SOV).
For a translation use case 600–900 ms is a healthier default.

## 🟠 6. `opusscript` is the slow path

[`src/processors/recordAudio.ts:6-7`](../src/processors/recordAudio.ts):
```ts
// Using opusscript instead of @discordjs/opus due to lack of support for macOS arm64
import OpusScript from 'opusscript';
```
- `@discordjs/opus` ships native arm64 prebuilds since 2024.
- `opusscript` is pure-JS and decodes ~5–10× slower. On a busy guild this matters.

## 🟠 7. No error handling around `python3` execa

[`src/processors/readText.ts:19-25`](../src/processors/readText.ts):
```ts
try {
  await execa('python3', [pythonScript, '--model', modelName, '--text', escapedMessage, '--output', fileName]);
  audioQueue.play(connection, fileName);
} catch (error) {
  console.error(error);
}
```
- Python crashes (OOM, model load failure) leave the user with no audible response and no in-Discord feedback.
- `escapedMessage = message.replaceAll('"', '')` is the only sanitization. Args are passed as a list (no shell), so command injection is not a real risk, but the quote-stripping silently corrupts dialogue containing English contractions written with a literal `"` (rare).

## 🟠 8. TTS subprocess spawn per utterance

Each translated sentence cold-starts a Python interpreter, imports `TTS.api`, loads a Coqui model into RAM, synthesizes, exits. This is by far the largest contributor to end-to-end latency and unnecessary RAM thrash. A persistent TTS sidecar (gRPC or HTTP) would amortize model load.

For the Kurdish-text goal this issue is moot — the TTS path is removed.

## 🟠 9. Voice connection error handling is minimal

`/join` does `await entersState(connection, VoiceConnectionStatus.Ready, 20e3)` once, then attaches the receive listener. If the connection later transitions to `Disconnected` or `Destroyed`, nothing reconnects. Combined with the DAVE reconnect-loop bug, expected reliability is low.

The `@discordjs/voice` README's recommended pattern is:

```ts
connection.on(VoiceConnectionStatus.Disconnected, async () => {
  try {
    await Promise.race([
      entersState(connection, VoiceConnectionStatus.Signalling, 5_000),
      entersState(connection, VoiceConnectionStatus.Connecting, 5_000),
    ]);
  } catch {
    connection.destroy();
  }
});
```
Worth adding when modernization is done.

## 🟠 10. Settings have no TTL and no scope-out

`settingsStorage.set` writes without `EX`. A user who leaves the guild keeps a Redis key forever. Cheap to fix; one-line change.

## 🟡 11. `HEARTBEAT_URL` declared required but read optionally

[`src/env.ts:20`](../src/env.ts) marks `HEARTBEAT_URL` as `z.string().url()` (no `.optional()`), but [`src/app.ts:78`](../src/app.ts) reads it inside `if (env.HEARTBEAT_URL)`. The bot will refuse to boot without a value, even though it would happily run without one. Should be `.optional()`.

## 🟡 12. `is.ts` duck-type check is fragile

```ts
export const isGuildMember = (obj: any): obj is GuildMember => obj.voice !== undefined;
```
APIPartialGuildMember can also have `voice` semantics. Prefer `obj instanceof GuildMember` or check `'permissionsIn' in obj`.

## 🟡 13. `// @ts-ignore` on `voiceAdapterCreator`

[`src/commands/join.ts:67-68`](../src/commands/join.ts):
```ts
// @ts-ignore
adapterCreator: channel.guild.voiceAdapterCreator
```
This was a discord.js 14.x type mismatch. Fixed in newer discord.js minor versions; the ignore can probably go after upgrade.

## 🟡 14. PostHog client uses `posthog-node` v4 (current is v5)

Minor; the v4 → v5 migration is mostly type-tightening. Worth bumping with the rest of the deps.

## 🟡 15. Coqui TTS upstream is dead

`TTS==0.22.0` is the last release of Coqui-AI's TTS (company shut down late 2023). The community fork is `coqui-tts` on PyPI. If the TTS path stays around — i.e., for the multilingual product, not the Kurdish-text goal — this should be migrated.

## 🟡 16. Pinned-everything `requirements.txt`

137 transitive packages all pinned (`==`). `pip-tools`/`uv` lockfiles or a `pyproject.toml` would make audits and security upgrades less painful. Several CVEs in the list are already patched in the pins (`requests==2.32.0`, `urllib3==2.2.2`, `aiohttp==3.10.2`), credit where due.

## 🟡 17. Rust toolchain pinned to 1.71

`stt/Dockerfile` builds with `rust:1.71-slim-bookworm` (mid-2023). `whisper-rs` has shipped multiple major versions since (currently 0.13+ at time of writing). Bumping picks up perf and Metal/CUDA support.

## 🟡 18. Cache directories are unbounded

`cache/rec` and `cache/tts` accumulate unless individual processors `unlink`. `recordAudio` does not unlink on success; `recognizeRecording` does. `readText` never unlinks the produced TTS wav. A long-running container leaks disk slowly.

## 🟡 19. `connect.mp3` as a "ready" signal blocks new-connection ack

In `/join`, the `interaction.editReply('Successfully connected ...')` only fires after the connect chime finishes playing (it's gated by `player.once(AudioPlayerStatus.Idle, ...)`). Users see the loading spinner for ~1–2 seconds longer than necessary.

## 🟡 20. No tests

Zero test files in the repo. For a project that processes audio, calls multiple external services, and has timing-sensitive voice logic, this is the most expensive long-term debt item. Even a small contract test against a fake STT and a fake translator would catch most regressions in the planned changes.

---

## Dependency-age table

| Dep | Pinned | Latest (2026-04) | Gap |
|-----|--------|------------------|-----|
| `discord.js` | 14.14.1 | 14.26.3 | 12 minor versions |
| `@discordjs/voice` | 0.16.1 | 0.19.2 | three minor; **DAVE introduced** |
| `@discordjs/builders` | 1.7.0 | 1.10.x | minor |
| `@discordjs/rest` | 2.2.0 | 2.4.x | minor |
| `discord-api-types` | 0.37.66 | 0.38.x | minor; **v9 → v10** |
| `posthog-node` | 4.4.1 | 5.x | major |
| `ioredis` | 5.3.2 | 5.4.x | safe minor |
| `zod` | 3.22.4 | 3.23.x | safe minor |
| `typescript` | 5.3.3 | 5.5+ | minor |
| `whisper-rs` | 0.10.0 | 0.13+ | three minor; perf + metal |
| Rust toolchain | 1.71 | 1.85+ | ~14 minor |
| `TTS` (Coqui) | 0.22.0 | abandoned; fork `coqui-tts` 0.24+ | switch fork |
| `torch` | 2.1.2 | 2.4+ | major |
| `transformers` | 4.38.0 | 4.45+ | minor |
| `LibreTranslate` | 1.3.11 | 1.6+ | minor; doesn't change Kurdish support |

## Things that are _correct_ and should be preserved

It's worth saying out loud that several decisions in this codebase are right and should not get rewritten in the modernization:

- **Whisper translate-mode in STT** — `set_translate(true) + set_language("en")` happens to be exactly the right shape for "everyone speaks English; we want non-English text out." It collapses ASR + EN normalization into one step.
- **Single Redis key per user-in-guild.** Simple, scoped, fast.
- **Slash commands only, minimal intents.** No Message Content intent, no privileged intents required to operate.
- **PostHog + heartbeat + structured log writer.** Operationally the bot is reasonably observable.
- **Multi-arch Docker build with GHCR.** Fine as-is.
- **`AudioQueue` per-channel + `PlayerPool` per-guild.** Right level of granularity.

These are good bones. The work below is targeted, not a rewrite.

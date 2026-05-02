# 03 — Discord Modernization

This file is about Goal 1: making the bot run reliably on Discord as it exists in April 2026.

The headline finding is one item: **DAVE**. Everything else is routine version drift.

> **Update 2026-05-02 — Phase 1.1 results:** the working-stack
> recommendation in this section (Option B with py-cord) was wrong.
> py-cord 2.7.2 has no DAVE implementation; the Python answer is
> discord.py 2.7.1 + the bundled `davey` package +
> `discord-ext-voice-recv` + a 30-line monkey-patch wiring DAVE
> decryption into the receive pipeline. Empirically validated; see
> [`10-de-risk-results.md`](./10-de-risk-results.md) §1.1. The
> rest of this file (gateway/REST/permissions analysis) is still
> current.

## 1. DAVE / E2EE — the single non-negotiable blocker

### What it is

DAVE (Discord A/V Encryption) is Discord's E2EE protocol for voice and video. The protocol is documented at [daveprotocol.com](https://daveprotocol.com/) and rolled out gradually through 2024–2025. It uses MLS for group key agreement and frame-level AEAD on RTP.

### What changed on 2026-03-02

Discord [now requires](https://support.discord.com/hc/en-us/articles/38749827197591-A-V-E2EE-Enforcement-for-Non-Stage-Voice-Calls) DAVE-capable clients on **all non-stage voice calls**. Stage channels remain exempt. Older or non-DAVE clients are simply not allowed to join. This applies to bot accounts the same way it applies to users.

### What it means for `@discordjs/voice`

The Node-side library bundles `@snazzah/davey` as the DAVE implementation. Audio _send_ (the bot speaking translations back, which is what this project does today) works. Audio _receive_ — what this project lives on — does **not** work reliably:

- `@discordjs/voice` 0.16.1 (currently pinned) predates DAVE entirely. On a DAVE-mandatory channel it cannot complete the handshake.
- 0.19.x adds DAVE but exhibits two open and confirmed bugs:
  1. Reconnect loops — the connection cycles `Signalling → Connecting → Ready → Disconnected` indefinitely ([discord.js #11419](https://github.com/discordjs/discord.js/issues/11419)).
  2. `VoiceReceiver.speaking.on('start', ...)` never fires; user audio frames either fail decryption (`DecryptionFailed(UnencryptedWhenPassthroughDisabled)`) or are silently dropped.

The same Discord channels work fine for receive bots written in py-cord 2.6+, which is the empirical proof that the bug is on the JS side and not on Discord's side.

### Options

| Option | Effort | Risk | Verdict |
|--------|--------|------|---------|
| **A — Wait for upstream fix in `@discordjs/voice`** | Low effort, indeterminate timeline | High schedule risk | Track [discord.js #11419](https://github.com/discordjs/discord.js/issues/11419) and PR #11449. Acceptable if shipping urgency is low. |
| **B — Port the audio-receive layer to Python** | ~1 week of work | Low technical risk; we'd run a small Python service that joins voice with py-cord, captures audio, and ships PCM to the existing STT service via gRPC/HTTP | **Recommended fallback.** Decouples receive from the rest of the stack and means the JS bot only handles slash commands, send-side audio, text channel posts. |
| **C — Use Discord Stage channels only** | Low | Stages are E2EE-exempt | Limits use case (Stage = lecture-style with speakers and audience). Probably acceptable for some communities, not for general voice chat. |
| **D — Implement DAVE receive ourselves** | High (multiple weeks; cryptography review) | High | Not recommended unless we plan to upstream the fix. |

For the current project, **B is the pragmatic answer** unless [#11419](https://github.com/discordjs/discord.js/issues/11419) is closed by the time work begins. See [`05-implementation-plan.md`](./05-implementation-plan.md) for the layout.

### Concrete check before committing to a path

Before writing any code, run a 30-minute proof:

1. Build a minimal Node test bot using `@discordjs/voice` 0.19.2 + `@snazzah/davey`.
2. Join a real (non-stage) voice channel and `subscribe()` to a speaker.
3. Confirm whether `speaking start` fires and whether decoded PCM is sane.
4. If yes — DAVE has been quietly fixed and Option A is open.
5. If no — Option B is mandatory and we plan accordingly.

This proof determines weeks of downstream work; it should be the first thing done.

## 2. Routine library bumps

These are version-drift items. They do not block, but each lands a small fix or new API surface.

### `discord.js` 14.14.1 → 14.26.3

Notable changes in the v14.15–14.26 window:
- New `MessageFlags.SuppressEmbeds`, ephemeral followups now use `flags: MessageFlags.Ephemeral` instead of `ephemeral: true` (the old form still works through 14.x but emits a deprecation warning).
- `interaction.deferReply({ ephemeral: true })` deprecated in favor of `flags: MessageFlags.Ephemeral`.
- New `Poll`, `EntitlementManager`, monetization APIs — irrelevant here.
- Better TypeScript narrowing for interaction types — kills the need for the `is.ts` duck-type check.

Action: bump, replace `ephemeral: true` calls (six of them across `src/commands/*.ts`), drop the `// @ts-ignore` on `voiceAdapterCreator`.

### `@discordjs/voice` 0.16.1 → 0.19.2

- DAVE plumbing (see above).
- `entersState` and connection state machine unchanged from a caller's POV.
- Receiver API surface (`receiver.subscribe`, `receiver.speaking`) unchanged.

### `discord-api-types/v9` → `v10`, `REST({version:'9'})` → `'10'`

Single grep-and-replace in `src/interactions.ts`. v9 is end-of-life; commands deployed against v9 keep working but new features (e.g., command localizations, certain context-menu refinements) require v10.

### `@discordjs/builders` and `@discordjs/rest`

Pulled transitively by discord.js; bump `discord.js` and these follow.

### Node 20 → Node 22 (optional)

Node 22 is current LTS as of late 2024 and adds some stable test-runner and `--watch` improvements. Not load-bearing. Node 20 is still in maintenance until April 2026 — basically aligned with current date — so this should be planned within the next year regardless.

## 3. Voice resilience

The current `/join` flow attaches `connection.receiver.speaking.on('start', ...)` and never reconnects on failure. The discord.js voice guide recommends:

```ts
connection.on(VoiceConnectionStatus.Disconnected, async (oldState, newState) => {
  if (newState.reason === VoiceConnectionDisconnectReason.WebSocketClose && newState.closeCode === 4014) {
    // moved or kicked; bail
    try {
      await entersState(connection, VoiceConnectionStatus.Connecting, 5_000);
    } catch {
      connection.destroy();
    }
  } else if (connection.rejoinAttempts < 5) {
    await new Promise((r) => setTimeout(r, (connection.rejoinAttempts + 1) * 5_000));
    connection.rejoin();
  } else {
    connection.destroy();
  }
});
```

Add this to `/join`. Also gate the `receiver.speaking` listener to avoid double-attaching on rejoin.

## 4. Slash command surface

No changes required for the modernization itself; new commands (`/text-channel`, `/script`) are introduced for the Kurdish goal — covered in [`04-kurdish-output-design.md`](./04-kurdish-output-design.md).

When commands change, `pnpm run deploy` re-registers globally. Global propagation can take up to an hour; for development use the `GUILD_ID` env var to register against a single guild instantly.

## 5. Permissions / scopes

The bot's invite URL needs:
- `bot` scope, OAuth2 permissions: `Connect`, `Speak`, **`Send Messages`** (new — for posting the Kurdish text into the chosen text channel), `Embed Links` (for the styled embed output recommended below).
- `applications.commands` scope.

Discord shows these in the Developer Portal → OAuth2 → URL Generator. Existing installs of the bot on guilds already have `Connect` + `Speak`; adding `Send Messages` will require either a re-invite flow or instructions to grant the bot Send/Embed in the chosen text channel via guild settings. The handler should emit a clean error when it lacks send permission rather than silently dropping translations.

## 6. Privileged intents

Currently configured intents are `Guilds + GuildVoiceStates`, neither of which is privileged. Adding text channel output does not require any privileged intent — `channel.send(...)` works without `MessageContent` because the bot is the author. Good.

## 7. Hosted Bot / Verification

The README links to `https://livetranslator.xyz` as a hosted version. If this hosted instance is part of the user's plan:
- Bots in 100+ servers go through Discord's verification process. The bot listing already exists, so verification has presumably been completed.
- DAVE compliance is part of verification renewal as of 2026; until the receive path is fixed, the hosted product is degraded for users on non-stage channels.

## 8. Migration risks

Most are mechanical; two are not:

1. **DAVE receive path** (covered above).
2. **`opusscript` → `@discordjs/opus`** swap. Native module. Image size goes up (~10 MB), build needs `python3` + `make` (already present for TTS). Worth doing because the perf gap matters at scale; can wait until after DAVE is solved.

## 9. Modernization checklist (one-page)

- [ ] **DAVE proof-of-receive** in a scratch project.
- [ ] If pass: bump `@discordjs/voice` 0.16.1 → 0.19.2 and `discord.js` 14.14.1 → 14.26.3.
- [ ] If fail: stand up a Python audio-receive sidecar (py-cord) that posts PCM/WAV to `STT_HOST`.
- [ ] Replace `discord-api-types/v9` → `v10`, `REST({version:'9'})` → `'10'` in `src/interactions.ts`.
- [ ] Replace `ephemeral: true` with `flags: MessageFlags.Ephemeral` in `src/commands/*.ts`.
- [ ] Add voice connection resilience block (`Disconnected` handler with bounded `rejoin`).
- [ ] Add `Send Messages` + `Embed Links` to invite URL.
- [ ] Replace `opusscript` with `@discordjs/opus` (after DAVE solved).
- [ ] Bump `posthog-node` 4 → 5.
- [ ] Drop `// @ts-ignore` on `voiceAdapterCreator`.
- [ ] Mark `HEARTBEAT_URL` as `.optional()` in `src/env.ts`.

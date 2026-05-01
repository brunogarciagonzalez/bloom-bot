# voice-recv

Python receive sidecar (py-cord 2.6+ with `voice_recv`).

This service is **not yet implemented**. It is built in Phase 5 of the
MVP plan — see `documentations/09-mvp-implementation-plan.md`.

## Why a separate service

Discord enforces DAVE end-to-end encryption on all non-stage voice
channels (since 2026-03-02). The `@discordjs/voice` library's audio
**receive** path is broken under DAVE (see
`documentations/03-discord-modernization.md` §1). py-cord's
implementation works on the same channels — so receive is moved out
of Node and into a small Python process.

## Responsibilities

- Maintain its own Discord bot identity (`LiveTranslator-Voice`).
- Receive `/voice/join` and `/voice/leave` REST calls from the Node bot.
- Capture per-user voice frames; segment by silence into utterances.
- POST utterance WAVs to the STT service.
- POST resulting English transcripts (with `guildId, userId, voiceChannelId`)
  to the Node bot's `/transcript` endpoint.

The Node bot remains the single source of truth for guild/user state.
This service is intentionally a thin "ear".

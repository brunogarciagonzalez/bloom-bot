# Phase 1.1 — DAVE proof-of-receive

This directory holds the throwaway smoke test that answers: **can our
chosen Python voice library (py-cord) decode audio under Discord's
DAVE end-to-end encryption?**

If the answer is yes, the entire MVP plan is unblocked. If no, we
have a different conversation.

## Files

- `smoke_dave.py` — the test script. Joins a VC, listens for ~30 s,
  reports per-user PCM byte / frame counts.

## Prerequisites

1. **Bot identity** — a Discord application registered in the
   Developer Portal, with a bot user. The bot user's token goes in
   `voice-recv/.env` (gitignored).

2. **Bot invited to your test guild** with these permissions:
   - View Channel (the test VC)
   - Connect
   - Speak (Discord requires it for any voice connection, even
     receive-only)

   One-click invite URL for **this** bot (Client ID `1499921587401396426`):

   ```
   https://discord.com/api/oauth2/authorize?client_id=1499921587401396426&permissions=3146752&scope=bot
   ```

   The `permissions=3146752` value is `View Channel (0x400) + Connect
   (0x100000) + Speak (0x200000)`. Nothing else — read-only voice.

3. **`voice-recv/.env`** populated with:
   ```
   BOT_TOKEN=...
   CLIENT_ID=...
   TEST_GUILD_ID=...
   TEST_VOICE_CHANNEL_ID=...
   ```

4. **`.venv` set up** at the repo root (see `.venv-requirements.txt`).

## Running

From the repo root:

```sh
.venv/bin/python voice-recv/scratch/smoke_dave.py
```

While it runs, **join the same VC with your own Discord account** and
speak for 20–30 s. The script prints periodic frame counts during
capture and a final summary.

## Pass / fail

- **PASS** — final summary shows `frames > 0` for at least one user
  and `bytes` is increasing roughly at the expected rate (Discord
  voice is ~64 kbps Opus → ~1.9 MB/s decoded PCM at 48 kHz/2ch/16-bit
  per speaker). DAVE works in py-cord; we proceed.
- **FAIL** — `frames == 0` despite someone speaking. py-cord's voice
  receive does not decrypt DAVE on this Discord channel today. We'd
  need to investigate further (py-cord version, library bug, alt
  library, channel-side issue).

Either outcome is recorded in `documentations/10-de-risk-results.md`.

## Why this is throwaway code

Phase 5 of the MVP plan rewrites the receive sidecar properly with
end-of-utterance segmentation, opt-out enforcement, HTTP RPC to the
Node bot, etc. This script only needs to answer a yes/no question.

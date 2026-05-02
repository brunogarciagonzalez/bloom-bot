# CLAUDE.md

Top-level guidance for Claude Code sessions on this repo. Loaded
automatically. Keep concise; longer context lives in `documentations/`.

## What this is

A Discord bot that emits realtime **text captions** in a configured
text channel while people speak English in a voice channel. Targets at
launch: Spanish, Modern Standard Arabic, Sorani Kurdish, Kurmanji
Kurdish.

**Single Python bot.** discord.py 2.7+ + voice-recv + DAVE-decrypt
patch handles slash commands, voice receive, segmentation, STT/MT
calls, and embed posting all in one process. The Docker stack is
four services: `bot` (Python; built from `voice-recv/`), `stt`,
`mt`, `redis`.

This is the `vc-captions-mvp` branch — a fork-and-gut rebuild of the
upstream `wotschofsky/discord-live-translator`. **Do not push to `main`**;
that's the frozen upstream snapshot. `git remote -v` should be empty.

## Read these in order before doing real work

1. [`documentations/11-handoff.md`](./documentations/11-handoff.md) —
   current state, dev env, what to do next. **Read first.**
2. [`documentations/08-scope-lock-in.md`](./documentations/08-scope-lock-in.md) —
   what v1 actually is.
3. [`documentations/10-de-risk-results.md`](./documentations/10-de-risk-results.md) —
   what's empirically true (DAVE/NLLB/STT findings).
4. [`documentations/09-mvp-implementation-plan.md`](./documentations/09-mvp-implementation-plan.md) —
   phased build plan with current status banners.
5. `git log --oneline main..HEAD` — what's been done.

## Architectural facts you can't relitigate without re-reading

- **Receive sidecar is discord.py 2.7+ + davey + a 30-line DAVE-decrypt
  monkey-patch on `discord-ext-voice-recv`.** py-cord 2.7.2 was tried
  and ruled out (no DAVE in source; close 4017 on every voice WS).
  Empirical proof in `10` §1.1; working scratch implementation in
  `voice-recv/scratch/smoke_dpy.py`.
- **MT is NLLB-200-distilled-600M via ctranslate2 int8** behind a
  FastAPI service in `mt/`. `POST /translate` + `GET /health`. Same
  model serves all 200 NLLB languages.
- **STT is whisper-large-v3-turbo** in the existing Rust `stt/` service.
  Image built for `linux/amd64` in Phase 3.
- **Two Python venvs deliberately**: `.venv/` (shared, has py-cord +
  torch + ctranslate2 + fastapi) and `.venv-dpy/` (discord.py + the
  bot's deps; the two libraries collide on the `discord` namespace
  so they cannot coexist in one venv).
- **`voice-recv/.env` is gitignored.** Holds the bot token + service
  URLs. Template at `voice-recv/.env.example`.

## Working style

- **One phase at a time.** Plan is in `09`. Get the user's goahead
  before starting any phase.
- **Commit at meaningful boundaries** with short imperative titles +
  context paragraphs + `Co-Authored-By: Claude Opus 4.7 (1M context)`.
  Match the existing `git log` style.
- **Use TaskCreate / TaskUpdate** for multi-step work; tell the user
  what you committed.
- **No emojis in files unless asked.** Commit messages on this branch
  don't use them either.
- **Use absolute paths in Bash.** Avoid `cd`; the working directory
  drifts otherwise. (Only exception: `cd mt && uvicorn server:app`
  for local mt/ dev.)
- **Don't commit secrets.** `.env`, `.env.*`, `.venv*/`, `mt/model/`
  are all gitignored.

## What's next

Phase 6 — End-to-end docker-compose wire-up + live smoke in
WikiSubmission. See `09 §Phase 6`. Don't start without the user's
goahead.

> **2026-05-02 deviation: Phase 4 + Phase 5 merged into a single
> Python bot.** The original plan was a Node bot (Phase 4) talking
> to a Python sidecar (Phase 5) over loopback HTTP. Both pieces were
> built, then thrown out and re-implemented as one Python process
> living in `voice-recv/voice_recv/`. The §5.1 "two bot identities"
> decision is reversed — one Discord application now does both slash
> commands and voice receive. See 09 §Phase 5 for the unified spec.

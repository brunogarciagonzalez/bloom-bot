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

All active work lives on `main` and is mirrored to `vc-captions-mvp`.
The GitHub remote is `git@github.com:brunogarciagonzalez/bloom-bot.git`
(the original `wotschofsky/discord-live-translator` is no longer
linked — this is now a standalone codebase, not a fork).

## Read these in order before doing real work

1. [`documentations/12-handoff-2026-05-03.md`](./documentations/12-handoff-2026-05-03.md) —
   current state, architecture, dev workflow, runtime knobs reference,
   what to do next. **Read first.** (Supersedes 11-handoff.md, which is
   kept for history but covers the abandoned two-bot architecture.)
2. [`documentations/13-hetzner-deployment.md`](./documentations/13-hetzner-deployment.md) —
   production deploy (Hetzner CPX41 in Ashburn). Hosting choice
   rationale, full provisioning sequence, resume checklist for the
   in-progress deploy, ops notes. **Read before touching anything
   in production.**
3. [`documentations/08-scope-lock-in.md`](./documentations/08-scope-lock-in.md) —
   what v1 actually is. Three top-of-file deviation banners override
   the original §10.
4. [`documentations/10-de-risk-results.md`](./documentations/10-de-risk-results.md) —
   what's empirically true (DAVE/NLLB/STT findings).
5. [`documentations/09-mvp-implementation-plan.md`](./documentations/09-mvp-implementation-plan.md) —
   phased build plan with current status banners.
6. `git log --oneline -20` — what's been done.

## Architectural facts you can't relitigate without re-reading

- **The bot is one Python process.** discord.py 2.7+ + davey + a
  30-line DAVE-decrypt monkey-patch on `discord-ext-voice-recv`.
  py-cord 2.7.2 was tried and ruled out (no DAVE in source; close 4017
  on every voice WS). Empirical proof in `10` §1.1; productionized
  patch in `voice-recv/voice_recv/dave_patch.py`.
- **MT is NLLB-200-distilled-1.3B via ctranslate2 int8** (was 600M
  early in Phase 5; bumped after live testing). FastAPI service in
  `mt/`. `POST /translate` + `GET /health`. **Single model serves all
  200 NLLB languages** including all four v1 targets — no per-language
  model downloads.
- **STT is whisper-large-v3-turbo** in the Rust `stt/` service.
  In dev, runs as a NATIVE Mac binary via `./stt/run-dev.sh` (NOT in
  compose) because QEMU emulation makes the linux/amd64 image
  ~15-20× too slow on Apple Silicon. In prod (native amd64) the
  compose service applies.
- **Two Python venvs deliberately**: `.venv/` (shared, has py-cord +
  torch + ctranslate2 + fastapi) and `.venv-dpy/` (discord.py + the
  bot's deps; the two libraries collide on the `discord` namespace
  so they cannot coexist in one venv).
- **`voice-recv/.env` is gitignored.** Holds the bot token + all
  runtime knobs (CAPTION_UX_MODE, PACKET_GAP_MS, LOG_LEVEL, etc).
  Template at `voice-recv/.env.example`. Full knob reference in
  `12-handoff-2026-05-03.md` §7.
- **Two caption UX modes ship side-by-side**, swappable via
  `CAPTION_UX_MODE` env var (default `sync`; `optimistic` posts a
  placeholder card on STT and edits to final on MT). User is A/B
  testing — don't remove either without explicit goahead.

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

Live in WikiSubmission and working for all four target languages.
Open work streams:

1. Native-speaker quality review for Sorani / Kurmanji / Arabic
   translations — the user is testing tomorrow. Same model handles
   all four; just `/captions on target:<lang>`.
2. A/B testing the two caption UX modes (sync vs optimistic) with
   real users.
3. Production deploy to Hetzner CPX41 in Ashburn — **in progress**.
   Server provisioned and bootstrapped; repo cloned via deploy key;
   stopped at scp the `.env` file + `docker compose build` + launch.
   Resume checklist in `13-hetzner-deployment.md` §3.

Don't start a new phase without the user's goahead.

> **2026-05-02 deviation: Phase 4 + Phase 5 merged into a single
> Python bot.** The original plan was a Node bot (Phase 4) talking
> to a Python sidecar (Phase 5) over loopback HTTP. Both pieces were
> built, then thrown out and re-implemented as one Python process
> living in `voice-recv/voice_recv/`. The §5.1 "two bot identities"
> decision is reversed — one Discord application now does both slash
> commands and voice receive. See 09 §Phase 5 for the unified spec.

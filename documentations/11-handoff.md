# 11 — Handoff

> _"And whoever taught me a letter, I am his slave."_ — al-Imam Ali

**You are a new LLM context (or a human on a new machine) picking up
this project. Read this file first. It is the canonical "you are here."**

This document is kept current. If it disagrees with anything else in
the repo, this file is authoritative for state-of-the-world; the
specs (`08`, `09`) are authoritative for direction.

---

## 1. What this project is

A Discord bot that listens in **one voice channel at a time**,
transcribes the English speech, translates it into a target language
chosen by whoever activated the bot, and posts the translation as
**text captions** into a single configured Discord text channel.

- Activator-driven, single-VC-per-guild, single-target at a time.
- v1 launch languages: **Spanish** (`spa_Latn`), **Modern Standard
  Arabic** (`arb_Arab`, RTL), **Sorani Kurdish** (`ckb_Arab`, RTL),
  **Kurmanji Kurdish** (`kmr_Latn`).
- Adding more languages later is one row in `bot/src/languages.ts`.
- **Text only — no voice TTS.** That whole subsystem is deleted.

The full product scope is locked in [`08-scope-lock-in.md`](./08-scope-lock-in.md).
Don't relitigate v1 scope without reading that file.

## 2. Where the work lives

- **Working branch**: `vc-captions-mvp` (created from `main`, no
  upstream remote — `git remote -v` returns nothing).
- **`main`** is left as the frozen upstream snapshot from the
  original repo (`wotschofsky/discord-live-translator`). Do not push
  to `main`; do not merge `vc-captions-mvp` into it without
  intention.
- All Phase-0/1/2 commits are on `vc-captions-mvp`. Run
  `git log --oneline main..HEAD` to see them.

## 3. Current state — what's done

| Phase | Status | Output |
|-------|--------|--------|
| 0 — Foundation | ✅ DONE | Branch + remote removal; deleted ~750 lines of TTS/LibreTranslate/opusscript/legacy commands; restructured `src/ → bot/src/`, added `mt/`, `voice-recv/` skeletons |
| 1 — De-risk gate | ✅ PASS (modulo human review) | DAVE receive proven via discord.py + 30-line patch (PASS); Whisper-large-v3-turbo STT meets latency budget (PASS); NLLB CSV ready for native-speaker review |
| 2 — MT service | ✅ DONE | `mt/` ctranslate2 int8 NLLB-200-distilled-600M behind FastAPI; `POST /translate` + `GET /health`; smoke-verified for spa/ckb/kmr; ~600 ms per short utterance |
| 3 — STT bump | ✅ CODE COMPLETE (prod perf TBD) | Model bumped to `ggml-large-v3-turbo.bin`; whisper-rs `0.10 → 0.16`; Rust base `1.71 → 1.88`; `stt/src/main.rs` refactored for the 0.16 API (`state.as_iter()`); `linux/amd64` image builds and transcribes correctly. `stt/bench.sh` added. Native-Mac-CPU bench: ~4 s for an 11 s clip; production latency on Hetzner CPX31 is not yet measured (deferred to Phase 6/7). |
| 4 — Node bot | ✅ DONE (pending live-Discord smoke) | discord.js 14.26 + fastify 5 + ioredis + zod + pino. Four slash commands (`/captions setup/on/off/status`), Stop button on activation marker, public audit log lines, hot-switch language same-VC, reject different-VC, auto-stop on empty VC, 19h TTL on `captions:active`. `POST /transcript` HMAC-verified, MT round-trip + embed render with RTL handling. `BOT_MOCK_PIPELINE=1` fakes outbound STT/MT for offline iteration. `pnpm build` + `pnpm typecheck` clean; bot boots, `/healthz` returns ok, bad-HMAC rejected. Five commits, top is `…`. |
| 5 — Receive sidecar | ✅ CODE COMPLETE (pending live-Discord smoke) | `voice-recv/voice_recv/` Python package: discord.py 2.7+ + davey + voice-recv + the productionized DAVE-decrypt monkey-patch (`dave_patch.py`); `TranscribingSink` with packet-gap (~200ms) + 8s hard-cutoff segmentation; `numpy + scipy.signal.decimate` for 48kHz stereo -> 16kHz mono; FastAPI control plane on port 9090 (`POST /voice/join`, `/voice/leave`, `GET /health`) with `x-bot-secret` auth; sidecar -> bot HMAC matches the Fastify verifier byte-for-byte; multi-stage `Dockerfile`. Headless smoke passes; live test needs the second bot token registered + invited to WikiSubmission with Connect+Speak. Four commits, top is `…`. |
| 6 — Wire end-to-end | depends on 4+5 | |
| 7 — Polish & ship | | |

**Outstanding human-pole task:** Native-speaker reviewer rates
`mt/scratch/output/spot_check.csv` (Sorani + Kurmanji × 600M + 1.3B)
to lock the production MT model size and the matching VPS spec
(CPX31 €13/mo if 600M passes; CPX41 €25/mo if 1.3B is needed).

## 4. The five empirical findings that matter

These are the load-bearing facts established during Phase 1; full
detail lives in [`10-de-risk-results.md`](./10-de-risk-results.md).

1. **py-cord 2.7.2 cannot do DAVE.** Its source contains zero DAVE/MLS
   references. WS closes with code 4017 on every voice handshake.
   **Do not use py-cord** for the receive sidecar.
2. **discord.py 2.7.1 + `davey` + discord-ext-voice-recv DOES work,
   but only with our 30-line monkey-patch** (`voice-recv/scratch/smoke_dpy.py`).
   The patch wires `davey.DaveSession.decrypt()` into voice-recv's
   reader, which the upstream package doesn't do. Any production
   voice-recv sidecar must vendor this patch (or upstream a PR).
3. **discord.py does NOT auto-load libopus on macOS.** Must call
   `discord.opus.load_opus("/opt/homebrew/lib/libopus.0.dylib")`
   explicitly at startup; on Linux use `libopus.so.0`. Without
   this, decoded packets get `OpusNotLoaded` errors.
4. **Whisper-large-v3-turbo on CPU: ~1.2 s warm per 10-s clip on
   Mac/Metal.** Hetzner CPU will be ~3× slower; for typical 2–5 s
   utterances this is still within the 3-s end-to-end budget.
5. **NLLB-200-distilled-600M via ctranslate2 int8 is 5–7× faster
   than vanilla HF transformers.** ~600 ms per short utterance on
   Mac CPU. Production-viable.

These findings supersede any earlier speculation in
[`03-discord-modernization.md`](./03-discord-modernization.md) about
which library "should" work.

## 5. What you do next

**The next phase to start is Phase 6 (end-to-end wire-up).** Plan
detail is in [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md)
§ Phase 6. In one paragraph:

> Glue Phases 0-5 with `docker-compose.dev.yml` (already partially in
> place), real shared `SIDECAR_SHARED_SECRET`, network names so
> `STT_URL=http://stt:8000` etc. resolve. Verify the full path: speak
> in WikiSubmission VC -> sidecar captures -> stt transcribes ->
> bot translates via mt -> embed posts to the captions channel with
> the right speaker attribution and target-language formatting.

**Before Phase 6, live-smoke Phase 5 + Phase 4 together** (this is
the Phase 6 verification, more or less, just outside docker-compose):

1. Register a SECOND Discord application (e.g., `LiveTranslator-Voice`)
   in the Developer Portal. Get its BOT_TOKEN and CLIENT_ID. Invite it
   to WikiSubmission with the **Connect + Speak** permissions only (no
   slash-command scope).
2. `cp voice-recv/.env.example voice-recv/.env`, fill in BOT_TOKEN,
   CLIENT_ID, and the SAME `SIDECAR_SHARED_SECRET` you put in
   `bot/.env`. Set `STT_URL` and `BOT_INGEST_URL` to point at your
   running services (default `http://127.0.0.1:8000` works for both
   if you run stt + bot locally on the same box).
3. Bring up the stack in three terminals:
   - `cd mt && ../.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8080`
   - `docker run -p 8000:8000 stt:phase3` (the Phase 3 image)
   - `cd bot && pnpm dev`  (no mock — we want real translation)
   - `cd voice-recv && ../.venv-dpy/bin/python -m voice_recv`
4. In WikiSubmission: `/captions setup channel:#captions-test` then
   `/captions on target:arabic`. The Node bot calls the sidecar's
   `POST /voice/join`. Both bots appear in the VC.
5. Speak English in the VC. Within ~5 seconds you should see (a) a
   pino INFO log line in the bot's stdout, and (b) the translated
   embed appear in `#captions-test`.
6. Click the **Stop captions** button -> sidecar leaves the VC, marker
   updates, audit line posts.

Phase 3 (STT image rebuild + whisper-rs bump) is done in code; the
remaining piece is a production-host latency check, which slots into
Phase 6/7 naturally (you have to deploy to Hetzner to measure anyway).

## 6. Dev environment setup from scratch

Assumes macOS Apple Silicon. Linux is similar; the only macOS-specific
detail is the libopus path.

### 6.1 System tools (one-time per machine)

```sh
# Required
brew install python@3.11        # 3.12+ also fine; pinned to .python-version eventually
brew install ffmpeg opus        # ffmpeg + libopus for voice
brew install whisper-cpp        # only needed for Phase 1.3 / 1.4 smoke tests

# Already needed for the broader stack
brew install pnpm node          # for bot/ (Node 22+)
# Docker Desktop (separate download from docker.com)
```

Verify:
```sh
python3 --version    # 3.11 or 3.12
node --version       # v22+
docker --version
ffmpeg -version | head -1
ls /opt/homebrew/lib/libopus.0.dylib   # must exist
```

### 6.2 Repository

```sh
git clone <transferred location>     # or copy the working directory
cd discord-live-translator
git checkout vc-captions-mvp
git remote -v                         # should return nothing — that's intentional
```

If a remote is added later (e.g., a new GitHub repo for this branch),
make sure `main` is treated as the historical reference and not
overwritten.

### 6.3 The two Python venvs

This project deliberately runs **two parallel venvs** because py-cord
and discord.py both occupy the `discord` namespace and cannot
coexist:

| Venv | Purpose | Requirements file |
|------|---------|-------------------|
| `.venv/` | Shared dev: NLLB spot-check, MT service, STT/MT smoke tests, vertical slice | `.venv-requirements.txt` |
| `.venv-dpy/` | DAVE receive smoke test only (`voice-recv/scratch/smoke_dpy.py`) | inline in this doc; see below |

Set both up:

```sh
# Shared venv
python3 -m venv .venv
.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -r .venv-requirements.txt

# discord.py venv (separate because of name collision)
python3 -m venv .venv-dpy
.venv-dpy/bin/pip install --upgrade pip wheel
.venv-dpy/bin/pip install \
    "discord.py>=2.5" \
    PyNaCl \
    python-dotenv \
    "git+https://github.com/imayhaveborkedit/discord-ext-voice-recv.git"
```

Both `.venv/` and `.venv-*/` are gitignored (root `.gitignore`
has `.venv*/`). Models pulled by ctranslate2/transformers cache to
`~/.cache/huggingface/`.

### 6.4 Secrets (`voice-recv/.env`)

This file is **gitignored**. To recreate on a new machine:

```sh
cp voice-recv/.env.example voice-recv/.env
# then edit it with real values
```

The file needs four values:

| Var | What | How to get |
|-----|------|------------|
| `BOT_TOKEN` | Bot token | Discord Developer Portal → your application → Bot → Reset Token |
| `CLIENT_ID` | Application ID (== bot user ID) | Developer Portal → General Information → Application ID |
| `TEST_GUILD_ID` | Test guild ID | Right-click server name → Copy Server ID (need Developer Mode on) |
| `TEST_VOICE_CHANNEL_ID` | Test VC ID | Right-click VC → Copy Channel ID |

Note: the prior session used the application registered as
`VC Translator` (Client ID `1499921587401396426`) in the
`WikiSubmission` guild (id `1295537396703690904`), VC `#VC2`
(id `1295537397911523381`). If you're reusing those — same token,
same IDs.

**The bot must be invited to the guild** with `Connect` + `Speak` +
`View Channel` permissions. Invite URL:

```
https://discord.com/api/oauth2/authorize?client_id=1499921587401396426&permissions=3146752&scope=bot
```

(For a different application, replace the client_id.)

### 6.5 NLLB model

The `mt/` service requires a converted ctranslate2 model in `mt/model/`.
This is gitignored (~622 MB for 600M, ~1.3 GB for 1.3B). On a fresh
clone:

```sh
.venv/bin/python mt/convert.py --output mt/model
# ~20 s if the HF cache from .venv usage is warm
# ~3-5 min if downloading the 2.5 GB HF model from scratch
```

The Docker build does this conversion inside the image, so deployment
doesn't depend on local conversion.

### 6.6 Whisper model (only needed for Phase 1.3 / 1.4 smoke tests)

```sh
mkdir -p .venv/whisper-models
curl -L -o .venv/whisper-models/ggml-large-v3-turbo.bin \
    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
```

Used by `whisper-cli` for STT smoke + the Phase 1.4 vertical slice.
Production STT is the `stt/` Rust service which downloads its own
copy at Docker build time.

### 6.7 Verification checklist

```sh
.venv/bin/python -c "import torch, transformers, ctranslate2, fastapi; print('OK')"
.venv-dpy/bin/python -c "import discord, davey; from discord.ext import voice_recv; print('OK')"
test -f voice-recv/.env && echo "env present"
test -f mt/model/model.bin && echo "mt model present"
test -f .venv/whisper-models/ggml-large-v3-turbo.bin && echo "whisper model present"
```

If those all print, you can run any Phase 1 smoke test or start the
mt/ service.

## 7. How to run things

### Start the MT service locally
```sh
cd mt && ../.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8080
```
In a second terminal: `mt/test.sh` to smoke-verify.

### Re-run the DAVE proof-of-receive (if you doubt it works)
```sh
.venv-dpy/bin/python voice-recv/scratch/smoke_dpy.py
# Join the VC and speak; script captures 30 s and prints PASS/FAIL.
```

### Re-run the NLLB Kurdish quality spot-check
```sh
.venv/bin/python mt/scratch/spot_check.py
# Outputs mt/scratch/output/spot_check.csv
```

### Run the end-to-end pipeline on a sample WAV
```sh
.venv/bin/python scripts/vertical_slice.py \
    --wav /tmp/test_sample.wav --target sorani --mt-model 600M
```

### Bring up the whole stack via docker-compose (once Phase 4+5 land)
```sh
docker compose -f docker-compose.dev.yml up
# Currently requires bot to be implemented (Phase 4).
```

## 8. Repo layout

```
.
├── bot/                          ← Node orchestrator (rewriting in Phase 4)
│   ├── src/                      ← Surviving Phase-0 files (broken imports OK until Phase 4)
│   ├── package.json              ← Pruned; needs more deps in Phase 4
│   └── Dockerfile, tsconfig, etc.
├── mt/                           ← NLLB-200 translation service (Phase 2: DONE)
│   ├── server.py, convert.py, Dockerfile, requirements.txt
│   ├── scratch/spot_check.py     ← Phase 1.2 quality spot-check
│   └── model/                    ← Generated; gitignored
├── voice-recv/                   ← Python receive sidecar (Phase 5)
│   ├── scratch/smoke_dpy.py      ← Phase 1.1 + DAVE-decrypt patch
│   └── .env                      ← Secrets; gitignored
├── stt/                          ← Rust whisper.cpp service (Phase 3: whisper-rs 0.16 + bench.sh)
├── scripts/vertical_slice.py     ← Phase 1.4 host pipeline measurement
├── documentations/
│   ├── 00-README.md
│   ├── 01..07                    ← Original audit docs (some superseded)
│   ├── 08-scope-lock-in.md       ← v1 scope (authoritative)
│   ├── 09-mvp-implementation-plan.md  ← Build plan (with phase status)
│   ├── 10-de-risk-results.md     ← Phase 1 empirical findings
│   └── 11-handoff.md             ← This file
├── docker-compose.{prod,dev}.yml
├── README.md                     ← Project README (rewritten)
├── CLAUDE.md                     ← Top-level LLM guidance
├── .venv/, .venv-dpy/            ← Both gitignored
└── .gitignore
```

## 9. Conventions and conventions to keep

- **Commits:** short imperative title + a paragraph or three of
  context, signed with `Co-Authored-By: Claude Opus 4.7 (1M context)`.
  See `git log` for the established style.
- **No emojis in files unless asked.** (Commit messages in the
  upstream repo had emojis; this branch doesn't.)
- **Don't push to `main`.** Don't add a remote that pushes to
  `wotschofsky/discord-live-translator`.
- **Don't commit secrets.** `.env` files are gitignored at the root
  (`.env`, `.env.*`, `.venv/`, `.venv-*/`).
- **One phase at a time.** The user has been asking for goahead
  before each phase. Ask, get an "OK", then execute.
- **TaskCreate / TaskUpdate** for any multi-step work; commit at
  meaningful boundaries; tell the user what you committed.
- **Use absolute paths in Bash** instead of `cd` so the shell's cwd
  doesn't drift.

## 10. Reading order if you have 30 minutes

1. This file (you're here).
2. [`08-scope-lock-in.md`](./08-scope-lock-in.md) — what we're building.
3. [`10-de-risk-results.md`](./10-de-risk-results.md) — what's empirically true.
4. [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md) §Phase 4 — what to do next.
5. `git log --oneline main..HEAD` — what's been done so far.

If you have only 5 minutes: read sections 1, 3, 5 of this file.
That's the executive summary.

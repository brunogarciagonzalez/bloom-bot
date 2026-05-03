# 11 — Handoff

> ⚠️ **SUPERSEDED by [`12-handoff-2026-05-03.md`](./12-handoff-2026-05-03.md)**.
> This file captured the project at the end of the Phase-4-and-5
> Node-bot-plus-sidecar build, before they were thrown out and
> re-implemented as a single Python bot. Most of the architectural
> claims here (two services, HMAC auth, two Discord identities) are
> historically correct but no longer match the running system. Open
> 12 for the current state.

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
- Adding more languages later is one entry in
  `voice-recv/voice_recv/languages.py` (TARGETS map).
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
| 4 + 5 — Unified Python bot | ✅ CODE COMPLETE (pending live-Discord smoke) | **Originally Phases 4 (Node bot) and 5 (Python sidecar) — both built, then thrown out and re-implemented as a single Python process** in `voice-recv/voice_recv/` after a discussion about why we need two bot identities. Now: discord.py 2.7+ + davey + voice-recv + the productionized DAVE-decrypt monkey-patch (`dave_patch.py`); slash command tree (`/captions setup/on/off/status`) with discord.py `app_commands.Group`; persistent Stop button (`StopCaptionsView` with @discord.ui.button + custom_id); public audit log lines; hot-switch language same-VC, reject different-VC, anyone-in-VC `/off`, empty-VC auto-stop via `on_voice_state_update`, 19h TTL on `captions:active`; `TranscribingSink` with packet-gap (~200 ms) + 8 s hard-cutoff segmentation; in-process `CaptionsPipeline` (no HTTP between segmenter and renderer — direct method call); MT call to NLLB; embed render with RTL handling for Arabic/Sorani; redis-py asyncio for state; optional `/healthz` FastAPI on `HEALTHZ_PORT`; multi-stage `Dockerfile`. Headless smoke passes; live test needs the bot token registered + invited to WikiSubmission with Connect+Speak (single bot, **same** application as before — no second bot needed). 8 commits in this branch range; chunks 1-4 of the original Phase-4-Node-bot work + chunks 1-4 of the original Phase-5-sidecar work + chunks 1-4 of the unified rewrite, top is `…`. |
| 6 — Wire end-to-end + live smoke | ⏳ NEXT | |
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

**The next phase to start is Phase 6 (end-to-end wire-up + live smoke).**
Plan detail is in [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md)
§ Phase 6. In one paragraph:

> `docker-compose.dev.yml` is already wired for the unified bot (service
> name `bot`, build context `./voice-recv`, env REDIS_URL/STT_URL/MT_URL
> pointing at the compose service names). Bring it up, verify the full
> path: speak in WikiSubmission VC -> bot captures via the in-process
> segmenter -> stt transcribes -> bot translates via mt -> embed posts
> to the captions channel with the right speaker attribution and
> target-language formatting.

**Live-smoke recipe (the Phase 6 verification, before docker-compose
even):**

1. **One bot, one token.** Use the existing `VC Translator` Discord
   application (Client ID `1499921587401396426`). The earlier "register
   a second bot for voice" instruction is reversed — the unified Python
   bot does both slash commands and voice receive in the same process.
2. `cp voice-recv/.env.example voice-recv/.env`, fill in `BOT_TOKEN`.
   Defaults for `STT_URL` / `MT_URL` / `REDIS_URL` work if you run
   everything locally on the same box. Set `GUILD_ID` to your test
   guild for instant slash-command propagation.
3. Bring up the stack in four terminals:
   - `redis-server` (or `docker run -p 6379:6379 redis:alpine`)
   - `cd mt && ../.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8080`
   - `docker run -p 8000:8000 stt:phase3` (the Phase 3 image)
   - `PYTHONPATH=voice-recv .venv-dpy/bin/python -m voice_recv`
4. In WikiSubmission: `/captions setup channel:#captions-test`, then
   `/captions on target:arabic`. The bot joins your VC.
5. Speak English in the VC. Within ~5 seconds you should see (a) the
   pino-equivalent INFO log line in the bot's stdout
   (`caption guild=… user=… target=arabic mt_ms=… en="…" tr="…"`) and
   (b) the translated embed in `#captions-test`.
6. Click the **Stop captions** button → bot leaves the VC, the marker
   updates to "Live captions ended", a 🛑 audit line posts.
7. `/captions on target:arabic` again, then leave the VC yourself
   → bot detects empty VC and auto-stops with `🛑 Captions stopped — voice
   channel is empty.`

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

### Bring up the whole stack via docker-compose
```sh
docker compose -f docker-compose.dev.yml up --build
# Single bot service named `bot` (built from voice-recv/), plus
# stt + mt + redis. Healthz on :9091 inside compose.
```

## 8. Repo layout

```
.
├── voice-recv/                   ← The unified Python bot (Phase 4 + 5)
│   ├── voice_recv/               ← The package
│   │   ├── main.py               ← entrypoint (`python -m voice_recv`)
│   │   ├── env.py, log_setup.py
│   │   ├── dave_patch.py         ← libopus loader + DAVE-decrypt monkey-patch
│   │   ├── pcm.py                ← 48k stereo s16 -> 16k mono WAV
│   │   ├── stt_client.py, mt_client.py
│   │   ├── languages.py          ← TARGETS map (4 entries; add a row to add a language)
│   │   ├── sink.py               ← TranscribingSink: per-user buffers + segmentation
│   │   ├── manager.py            ← VoiceManager: per-guild VC connection + sink lifecycle
│   │   ├── pipeline.py           ← CaptionsPipeline: in-process MT + caption render
│   │   ├── voice_state.py        ← empty-VC auto-stop listener
│   │   ├── commands/captions.py  ← /captions setup/on/off/status + Stop button + tear_down
│   │   ├── render/               ← embed builders (post_caption, activation_marker, audit_log)
│   │   └── storage/captions.py   ← redis-py asyncio wrapper
│   ├── scripts/deploy_commands.py  ← optional standalone slash sync
│   ├── scratch/smoke_dpy.py      ← Phase 1.1 DAVE-receive smoke (kept for archival)
│   ├── requirements.txt, Dockerfile, .env.example
│   └── .env                      ← Secrets; gitignored
├── mt/                           ← NLLB-200 translation service (Phase 2: DONE)
│   ├── server.py, convert.py, Dockerfile, requirements.txt
│   ├── scratch/spot_check.py     ← Phase 1.2 quality spot-check
│   └── model/                    ← Generated; gitignored
├── stt/                          ← Rust whisper.cpp service (Phase 3: whisper-rs 0.16 + bench.sh)
├── scripts/vertical_slice.py     ← Phase 1.4 host pipeline measurement
├── documentations/
│   ├── 00-README.md
│   ├── 01..07                    ← Original audit docs (some superseded)
│   ├── 08-scope-lock-in.md       ← v1 scope (authoritative; with two top-of-file deviation notes)
│   ├── 09-mvp-implementation-plan.md  ← Build plan (with phase status)
│   ├── 10-de-risk-results.md     ← Phase 1 empirical findings
│   └── 11-handoff.md             ← This file
├── docker-compose.{prod,dev}.yml ← `bot` service builds from voice-recv/
├── README.md                     ← Project README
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

# Discord Live Translator — `vc-captions-mvp`

Realtime text captions for Discord voice channels. People speak English
in voice; Spanish, Modern Standard Arabic, Sorani Kurdish, or Kurmanji
Kurdish text appears in a configured text channel.

This is an in-progress fork-and-gut rebuild of the original
[`wotschofsky/discord-live-translator`](https://github.com/wotschofsky/discord-live-translator).
The original was a voice-to-voice translator (5 European languages,
Coqui TTS, LibreTranslate). This branch deletes that, replaces the MT
engine with NLLB-200, swaps voice receive to a DAVE-aware Python
sidecar, and emits text captions instead of synthesized speech.

> **Branch warning.** Work happens on the `vc-captions-mvp` branch. The
> `main` branch is the frozen upstream snapshot — don't push to it,
> don't merge into it, don't add a remote that pushes to the upstream
> repo. `git remote -v` should return nothing.

## Status (2026-05-02)

| Phase | Status |
|-------|--------|
| 0 Foundation | ✅ done |
| 1 De-risk gate (DAVE / NLLB / STT) | ✅ pass (modulo Kurdish reviewer) |
| 2 MT service (NLLB-200 + ctranslate2) | ✅ done |
| 3 STT bump (whisper-large-v3-turbo) | ✅ code complete (prod perf TBD) |
| 4 Node bot skeleton | ✅ code complete (pending live smoke) |
| 5 Python receive sidecar | ✅ code complete (pending live smoke) |
| 6 End-to-end wire-up | |
| 7 Polish & ship | |

The `documentations/` folder is the canonical record. Read
[`documentations/11-handoff.md`](./documentations/11-handoff.md) first.

## Architecture

Five containers in docker-compose:

```
                     ┌──────────────────────────┐
   slash commands ──▶│  bot   (Node, Phase 4)   │── posts ─▶ Discord text channel
                     │  /captions               │
                     └─────┬──────────▲─────────┘
        join/leave RPC ↓             ↑ POST /transcript
                     ┌─────────────────────────┐
   voice (DAVE) ────▶│  voice-recv (Python)    │── decoded WAV ──▶ stt
                     │  discord.py + voice_recv│
                     │  + DAVE decrypt patch   │
                     └─────────────────────────┘
                                 ▲
                     ┌──────────────────────────┐
                     │  stt (Rust whisper.cpp)  │── English text ──▶ bot ──▶ mt
                     │  large-v3-turbo          │
                     └──────────────────────────┘

                     ┌──────────────────────────┐
                     │  mt (Python FastAPI)     │── Spanish/Arabic/Sorani/Kurmanji text ──▶ bot
                     │  NLLB-200 ctranslate2    │
                     └──────────────────────────┘

                     ┌──────────────────────────┐
                     │  redis (state)           │
                     └──────────────────────────┘
```

## Languages at launch

- 🇪🇸 **Spanish** (`spa_Latn`)
- 🇵🇸 **Modern Standard Arabic** (`arb_Arab`, RTL, Arabic script)
- 🇮🇶 **Sorani Kurdish** (`ckb_Arab`, RTL, Arabic script)
- 🇹🇷 **Kurmanji Kurdish** (`kmr_Latn`, Latin script)

Adding more languages later is one row in `bot/src/languages.ts` —
NLLB-200 supports 200 languages from one model.

## Set up (development on a fresh machine)

Full instructions in
[`documentations/11-handoff.md`](./documentations/11-handoff.md) §6.
The short version:

```sh
# system
brew install python@3.11 ffmpeg opus pnpm node whisper-cpp
# (Docker Desktop separately)

# repo
git checkout vc-captions-mvp

# two venvs
python3 -m venv .venv
.venv/bin/pip install -r .venv-requirements.txt
python3 -m venv .venv-dpy
.venv-dpy/bin/pip install discord.py PyNaCl python-dotenv \
    "git+https://github.com/imayhaveborkedit/discord-ext-voice-recv.git"

# secrets
cp voice-recv/.env.example voice-recv/.env
# edit with BOT_TOKEN / CLIENT_ID / TEST_GUILD_ID / TEST_VOICE_CHANNEL_ID

# convert NLLB model
.venv/bin/python mt/convert.py --output mt/model

# verify
mt/test.sh                                     # once mt/ server is running
.venv-dpy/bin/python voice-recv/scratch/smoke_dpy.py   # speaker in VC required
```

## Documentation map

```
documentations/
├── 11-handoff.md                ← Read this first
├── 08-scope-lock-in.md          ← What v1 actually is
├── 09-mvp-implementation-plan.md ← Phased build plan with status
├── 10-de-risk-results.md        ← Empirical findings from Phase 1
├── 06-infra-and-cost.md         ← VPS sizing, cost models
├── 04-kurdish-output-design.md  ← Caption rendering design
├── 03-discord-modernization.md  ← Discord platform changes
├── 02-current-state-audit.md    ← Original codebase audit
├── 01-architecture.md           ← Original codebase map
├── 05-implementation-plan.md    ← Original plan (superseded by 09)
├── 07-risks-and-open-questions.md
└── 00-README.md                 ← Index + TL;DR
```

## License

AGPL-3.0-only (inherited from the upstream repo). See `LICENSE`.

## Credits

- Original project by Felix Wotschofsky and contributors
  (`wotschofsky/discord-live-translator`, started 2019 Discord Hack
  Week).
- This branch (rebuild for Kurdish/Spanish text captions, DAVE-era
  Discord) by Bruno Garcia Gonzalez (with Claude Code assistance,
  2026-05).

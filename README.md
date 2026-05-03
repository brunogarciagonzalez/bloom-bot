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

## Status (2026-05-03)

| Phase | Status |
|-------|--------|
| 0 Foundation | ✅ done |
| 1 De-risk gate (DAVE / NLLB / STT) | ✅ pass |
| 2 MT service (NLLB-200 1.3B int8 ctranslate2) | ✅ done |
| 3 STT bump (whisper-large-v3-turbo, beam=3, prewarmed) | ✅ done |
| 4 + 5 Unified Python bot (commands + voice receive + pipeline) | ✅ live in WikiSubmission, all 4 langs working |
| 6 End-to-end docker-compose wire-up | ✅ done (dev) |
| 7 Polish + production deploy | ⏳ in progress |

The `documentations/` folder is the canonical record. Read
[`documentations/12-handoff-2026-05-03.md`](./documentations/12-handoff-2026-05-03.md)
first.

## Architecture

Four containers in docker-compose:

```
                     ┌─────────────────────────────────┐
   slash commands ──▶│  bot   (Python, voice-recv/)    │
   voice (DAVE)   ──▶│  discord.py + voice_recv +      │── embed ──▶ Discord text channel
                     │  DAVE patch + segmenter +       │
                     │  in-process MT/STT pipeline     │
                     └─┬───────────────────┬─────┬─────┘
                       │                   │     │
                       ▼                   ▼     ▼
              ┌────────────────┐   ┌──────────────┐  ┌──────────────┐
              │ stt (Rust      │   │ mt (Python   │  │ redis        │
              │  whisper.cpp,  │   │  FastAPI,    │  │ (per-guild   │
              │  large-v3-     │   │  NLLB-200    │  │  state)      │
              │  turbo)        │   │  ctranslate2)│  │              │
              └────────────────┘   └──────────────┘  └──────────────┘
```

A single Python process holds the gateway connection (slash commands +
voice receive), runs the segmenter, calls out to STT and MT over
HTTP, and posts the caption embeds. The `bot` directory is named
`voice-recv/` for historical reasons (it started as just the voice
sidecar before being unified).

## Languages at launch

- 🇪🇸 **Spanish** (`spa_Latn`)
- 🇵🇸 **Modern Standard Arabic** (`arb_Arab`, RTL, Arabic script)
- 🇮🇶 **Sorani Kurdish** (`ckb_Arab`, RTL, Arabic script)
- 🇹🇷 **Kurmanji Kurdish** (`kmr_Latn`, Latin script)

Adding more languages later is one entry in
`voice-recv/voice_recv/languages.py` — NLLB-200 supports 200 languages
from one model.

## Set up (development on a fresh machine)

Full instructions in
[`documentations/11-handoff.md`](./documentations/11-handoff.md) §6.
The short version:

```sh
# system
brew install python@3.11 ffmpeg opus whisper-cpp
# (Docker Desktop separately)

# repo
git checkout vc-captions-mvp

# two venvs
python3 -m venv .venv
.venv/bin/pip install -r .venv-requirements.txt
python3 -m venv .venv-dpy
.venv-dpy/bin/pip install -r voice-recv/requirements.txt

# secrets
cp voice-recv/.env.example voice-recv/.env
# edit with BOT_TOKEN

# convert NLLB model (mt/)
.venv/bin/python mt/convert.py --output mt/model

# verify
mt/test.sh                                                # once mt/ server is running
.venv-dpy/bin/python voice-recv/scratch/smoke_dpy.py      # original DAVE-receive smoke
PYTHONPATH=voice-recv .venv-dpy/bin/python -m voice_recv  # the unified bot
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

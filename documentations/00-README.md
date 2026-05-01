# Discord Live Translator — Modernization & Kurdish Output Study

> _"In the name of God, Most Gracious, Most Merciful."_

This folder is a deep, opinionated study of the `discord-live-translator` repository as of **2026-04-30**. It exists to answer two questions:

1. **What is the lift to bring the bot back to life on the current Discord platform?** (everything from API/gateway/voice stack to the DAVE end-to-end-encryption mandate that landed on 2026-03-02)
2. **What is the lift to make the bot emit realtime Kurdish text into a Discord text channel while people speak English in voice?**

The current `main` branch ships a working translate-and-speak-back pipeline for 5 European languages. Neither of the goals above is supported today, and one of them (Discord modernization) is not just a nice-to-have — the bot's audio-receive path is **silently broken** on most Discord guilds right now because of DAVE.

## How to read these docs

The files are numbered and meant to be read in order, but each one is also self-contained.

| File | What it covers |
|------|----------------|
| [`01-architecture.md`](./01-architecture.md) | Full as-built map of the system: every service, every file, every data path, with line-level references. |
| [`02-current-state-audit.md`](./02-current-state-audit.md) | Health check of the codebase as it stands: dependency ages, dead code, latent bugs, broken assumptions. |
| [`03-discord-modernization.md`](./03-discord-modernization.md) | What changed in Discord between the bot's last build and 2026-04, what breaks, and what to do about each item. **Includes the DAVE / E2EE blocker.** |
| [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) | Concrete design for English-voice → Kurdish-text. Covers script choice (Sorani/Arabic vs. Kurmanji/Latin), MT model selection, latency budget, and how the output should appear in Discord. |
| [`05-implementation-plan.md`](./05-implementation-plan.md) | Phased, task-by-task implementation plan with effort estimates, dependencies, acceptance criteria, and a critical path. |
| [`06-infra-and-cost.md`](./06-infra-and-cost.md) | What it costs to run the modernized bot — self-hosted vs. managed, GPU vs. CPU, cloud APIs vs. open-source models, plus a sizing exercise. |
| [`07-risks-and-open-questions.md`](./07-risks-and-open-questions.md) | What can still go wrong, what is unknown, and what we should validate with a proof-of-concept before committing. |
| [`08-scope-lock-in.md`](./08-scope-lock-in.md) | **Decisions made after the audit.** What v1 actually is, what's deferred, what's dropped, and the answers to all the open questions from `07`. **Read this before writing code.** |
| [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md) | The build plan for the locked-in scope: phased, ordered for shipping, with effort estimates and a GO/NO-GO gate. Supersedes `05` for current scope. |

## TL;DR

- The repo is a **3-process Docker stack**: Node bot ⇄ Rust whisper.cpp STT ⇄ Python LibreTranslate ⇄ Python Coqui TTS (TTS lives inside the bot container and is invoked via `execa python3`).
- The `discord.js` and `@discordjs/voice` versions are ~16 months old and the Whisper STT runs `whisper-small`. None of these are individually fatal — the fatal one is **DAVE**.
- **DAVE (Discord A/V E2E Encryption) is mandatory on all non-stage voice channels as of 2026-03-02.** Even the latest `@discordjs/voice` 0.19.2 has confirmed bugs on the receive path under DAVE — bots reconnect-loop and `speaking` events never fire ([discord.js #11419](https://github.com/discordjs/discord.js/issues/11419)). Fixing this is **the** blocker. There is no production-ready Node-side fix today; the practical answers are (a) wait for/contribute the upstream fix, (b) port the audio-receive layer to a Python wrapper (py-cord / discord-ext-voice-recv) that works under DAVE, or (c) move to Stage channels (which are exempt from the E2EE mandate).
- For the **Kurdish output goal**, the existing pipeline is _almost_ correctly shaped: Whisper is already configured with `set_translate(true)` and `set_language("en")`, which means it produces English text from any input. We need to (1) replace LibreTranslate with an MT engine that supports Kurdish (NLLB-200 is the obvious pick — it ships both `ckb_Arab` and `kmr_Latn` natively), (2) bypass the entire TTS stack and instead post the translated text into a Discord text channel via a new processor, (3) add Kurdish to the language registry and `/start` choices, and (4) decide on Sorani vs. Kurmanji default (recommend Sorani / `ckb_Arab` for the larger speaker population, with `kmr_Latn` as a second option).
- Total lift, conservatively, is **2–4 engineer-weeks** assuming the DAVE blocker is resolved by either an upstream fix or by porting the receive layer to Python; **6–10 weeks** if we have to build/maintain our own DAVE receive implementation.

The rest of this folder spells out _why_ each of these statements is true.

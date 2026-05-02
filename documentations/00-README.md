# Discord Live Translator — vc-captions-mvp branch

> _"In the name of God, Most Gracious, Most Merciful."_

This folder is the documentation for the **`vc-captions-mvp`** branch of
the `discord-live-translator` repo — a fork-and-gut rebuild that turns
the original "voice translate-and-speak-back" bot into a **realtime text
captions** product. As of 2026-05-02, three of seven build phases are
complete on this branch.

The original goal of this study was to answer two questions:

1. **What is the lift to bring the bot back to life on the current
   Discord platform?** (DAVE end-to-end-encryption mandate of 2026-03-02)
2. **What is the lift to make the bot emit realtime Kurdish text into a
   Discord text channel while people speak English in voice?**

Both questions have been answered empirically; the answers are below
and in [`10-de-risk-results.md`](./10-de-risk-results.md).

---

## Where to start

**If you have 5 minutes:** read [`11-handoff.md`](./11-handoff.md) §3 and §5.

**If you have 30 minutes:** in order — `11`, `08`, `10`, `09 §Phase 4`,
then `git log --oneline main..HEAD` for what's been done.

**If you're auditing a decision:** the file table below tells you which
doc owns which question.

| File | What it covers |
|------|----------------|
| [`01-architecture.md`](./01-architecture.md) | Original codebase as-built map (pre-rewrite). |
| [`02-current-state-audit.md`](./02-current-state-audit.md) | Original codebase health check (pre-rewrite). |
| [`03-discord-modernization.md`](./03-discord-modernization.md) | Discord-side changes (DAVE, etc.) — speculation; superseded for the receive path by `10`. |
| [`04-kurdish-output-design.md`](./04-kurdish-output-design.md) | Caption rendering design: script choice, RTL handling, latency budget, embed shape. |
| [`05-implementation-plan.md`](./05-implementation-plan.md) | Original phased plan from the audit. **Superseded by `09` for current scope.** |
| [`06-infra-and-cost.md`](./06-infra-and-cost.md) | Cost / sizing — VPS shapes, model RAM, cloud-API cost models. |
| [`07-risks-and-open-questions.md`](./07-risks-and-open-questions.md) | Risk register. Open questions resolved in `08`. |
| [`08-scope-lock-in.md`](./08-scope-lock-in.md) | **Authoritative v1 scope.** Read before writing code. |
| [`09-mvp-implementation-plan.md`](./09-mvp-implementation-plan.md) | **Authoritative build plan.** Phase status banners reflect what's actually been built. |
| [`10-de-risk-results.md`](./10-de-risk-results.md) | Phase 1 empirical findings — what's actually true about the libraries / latency / quality. |
| [`11-handoff.md`](./11-handoff.md) | **Read this first.** Current state, dev environment setup from scratch, key gotchas, what to do next. |

## TL;DR (current as of 2026-05-02)

- **Branch**: `vc-captions-mvp`. Remote removed. `main` is the frozen
  upstream snapshot.
- **Product**: text captions for one VC at a time → one configured text
  channel; activator picks target language. v1 launches Spanish,
  Sorani Kurdish, Kurmanji Kurdish.
- **Architecture**: 5 services in docker-compose — `bot/` (Node, Phase 4),
  `voice-recv/` (Python, Phase 5), `stt/` (Rust whisper.cpp, exists),
  `mt/` (Python NLLB-200 + ctranslate2 int8, **DONE**), `redis`.
- **Stack pivot from py-cord to discord.py.** Per Phase 1.1 results,
  py-cord 2.7.2 cannot complete a DAVE handshake (close 4017). The
  validated stack is discord.py 2.7.1 + the bundled `davey` package +
  `discord-ext-voice-recv` + a 30-line monkey-patch wiring DAVE
  decrypt into the receive pipeline. See `10` §1.1.
- **Phase status**: 0 ✅, 1 ✅ (PASS modulo human review), 2 ✅, 3 ⚠️
  partial, 4–7 not started.
- **Outstanding human-pole task**: native-speaker reviewer rates
  `mt/scratch/output/spot_check.csv` to lock the production NLLB
  model size (600M = €13/mo VPS, 1.3B = €25/mo).
- **Total lift remaining**: roughly 8 working days of focused work
  through Phases 3 + 4 + 5 + 6 + 7 if Kurdish review goes cleanly.

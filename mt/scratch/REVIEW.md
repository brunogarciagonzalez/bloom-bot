# Spot-check review instructions

Phase 1.2 of the MVP plan asks: **is NLLB-200's Kurdish quality
acceptable to native speakers?** This file explains how to read the
CSV output and what to send back.

## Files

- `spot_check.py` — the script that generates the translations.
- `output/spot_check.csv` — the output. One row per English sentence,
  one column per (target language × model size) combination.

## How to review

1. Open `output/spot_check.csv` in a spreadsheet (Numbers, Excel,
   Google Sheets — anything that handles UTF-8 + RTL Arabic script).
2. For each row, read the English sentence.
3. Rate each Kurdish translation cell as:
   - **C** — correct: meaning preserved, grammatical, natural.
   - **U** — understandable: imperfect but the listener gets the
     meaning. May have grammar quirks or word choice issues.
   - **W** — wrong: meaning lost, mistranslated, or unintelligible.
4. (Optional) Add a free-text comment for any cell where the
   translation is surprising — useful for diagnosing systemic issues.

A separate column or a marker beside each cell is fine; whatever
makes review fastest.

## Pass criterion

For each Kurdish dialect (Sorani / Kurmanji), each model variant
(600M / 1.3B):

- **Pass**: ≥80% of cells rated C or U.
- **Fail**: <80% C-or-U.

If 600M passes for both Kurdish dialects, the production deploy can
use the lighter 600M model (4 vCPU / 8 GB Hetzner CPX31, ~€13/mo).

If 1.3B passes but 600M fails, deploy uses 1.3B (4 vCPU / 16 GB
CPX41, ~€25/mo).

If both fail, escalate — we'd consider NLLB-200 3.3B (much larger
host needed) or a cloud MT API as fallbacks.

## Spanish baseline

The Spanish columns are a sanity check, not a product target. NLLB
Spanish is well-known to be near-human; if those columns look bad,
something is wrong with the script or the model download, not with
the language coverage.

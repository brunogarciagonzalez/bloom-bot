"""Target language registry.

Mirror of bot/src/languages.ts (now retired). Adding a language is one
entry here — the slash command's `target` choices are generated from
`TARGETS.keys()`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TargetSpec:
    display_name: str
    icon: str
    translator_code: str  # FLORES-200 code consumed by mt/
    script: Literal["latin", "arabic"]
    direction: Literal["ltr", "rtl"]
    accent_color: int  # discord embed color


TARGETS: dict[str, TargetSpec] = {
    "spanish": TargetSpec(
        display_name="Spanish",
        icon="🇪🇸",
        translator_code="spa_Latn",
        script="latin",
        direction="ltr",
        accent_color=0xC60B1E,
    ),
    "arabic": TargetSpec(
        display_name="Arabic",
        icon="🇵🇸",
        translator_code="arb_Arab",
        script="arabic",
        direction="rtl",
        accent_color=0x009639,
    ),
    "sorani": TargetSpec(
        display_name="Sorani Kurdish",
        icon="🇮🇶",
        translator_code="ckb_Arab",
        script="arabic",
        direction="rtl",
        accent_color=0xED1C24,
    ),
    "kurmanji": TargetSpec(
        display_name="Kurmanji Kurdish",
        icon="🇹🇷",
        translator_code="kmr_Latn",
        script="latin",
        direction="ltr",
        accent_color=0xFECB00,
    ),
}

TARGET_KEYS: list[str] = list(TARGETS.keys())


def is_target_key(value: str) -> bool:
    return value in TARGETS

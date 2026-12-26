"""Language-neutral text signals for grounded video selection.

These are modest ranking hints, not a translation engine or a claim that a
phrase will go viral. Keep combining marks with their base letters.
"""
from __future__ import annotations
import unicodedata


HOOK_TERMS = frozenset({
    "but", "however", "secret", "mistake", "problem", "why", "how", "never",
    "best", "worst", "surprising", "important", "truth", "actually", "because",
    "क्यों", "कैसे", "गलती", "सच", "लेकिन",
    "ఎందుకు", "ఎలా", "తప్పు", "నిజం", "కానీ",
    "ஏன்", "எப்படி", "தவறு", "உண்மை", "ஆனால்",
    "ಯಾಕೆ", "ಹೇಗೆ", "ತಪ್ಪು", "ನಿಜ", "ಆದರೆ",
    "എന്തുകൊണ്ട്", "എങ്ങനെ", "തെറ്റ്", "സത്യം", "പക്ഷേ",
    "kyun", "kaise", "galti", "enduku", "ela", "tappu",
    "eppadi", "yaake", "hege", "engane",
})
SENTENCE_ENDINGS = (".", "?", "!", "।", "॥", "…", "？", "！")


def normalized_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    result, current = [], []
    for char in text:
        category = unicodedata.category(char)
        if category[0] in {"L", "N"} or category[0] == "M" and current:
            current.append(char)
        elif char in "\u200c\u200d":
            # Formatting joiners do not create word breaks for ranking.
            continue
        elif current:
            result.append("".join(current))
            current = []
    if current:
        result.append("".join(current))
    return result


def hook_hits(text: str) -> set[str]:
    return set(normalized_tokens(text)) & HOOK_TERMS


def complete_sentence(text: str) -> bool:
    return text.rstrip().rstrip("\"'”’»)]}").rstrip().endswith(SENTENCE_ENDINGS)

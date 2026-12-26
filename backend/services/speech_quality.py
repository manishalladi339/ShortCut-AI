"""Shared speech-safe editing and deterministic caption coverage checks.

Measured timestamps are evidence, not a guarantee of ASR accuracy. No timing is
fabricated. Prefer retaining silence to cutting through measured speech.
"""
from __future__ import annotations

from services.speech_captions import _rows, source_caption_cues


class SpeechQualityError(ValueError):
    pass


def protect_speech_ranges(record, source_ranges):
    """Drop partial outer words and restore any internal cut crossing speech.

    Never expand outside the selected highlight: doing so could overlap another
    highlight or violate an explicit duration budget. When only coarse segment
    timing exists, protect the entire segment rather than guessing word times.
    """
    if not source_ranges:
        return []
    speech = _rows(record.get("words")) or _rows(record.get("segments"))
    if not speech:
        return [dict(part) for part in source_ranges]
    a, b = float(source_ranges[0]["start"]), float(source_ranges[-1]["end"])
    for start, end, _, _ in speech:
        if start < a < end:
            a = end
    for start, end, _, _ in reversed(speech):
        if start < b < end:
            b = start
    if b <= a:
        return []
    retained = []
    for part in source_ranges:
        start = max(a, float(part["start"]))
        end = min(b, float(part["end"]))
        if end <= start:
            continue
        if retained and (start <= retained[-1]["end"] or any(
            word_start < start and word_end > retained[-1]["end"]
            for word_start, word_end, _, _ in speech
        )):
            retained[-1]["end"] = max(end, retained[-1]["end"])
        else:
            retained.append({"start": start, "end": end})
    return retained


def verified_source_cues(*, record, source_ranges, timeline_start, ticks_per_second, granularity="phrase"):
    """Generate cues and compare their text to all measured retained speech.

    Verify original-language text before optional translation. This cannot
    verify words the recognizer never returned, or translation quality.
    """
    try:
        cues = source_caption_cues(record=record, source_ranges=source_ranges,
                                   timeline_start=timeline_start,
                                   ticks_per_second=ticks_per_second, granularity=granularity)
    except ValueError as exc:
        raise SpeechQualityError(str(exc)) from exc
    speech = _rows(record.get("words")) or _rows(record.get("segments"))
    expected = []
    for part in source_ranges:
        a, b = part["start"], part["end"]
        for start, end, text, _ in speech:
            if end > a and start < b:
                expected.extend(text.split())
    actual = [word for cue in cues for word in cue["text"].split()]
    if actual != expected:
        raise SpeechQualityError("Measured speech and generated subtitle text do not match. "
                                 "No incomplete captioned edit was applied.")
    return cues

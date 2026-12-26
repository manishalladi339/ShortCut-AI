"""Shared caption QA safety rules; measured timing is not a repair guess."""
from __future__ import annotations


def can_retime(style):
    style = style or {}
    return (style.get("source") not in {
        "narration_transcript", "generated_overlay", "voiceover_disclosure"
    } and style.get("timing_quality") not in {
        "provider_word_timestamps", "provider_segment_timestamps",
        "provider_timestamps", "chunk_aligned"
    })


def caption_lane(style):
    # Matches the independent positions of the ASS renderer. Higher/lower
    # speech captions remain one lane because multiple lines can collide.
    pos = str((style or {}).get("vertical_position") or "default").lower()
    if pos == "voiceover_label":
        return "disclosure"
    if pos == "top":
        return "top"
    return "speech"

"""Opt-in source audio restoration with bounded local FFmpeg filters.

Noise reduction is conservative and cannot reliably isolate a voice from
other speakers, music, clipping or strong reverberation. Never apply it to a
music bed, generated narration or an unrequested source.
"""
from __future__ import annotations

CLEANUP_FILTERS = {
    "off": "",
    "light": "highpass=f=65,afftdn=nr=8:nf=-42:tn=1",
    "strong": "highpass=f=85,afftdn=nr=14:nf=-38:tn=1",
}


def source_cleanup_filter(mode: str) -> str:
    if mode not in CLEANUP_FILTERS:
        raise ValueError("Unsupported source audio cleanup mode")
    return CLEANUP_FILTERS[mode]


def apply_source_cleanup(plan, body):
    for op in plan.get("operations") or []:
        if op["operation"] == "add_clip":
            metadata = op["payload"].setdefault("metadata", {})
            if body.audio_cleanup == "off":
                metadata.pop("audio_cleanup", None)
            else:
                metadata["audio_cleanup"] = body.audio_cleanup
    return plan

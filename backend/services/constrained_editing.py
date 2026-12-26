"""Localized Create-With-Me planning and deterministic mutation.

The planner supports localized caption/B-roll/music edits plus a conservative
sequence-wide speaker-removal operation. Story edits are applied atomically with
global ripple semantics so synchronized timeline content cannot silently drift.
"""
from __future__ import annotations

import re
import math
import uuid
from copy import deepcopy
from typing import Any

from models.project_state import ProjectStateDocument
from services.scoped_pacing import apply_retime_scope, pacing_operations


def _active_sequence(state: dict) -> dict:
    sequence = next(
        (
            item
            for item in state.get("sequences", [])
            if item.get("id") == state.get("active_sequence_id")
        ),
        None,
    )
    if not sequence:
        raise ValueError("Active sequence is unavailable")
    return sequence


def _ticks_per_second(sequence: dict) -> float:
    timebase = sequence.get("timebase") or {}
    return float(timebase.get("numerator") or 1000) / float(
        timebase.get("denominator") or 1
    )


def _timeline_end_ticks(sequence: dict) -> int:
    ends = [0]
    for track in sequence.get("tracks") or []:
        for clip in track.get("clips") or []:
            ends.append(int(clip.get("timeline_start") or 0) + int(clip.get("duration") or 0))
    for cue in sequence.get("captions") or []:
        ends.append(int(cue.get("start") or 0) + int(cue.get("duration") or 0))
    return max(ends)


def _contained(start: int, duration: int, scope_start: int, scope_end: int) -> bool:
    """True only when mutating the whole item cannot leak outside approved scope."""
    end = start + duration
    return start >= scope_start and end <= scope_end


_NUMBER_WORDS = {
    "one": 1.0,
    "two": 2.0,
    "three": 3.0,
    "four": 4.0,
    "five": 5.0,
    "six": 6.0,
    "seven": 7.0,
    "eight": 8.0,
    "nine": 9.0,
    "ten": 10.0,
    "eleven": 11.0,
    "twelve": 12.0,
    "thirteen": 13.0,
    "fourteen": 14.0,
    "fifteen": 15.0,
    "sixteen": 16.0,
    "seventeen": 17.0,
    "eighteen": 18.0,
    "nineteen": 19.0,
    "twenty": 20.0,
}


def _duration_token_value(token: str) -> float:
    lowered = token.strip().lower()
    if lowered in _NUMBER_WORDS:
        return _NUMBER_WORDS[lowered]
    return float(lowered)


def _derive_scope(
    *,
    instruction: str,
    sequence: dict,
    explicit_start_sec: float | None,
    explicit_end_sec: float | None,
) -> tuple[float, float]:
    tps = _ticks_per_second(sequence)
    total_sec = max(0.1, _timeline_end_ticks(sequence) / tps)
    lowered = instruction.lower()

    def bounded(start, end):
        if not all(math.isfinite(v) for v in (start,end)) or start < 0 or end <= start or start >= total_sec:
            raise ValueError("The requested time range is invalid or outside this video.")
        return start, min(end,total_sec)

    if explicit_start_sec is not None or explicit_end_sec is not None:
        return bounded(float(explicit_start_sec or 0.0),
                       float(explicit_end_sec if explicit_end_sec is not None else total_sec))

    # Recognize explicit clock/second ranges before any intro/outro defaults.
    token = r"(?:\d{1,3}:\d{2}(?::\d{2})?|\d+(?:\.\d+)?|" + "|".join(_NUMBER_WORDS) + r")"
    unit = r"\s*(?:seconds?|secs?|s)?"
    def seconds(value):
        if ":" in value:
            parts = list(map(int,value.split(":")))
            if any(v >= 60 for v in parts[1:]):
                raise ValueError("Invalid clock timestamp.")
            return float(sum(v*60**i for i,v in enumerate(reversed(parts))))
        return _duration_token_value(value)

    ranges = list(re.finditer(
        rf"\b(?:from\s+({token}){unit}\s+to\s+({token}){unit}|"
        rf"between\s+({token}){unit}\s+and\s+({token}){unit})\b",lowered))
    ranges += list(re.finditer(rf"(?<![\w.])({token}){unit}\s*[-–—]\s*({token}){unit}(?![\w.])",lowered))
    if len(ranges)>1:
        raise ValueError("Please request one time range at a time.")
    if ranges:
        values=[v for v in ranges[0].groups() if v is not None]
        return bounded(seconds(values[0]), seconds(values[1]))

    first_last = list(re.finditer(
        rf"\b(first|opening|intro(?:duction)?|last|final|ending)\s+({token})\s*(?:seconds?|secs?|s)\b",lowered))
    if len(first_last)>1:
        raise ValueError("Please request one time range at a time.")
    if first_last:
        kind,value=first_last[0].groups()
        length=seconds(value)
        return bounded(max(0.,total_sec-length),total_sec) if kind in {"last","final","ending"} else bounded(0.,length)

    # An unresolved local reference is not permission to edit the whole video.
    if re.search(r"\b(?:between|from|at|after|before)\s+(?:\d|"+ "|".join(_NUMBER_WORDS) +r"\b)",lowered) or re.search(
            r"\b(?:this|that|the selected|the current)\s+(?:shot|clip|section|part|segment)\b|\b(?:middle|halfway)\b|\b(?:first|last|final)\s+\d",lowered):
        raise ValueError("Please specify one exact time range, such as from 5 to 10 seconds.")
    if any(term in lowered for term in ("intro", "opening", "beginning")):
        return 0.0, min(total_sec, 10.0)
    if any(term in lowered for term in ("ending", "outro", "at the end")):
        return max(0.0, total_sec - 10.0), total_sec
    return 0.0, total_sec


def _operation(
    *,
    operation: str,
    component: str,
    payload: dict,
    reason: str,
) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "operation": operation,
        "component": component,
        "payload": payload,
        "reason": reason,
    }


def _merge_tick_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[list[int]] = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return [(start, end) for start, end in merged]


def _deleted_before(tick: int, intervals: list[tuple[int, int]]) -> int:
    deleted = 0
    for start, end in intervals:
        if tick <= start:
            break
        deleted += max(0, min(tick, end) - start)
    return deleted


def _deleted_overlap(
    start: int,
    end: int,
    intervals: list[tuple[int, int]],
) -> int:
    return sum(
        max(0, min(end, removed_end) - max(start, removed_start))
        for removed_start, removed_end in intervals
    )


def _available_primary_speakers(sequence: dict) -> list[str]:
    return sorted(
        {
            str((clip.get("metadata") or {}).get("primary_speaker"))
            for track in (sequence.get("tracks") or [])
            if track.get("kind") == "video"
            for clip in (track.get("clips") or [])
            if (clip.get("metadata") or {}).get("primary_speaker")
        }
    )


def _resolve_speaker_target(instruction: str, available: list[str]) -> str | None:
    lowered = instruction.lower()
    normalized = lowered.replace("-", "_").replace(" ", "_")

    for speaker in available:
        value = speaker.lower()
        if value in lowered or value in normalized:
            return speaker

    letter = re.search(r"\bspeaker\s+([a-z])\b", lowered)
    if letter:
        candidate = f"speaker_{ord(letter.group(1)) - ord('a')}"
        return next(
            (speaker for speaker in available if speaker.lower() == candidate),
            None,
        )

    number = re.search(r"\bspeaker[_\s-]?(\d+)\b", lowered)
    if number:
        candidate = f"speaker_{number.group(1)}"
        return next(
            (speaker for speaker in available if speaker.lower() == candidate),
            None,
        )
    return None


def _speaker_removal_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    lowered = instruction.lower()
    wants_removal = bool(
        re.search(r"\b(?:remove|delete|cut)\s+(?:out\s+)?(?:all\s+of\s+)?speaker", lowered)
    )
    if not wants_removal:
        return [], []

    available = _available_primary_speakers(sequence)
    target = _resolve_speaker_target(instruction, available)
    if not target:
        names = ", ".join(available) if available else "none"
        raise ValueError(
            "Could not resolve the requested speaker from diarized primary clips. "
            f"Available speaker labels: {names}."
        )

    matching: list[dict] = []
    for track in sequence.get("tracks") or []:
        if track.get("kind") != "video":
            continue
        if track.get("locked"):
            raise ValueError("Primary video track is locked; speaker removal was not proposed.")
        for clip in track.get("clips") or []:
            metadata = clip.get("metadata") or {}
            if metadata.get("primary_speaker") != target:
                continue
            if not _contained(
                int(clip.get("timeline_start") or 0),
                int(clip.get("duration") or 0),
                scope_start,
                scope_end,
            ):
                continue
            matching.append(clip)

    if not matching:
        return [f"remove_{target}"], []

    intervals = _merge_tick_intervals(
        [
            (
                int(clip["timeline_start"]),
                int(clip["timeline_start"]) + int(clip["duration"]),
            )
            for clip in matching
        ]
    )
    total_removed = sum(end - start for start, end in intervals)
    tps = _ticks_per_second(sequence)
    operation = _operation(
        operation="remove_speaker_ripple",
        component="story",
        payload={
            "sequence_id": sequence["id"],
            "speaker": target,
            "clip_ids": [clip["id"] for clip in matching],
            "removed_intervals": [
                {"start": start, "end": end} for start, end in intervals
            ],
            "removed_duration_ticks": total_removed,
        },
        reason=(
            f"Remove {len(matching)} diarized primary clip"
            f"{'' if len(matching) == 1 else 's'} for {target} and ripple "
            f"{total_removed / tps:.2f}s out of the complete sequence."
        ),
    )
    return [f"remove_{target}"], [operation]


def _apply_speaker_ripple(sequence: dict, payload: dict) -> None:
    target = str(payload.get("speaker") or "")
    selected_ids = {str(value) for value in (payload.get("clip_ids") or [])}
    if not target or not selected_ids:
        raise ValueError("Speaker-removal proposal is missing its grounded clip selection")

    selected: list[dict] = []
    for track in sequence.get("tracks") or []:
        if track.get("kind") != "video":
            continue
        for clip in track.get("clips") or []:
            if clip.get("id") not in selected_ids:
                continue
            if (clip.get("metadata") or {}).get("primary_speaker") != target:
                raise ValueError("Speaker-removal target no longer matches the proposal")
            selected.append(clip)

    if {clip.get("id") for clip in selected} != selected_ids:
        raise ValueError("One or more speaker-removal clips no longer exist")

    intervals = _merge_tick_intervals(
        [
            (
                int(clip["timeline_start"]),
                int(clip["timeline_start"]) + int(clip["duration"]),
            )
            for clip in selected
        ]
    )
    if not intervals:
        raise ValueError("Speaker-removal proposal has no valid timeline intervals")

    earliest = intervals[0][0]
    for track in sequence.get("tracks") or []:
        clips = track.get("clips") or []
        if track.get("locked") and any(
            int(clip.get("timeline_start") or 0) + int(clip.get("duration") or 0)
            > earliest
            for clip in clips
        ):
            raise ValueError(
                f"Track '{track.get('name') or track.get('id')}' is locked and would lose sync"
            )

        next_clips: list[dict] = []
        for clip in clips:
            clip_id = str(clip.get("id") or "")
            start = int(clip.get("timeline_start") or 0)
            duration = int(clip.get("duration") or 0)
            end = start + duration

            if track.get("kind") == "video" and clip_id in selected_ids:
                continue

            overlap = _deleted_overlap(start, end, intervals)
            if track.get("kind") == "video" and overlap > 0:
                raise ValueError(
                    "Another primary video clip overlaps the removed speaker range; "
                    "ShortCut refused to create an ambiguous ripple edit"
                )

            shifted = deepcopy(clip)
            new_start = start - _deleted_before(start, intervals)
            new_end = end - _deleted_before(end, intervals)
            new_duration = max(0, new_end - new_start)

            if overlap > 0:
                metadata = clip.get("metadata") or {}
                kind = track.get("kind")
                safe_ai_overlay = kind == "overlay" and bool(
                    metadata.get("broll") or metadata.get("ai_plan_id")
                )
                safe_music = kind == "audio" and bool(metadata.get("music_bed"))
                if not (safe_ai_overlay or safe_music):
                    raise ValueError(
                        "A user-authored or non-music clip overlaps the speaker range; "
                        "ShortCut refused to truncate it automatically"
                    )
                if new_duration <= 0:
                    continue

                ratio = new_duration / max(1, duration)
                shifted["duration"] = new_duration
                shifted["source_duration"] = max(
                    1,
                    round(int(clip.get("source_duration") or duration) * ratio),
                )
                shifted["transition_in"] = None
                shifted["transition_out"] = None
                shifted["metadata"] = {
                    **metadata,
                    "ripple_trimmed": True,
                    "ripple_removed_speaker": target,
                }

            shifted["timeline_start"] = new_start
            next_clips.append(shifted)

        track["clips"] = next_clips

    next_captions: list[dict] = []
    for cue in sequence.get("captions") or []:
        start = int(cue.get("start") or 0)
        duration = int(cue.get("duration") or 0)
        end = start + duration
        overlap = _deleted_overlap(start, end, intervals)
        if overlap >= duration and duration > 0:
            style = cue.get("style") or {}
            if style.get("source") == "transcript" or style.get("ai_plan_id"):
                continue
            raise ValueError(
                "A user-authored caption is fully inside the removed speaker range"
            )
        if overlap > 0:
            raise ValueError(
                "A caption crosses the speaker-removal boundary; "
                "ShortCut refused to truncate its text automatically"
            )

        shifted = deepcopy(cue)
        shifted["start"] = start - _deleted_before(start, intervals)
        next_captions.append(shifted)

    sequence["captions"] = next_captions


def _motion_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    """Plan appearance-only motion without changing clip timing or source ranges."""
    lowered = instruction.lower()
    motion_terms = (
        "zoom",
        "push in",
        "push-in",
        "pull out",
        "pull-out",
        "pan left",
        "pan right",
        "pan up",
        "pan down",
        "ken burns",
        "motion",
    )
    if not any(term in lowered for term in motion_terms):
        return [], []

    remove_motion = bool(
        re.search(
            r"\b(?:remove|disable|clear|turn\s+off)\s+(?:the\s+)?"
            r"(?:motion|push[- ]?in|zoom|pan)\b",
            lowered,
        )
        or re.search(
            r"\b(?:make|keep)\s+(?:this\s+|the\s+)?(?:shot|clip)\s+static\b",
            lowered,
        )
    )

    target_overlay = any(
        term in lowered for term in ("b-roll", "broll", "b roll", "overlay")
    )
    target_kind = "overlay" if target_overlay else "video"

    zoom_in = bool(
        re.search(r"\b(?:zoom\s+in|push[ -]?in)\b", lowered)
        or "ken burns" in lowered
    )
    zoom_out = bool(re.search(r"\b(?:zoom\s+out|pull[ -]?out)\b", lowered))
    pan_left = "pan left" in lowered
    pan_right = "pan right" in lowered
    pan_up = "pan up" in lowered
    pan_down = "pan down" in lowered

    if not remove_motion and not any(
        (zoom_in, zoom_out, pan_left, pan_right, pan_up, pan_down)
    ):
        if re.search(
            r"\b(?:(?:add|give|use)\s+(?:some\s+)?(?:subtle\s+|gentle\s+)?motion|"
            r"subtle\s+motion)\b",
            lowered,
        ):
            zoom_in = True
        else:
            return [], []

    intensity = 0.08
    if re.search(r"\b(?:slight|slightly|subtle|gentle|slow|slowly)\b", lowered):
        intensity = 0.05
    elif re.search(r"\b(?:strong|stronger|dramatic|much)\b", lowered):
        intensity = 0.12

    easing = "ease_in_out"
    if "linear" in lowered:
        easing = "linear"
    elif re.search(r"\bease\s+in\b", lowered) and "out" not in lowered:
        easing = "ease_in"
    elif re.search(r"\bease\s+out\b", lowered) and "in" not in lowered:
        easing = "ease_out"

    operations: list[dict] = []
    for track in sequence.get("tracks") or []:
        if track.get("kind") != target_kind or track.get("locked"):
            continue
        for clip in track.get("clips") or []:
            start_tick = int(clip.get("timeline_start") or 0)
            duration = int(clip.get("duration") or 0)
            if duration <= 0 or not _contained(
                start_tick,
                duration,
                scope_start,
                scope_end,
            ):
                continue

            transform = deepcopy(clip.get("transform") or {})
            base_scale = float(transform.get("scale", 1.0))
            base_x = float(transform.get("position_x", 0.0))
            base_y = float(transform.get("position_y", 0.0))
            metadata = clip.get("metadata") or {}

            has_pan = any((pan_left, pan_right, pan_up, pan_down))
            has_crop_slack = bool(metadata.get("reframe")) or base_scale >= 1.1
            if has_pan and not has_crop_slack:
                # Without source dimensions here, ShortCut cannot prove that moving
                # an uncropped frame will not expose canvas. Prefer no edit.
                continue

            if remove_motion:
                keyframes: list[dict] = []
                preset = "static"
                reason = (
                    "Remove transform motion while preserving the clip's static framing, "
                    "timeline position, duration and source range."
                )
            else:
                start_scale = base_scale
                end_scale = base_scale
                start_x = base_x
                end_x = base_x
                start_y = base_y
                end_y = base_y

                if zoom_in:
                    end_scale = min(10.0, base_scale * (1.0 + intensity))
                elif zoom_out:
                    start_scale = min(10.0, base_scale * (1.0 + intensity))

                x_offset = float(sequence.get("width") or 1080) * intensity * 0.30
                y_offset = float(sequence.get("height") or 1920) * intensity * 0.20

                if any((pan_left, pan_right, pan_up, pan_down)):
                    # Grow the frame while moving it so a verified crop keeps
                    # enough edge coverage throughout the pan.
                    end_scale = max(end_scale, min(10.0, base_scale * (1.0 + intensity)))

                # Camera-direction semantics: pan right moves the media left.
                if pan_right:
                    end_x = base_x - x_offset
                elif pan_left:
                    end_x = base_x + x_offset
                if pan_up:
                    end_y = base_y + y_offset
                elif pan_down:
                    end_y = base_y - y_offset

                keyframes = [
                    {
                        "at": 0.0,
                        "scale": round(start_scale, 6),
                        "position_x": round(start_x, 3),
                        "position_y": round(start_y, 3),
                        "easing": easing,
                    },
                    {
                        "at": 1.0,
                        "scale": round(end_scale, 6),
                        "position_x": round(end_x, 3),
                        "position_y": round(end_y, 3),
                        "easing": easing,
                    },
                ]

                labels = []
                if zoom_in:
                    labels.append("push in")
                if zoom_out:
                    labels.append("pull out")
                if pan_left:
                    labels.append("pan left")
                if pan_right:
                    labels.append("pan right")
                if pan_up:
                    labels.append("pan up")
                if pan_down:
                    labels.append("pan down")
                preset = "_".join(label.replace(" ", "_") for label in labels) or "motion"
                reason = (
                    "Apply "
                    + " + ".join(labels or ["subtle motion"])
                    + f" using {easing.replace('_', ' ')} easing without changing "
                    "clip timing or source media."
                )

            operations.append(
                _operation(
                    operation="set_motion_keyframes",
                    component="broll" if target_kind == "overlay" else "story",
                    payload={
                        "sequence_id": sequence["id"],
                        "track_id": track["id"],
                        "clip_id": clip["id"],
                        "keyframes": keyframes,
                        "motion_preset": preset,
                    },
                    reason=reason,
                )
            )

    if remove_motion:
        intent = "remove_motion"
    else:
        requested = [
            ("push_in", zoom_in),
            ("pull_out", zoom_out),
            ("pan_left", pan_left),
            ("pan_right", pan_right),
            ("pan_up", pan_up),
            ("pan_down", pan_down),
        ]
        active = [name for name, enabled in requested if enabled]
        intent = active[0] if len(active) == 1 else "visual_motion"
    return [intent], operations

def _transition_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    """Plan visual entrance/exit transitions without changing timeline geometry."""
    lowered = instruction.lower()
    if any(term in lowered for term in ("caption", "captions", "subtitle", "subtitles")):
        return [], []
    if (
        any(term in lowered for term in ("music", "soundtrack", "audio bed"))
        and not any(term in lowered for term in ("shot", "clip", "video", "b-roll", "broll", "overlay"))
    ):
        return [], []

    mentions_broll = any(term in lowered for term in ("b-roll", "broll", "b roll", "overlay"))
    remove = bool(
        re.search(
            r"\b(?:remove|clear|disable|turn\s+off)\s+(?:the\s+)?(?:visual\s+)?transitions?\b",
            lowered,
        )
        or re.search(r"\bno\s+transitions?\b", lowered)
    )
    mentions_fade = bool(re.search(r"\bfade\b", lowered))
    mentions_slide = bool(re.search(r"\bslide\b", lowered))
    if not (remove or mentions_fade or mentions_slide):
        return [], []

    if re.search(r"\b(?:quick|fast|snappy)\b", lowered):
        duration_sec = 0.18
    elif re.search(r"\b(?:slow|smooth|gentle)\b", lowered):
        duration_sec = 0.40
    else:
        duration_sec = 0.25

    set_in = False
    set_out = False
    kind: str | None = None

    if remove:
        mode = "remove_transition"
        set_in = True
        set_out = True
    elif mentions_fade:
        kind = "fade"
        has_in = bool(re.search(r"\bin\b", lowered))
        has_out = bool(re.search(r"\bout\b", lowered))
        set_in = has_in or not has_out
        set_out = has_out or not has_in
        mode = "fade_transition"
    else:
        if re.search(r"\b(?:from\s+(?:the\s+)?left|slide\s+(?:in\s+)?from\s+(?:the\s+)?left)\b", lowered):
            kind = "slide_left"
        elif re.search(r"\b(?:from\s+(?:the\s+)?right|slide\s+(?:in\s+)?from\s+(?:the\s+)?right)\b", lowered):
            kind = "slide_right"
        elif re.search(r"\b(?:from\s+(?:the\s+)?bottom|slide\s+up)\b", lowered):
            kind = "slide_up"
        elif re.search(r"\b(?:from\s+(?:the\s+)?top|slide\s+down)\b", lowered):
            kind = "slide_down"
        elif re.search(r"\b(?:to\s+(?:the\s+)?left|out\s+left)\b", lowered):
            kind = "slide_left"
        elif re.search(r"\b(?:to\s+(?:the\s+)?right|out\s+right)\b", lowered):
            kind = "slide_right"
        elif re.search(r"\b(?:to\s+(?:the\s+)?top|out\s+up)\b", lowered):
            kind = "slide_up"
        elif re.search(r"\b(?:to\s+(?:the\s+)?bottom|out\s+down)\b", lowered):
            kind = "slide_down"
        else:
            raise ValueError(
                "Slide transitions need a direction such as from left, from right, "
                "slide up, or slide down."
            )

        set_out = bool(
            re.search(
                r"\b(?:out|exit|to\s+(?:the\s+)?(?:left|right|top|bottom))\b",
                lowered,
            )
        )
        set_in = not set_out
        mode = f"{kind}_{'out' if set_out else 'in'}"

    operations: list[dict] = []
    tps = _ticks_per_second(sequence)
    for track in sequence.get("tracks") or []:
        kind_name = track.get("kind")
        if mentions_broll:
            if kind_name != "overlay" or track.get("locked"):
                continue
            component = "broll"
        else:
            if kind_name != "video" or track.get("locked"):
                continue
            component = "story"

        for clip in track.get("clips") or []:
            if not _contained(
                int(clip.get("timeline_start") or 0),
                int(clip.get("duration") or 0),
                scope_start,
                scope_end,
            ):
                continue
            if component == "broll":
                metadata = clip.get("metadata") or {}
                if not (metadata.get("broll") or metadata.get("ai_plan_id")):
                    continue

            payload = {
                "sequence_id": sequence["id"],
                "track_id": track["id"],
                "clip_id": clip["id"],
            }
            if remove:
                payload["transition_in"] = None
                payload["transition_out"] = None
                reason = (
                    "Remove visual transitions while preserving clip timing, source "
                    "range and all other clip properties."
                )
            else:
                clip_duration = int(clip.get("duration") or 0)
                transition_ticks = max(
                    1,
                    min(round(duration_sec * tps), max(1, clip_duration // 2)),
                )
                transition = {"kind": kind, "duration": transition_ticks}
                if set_in:
                    payload["transition_in"] = transition
                if set_out:
                    payload["transition_out"] = transition
                reason = (
                    f"Apply {kind.replace('_', ' ')} transition "
                    f"({transition_ticks / tps:.2f}s) without changing timeline "
                    "position, duration or source range."
                )

            operations.append(
                _operation(
                    operation="set_clip_transition",
                    component=component,
                    payload=payload,
                    reason=reason,
                )
            )

    return [mode], operations



def _caption_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    lowered = instruction.lower()
    mentions = any(term in lowered for term in ("caption", "captions", "subtitle", "subtitles"))
    if not mentions:
        return [], []

    captions = [
        cue
        for cue in sequence.get("captions") or []
        if (cue.get("style") or {}).get("source") not in {"generated_overlay","voiceover_disclosure"}
        and _contained(
            int(cue.get("start") or 0),
            int(cue.get("duration") or 0),
            scope_start,
            scope_end,
        )
    ]
    operations: list[dict] = []
    intents: list[str] = []

    caption_subject = r"(?:caption|captions|subtitle|subtitles)"
    remove = bool(
        re.search(
            rf"\b(?:remove|delete|hide)\s+(?:the\s+)?(?:all\s+)?{caption_subject}\b",
            lowered,
        )
        or re.search(rf"\bno\s+{caption_subject}\b", lowered)
    )
    if remove:
        intents.append("remove_captions")
        for cue in captions:
            operations.append(
                _operation(
                    operation="remove_caption",
                    component="captions",
                    payload={
                        "sequence_id": sequence["id"],
                        "caption_id": cue["id"],
                    },
                    reason="Caption is fully contained in the requested edit scope.",
                )
            )
        return intents, operations

    style_patch: dict[str, Any] = {}
    style_reasons: list[str] = []
    if re.search(
        rf"\b(?:minimal|simpler|simple)\s+(?:the\s+)?{caption_subject}\b|"
        rf"\b{caption_subject}\s+(?:more\s+)?(?:minimal|simpler|simple)\b",
        lowered,
    ):
        style_patch["preset"] = "minimal"
        style_reasons.append("use a minimal caption preset")
    if re.search(
        rf"\b(?:make\s+)?(?:the\s+)?{caption_subject}\s+(?:a\s+)?(?:bit\s+)?smaller\b|"
        rf"\b(?:smaller|shrink|reduce)\s+(?:the\s+)?{caption_subject}\b",
        lowered,
    ):
        style_patch["size_scale"] = 0.85
        style_reasons.append("reduce caption size")
    if re.search(
        rf"\b(?:make\s+)?(?:the\s+)?{caption_subject}\s+(?:a\s+)?(?:bit\s+)?(?:larger|bigger)\b|"
        rf"\b(?:larger|bigger|increase)\s+(?:the\s+)?{caption_subject}\b",
        lowered,
    ):
        style_patch["size_scale"] = 1.15
        style_reasons.append("increase caption size")
    if re.search(
        rf"\b(?:move\s+)?(?:the\s+)?{caption_subject}\s+lower\b|"
        rf"\b{caption_subject}\s+lower\s+on\s+screen\b",
        lowered,
    ):
        style_patch["vertical_position"] = "lower"
        style_reasons.append("move captions lower")
    if re.search(
        rf"\b(?:move\s+)?(?:the\s+)?{caption_subject}\s+higher\b|"
        rf"\b{caption_subject}\s+higher\s+on\s+screen\b",
        lowered,
    ):
        style_patch["vertical_position"] = "higher"
        style_reasons.append("move captions higher")

    if re.search(
        rf"\b(?:social|bold|punchy)\s+{caption_subject}\b|"
        rf"\b{caption_subject}\s+(?:more\s+)?(?:social|bold|punchy)\b",
        lowered,
    ):
        style_patch["preset"] = "social"
        style_reasons.append("use a bold social caption preset")

    animation: str | None = None
    if (
        re.search(
            rf"\b(?:remove|disable|turn\s+off)\s+(?:the\s+)?(?:{caption_subject}\s+)?animation\b",
            lowered,
        )
        or re.search(rf"\bstatic\s+{caption_subject}\b", lowered)
        or re.search(
            rf"\b(?:make\s+)?(?:the\s+)?{caption_subject}\s+static\b",
            lowered,
        )
    ):
        animation = "none"
        style_reasons.append("disable caption animation")
    elif (
        re.search(
            rf"\b(?:make\s+)?(?:the\s+)?{caption_subject}\s+(?:pop|bounce|punch)\b",
            lowered,
        )
        or re.search(rf"\b(?:pop|bouncy|punchy)\s+{caption_subject}\b", lowered)
        or re.search(rf"\banimated\s+{caption_subject}\b", lowered)
    ):
        animation = "pop"
        style_reasons.append("use pop caption animation")
    elif (
        re.search(
            rf"\b(?:slide|move)\s+(?:the\s+)?{caption_subject}\s+up\b",
            lowered,
        )
        or re.search(rf"\b{caption_subject}\s+(?:slide|rise)\s+up\b", lowered)
    ):
        animation = "slide_up"
        style_reasons.append("use slide-up caption animation")
    elif (
        re.search(
            rf"\bfade\s+(?:the\s+)?{caption_subject}\s+in\b",
            lowered,
        )
        or re.search(rf"\b{caption_subject}\s+(?:fade|fade\s+in)\b", lowered)
    ):
        animation = "fade"
        style_reasons.append("use fade caption animation")

    if animation is not None:
        style_patch["animation"] = animation

    if style_patch:
        intents.append("restyle_captions")
        for cue in captions:
            operations.append(
                _operation(
                    operation="update_caption",
                    component="captions",
                    payload={
                        "sequence_id": sequence["id"],
                        "caption_id": cue["id"],
                        "style": style_patch,
                    },
                    reason="; ".join(style_reasons).capitalize() + " within the requested scope.",
                )
            )
    return intents, operations


def _broll_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    lowered = instruction.lower()
    mentions_broll = any(term in lowered for term in ("b-roll", "broll", "b roll", "overlay"))
    removes = bool(
        re.search(
            r"\b(?:remove|delete|hide|clear)\s+(?:the\s+)?(?:all\s+)?(?:b-roll|broll|b\s+roll|overlays?)\b",
            lowered,
        )
    )
    if not (mentions_broll and removes):
        return [], []

    operations: list[dict] = []
    for track in sequence.get("tracks") or []:
        if track.get("kind") != "overlay" or track.get("locked"):
            continue
        for clip in track.get("clips") or []:
            if not _contained(
                int(clip.get("timeline_start") or 0),
                int(clip.get("duration") or 0),
                scope_start,
                scope_end,
            ):
                continue
            metadata = clip.get("metadata") or {}
            if metadata.get("broll") or metadata.get("ai_plan_id"):
                operations.append(
                    _operation(
                        operation="remove_clip",
                        component="broll",
                        payload={
                            "sequence_id": sequence["id"],
                            "track_id": track["id"],
                            "clip_id": clip["id"],
                        },
                        reason="AI B-roll overlaps the requested edit scope.",
                    )
                )
    return ["remove_broll"], operations


def _music_operations(
    *,
    instruction: str,
    sequence: dict,
    scope_start: int,
    scope_end: int,
) -> tuple[list[str], list[dict]]:
    lowered = instruction.lower()
    if not any(term in lowered for term in ("music", "music bed", "background audio")):
        return [], []

    music_subject = r"(?:background\s+)?music(?:\s+bed)?"
    mode = None
    if re.search(rf"\b(?:remove|delete)\s+(?:the\s+)?{music_subject}\b", lowered) or re.search(
        rf"\bno\s+{music_subject}\b", lowered
    ):
        mode = "remove_music"
    elif re.search(rf"\b(?:mute|silence)\s+(?:the\s+)?{music_subject}\b", lowered):
        mode = "mute_music"
    elif (
        re.search(rf"\b(?:lower|reduce|decrease)\s+(?:the\s+)?{music_subject}\b", lowered)
        or re.search(rf"\bturn\s+down\s+(?:the\s+)?{music_subject}\b", lowered)
        or re.search(rf"\bmake\s+(?:the\s+)?{music_subject}\s+quieter\b", lowered)
    ):
        mode = "lower_music"
    elif (
        re.search(rf"\b(?:raise|increase)\s+(?:the\s+)?{music_subject}\b", lowered)
        or re.search(rf"\bturn\s+up\s+(?:the\s+)?{music_subject}\b", lowered)
        or re.search(rf"\bmake\s+(?:the\s+)?{music_subject}\s+louder\b", lowered)
    ):
        mode = "raise_music"
    if mode is None:
        return [], []

    operations: list[dict] = []
    for track in sequence.get("tracks") or []:
        if track.get("kind") != "audio" or track.get("locked"):
            continue
        for clip in track.get("clips") or []:
            metadata = clip.get("metadata") or {}
            if not metadata.get("music_bed"):
                continue
            start=int(clip.get("timeline_start") or 0)
            end=start+int(clip.get("duration") or 0)
            if start>=scope_end or end<=scope_start:
                continue
            contained=_contained(start,end-start,scope_start,scope_end)
            payload = {
                "sequence_id": sequence["id"],
                "track_id": track["id"],
                "clip_id": clip["id"],
            }
            if not contained:
                if mode=="remove_music":
                    # A partial removal is intentionally a mute rather than
                    # destructive deletion: retain the source and timing.
                    volume=0.
                elif mode=="mute_music":
                    volume=0.
                elif mode=="lower_music":
                    volume=max(0.,round(float(clip.get("volume",1.))*.5,4))
                else:
                    volume=min(4.,round(float(clip.get("volume",1.))*1.25,4))
                lo,hi=max(start,scope_start),min(end,scope_end)
                # Never restart a fade midway or duplicate its transition.
                if start<lo<start+int((clip.get("transition_in") or {}).get("duration") or 0) or end-int((clip.get("transition_out") or {}).get("duration") or 0)<hi<end:
                    raise ValueError("The requested music scope crosses an existing fade. Choose a boundary outside the fade.")
                operations.append(_operation(operation="scope_music_volume",component="music",
                    payload={**payload,"scope_start":lo,"scope_end":hi,"volume":volume},
                    reason="Adjust only the requested interval of the music bed, preserving all other source ranges."))
                continue
            if mode == "remove_music":
                operations.append(
                    _operation(
                        operation="remove_clip",
                        component="music",
                        payload=payload,
                        reason="Music bed overlaps the requested edit scope.",
                    )
                )
            else:
                current = float(clip.get("volume", 1.0))
                if mode == "mute_music":
                    volume = 0.0
                elif mode == "lower_music":
                    volume = max(0.0, round(current * 0.5, 4))
                else:
                    volume = min(4.0, round(current * 1.25, 4))
                operations.append(
                    _operation(
                        operation="set_clip_properties",
                        component="music",
                        payload={**payload, "volume": volume},
                        reason=f"Adjust the music bed from volume {current:.3f} to {volume:.3f}.",
                    )
                )
    return [mode], operations


def _multi_caption_scope(instruction, sequence, explicit_start_sec, explicit_end_sec):
    """Recognize one repeated caption action over disjoint numeric intervals.

    Other compound edits must be requested separately. This narrow grammar
    prevents an action in one interval being silently applied to another.
    """
    if explicit_start_sec is not None or explicit_end_sec is not None:
        return None
    number=r"\d+(?:\.\d+)?"
    interval=rf"(?:from\s+{number}\s+to\s+{number}|{number}\s*[-–—]\s*{number})\s*(?:seconds?|secs?|s)?"
    pattern=(r"(?P<action>make\s+(?:the\s+)?(?:captions|subtitles)\s+(?:smaller|larger|bigger|pop|static|bold|simple|minimal)"
             r"|(?:remove|hide|delete)\s+(?:the\s+)?(?:captions|subtitles))"
             rf"\s+(?:in\s+)?(?P<ranges>{interval}(?:\s*(?:,\s*|\s+and\s+){interval}){{1,7}})")
    match=re.fullmatch(pattern,instruction.strip().lower())
    if not match:
        return None
    total=_timeline_end_ticks(sequence)/_ticks_per_second(sequence)
    ranges=[]
    for item in re.finditer(interval,match["ranges"]):
        nums=re.findall(number,item.group())
        start,end=map(float,nums)
        if not 0<=start<end<=total:
            raise ValueError("A requested caption interval is invalid or outside this video.")
        ranges.append((start,end))
    ranges.sort()
    if any(a[1]>b[0] for a,b in zip(ranges,ranges[1:])):
        raise ValueError("Caption intervals must not overlap.")
    return match["action"],ranges


def build_constrained_proposal(
    *,
    project_id: str,
    user_id: str,
    state: dict,
    instruction: str,
    scope_start_sec: float | None = None,
    scope_end_sec: float | None = None,
    additional_intents: list[str] | None = None,
    additional_operations: list[dict] | None = None,
) -> dict:
    # A keyword parser must never turn "don't remove captions" into
    # permission to remove them. The language adapter should resolve clear
    # positive edits separately; ambiguous negated mutations fail closed.
    if re.search(r"\b(?:do\s+not|don['’]t|never|must\s+not)\s+(?:remove|delete|hide|cut|mute|silence|lower|raise|reduce|increase|speed|change|replace|add|make|move|fade|zoom|pan)\b", instruction.lower()):
        raise ValueError("Please describe the change you want to apply; no negated edit was applied.")
    if re.search(r"\b(?:voiceover|voice-over|narration)\b",instruction.lower()) and not re.fullmatch(
        r"translate captions to (?:en|hi|te|ta|kn|ml|original)(?: from [\d.]+ to [\d.]+ seconds)?",instruction.strip().lower()):
        # The dedicated reviewed narration path handles valid additions;
        # do not partly apply unsupported compound narration requests.
        if re.search(r"\b(?:add|generate|create|replace|remove|delete|mute)\b.{0,60}\b(?:voiceover|voice-over|narration)\b",instruction.lower()):
            raise ValueError("Request narration separately; use a supported whole-reel voiceover command.")
    sequence = _active_sequence(state)
    tps = _ticks_per_second(sequence)
    if instruction.strip().lower() in {"create new variant","make a completely new variant while preserving this reel"}:
        if scope_start_sec is not None or scope_end_sec is not None or additional_operations or additional_intents:
            raise ValueError("Create a variant separately from other timeline edits.")
        if len(state["sequences"])>=20:
            raise ValueError("This project already has the maximum 20 drafts.")
        if not any(track.get("kind")=="video" and track.get("clips") for track in sequence.get("tracks",[])):
            raise ValueError("Create your first edit before making a variant.")
        return {
            "project_id":project_id,"user_id":user_id,"project_state_version":int(state["version"]),
            "status":"proposed","instruction":instruction.strip(),"interpreted_intents":["create_variant"],
            "scope_start_sec":0.,"scope_end_sec":max(.001,_timeline_end_ticks(sequence)/tps),
            "preserve_rules":["Keep every existing sequence and source unchanged."],
            "summary":"Create an independent empty draft using the same original footage. Choose a new creative brief after applying.",
            "operations":[_operation(operation="create_variant",component="story",
                payload={"sequence_id":sequence["id"],"variant_id":str(uuid.uuid4())},
                reason="Keep the original edit and its approval intact; plan the alternate edit in its own draft.")],
        }
    multi=_multi_caption_scope(instruction,sequence,scope_start_sec,scope_end_sec)
    intents: list[str] = []
    operations: list[dict] = []
    if multi:
        action,ranges=multi
        start_sec,end_sec=ranges[0][0],ranges[-1][1]
        if additional_intents or additional_operations:
            raise ValueError("Request other edits separately from multi-range caption changes.")
        for start,end in ranges:
            next_intents,next_operations=_caption_operations(instruction=action,sequence=sequence,
                scope_start=round(start*tps),scope_end=round(end*tps))
            intents.extend(i for i in next_intents if i not in intents)
            operations.extend(next_operations)
    else:
        start_sec, end_sec = _derive_scope(
            instruction=instruction, sequence=sequence,
            explicit_start_sec=scope_start_sec, explicit_end_sec=scope_end_sec)
        scope_start = round(start_sec * tps)
        scope_end = max(scope_start + 1, round(end_sec * tps))
        for planner in (pacing_operations,_speaker_removal_operations,_motion_operations,
                        _transition_operations,_caption_operations,_broll_operations,_music_operations):
            next_intents,next_operations=planner(instruction=instruction,sequence=sequence,
                scope_start=scope_start,scope_end=scope_end)
            intents.extend(next_intents)
            operations.extend(next_operations)

    intents.extend(additional_intents or [])
    operations.extend(additional_operations or [])

    if not intents:
        raise ValueError(
            "Create With Me currently supports scoped pacing changes, diarized "
            "speaker removal with sequence-wide ripple, semantic B-roll "
            "replacement/removal, bounded zoom/pan visual motion, visual fade/slide transitions, caption "
            "styling/animation/removal, and music volume/removal."
        )

    structural = [
        operation
        for operation in operations
        if operation.get("operation") in {"retime_scope", "remove_speaker_ripple"}
    ]
    if structural and len(operations) > len(structural):
        raise ValueError(
            "Structural story edits must be reviewed separately from caption, "
            "B-roll, or music changes. Apply the story change first, then build "
            "a second constrained edit proposal."
        )
    if len(structural) > 1:
        raise ValueError(
            "Only one structural story edit can be reviewed in a constrained "
            "proposal at a time."
        )

    if not operations:
        raise ValueError(
            "The instruction was understood, but there are no matching timeline "
            "items inside the requested scope."
        )

    touched = sorted({operation["component"] for operation in operations})
    touched_labels = {
        "story": "primary story clips",
        "captions": "captions",
        "broll": "B-roll",
        "music": "music",
    }
    preserved = [
        component
        for component in ("primary story clips", "captions", "B-roll", "music")
        if component not in {touched_labels.get(value, value) for value in touched}
    ]
    scope_label=", ".join(f"{a:.2f}s–{b:.2f}s" for a,b in ranges) if multi else f"{start_sec:.2f}s–{end_sec:.2f}s"
    preserve_rules = [f"Preserve all timeline content outside the requested interval(s): {scope_label}."]
    if structural:
        preserve_rules.append(
            "Ripple synchronized timeline items globally while preserving retained "
            "primary clip source ranges and ordering."
        )
    elif "story" in touched:
        preserve_rules.append(
            "Preserve primary clip timing, ordering and source ranges; change only "
            "the approved visual transform motion."
        )
    else:
        preserve_rules.append("Do not regenerate or reorder primary story clips.")
    if preserved:
        preserve_rules.append("Preserve untouched components: " + ", ".join(preserved) + ".")

    return {
        "project_id": project_id,
        "user_id": user_id,
        "project_state_version": int(state["version"]),
        "status": "proposed",
        "instruction": instruction.strip(),
        "interpreted_intents": intents,
        "scope_start_sec": round(start_sec, 3),
        "scope_end_sec": round(end_sec, 3),
        "preserve_rules": preserve_rules,
        "summary": (
            f"Proposed {len(operations)} localized change"
            f"{'' if len(operations) == 1 else 's'} to "
            + ", ".join(touched)
            + f" in {scope_label}."
        ),
        "operations": operations,
    }


def apply_constrained_operations(
    *,
    state: dict,
    operations: list[dict],
) -> dict:
    """Apply only the restricted proposal operation set to an in-memory state."""
    candidate = deepcopy(state)
    sequence_by_id = {
        sequence["id"]: sequence for sequence in candidate.get("sequences") or []
    }

    for operation in operations:
        payload = operation.get("payload") or {}
        sequence = sequence_by_id.get(str(payload.get("sequence_id") or ""))
        if not sequence:
            raise ValueError("Proposal target sequence no longer exists")

        op = operation.get("operation")
        component = operation.get("component")

        if op == "add_reviewed_voiceover":
            if component!="narration" or len(operations)!=1:
                raise ValueError("Narration and its disclosure must be applied together.")
            from services.voiceover_revision import apply_voiceover_revision
            apply_voiceover_revision(sequence,payload)
            continue

        if op == "create_variant":
            if component!="story" or len(operations)!=1 or set(payload)!={"sequence_id","variant_id"}:
                raise ValueError("Invalid variant operation")
            new_id=str(payload["variant_id"])
            if not new_id or len(new_id)>120 or new_id in sequence_by_id or len(candidate["sequences"])>=20:
                raise ValueError("Variant is no longer available")
            if not any(track.get("kind")=="video" and track.get("clips") for track in sequence.get("tracks",[])):
                raise ValueError("Original edit is empty")
            variant={
                "id":new_id,"name":f"Variant {len(candidate['sequences'])}",
                "width":sequence["width"],"height":sequence["height"],
                "timebase":deepcopy(sequence["timebase"]),
                "tracks":[{"id":str(uuid.uuid4()),"kind":kind,"name":name,"clips":[]}
                          for kind,name in (("video","Video 1"),("overlay","Overlays"),("audio","Audio 1"),("caption","Captions"))],
                "captions":[],"metadata":{"variant_of":sequence["id"]},
            }
            candidate["sequences"].append(variant)
            candidate["active_sequence_id"]=new_id
            continue

        if op == "set_clip_transition":
            if component not in {"story", "broll"}:
                raise ValueError("Visual transition operation has invalid component")
            track = next(
                (
                    item
                    for item in sequence.get("tracks") or []
                    if item.get("id") == payload.get("track_id")
                ),
                None,
            )
            expected_kind = "video" if component == "story" else "overlay"
            if not track or track.get("kind") != expected_kind or track.get("locked"):
                raise ValueError("Transition target track is unavailable or locked")
            clip = next(
                (
                    item
                    for item in track.get("clips") or []
                    if item.get("id") == payload.get("clip_id")
                ),
                None,
            )
            if not clip:
                raise ValueError("Transition target clip no longer exists")
            if component == "broll":
                metadata = clip.get("metadata") or {}
                if not (metadata.get("broll") or metadata.get("ai_plan_id")):
                    raise ValueError("Transition proposal cannot mutate non-AI B-roll")

            allowed = {
                "sequence_id",
                "track_id",
                "clip_id",
                "transition_in",
                "transition_out",
            }
            if set(payload) - allowed:
                raise ValueError("Transition proposal contains unsupported properties")
            if "transition_in" in payload:
                clip["transition_in"] = deepcopy(payload["transition_in"])
                for key in ("reference_visual_only_fade_in","reference_fade_in_sec","reference_internal_dip_in"):
                    clip.get("metadata",{}).pop(key,None)
            if "transition_out" in payload:
                clip["transition_out"] = deepcopy(payload["transition_out"])
                for key in ("reference_visual_only_fade_out","reference_fade_out_sec","reference_internal_dip_out"):
                    clip.get("metadata",{}).pop(key,None)
            continue

        if op == "set_motion_keyframes":
            if component not in {"story", "broll"}:
                raise ValueError("Motion-keyframe operation has invalid component")
            track = next(
                (
                    item
                    for item in sequence.get("tracks") or []
                    if item.get("id") == payload.get("track_id")
                ),
                None,
            )
            expected_kind = "video" if component == "story" else "overlay"
            if (
                not track
                or track.get("kind") != expected_kind
                or track.get("locked")
            ):
                raise ValueError("Motion target track is unavailable or locked")

            clip = next(
                (
                    item
                    for item in track.get("clips") or []
                    if item.get("id") == payload.get("clip_id")
                ),
                None,
            )
            if not clip:
                raise ValueError("Motion target clip no longer exists")

            allowed = {
                "sequence_id",
                "track_id",
                "clip_id",
                "keyframes",
                "motion_preset",
            }
            if set(payload) - allowed:
                raise ValueError("Motion proposal contains unsupported properties")

            keyframes = deepcopy(payload.get("keyframes") or [])
            transform = deepcopy(clip.get("transform") or {})
            transform["keyframes"] = keyframes
            clip["transform"] = transform
            clip["metadata"] = {
                **(clip.get("metadata") or {}),
                "motion_preset": str(payload.get("motion_preset") or "custom"),
                "motion_keyframe_count": len(keyframes),
            }
            continue

        if op == "retime_scope":
            if component != "story":
                raise ValueError("Pacing operation has invalid component")
            apply_retime_scope(sequence, payload)
            continue

        if op == "remove_speaker_ripple":
            if component != "story":
                raise ValueError("Speaker-removal operation has invalid component")
            _apply_speaker_ripple(sequence, payload)
            continue

        if op == "replace_broll":
            if component != "broll":
                raise ValueError("B-roll replacement has invalid component")
            track = next(
                (
                    item
                    for item in sequence.get("tracks") or []
                    if item.get("id") == payload.get("track_id")
                ),
                None,
            )
            if not track or track.get("kind") != "overlay" or track.get("locked"):
                raise ValueError("B-roll replacement target track is unavailable or locked")
            clip_id = str(payload.get("clip_id") or "")
            clip = next(
                (
                    item
                    for item in track.get("clips") or []
                    if item.get("id") == clip_id
                ),
                None,
            )
            if not clip:
                raise ValueError("B-roll replacement target no longer exists")
            metadata = clip.get("metadata") or {}
            if not (metadata.get("broll") or metadata.get("ai_plan_id")):
                raise ValueError("Proposal cannot replace a non-AI overlay")

            replacement_asset_id = str(payload.get("asset_id") or "")
            source_start = int(payload.get("source_start") or 0)
            source_duration = int(payload.get("source_duration") or 0)
            if not replacement_asset_id or source_start < 0 or source_duration <= 0:
                raise ValueError("B-roll replacement source range is invalid")
            if source_duration != int(clip.get("duration") or 0):
                raise ValueError(
                    "B-roll replacement must preserve the exact timeline-slot duration"
                )

            old_asset_id = clip.get("asset_id")
            clip["asset_id"] = replacement_asset_id
            clip["source_start"] = source_start
            clip["source_duration"] = source_duration
            clip["metadata"] = {
                **metadata,
                "broll": True,
                "semantic_replacement": True,
                "replacement_from_asset_id": old_asset_id,
                "source_intelligence_id": payload.get("source_intelligence_id"),
                "source_observation_index": payload.get("source_observation_index"),
                "broll_relevance_score": payload.get("relevance_score"),
                "replacement_query": payload.get("replacement_query"),
            }
            continue

        if op == "repair_caption":
            if component != "captions":
                raise ValueError("QA caption repair has invalid component")
            caption_id = str(payload.get("caption_id") or "")
            cue = next(
                (
                    item
                    for item in sequence.get("captions") or []
                    if item.get("id") == caption_id
                ),
                None,
            )
            if not cue:
                raise ValueError("QA repair target caption no longer exists")

            replacements = deepcopy(payload.get("replacements") or [])
            from services.caption_qa_policy import can_retime,caption_lane,measured_long_caption_parts
            cue_style=cue.get("style") or {}
            if not can_retime(cue_style):
                lane=caption_lane(cue_style)
                previous_end=max((int(other["start"])+int(other["duration"])
                    for other in sequence.get("captions",[]) if other["id"]!=cue["id"]
                    and (other["start"],other["id"])<(cue["start"],cue["id"])
                    and caption_lane(other.get("style"))==lane),default=-1)
                visual_end=max((c["timeline_start"]+c["duration"] for t in sequence.get("tracks",[])
                    if t["kind"]=="video" and not t.get("muted") for c in t.get("clips",[])
                    if c.get("enabled",True)),default=0)
                expected=measured_long_caption_parts(cue,previous_end=previous_end,visual_end=visual_end)
                actual=[{"start":item.get("start"),"duration":item.get("duration"),"text":item.get("text"),
                    "measured_word_spans":(item.get("style") or {}).get("measured_word_spans")} for item in replacements]
                if not expected or actual!=expected or payload.get("qa_issue_codes")!=["captions.long_text"]:
                    raise ValueError("Measured caption repair must follow the stored word timing exactly.")
                for item,part in zip(replacements,expected):
                    style={**cue_style,"measured_word_spans":part["measured_word_spans"],"original_text":part["text"],
                        "qa_repaired":True,"qa_source_export_id":payload["source_export_id"],
                        "qa_issue_codes":["captions.long_text"]}
                    if cue_style.get("source")=="narration_transcript":
                        style["narration_relative_start"]=cue_style["narration_relative_start"]+part["start"]-cue["start"]
                        style["narration_duration"]=part["duration"]
                    if item.get("style")!=style:
                        raise ValueError("Measured caption repair cannot alter caption provenance or style.")
            if not replacements:
                raise ValueError("QA caption repair contains no replacement cues")
            ids = [str(item.get("id") or "") for item in replacements]
            if any(not item for item in ids) or len(ids) != len(set(ids)):
                raise ValueError("QA caption repair contains invalid replacement IDs")

            original_start = int(cue.get("start") or 0)
            original_end = original_start + int(cue.get("duration") or 0)
            normalized_original = " ".join(str(cue.get("text") or "").split())
            normalized_replacement = " ".join(
                " ".join(str(item.get("text") or "").split())
                for item in replacements
            ).strip()
            if normalized_replacement != normalized_original:
                raise ValueError("QA caption repair must preserve the original caption text")

            previous_end = None
            for item in sorted(
                replacements,
                key=lambda value: (int(value.get("start") or 0), str(value.get("id") or "")),
            ):
                start = int(item.get("start") or 0)
                duration = int(item.get("duration") or 0)
                end = start + duration
                if duration <= 0 or start < original_start or end > original_end:
                    raise ValueError(
                        "QA caption repair must stay inside the original caption interval"
                    )
                if previous_end is not None and start < previous_end:
                    raise ValueError("QA caption repair replacement cues cannot overlap")
                previous_end = end

            sequence["captions"] = [
                item
                for item in sequence.get("captions") or []
                if item.get("id") != caption_id
            ] + replacements
            sequence["captions"].sort(
                key=lambda item: (int(item.get("start") or 0), str(item.get("id") or ""))
            )
            continue

        if op in {"update_caption", "remove_caption", "translate_caption"}:
            if component != "captions":
                raise ValueError("Caption operation has invalid component")
            caption_id = str(payload.get("caption_id") or "")
            cue = next(
                (
                    item
                    for item in sequence.get("captions") or []
                    if item.get("id") == caption_id
                ),
                None,
            )
            if not cue:
                raise ValueError("Proposal target caption no longer exists")
            if (cue.get("style") or {}).get("source") == "voiceover_disclosure":
                raise ValueError("The synthetic narration disclosure must remain visible.")
            if op == "remove_caption":
                sequence["captions"] = [
                    item
                    for item in sequence.get("captions") or []
                    if item.get("id") != caption_id
                ]
            elif op == "translate_caption":
                if str(cue.get("text")) != payload.get("expected_text"):
                    raise ValueError("Caption changed after translation was proposed")
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 500:
                    raise ValueError("Invalid translated caption")
                cue["text"] = text
                cue["style"] = {**(cue.get("style") or {}), **(payload.get("style") or {})}
            else:
                style = payload.get("style") or {}
                cue["style"] = {**(cue.get("style") or {}), **style}
            continue

        if op not in {"remove_clip", "set_clip_properties", "scope_music_volume"}:
            raise ValueError("Proposal contains unsupported mutation")

        track = next(
            (
                item
                for item in sequence.get("tracks") or []
                if item.get("id") == payload.get("track_id")
            ),
            None,
        )
        if not track or track.get("locked"):
            raise ValueError("Proposal target track is unavailable or locked")

        expected_kind = "overlay" if component == "broll" else "audio"
        if track.get("kind") != expected_kind:
            raise ValueError("Proposal cannot mutate that track kind")

        clip_id = str(payload.get("clip_id") or "")
        clip = next(
            (
                item
                for item in track.get("clips") or []
                if item.get("id") == clip_id
            ),
            None,
        )
        if not clip:
            raise ValueError("Proposal target clip no longer exists")

        metadata = clip.get("metadata") or {}
        if component == "broll" and not (metadata.get("broll") or metadata.get("ai_plan_id")):
            raise ValueError("Proposal cannot remove a non-AI overlay")
        if component == "music" and not metadata.get("music_bed"):
            raise ValueError("Proposal cannot mutate non-music audio")

        if op == "scope_music_volume":
            if component!="music" or set(payload)!={"sequence_id","track_id","clip_id","scope_start","scope_end","volume"}:
                raise ValueError("Invalid scoped music operation")
            start=int(clip["timeline_start"])
            end=start+int(clip["duration"])
            lo,hi=int(payload["scope_start"]),int(payload["scope_end"])
            volume=float(payload["volume"])
            if not start<=lo<hi<=end or not math.isfinite(volume) or not 0<=volume<=4:
                raise ValueError("Invalid scoped music bounds or volume")
            source_start=int(clip["source_start"])
            source_duration=int(clip["source_duration"])
            fade_in=int((clip.get("transition_in") or {}).get("duration") or 0)
            fade_out=int((clip.get("transition_out") or {}).get("duration") or 0)
            boundaries=sorted({start,lo,hi,end})
            if any(start<b<start+fade_in or end-fade_out<b<end for b in boundaries[1:-1]):
                raise ValueError("A music split would cross an existing fade")
            pieces=[]
            for index,(a,b) in enumerate(zip(boundaries,boundaries[1:])):
                sa=source_start+round(source_duration*(a-start)/(end-start))
                sb=source_start+round(source_duration*(b-start)/(end-start))
                if sb<=sa:
                    raise ValueError("Music scope is too short to split safely")
                piece=deepcopy(clip)
                piece.update(id=f"{clip_id}-scope-{uuid.uuid4().hex}",timeline_start=a,duration=b-a,
                             source_start=sa,source_duration=sb-sa,playback_rate=(sb-sa)/(b-a),
                             transition_in=clip.get("transition_in") if index==0 else None,
                             transition_out=clip.get("transition_out") if b==end else None)
                if lo<=a and b<=hi:
                    piece["volume"]=volume
                pieces.append(piece)
            track["clips"]=[piece for item in track.get("clips") or []
                             for piece in (pieces if item["id"]==clip_id else [item])]
        elif op == "remove_clip":
            track["clips"] = [
                item for item in track.get("clips") or [] if item.get("id") != clip_id
            ]
        else:
            if set(payload) - {"sequence_id", "track_id", "clip_id", "volume"}:
                raise ValueError("Music proposal contains unsupported properties")
            if "volume" in payload:
                clip["volume"] = float(payload["volume"])

    # Validate the complete resulting state before persistence.
    return ProjectStateDocument(**candidate).model_dump()

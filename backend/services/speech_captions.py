"""Map measured speech timing to compacted source footage, without inventing timing."""
from __future__ import annotations

import math


def _rows(items):
    rows = []
    for item in items or []:
        try:
            start, end = float(item["start"]), float(item["end"])
        except (KeyError, TypeError, ValueError):
            continue
        text = str(item.get("text") or item.get("word") or "").strip()
        if text and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
            rows.append((start, end, text, item.get("speaker")))
    return sorted(rows, key=lambda row: (row[0], row[1]))


def source_caption_cues(*, record, source_ranges, timeline_start, ticks_per_second, granularity="phrase"):
    """Use word timestamps when present, otherwise whole measured speech segments.

    Map each retained clip using exactly the same tick rounding as the planner.
    Never stretch captions over an entire semantic unit or assign words fabricated
    timings. Do not carry a phrase across a removed range.
    """
    tps = float(ticks_per_second)
    if not math.isfinite(tps) or tps <= 0:
        raise ValueError("Invalid caption timebase")
    words = _rows(record.get("words"))
    segments = _rows(record.get("segments"))
    if granularity not in {"phrase","word"}:
        raise ValueError("Unsupported caption granularity")
    if granularity == "word" and not words and any(
        end > part["start"] and start < part["end"]
        for start,end,_,_ in segments for part in source_ranges
    ):
        raise ValueError("Source word-by-word captions require measured word timestamps")
    cues = []
    cursor = int(timeline_start)
    for part in source_ranges:
        a, b = float(part["start"]), float(part["end"])
        if b <= a:
            continue
        source_tick = round(a * tps)
        duration = max(1, round((b-a)*tps))
        part_end = cursor + duration

        def emit(group, quality):
            start = max(cursor, cursor + round(group[0][0]*tps)-source_tick)
            end = min(part_end, cursor + round(max(row[1] for row in group)*tps)-source_tick)
            text = " ".join(row[2] for row in group)
            spans=[]
            if quality=="provider_word_timestamps":
                for row in group:
                    wa=max(cursor,cursor+round(row[0]*tps)-source_tick)
                    wb=min(part_end,cursor+round(row[1]*tps)-source_tick)
                    if wb>wa:
                        spans.append({"start":wa,"end":wb,"text":row[2]})
            if cues and cues[-1]["start"] >= cursor:
                previous = cues[-1]
                previous_end = previous["start"] + previous["duration"]
                if start < previous_end:
                    if granularity == "word":
                        raise ValueError("Overlapping measured words cannot be displayed individually without guessing timing")
                    # Overlapping ASR times must not discard a spoken phrase.
                    combined = previous["text"] + " " + text
                    if end > cursor and len(combined) <= 500:
                        previous["text"] = combined
                        previous["duration"] = max(previous_end, end)-previous["start"]
                        if "measured_word_spans" in previous and len(spans)==len(group):
                            previous["measured_word_spans"].extend(spans)
                        else:
                            previous.pop("measured_word_spans",None)
                        return
                    start = max(start, previous_end)
            if granularity == "word" and (len(text.split()) != 1 or end <= start):
                raise ValueError("Cannot display an individual measured word without guessing timing")
            if end > start and 0 < len(text) <= 500:
                cues.append({"start": start, "duration": end-start, "text": text,
                             "speaker": group[0][3], "timing_quality": quality,
                             **({"measured_word_spans":spans} if spans and len(spans)==len(group) else {})})

        if words:
            group = []
            for row in words:
                # Include every measured word overlapping retained audio.
                # A word cut at the boundary is still represented, with its
                # cue clamped to the retained portion.
                if row[1] <= a or row[0] >= b:
                    continue
                if granularity == "word":
                    emit([row], "provider_word_timestamps")
                    continue
                if group and (len(group) >= 6 or row[1]-group[0][0] > 2.5
                              or row[0]-group[-1][1] > .45
                              or len(" ".join(x[2] for x in [*group, row])) > 48
                              or group[-1][2].endswith((".", "?", "!", "।"))
                              or (row[3] and group[-1][3] and row[3] != group[-1][3])):
                    emit(group, "provider_word_timestamps")
                    group = []
                group.append(row)
            if group:
                emit(group, "provider_word_timestamps")
        else:
            # A partially removed segment cannot safely be split without word
            # timing. Keep only fully retained measured segments.
            for row in segments:
                if row[0] >= a-.001 and row[1] <= b+.001:
                    emit([row], "provider_segment_timestamps")
        cursor = part_end
    return cues

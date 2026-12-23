"""Grounded visual candidates for footage without usable spoken transcript.

Only real, analyzed video or still-image observations can become primary clips. Keep import order
for visual procedures (e.g. cooking); visual descriptions are never captions.
"""
from __future__ import annotations

import math

from services.broll_planning import cosine_similarity


def build_visual_story_candidates(
    visual_candidates: list[dict],
    assets: dict[str, dict],
    objective_vector: list[float],
    *,
    min_clip_sec: float,
    max_clip_sec: float,
) -> list[dict]:
    result = []
    for item in visual_candidates:
        asset = assets.get(item["asset_id"]) or {}
        kind = asset.get("kind")
        if kind not in {"video", "image"}:
            continue
        time = float(item["time"])
        if kind == "image":
            if time != 0.0:
                continue
            # Display duration is a creative hold, not an invented source timestamp.
            duration = min(max_clip_sec, max(4.0, min_clip_sec))
        else:
            duration = float(asset.get("duration_sec") or 0)
        text = str(item.get("description") or "").strip()
        if not text or not math.isfinite(duration) or not math.isfinite(time):
            continue
        if duration < min_clip_sec or time < 0 or time > duration:
            continue
        length = min(duration, max_clip_sec, max(4.0, min_clip_sec))
        if length < min_clip_sec:
            continue
        start = min(max(0.0, time - length / 2), duration - length)
        end = min(duration, start + length)
        vector = item.get("vector") or []
        if not vector:
            continue
        relevance = max(-1.0, min(1.0, cosine_similarity(objective_vector, vector)))
        result.append({
            "asset_id": item["asset_id"],
            "intelligence_id": item["intelligence_id"],
            "unit_index": item["observation_index"],
            "start": start,
            "end": end,
            "text": text,
            "heuristic_score": 0.5,
            "relevance_score": relevance,
            "final_score": 0.5 + 0.5 * relevance,
            "reasons": ["grounded visual observation; no transcript inferred"],
            "narrative_role": None,
            "speakers": [],
            "primary_speaker": None,
            "source_segments": [],
            "dead_air_removed_sec": 0.0,
            "planned_duration_sec": None,
            "visual_context": {k: v for k, v in item.items() if k != "vector"},
            "semantic_vector": vector,
            "source_kind": "visual",
        })
    return result


def chronological_visual_narrative(chosen: list[dict], assets: dict[str, dict]) -> dict:
    ordered = sorted(chosen, key=lambda c: (
        str(assets.get(c["asset_id"], {}).get("created_at") or ""),
        c["asset_id"], c["start"],
    ))
    keys = [f"{c['asset_id']}:{c['unit_index']}" for c in ordered]
    roles = {
        key: "hook" if i == 0 else "payoff" if i == len(keys) - 1 else "body"
        for i, key in enumerate(keys)
    }
    return {
        "ordered_keys": keys, "roles": roles,
        "narrative_summary": "Selected relevant visible moments and retained upload order.",
        "audience_profile": {}, "caption_suggestion": "", "cta_suggestion": "",
        "provider": "grounded_visual", "model": None,
    }

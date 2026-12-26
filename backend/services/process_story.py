"""Chronological, multi-source selection for procedures and demonstrations.

This is temporal/source coverage, not a claim that sampled observations capture
every real-world action. Preserve evidence and reject an impossible budget.
"""
from __future__ import annotations

from collections import defaultdict


def select_process_candidates(candidates, assets, *, target_duration_sec, max_clips,
                              min_clip_sec, max_clip_sec):
    def order(row):
        return (str(assets.get(row["asset_id"], {}).get("created_at") or ""),
                row["asset_id"], row["start"], row["end"])

    def length(row):
        return row["end"] - row["start"]

    def score(row):
        return float(row.get("final_score") or 0)

    groups = defaultdict(list)
    for row in sorted(candidates, key=order):
        if min_clip_sec <= length(row) <= max_clip_sec:
            groups[row["asset_id"]].append(row)
    if not groups or len(groups) > max_clips:
        return []
    ordered_groups = sorted(groups.values(), key=lambda rows: order(rows[0]))
    min_required = sum(min(map(length, rows)) for rows in ordered_groups)
    if min_required > target_duration_sec + 1e-6:
        return []

    chosen = []
    remaining = float(target_duration_sec)
    # Cover each usable source before spending the duration budget on another.
    for i, rows in enumerate(ordered_groups):
        reserve = sum(min(map(length, future)) for future in ordered_groups[i+1:])
        available = [r for r in rows if length(r) <= remaining-reserve+1e-6]
        if not available:
            return []
        # A short, relevant passage leaves room for later procedural steps.
        best = max(available, key=lambda r: (score(r), -length(r), -r["start"]))
        chosen.append(best)
        remaining -= length(best)

    def midpoint(row):
        return (row["start"] + row["end"])/2

    def coverage_gain(row):
        peers = [c for c in chosen if c["asset_id"] == row["asset_id"]]
        distance = min(abs(midpoint(row)-midpoint(c)) for c in peers)
        duration = max(1., float(assets[row["asset_id"]].get("duration_sec") or row["end"]))
        return min(1., distance/duration)*.7 + score(row)*.3

    while len(chosen) < max_clips:
        available = [r for rows in ordered_groups for r in rows
                     if length(r) <= remaining+1e-6
                     and not any(c["asset_id"] == r["asset_id"]
                                 and c["start"] < r["end"] and r["start"] < c["end"]
                                 for c in chosen)]
        if not available:
            break
        best = max(available, key=lambda r: (coverage_gain(r), score(r), -r["start"]))
        chosen.append(best)
        remaining -= length(best)
    return sorted(chosen, key=order)

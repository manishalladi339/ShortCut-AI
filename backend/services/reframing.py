"""Evidence-gated subject-aware reframing.

This module uses frame-local evidence and bounded interpolation between
reliable samples. It never performs identity recognition or claims continuous
tracking in unsampled frames.
"""
from __future__ import annotations

from typing import Any
import math


def _subject_center(box: dict) -> tuple[float, float]:
    return (
        float(box["x"]) + float(box["width"]) / 2.0,
        float(box["y"]) + float(box["height"]) / 2.0,
    )


def _choose_subject(observation: dict) -> tuple[dict, str, float] | None:
    subjects = [
        item
        for item in (observation.get("subjects") or [])
        if isinstance(item, dict) and isinstance(item.get("box"), dict)
    ]
    people_count = int(observation.get("people_count") or 0)
    if not subjects:
        return None

    # A one-person shot is safe to center without claiming speaker identity.
    if people_count <= 1 and len(subjects) == 1:
        subject = subjects[0]
        prominence = float(subject.get("prominence") or 0.0)
        if prominence >= 0.45:
            return (
                subject,
                "single_visible_subject",
                round(max(0.55, min(1.0, prominence)), 4),
            )
        return None

    # Multi-person footage is reframed only when visible speaking cues are
    # meaningfully stronger for one frame-local person.
    ranked = sorted(
        subjects,
        key=lambda item: float(item.get("speaking_likelihood") or 0.0),
        reverse=True,
    )
    top = ranked[0]
    top_score = float(top.get("speaking_likelihood") or 0.0)
    second_score = (
        float(ranked[1].get("speaking_likelihood") or 0.0)
        if len(ranked) > 1
        else 0.0
    )
    if top_score >= 0.72 and top_score - second_score >= 0.18:
        return (
            top,
            "visible_speaking_cue",
            round(top_score, 4),
        )
    return None


def calculate_reframe_transform(
    *,
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    box: dict,
) -> dict | None:
    if min(source_width, source_height, target_width, target_height) <= 0:
        return None

    x = float(box.get("x") or 0.0)
    y = float(box.get("y") or 0.0)
    width = float(box.get("width") or 0.0)
    height = float(box.get("height") or 0.0)
    if (not all(math.isfinite(v) for v in (x,y,width,height)) or width <= 0 or height <= 0
            or x < 0 or y < 0 or x+width > 1.000001 or y+height > 1.000001):
        return None

    center_x, center_y = _subject_center(
        {"x": x, "y": y, "width": width, "height": height}
    )

    # Render executor first performs a contain-fit into the output canvas.
    contain = min(
        target_width / source_width,
        target_height / source_height,
    )
    base_width = source_width * contain
    base_height = source_height * contain

    # Additional ProjectState scale converts the contain fit to a cover crop.
    cover_scale = max(
        target_width / max(1e-9, base_width),
        target_height / max(1e-9, base_height),
    )
    covered_width = base_width * cover_scale
    covered_height = base_height * cover_scale

    # Wide shots may benefit from a small additional zoom, but cap it so the
    # planner does not generate aggressive face crops from sparse observations.
    desired_subject_width = target_width * 0.28
    desired_subject_height = target_height * 0.38
    current_subject_width = width * covered_width
    current_subject_height = height * covered_height
    subject_zoom = max(
        1.0,
        desired_subject_width / max(1e-9, current_subject_width),
        desired_subject_height / max(1e-9, current_subject_height),
    )
    subject_zoom = min(1.35, subject_zoom)

    # Do not zoom past the point where the complete observed subject fits.
    maximum_safe = min(target_width/(width*base_width), target_height/(height*base_height),10.)
    if maximum_safe + 1e-6 < cover_scale:
        return None
    scale = min(maximum_safe, cover_scale * subject_zoom)
    final_width = base_width * scale
    final_height = base_height * scale

    # Place the subject slightly above vertical center when geometry permits.
    target_center_x = target_width * 0.5
    target_center_y = target_height * 0.46
    desired_left = target_center_x - center_x * final_width
    desired_top = target_center_y - center_y * final_height

    min_left = min(0.0, target_width - final_width)
    max_left = max(0.0, target_width - final_width)
    min_top = min(0.0, target_height - final_height)
    max_top = max(0.0, target_height - final_height)

    left = max(min_left, -x*final_width, min(max_left, target_width-(x+width)*final_width, desired_left))
    top = max(min_top, -y*final_height, min(max_top, target_height-(y+height)*final_height, desired_top))

    default_left = (target_width - final_width) / 2.0
    default_top = (target_height - final_height) / 2.0
    position_x = left - default_left
    position_y = top - default_top

    # No-op transforms add noise to plan review and metadata.
    if (
        abs(scale - 1.0) < 0.01
        and abs(position_x) < 2.0
        and abs(position_y) < 2.0
    ):
        return None

    return {
        "scale": round(scale, 6),
        "position_x": round(position_x, 3),
        "position_y": round(position_y, 3),
        "rotation_deg": 0.0,
        "opacity": 1.0,
    }


def _motion_suggestion(observations, *, start, end, source_width, source_height,
                       target_width, target_height):
    """Use a constant cover scale and interpolate safe crop positions.

    Only densely sampled, unambiguous single-subject shots qualify. No
    identity matching is inferred from labels. A wide group or uncertain
    motion falls back to contain framing, not an aggressive static crop.
    """
    samples = []
    span = end - start
    if len(observations) < 3 or span <= 0:
        return None
    contain = min(target_width / source_width, target_height / source_height)
    bw, bh = source_width * contain, source_height * contain
    scale = max(target_width / bw, target_height / bh)
    if scale > 10:
        return None
    fw, fh = bw * scale, bh * scale
    for observation in sorted(observations, key=lambda item: float(item["time"])):
        chosen = _choose_subject(observation)
        if not chosen or chosen[1] != "single_visible_subject" or chosen[2] < .65:
            return None
        subject, _, confidence = chosen
        box = subject["box"]
        x, y, w, h = (float(box[k]) for k in ("x", "y", "width", "height"))
        if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0:
            return None
        if x < 0 or y < 0 or x+w > 1.0001 or y+h > 1.0001:
            return None
        # At least a small framing margin around the measured subject.
        if w * fw > .94 * target_width or h * fh > .96 * target_height:
            return None
        time = float(observation["time"])
        left = max(target_width-fw, min(0., target_width/2-(x+w/2)*fw))
        top = max(target_height-fh, min(0., target_height*.46-(y+h/2)*fh))
        # Clamp to the interval that keeps the complete box on screen.
        left = max(-x*fw, min(target_width-(x+w)*fw, left))
        top = max(-y*fh, min(target_height-(y+h)*fh, top))
        samples.append((time, left-(target_width-fw)/2, top-(target_height-fh)/2,
                        confidence, box, observation))
    max_gap = 2.5
    if samples[0][0]-start > max_gap/2 or end-samples[-1][0] > max_gap/2:
        return None
    for a,b in zip(samples,samples[1:]):
        dt = b[0]-a[0]
        if dt <= 0 or dt > max_gap or abs(b[1]-a[1]) > target_width*.65*dt:
            return None
    # At most eight canonical keyframes, with endpoints explicitly defined.
    # Preserve every actual observation or decline motion rather than discard
    # evidence to fit the schema.
    keyframes = []
    def append(time, row):
        progress = round((time-start)/span, 8)
        keyframes.append({"at": progress, "scale": round(scale, 6),
                          "position_x": round(row[1], 3),
                          "position_y": round(row[2], 3), "easing": "linear"})
    if samples[0][0] > start:
        append(start, samples[0])
    for row in samples:
        append(row[0], row)
    if samples[-1][0] < end:
        append(end, samples[-1])
    if len(keyframes) > 8 or len({k["at"] for k in keyframes}) != len(keyframes):
        return None
    # No visible pan needed: use the safe crop, with no extra zoom.
    moving = max(k["position_x"] for k in keyframes)-min(k["position_x"] for k in keyframes) >= target_width*.035 or max(k["position_y"] for k in keyframes)-min(k["position_y"] for k in keyframes) >= target_height*.035
    first = keyframes[0]
    transform = {k:first[k] for k in ("scale","position_x","position_y")}
    transform.update(rotation_deg=0., opacity=1.)
    if moving:
        transform["keyframes"] = keyframes
    else:
        # Retain the precise sample path if positions vary even slightly;
        # the threshold is for the strategy label, not for dropping evidence.
        if any(k["position_x"] != first["position_x"] or k["position_y"] != first["position_y"] for k in keyframes):
            transform["keyframes"] = keyframes
    anchor = min(samples, key=lambda row: abs(row[0]-(start+end)/2))
    return {"transform": transform,
            "strategy": "sampled_subject_motion" if moving else "sampled_safe_crop",
            "confidence": min(row[3] for row in samples),
            "observation_index": anchor[5].get("index"), "observation_time": anchor[0],
            "subject_label": "visible_subject", "subject_box": dict(anchor[4]),
            "people_count": 1, "identity_claimed": False,
            "motion_observation_count": len(samples)}


def build_reframe_suggestion(
    *,
    record: dict,
    start: float,
    end: float,
    source_width: int | None,
    source_height: int | None,
    target_width: int,
    target_height: int,
) -> dict | None:
    if not source_width or not source_height or end <= start:
        return None

    midpoint = start + (end - start) / 2.0
    observations = [
        item
        for item in (record.get("visual_observations") or [])
        if item.get("time") is not None and start <= float(item["time"]) <= end
    ]
    if not observations:
        return None
    # A scene boundary breaks interpolation: frame-local subject boxes on
    # either side of a cut do not prove continuous motion or identity.
    if any(start + .001 < float(scene.get("start") or 0) < end - .001
           for scene in (record.get("scenes") or [])):
        return None
    if len(observations) > 1:
        return _motion_suggestion(observations, start=start, end=end,
                                  source_width=source_width, source_height=source_height,
                                  target_width=target_width, target_height=target_height)

    observation = min(
        observations,
        key=lambda item: abs(float(item.get("time") or 0.0) - midpoint),
    )
    chosen = _choose_subject(observation)
    if not chosen:
        return None

    subject, strategy, confidence = chosen
    transform = calculate_reframe_transform(
        source_width=int(source_width),
        source_height=int(source_height),
        target_width=int(target_width),
        target_height=int(target_height),
        box=subject["box"],
    )
    if not transform:
        return None

    return {
        "transform": transform,
        "strategy": strategy,
        "confidence": confidence,
        "observation_index": observation.get("index"),
        "observation_time": float(observation.get("time") or 0.0),
        "subject_label": str(subject.get("label") or "visible_subject"),
        "subject_box": dict(subject["box"]),
        "people_count": int(observation.get("people_count") or 0),
        "speaking_likelihood": subject.get("speaking_likelihood"),
        "identity_claimed": False,
    }

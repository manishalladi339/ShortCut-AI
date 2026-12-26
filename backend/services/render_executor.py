"""FFmpeg execution for deterministic ShortCut AI render plans.

This executor supports:
- multiple video/overlay clips and tracks
- overlapping visual clips via ordered compositing
- clip transforms: scale, position, rotation, opacity + eased keyframes
- visual fade and directional slide transitions
- source audio plus standalone audio-track mixing
- deterministic speech-responsive music ducking via sidechain compression
- playback-rate and volume changes
- timeline gaps
- caption burn-in
- two-pass final loudness/true-peak mastering

Unsupported effect metadata still fails explicitly at higher layers rather than
being silently ignored.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from time import perf_counter
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from core.config import settings
from models.render_plan import RenderPlan
from services.audio_mastering import AudioMasteringError, master_audio
from services.audio_cleanup import source_cleanup_filter
from services.voice_isolation import isolate_clip, validate_budget, VoiceIsolationError
from services.caption_rendering import build_ass_document
from services.storage import materialize
from services.media_probe import probe
from services.color_fidelity import inspect_color_samples
from services.video_color import (hdr_to_sdr_filter, sdr_to_bt709_filter, dolby_base_compatible, color_policy,
                                  SDR_FRAME_TAGS, SDR_ENCODER_TAGS,
                                  HLG_FRAME_TAGS, HLG_ENCODER_TAGS, PQ_FRAME_TAGS, PQ_ENCODER_TAGS,
                                  native_hdr_transfer)


class RenderExecutionError(RuntimeError):
    pass


def _ticks_to_seconds(ticks: int, numerator: int, denominator: int) -> float:
    return ticks * denominator / numerator


def _atempo_chain(rate: float) -> str:
    if rate <= 0:
        raise RenderExecutionError("playback rate must be positive")
    remaining = rate
    stages: list[float] = []
    while remaining > 2.0:
        stages.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        stages.append(0.5)
        remaining /= 0.5
    stages.append(remaining)
    return ",".join(f"atempo={value:.8f}" for value in stages)


def _ease_expression(progress: str, easing: str) -> str:
    q = f"clip({progress},0,1)"
    if easing == "linear":
        return q
    if easing == "ease_in":
        return f"({q})*({q})"
    if easing == "ease_out":
        return f"1-(1-({q}))*(1-({q}))"
    if easing == "ease_in_out":
        return f"({q})*({q})*(3-2*({q}))"
    raise RenderExecutionError(f"unsupported keyframe easing: {easing}")


def _keyframe_expression(
    keyframes: list[dict],
    *,
    field: str,
    progress_expression: str,
    fallback: float,
) -> str:
    """Compile normalized transform keyframes into an FFmpeg expression."""
    if not keyframes:
        return f"{fallback:.8f}"

    ordered = sorted(keyframes, key=lambda item: float(item.get("at", 0.0)))
    if len(ordered) < 2:
        raise RenderExecutionError("motion transform requires at least two keyframes")

    pieces: list[tuple[float, str]] = []
    for left, right in zip(ordered, ordered[1:]):
        start = float(left["at"])
        end = float(right["at"])
        if end <= start:
            raise RenderExecutionError("motion keyframes must be strictly increasing")
        left_value = float(left.get(field, fallback))
        right_value = float(right.get(field, left_value))
        local = f"(({progress_expression})-{start:.8f})/{(end - start):.8f}"
        eased = _ease_expression(local, str(left.get("easing") or "ease_in_out"))
        interpolated = (
            f"({left_value:.8f})+"
            f"(({right_value:.8f})-({left_value:.8f}))*({eased})"
        )
        pieces.append((end, interpolated))

    expression = f"{float(ordered[-1].get(field, fallback)):.8f}"
    for end, interpolated in reversed(pieces):
        expression = (
            f"if(lte(({progress_expression}),{end:.8f}),"
            f"({interpolated}),({expression}))"
        )
    return expression


def _motion_expressions(
    transform: dict,
    *,
    target_duration: float,
    timeline_start: float,
) -> tuple[str, str, str]:
    keyframes = list(transform.get("keyframes") or [])
    scale = float(transform.get("scale", 1.0))
    position_x = float(transform.get("position_x", 0.0))
    position_y = float(transform.get("position_y", 0.0))
    if not keyframes:
        return (
            f"{scale:.8f}",
            f"{position_x:.8f}",
            f"{position_y:.8f}",
        )

    if target_duration <= 0:
        raise RenderExecutionError("motion keyframes require a positive clip duration")

    # Scale is evaluated while clip PTS starts at zero. Overlay position is
    # evaluated after the clip has been shifted to its global timeline position.
    local_progress = f"clip(t/{target_duration:.8f},0,1)"
    global_progress = (
        f"clip((t-{timeline_start:.8f})/{target_duration:.8f},0,1)"
    )
    return (
        _keyframe_expression(
            keyframes,
            field="scale",
            progress_expression=local_progress,
            fallback=scale,
        ),
        _keyframe_expression(
            keyframes,
            field="position_x",
            progress_expression=global_progress,
            fallback=position_x,
        ),
        _keyframe_expression(
            keyframes,
            field="position_y",
            progress_expression=global_progress,
            fallback=position_y,
        ),
    )


_VISUAL_TRANSITIONS = {
    "fade",
    "slide_left",
    "slide_right",
    "slide_up",
    "slide_down",
}


def _transition_kind(transition) -> str | None:
    if transition is None:
        return None
    value = getattr(transition, "kind", None)
    return str(getattr(value, "value", value))


def _transition_seconds(
    transition,
    *,
    numerator: int,
    denominator: int,
    clip_duration_sec: float,
) -> float:
    if transition is None:
        return 0.0
    kind = _transition_kind(transition)
    if kind not in _VISUAL_TRANSITIONS:
        raise RenderExecutionError(f"unsupported transition kind: {kind}")
    duration = _ticks_to_seconds(transition.duration, numerator, denominator)
    if duration <= 0 or duration > clip_duration_sec + 1e-6:
        raise RenderExecutionError("transition duration must fit inside the clip")
    return duration


def _audio_transition_seconds(
    transition,
    *,
    track_kind: str,
    numerator: int,
    denominator: int,
    clip_duration_sec: float,
) -> float:
    """Return audio fade duration without applying visual slide semantics to audio."""
    if transition is None:
        return 0.0
    kind = _transition_kind(transition)
    if kind != "fade":
        if track_kind == "audio":
            raise RenderExecutionError(
                "standalone audio clips support fade transitions only"
            )
        return 0.0
    return _transition_seconds(
        transition,
        numerator=numerator,
        denominator=denominator,
        clip_duration_sec=clip_duration_sec,
    )


def _lerp_expression(start: str, end: str, progress: str) -> str:
    eased = _ease_expression(progress, "ease_in_out")
    return f"({start})+(({end})-({start}))*({eased})"


def _transition_position_expressions(
    *,
    base_x: str,
    base_y: str,
    transition_in,
    transition_out,
    transition_in_sec: float,
    transition_out_sec: float,
    timeline_start: float,
    target_duration: float,
) -> tuple[str, str]:
    """Apply deterministic slide entry/exit motion around the base transform."""
    x = base_x
    y = base_y

    in_kind = _transition_kind(transition_in)
    if transition_in_sec > 0 and in_kind and in_kind != "fade":
        progress = (
            f"(t-{timeline_start:.8f})/{transition_in_sec:.8f}"
        )
        if in_kind == "slide_left":
            start_x, start_y = "-w", base_y
        elif in_kind == "slide_right":
            start_x, start_y = "W", base_y
        elif in_kind == "slide_up":
            start_x, start_y = base_x, "H"
        elif in_kind == "slide_down":
            start_x, start_y = base_x, "-h"
        else:
            raise RenderExecutionError(f"unsupported slide transition: {in_kind}")
        enter_x = _lerp_expression(start_x, base_x, progress)
        enter_y = _lerp_expression(start_y, base_y, progress)
        cutoff = timeline_start + transition_in_sec
        x = f"if(lt(t,{cutoff:.8f}),({enter_x}),({x}))"
        y = f"if(lt(t,{cutoff:.8f}),({enter_y}),({y}))"

    out_kind = _transition_kind(transition_out)
    if transition_out_sec > 0 and out_kind and out_kind != "fade":
        out_start = timeline_start + target_duration - transition_out_sec
        progress = f"(t-{out_start:.8f})/{transition_out_sec:.8f}"
        if out_kind == "slide_left":
            end_x, end_y = "-w", base_y
        elif out_kind == "slide_right":
            end_x, end_y = "W", base_y
        elif out_kind == "slide_up":
            end_x, end_y = base_x, "-h"
        elif out_kind == "slide_down":
            end_x, end_y = base_x, "H"
        else:
            raise RenderExecutionError(f"unsupported slide transition: {out_kind}")
        leave_x = _lerp_expression(base_x, end_x, progress)
        leave_y = _lerp_expression(base_y, end_y, progress)
        x = f"if(gte(t,{out_start:.8f}),({leave_x}),({x}))"
        y = f"if(gte(t,{out_start:.8f}),({leave_y}),({y}))"

    return x, y


def _is_speech_sidechain_source(clip) -> bool:
    """Return whether this clip should drive music ducking.

    Create For Me speech normally comes from the primary video track. Explicit
    voiceover/speech metadata allows future standalone narration to opt in
    without treating sound effects or unrelated audio tracks as speech.
    """
    if clip.volume <= 0:
        return False
    if clip.ducking and clip.ducking.enabled:
        return False
    if clip.track_kind == "video":
        return bool(clip.metadata.get("_asset_audio_codec"))
    return bool(
        clip.metadata.get("speech_source")
        or clip.metadata.get("voiceover")
    )


def _sidechain_options(ducking) -> str:
    return (
        f"threshold={ducking.threshold:.8f}:"
        f"ratio={ducking.ratio:.8f}:"
        f"attack={ducking.attack_ms:.6f}:"
        f"release={ducking.release_ms:.6f}:"
        f"makeup={ducking.makeup:.8f}"
    )


def _run(command: list[str]) -> None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.RENDER_TIMEOUT_SEC,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RenderExecutionError(
            "ffmpeg is not installed or FFMPEG_PATH is invalid"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RenderExecutionError("render timed out") from exc

    if completed.returncode != 0:
        raise RenderExecutionError((completed.stderr or "ffmpeg failed").strip()[-6000:])


def _escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def execute(plan: RenderPlan, output_path: Path, *, preview: bool = False) -> dict:
    """Render a deterministic timeline to H.264/HEVC and AAC MP4."""
    started = perf_counter()
    visual_clips = [
        clip for clip in plan.clips if clip.track_kind in {"video", "overlay"}
    ]
    audio_clips = [
        clip
        for clip in plan.clips
        if clip.track_kind == "audio"
        or (
            clip.track_kind in {"video", "overlay"}
            and bool(clip.metadata.get("_asset_audio_codec"))
        )
    ]

    if not visual_clips:
        raise RenderExecutionError("render requires at least one visual clip")

    duration_sec = _ticks_to_seconds(
        plan.duration_ticks, plan.timebase_numerator, plan.timebase_denominator
    )
    if duration_sec <= 0:
        raise RenderExecutionError("render duration must be positive")

    ordered_visuals = sorted(
        visual_clips,
        key=lambda clip: (clip.track_index, clip.timeline_start, clip.clip_id),
    )

    with TemporaryDirectory(prefix="shortcut-render-") as tmp:
        root = Path(tmp)
        composed = root / "composed.mp4"

        command: list[str] = [
            settings.FFMPEG_PATH,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={plan.width}x{plan.height}:r=30:d={duration_sec:.6f}",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=48000:cl=stereo:d={duration_sec:.6f}",
        ]

        clip_input_index: dict[str, int] = {}
        source_colors: dict[str, dict] = {}
        source_paths: dict[str, Path] = {}
        source_started = perf_counter()
        with ExitStack() as stack:
            for clip in plan.clips:
                # Reuse one local copy per object; retain independent FFmpeg
                # inputs so trimming and audio filters remain unchanged.
                key = clip.source_storage_key
                if key not in source_paths:
                    source_paths[key] = stack.enter_context(materialize(key, suffix=Path(key).suffix))
                source = source_paths[key]
                if clip.track_kind in {"video", "overlay"} and clip.metadata.get("_asset_kind") != "image":
                    if clip.source_storage_key not in source_colors:
                        source_colors[clip.source_storage_key] = probe(source)
                input_index = 2 + len(clip_input_index)
                clip_input_index[clip.clip_id] = input_index

                if clip.metadata.get("_asset_kind") == "image":
                    command.extend(["-loop", "1", "-framerate", "30", "-i", str(source)])
                else:
                    command.extend(["-i", str(source)])

            isolated_inputs = {}
            isolation_cache = {}
            isolation_clips = [c for c in audio_clips if c.track_kind=="video" and c.volume>0 and c.metadata.get("audio_cleanup")=="isolate_voice"]
            try:
                validate_budget([_ticks_to_seconds(c.source_duration, plan.timebase_numerator, plan.timebase_denominator) for c in isolation_clips])
                for idx,clip in enumerate(isolation_clips):
                    start=_ticks_to_seconds(clip.source_start,plan.timebase_numerator,plan.timebase_denominator)
                    duration=_ticks_to_seconds(clip.source_duration,plan.timebase_numerator,plan.timebase_denominator)
                    key=(clip.source_storage_key,clip.source_start,clip.source_duration)
                    if key not in isolation_cache:
                        stem=isolate_clip(source_paths[clip.source_storage_key],start,duration,root/f"isolated-{idx}")
                        isolation_cache[key]=2+len(clip_input_index)+len(isolation_cache)
                        command.extend(["-i",str(stem)])
                    isolated_inputs[clip.clip_id]=isolation_cache[key]
            except (VoiceIsolationError,OSError,ValueError) as exc:
                raise RenderExecutionError(str(exc)) from exc
            source_seconds = perf_counter() - source_started
            if any(not dolby_base_compatible(meta) for meta in source_colors.values()):
                raise RenderExecutionError("This Dolby Vision source has no supported tagged base layer. Convert it to standard HLG, HDR10 or SDR before editing; no incorrect color conversion was applied.")
            hdr_transfer = native_hdr_transfer(ordered_visuals, source_colors)
            render_color_policy=color_policy(source_colors,hdr_transfer)
            native_hdr = hdr_transfer is not None
            frame_tags = (HLG_FRAME_TAGS if hdr_transfer == "arib-std-b67" else
                          PQ_FRAME_TAGS if native_hdr else SDR_FRAME_TAGS)
            encoder_tags = (HLG_ENCODER_TAGS if hdr_transfer == "arib-std-b67" else
                            PQ_ENCODER_TAGS if native_hdr else SDR_ENCODER_TAGS)
            codec = "libx265" if native_hdr else "libx264"
            pixel_format = "yuv420p10le" if native_hdr else "yuv420p"
            encoder_options = ["-x265-params", "pools=2:frame-threads=2:log-level=error"] if native_hdr else []
            if native_hdr:
                # Start with a tagged 10-bit canvas and keep YUV data in its
                # original HDR transfer/matrix through composition.
                command[5] += f",format=yuv420p10le,{frame_tags}"
            else:
                command[5] += f",format=yuv420p,{frame_tags}"
            filters: list[str] = []
            current_video = "0:v"

            for idx, clip in enumerate(ordered_visuals):
                input_index = clip_input_index[clip.clip_id]
                source_start = _ticks_to_seconds(
                    clip.source_start, plan.timebase_numerator, plan.timebase_denominator
                )
                source_duration = _ticks_to_seconds(
                    clip.source_duration, plan.timebase_numerator, plan.timebase_denominator
                )
                target_duration = _ticks_to_seconds(
                    clip.duration, plan.timebase_numerator, plan.timebase_denominator
                )
                timeline_start = _ticks_to_seconds(
                    clip.timeline_start, plan.timebase_numerator, plan.timebase_denominator
                )

                transform = clip.metadata.get("_transform", {})
                scale = float(transform.get("scale", 1.0))
                pos_x = float(transform.get("position_x", 0.0))
                pos_y = float(transform.get("position_y", 0.0))
                rotation = float(transform.get("rotation_deg", 0.0))
                opacity = float(transform.get("opacity", 1.0))
                if not 0 <= opacity <= 1:
                    raise RenderExecutionError("opacity must be between 0 and 1")
                scale_expr, pos_x_expr, pos_y_expr = _motion_expressions(
                    transform,
                    target_duration=target_duration,
                    timeline_start=timeline_start,
                )

                source_label = f"{input_index}:v"
                prepared = f"vprep{idx}"
                rotation_radians = rotation * math.pi / 180.0

                from services.reference_style import COLOR_FILTERS
                grade = COLOR_FILTERS.get(str(clip.metadata.get("reference_color_grade", "natural")))
                source_color = source_colors.get(clip.source_storage_key, {})
                hdr_filter = "" if native_hdr else (hdr_to_sdr_filter(source_color) or sdr_to_bt709_filter(source_color))
                # Keep already compatible video in YUV. An unnecessary RGB
                # round trip can change luma/chroma, especially across FFmpeg
                # builds. Use RGBA only when the input/effect needs it.
                direct_yuv = native_hdr or (
                    not grade and abs(rotation) <= 0.000001 and opacity == 1
                    and (bool(hdr_filter) or (
                        source_color.get("color_space") == "bt709"
                        and source_color.get("color_transfer") == "bt709"
                        and source_color.get("color_primaries") == "bt709"
                        and source_color.get("color_range") == "tv"
                    ))
                )
                visual_filter = (
                    f"[{source_label}]"
                    f"trim=start={source_start:.6f}:duration={source_duration:.6f},"
                    f"setpts=(PTS-STARTPTS)/{clip.playback_rate},"
                    f"trim=duration={target_duration:.6f},"
                    + (hdr_filter + "," if hdr_filter else "")
                    + (grade + "," if grade else "")
                    + f"scale={plan.width}:{plan.height}:force_original_aspect_ratio=decrease,"
                    f"scale=w='iw*({scale_expr})':h='ih*({scale_expr})':eval=frame,"
                    + ("format=yuva420p10le," if native_hdr else "format=yuva420p," if direct_yuv else "format=rgba,")
                )
                if abs(rotation) > 0.000001:
                    visual_filter += (
                        f"rotate={rotation_radians:.10f}:"
                        "ow=rotw(iw):oh=roth(ih):c=none,"
                    )
                fade_in = _transition_seconds(
                    clip.transition_in,
                    numerator=plan.timebase_numerator,
                    denominator=plan.timebase_denominator,
                    clip_duration_sec=target_duration,
                )
                fade_out = _transition_seconds(
                    clip.transition_out,
                    numerator=plan.timebase_numerator,
                    denominator=plan.timebase_denominator,
                    clip_duration_sec=target_duration,
                )
                if fade_in > 0 and _transition_kind(clip.transition_in) == "fade":
                    visual_filter += f"fade=t=in:st=0:d={fade_in:.6f}:alpha=1,"
                if fade_out > 0 and _transition_kind(clip.transition_out) == "fade":
                    fade_out_start = max(0.0, target_duration - fade_out)
                    visual_filter += (
                        f"fade=t=out:st={fade_out_start:.6f}:"
                        f"d={fade_out:.6f}:alpha=1,"
                    )
                visual_filter += (
                    ("" if direct_yuv else
                     f"colorchannelmixer=aa={opacity:.8f},"
                     "scale=out_color_matrix=bt709:out_range=tv,format=yuva420p,")
                    + f"setpts=PTS+{timeline_start:.6f}/TB"
                    f"[{prepared}]"
                )
                filters.append(visual_filter)

                base_x_expr = f"(W-w)/2+({pos_x_expr})"
                base_y_expr = f"(H-h)/2+({pos_y_expr})"
                overlay_x_expr, overlay_y_expr = _transition_position_expressions(
                    base_x=base_x_expr,
                    base_y=base_y_expr,
                    transition_in=clip.transition_in,
                    transition_out=clip.transition_out,
                    transition_in_sec=fade_in,
                    transition_out_sec=fade_out,
                    timeline_start=timeline_start,
                    target_duration=target_duration,
                )

                out_label = f"vout{idx}"
                filters.append(
                    f"[{current_video}][{prepared}]"
                    f"overlay=x='{overlay_x_expr}':"
                    f"y='{overlay_y_expr}':"
                    "eval=frame:eof_action=pass:shortest=0"
                    + (":format=yuv420p10" if native_hdr else "")
                    + f"[{out_label}]"
                )
                current_video = out_label

            prepared_audio: list[tuple[object, str]] = []
            cleanup_count = 0
            for idx, clip in enumerate(audio_clips):
                input_index = clip_input_index[clip.clip_id]
                source_start = _ticks_to_seconds(
                    clip.source_start, plan.timebase_numerator, plan.timebase_denominator
                )
                source_duration = _ticks_to_seconds(
                    clip.source_duration, plan.timebase_numerator, plan.timebase_denominator
                )
                target_duration = _ticks_to_seconds(
                    clip.duration, plan.timebase_numerator, plan.timebase_denominator
                )
                delay_ms = round(
                    _ticks_to_seconds(
                        clip.timeline_start,
                        plan.timebase_numerator,
                        plan.timebase_denominator,
                    )
                    * 1000
                )
                label = f"amixsrc{idx}"
                fade_in = _audio_transition_seconds(
                    None if clip.metadata.get("reference_visual_only_fade_in") and clip.track_kind=="video" else clip.transition_in,
                    track_kind=clip.track_kind,
                    numerator=plan.timebase_numerator,
                    denominator=plan.timebase_denominator,
                    clip_duration_sec=target_duration,
                )
                fade_out = _audio_transition_seconds(
                    None if clip.metadata.get("reference_visual_only_fade_out") and clip.track_kind=="video" else clip.transition_out,
                    track_kind=clip.track_kind,
                    numerator=plan.timebase_numerator,
                    denominator=plan.timebase_denominator,
                    clip_duration_sec=target_duration,
                )
                if clip.clip_id in isolated_inputs:
                    input_index=isolated_inputs[clip.clip_id]
                    source_start=0.0
                    cleanup_count+=1
                audio_filter = (
                    f"[{input_index}:a]"
                    f"atrim=start={source_start:.6f}:duration={source_duration:.6f},"
                    "asetpts=PTS-STARTPTS,"
                    f"{_atempo_chain(clip.playback_rate)},"
                    f"atrim=duration={target_duration:.6f},"
                )
                if clip.track_kind == "video" and clip.volume > 0:
                    try:
                        cleanup = source_cleanup_filter(clip.metadata.get("audio_cleanup", "off"))
                    except ValueError as exc:
                        raise RenderExecutionError(str(exc)) from exc
                    if cleanup:
                        audio_filter += cleanup + ","
                        cleanup_count += 1
                in_kind = _transition_kind(clip.transition_in)
                out_kind = _transition_kind(clip.transition_out)
                if clip.track_kind == "audio" and in_kind not in {None, "fade"}:
                    raise RenderExecutionError("standalone audio transitions support fade only")
                if clip.track_kind == "audio" and out_kind not in {None, "fade"}:
                    raise RenderExecutionError("standalone audio transitions support fade only")
                if fade_in > 0 and in_kind == "fade":
                    audio_filter += f"afade=t=in:st=0:d={fade_in:.6f},"
                if fade_out > 0 and out_kind == "fade":
                    audio_filter += (
                        f"afade=t=out:st={max(0.0, target_duration - fade_out):.6f}:"
                        f"d={fade_out:.6f},"
                    )
                audio_filter += (
                    f"volume={clip.volume:.8f},"
                    "aresample=48000,"
                    "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    f"adelay={delay_ms}|{delay_ms}"
                    f"[{label}]"
                )
                filters.append(audio_filter)
                prepared_audio.append((clip, label))

            ducked_audio = [
                (clip, label)
                for clip, label in prepared_audio
                if clip.ducking and clip.ducking.enabled
            ]
            speech_audio = [
                (clip, label)
                for clip, label in prepared_audio
                if _is_speech_sidechain_source(clip)
            ]

            final_audio_labels: list[str] = ["1:a"]
            if ducked_audio and speech_audio:
                speech_input_labels = "".join(
                    f"[{label}]" for _, label in speech_audio
                )
                if len(speech_audio) == 1:
                    speech_bus = speech_audio[0][1]
                else:
                    speech_bus = "speechbus"
                    filters.append(
                        f"{speech_input_labels}amix=inputs={len(speech_audio)}:"
                        "duration=longest:normalize=0"
                        f"[{speech_bus}]"
                    )

                split_outputs = ["speechfinal"] + [
                    f"speechsc{index}" for index in range(len(ducked_audio))
                ]
                split_labels = "".join(f"[{label}]" for label in split_outputs)
                filters.append(
                    f"[{speech_bus}]asplit={len(split_outputs)}{split_labels}"
                )
                final_audio_labels.append("speechfinal")

                speech_label_set = {label for _, label in speech_audio}
                ducked_label_set = {label for _, label in ducked_audio}
                for clip, label in prepared_audio:
                    if label not in speech_label_set and label not in ducked_label_set:
                        final_audio_labels.append(label)

                for index, (clip, label) in enumerate(ducked_audio):
                    ducked_label = f"duckedmusic{index}"
                    filters.append(
                        f"[{label}][speechsc{index}]"
                        f"sidechaincompress={_sidechain_options(clip.ducking)}"
                        f"[{ducked_label}]"
                    )
                    final_audio_labels.append(ducked_label)
            else:
                final_audio_labels.extend(label for _, label in prepared_audio)

            mix_inputs = "".join(f"[{label}]" for label in final_audio_labels)
            filters.append(
                f"{mix_inputs}amix=inputs={len(final_audio_labels)}:"
                f"duration=longest:normalize=0,"
                f"atrim=duration={duration_sec:.6f},"
                "aresample=48000[aout]"
            )

            # Burn subtitles and the server-owned draft watermark into the
            # same filter graph. Re-encoding intermediate H.264/HEVC files
            # can degrade the source and triple video encoding work.
            finishing_filters = []
            if plan.captions:
                ass_path = root / "captions.ass"
                ass_path.write_text(build_ass_document(plan), encoding="utf-8")
                finishing_filters.append(f"subtitles='{_escape_filter_path(ass_path)}'")
            if preview:
                from services.preview_policy import WATERMARK_FILTER
                finishing_filters.append(WATERMARK_FILTER)
            finishing_filters.append(frame_tags)
            filters.append(f"[{current_video}]{','.join(finishing_filters)}[finished_video]")
            current_video = "finished_video"
            filter_complex = ";".join(filters)
            command.extend(
                [
                    "-filter_complex",
                    filter_complex,
                    "-map",
                    f"[{current_video}]",
                    "-map",
                    "[aout]",
                    "-t",
                    f"{duration_sec:.6f}",
                    "-c:v",
                    codec,
                    *encoder_options,
                    "-preset",
                    "veryfast",
                    "-crf",
                    "25" if preview else "23",
                    "-pix_fmt",
                    pixel_format,
                    *encoder_tags,
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-movflags",
                    "+faststart",
                    str(composed),
                ]
            )
            encode_started = perf_counter()
            _run(command)
            encode_seconds = perf_counter() - encode_started
            sample_started=perf_counter()
            render_color_policy["sample_fidelity"]=inspect_color_samples(plan,source_paths,source_colors,composed,
                render_color_policy["output_transfer"],preview=preview)
            sample_seconds=perf_counter()-sample_started

        master_started = perf_counter()
        pre_master = composed
        if settings.AUDIO_MASTERING_ENABLED:
            try:
                audio_mastering = master_audio(pre_master, output_path)
            except AudioMasteringError as exc:
                raise RenderExecutionError(str(exc)) from exc
        else:
            shutil.copyfile(pre_master, output_path)
            audio_mastering = {
                "status": "disabled",
                "target_lufs": float(settings.AUDIO_TARGET_LUFS),
                "target_true_peak_dbtp": float(settings.AUDIO_TRUE_PEAK_DBTP),
                "target_lra": float(settings.AUDIO_TARGET_LRA),
                "before": None,
                "after": None,
            }

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RenderExecutionError("renderer did not produce a valid output file")

    return {
        "bytes": output_path.stat().st_size,
        "duration_sec": duration_sec,
        "visual_clip_count": len(visual_clips),
        "audio_source_count": len(audio_clips),
        "ducked_audio_source_count": len(ducked_audio),
        "caption_count": len(plan.captions),
        "audio_cleanup_source_count": cleanup_count,
        "voice_isolation_source_count": len(isolated_inputs),
        "audio_mastering": audio_mastering,
        "color_policy":render_color_policy,
        "performance": {"unique_source_count": len(source_paths),
                        "input_count": len(plan.clips),
                        "source_prepare_seconds": round(source_seconds,3),
                        "encode_seconds": round(encode_seconds,3),
                        "color_sample_seconds": round(sample_seconds,3),
                        "audio_finish_seconds": round(perf_counter()-master_started,3),
                        "total_seconds": round(perf_counter()-started,3)},
    }

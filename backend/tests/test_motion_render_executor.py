"""Generated-media integration test for transform motion keyframes."""
from __future__ import annotations

import subprocess
from pathlib import Path

from models.render_plan import RenderClip, RenderPlan
from services.render_executor import execute
from services.storage import get_storage


def _run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, check=True, capture_output=True)


def _test_video(path: Path, duration: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=320x180:r=30:d={duration}",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ]
    )


def test_ffmpeg_render_accepts_zoom_and_pan_keyframes(tmp_path):
    storage = get_storage()
    key = "tests/motion-render/source.mp4"
    source = storage.local_path(key)
    _test_video(source, 3.0)

    plan = RenderPlan(
        project_id="p",
        project_state_version=5,
        sequence_id="seq",
        width=320,
        height=180,
        timebase_numerator=1000,
        timebase_denominator=1,
        duration_ticks=3000,
        clips=[
            RenderClip(
                clip_id="motion",
                track_id="main",
                track_kind="video",
                track_index=0,
                asset_id="source",
                source_storage_key=key,
                timeline_start=0,
                duration=3000,
                source_start=0,
                source_duration=3000,
                playback_rate=1.0,
                volume=0.0,
                metadata={
                    "_asset_kind": "video",
                    "_asset_audio_codec": None,
                    "_transform": {
                        "scale": 1.0,
                        "position_x": 0.0,
                        "position_y": 0.0,
                        "rotation_deg": 0.0,
                        "opacity": 1.0,
                        "keyframes": [
                            {
                                "at": 0.0,
                                "scale": 1.0,
                                "position_x": 0.0,
                                "position_y": 0.0,
                                "easing": "ease_in_out",
                            },
                            {
                                "at": 1.0,
                                "scale": 1.12,
                                "position_x": -24.0,
                                "position_y": 8.0,
                                "easing": "ease_in_out",
                            },
                        ],
                    },
                },
            )
        ],
    )

    output = tmp_path / "motion.mp4"
    result = execute(plan, output)

    assert output.is_file()
    assert output.stat().st_size > 0
    assert result["visual_clip_count"] == 1

    probe = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,nb_frames",
            "-of",
            "csv=p=0",
            str(output),
        ]
    )
    text = probe.stdout.decode("utf-8").strip()
    assert text.startswith("320,180,")


def test_repeated_source_materialized_only_once_and_rendered(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from services import render_executor
    source = tmp_path / "source.mp4"
    _test_video(source, 3.)
    calls=[]
    @contextmanager
    def materialize(key, suffix=""):
        calls.append(key)
        yield source
    monkeypatch.setattr(render_executor,"materialize",materialize)
    clips=[RenderClip(clip_id=str(i),track_id="main",track_kind="video",track_index=0,
                      asset_id="source",source_storage_key="same.mp4",timeline_start=i*1000,
                      duration=1000,source_start=i*1000,source_duration=1000,
                      playback_rate=1,volume=0,metadata={"_asset_kind":"video"})
           for i in range(3)]
    plan=RenderPlan(project_id="p",project_state_version=1,sequence_id="s",width=320,height=180,
                    timebase_numerator=1000,timebase_denominator=1,duration_ticks=3000,clips=clips)
    output=tmp_path/"three.mp4"
    result=execute(plan,output)
    assert output.stat().st_size>0
    assert calls==["same.mp4"]
    assert result["performance"]["unique_source_count"]==1
    assert result["performance"]["input_count"]==3
    assert result["performance"]["total_seconds"]>=result["performance"]["encode_seconds"]>=0


def test_render_attempts_have_independent_storage_keys():
    from workers.render_worker import attempt_storage_key
    job={"user_id":"owner","project_id":"project"}
    a=attempt_storage_key(job,"export")
    b=attempt_storage_key(job,"export")
    assert a!=b
    assert all(k.startswith("users/owner/exports/project/export/") and k.endswith(".mp4") for k in (a,b))

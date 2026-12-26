"""No-credit tests for draft resolution, identity, and actual encoded watermark."""
from models.render_plan import RenderPlan
from services.preview_policy import PREVIEW_PRESET, preview_approval_query, preview_plan, WATERMARK_FILTER


def make_plan(width=1080, height=1920):
    return RenderPlan(project_id="p", project_state_version=7, sequence_id="s",
                      width=width, height=height, timebase_numerator=1000,
                      timebase_denominator=1, duration_ticks=1000)


def test_preview_dimensions_and_approval():
    plan = make_plan()
    draft = preview_plan(plan)
    assert (draft.width, draft.height) == (480, 852)
    assert plan.width == 1080 and plan.height == 1920
    assert preview_plan(make_plan(320, 240)).width == 320
    assert draft.duration_ticks == plan.duration_ticks
    assert preview_approval_query(plan, "owner", "draft") == {
        "id": "draft", "user_id": "owner", "project_id": "p",
        "sequence_id": "s", "project_state_version": 7,
        "preset": PREVIEW_PRESET, "status": "completed",
        "qa_status": {"$ne": "failed"},
    }


def test_preview_watermark_is_burned_into_video(tmp_path):
    import shutil
    import subprocess
    import pytest
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    raw = tmp_path / "raw.mp4"
    marked = tmp_path / "marked.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=480x852:d=1", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(raw)], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-i", str(raw), "-vf",
                    WATERMARK_FILTER, "-c:v", "libx264", str(marked)], check=True)
    def pixels(path):
        return subprocess.check_output([ffmpeg, "-v", "error", "-i", str(path),
                                        "-frames:v", "1", "-f", "rawvideo",
                                        "-pix_fmt", "gray", "-"])
    assert pixels(raw) != pixels(marked)

def test_preview_artifact_never_has_a_download_url(monkeypatch):
    from datetime import datetime, timezone
    from routers import render
    class Storage:
        def presign_download(self, key, ttl_seconds=3600):
            return f"https://example.invalid/{key}?ttl={ttl_seconds}"
    monkeypatch.setattr(render, "get_storage", lambda: Storage())
    now = datetime.now(timezone.utc)
    doc = dict(id="draft", user_id="owner", project_id="p", sequence_id="s",
               project_state_version=7, status="completed", preset=PREVIEW_PRESET,
               job_id="j", storage_key="draft.mp4", created_at=now, updated_at=now)
    draft = render._export_out(doc)
    assert draft.download_url is None
    assert draft.preview_url.endswith("?ttl=600")
    final = render._export_out({**doc, "preset": "vertical_1080p"})
    assert final.preview_url is None
    assert final.download_url.endswith("?ttl=3600")



def test_preview_scales_static_and_motion_positions_without_mutating_final():
    from models.render_plan import RenderClip
    plan = make_plan()
    transform = {"scale": 3.2, "position_x": 270, "position_y": -192,
                 "keyframes": [{"at": 0, "scale": 3.2, "position_x": 270, "position_y": -192},
                               {"at": 1, "scale": 3.2, "position_x": -270, "position_y": 192}]}
    clip = RenderClip(clip_id="c", track_id="t", track_kind="video", track_index=0,
                      asset_id="a", source_storage_key="a.mp4", timeline_start=0,
                      duration=1000, source_start=0, source_duration=1000,
                      playback_rate=1, volume=1, metadata={"_transform": transform})
    plan = plan.model_copy(update={"clips": [clip]})
    draft = preview_plan(plan)
    t = draft.clips[0].metadata["_transform"]
    assert t["position_x"] == 120
    assert abs(t["position_y"] + 85.2) < 1e-6
    assert t["keyframes"][1]["position_x"] == -120
    assert t["scale"] == 3.2
    assert plan.clips[0].metadata["_transform"] == transform
    assert transform["keyframes"][0]["position_x"] == 270



def test_failed_clean_export_does_not_expose_download_url(monkeypatch):
    from datetime import datetime,timezone
    from routers import render
    class Storage:
        def presign_download(self,*args,**kwargs):
            raise AssertionError("Failed export must not sign a download URL")
    monkeypatch.setattr(render,"get_storage",lambda:Storage())
    now=datetime.now(timezone.utc)
    out=render._export_out(dict(id="failed",user_id="owner",project_id="p",
        sequence_id="s",project_state_version=1,status="completed",
        preset="vertical_1080p",job_id="job",storage_key="bad.mp4",
        created_at=now,updated_at=now,qa_status="failed"))
    assert out.download_url is None and out.preview_url is None

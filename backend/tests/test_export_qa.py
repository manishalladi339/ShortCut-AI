"""Tests for render-plan and file-signal QA."""
from services.export_qa import analyze_plan_quality, parse_ffmpeg_signal_output
from models.render_plan import RenderCaption, RenderClip, RenderPlan


def _clip(
    clip_id: str,
    *,
    asset_id: str,
    start: int,
    duration: int,
    kind: str = "video",
    track_index: int = 0,
):
    return RenderClip(
        clip_id=clip_id,
        track_id=f"track-{kind}",
        track_kind=kind,
        track_index=track_index,
        asset_id=asset_id,
        source_storage_key=f"source/{asset_id}.mp4",
        timeline_start=start,
        duration=duration,
        source_start=0,
        source_duration=duration,
        playback_rate=1.0,
        volume=1.0,
        metadata={},
    )


def _plan(*, clips=None, captions=None, duration=10000):
    return RenderPlan(
        project_id="project-1",
        project_state_version=4,
        sequence_id="seq",
        width=1080,
        height=1920,
        timebase_numerator=1000,
        timebase_denominator=1,
        duration_ticks=duration,
        clips=clips or [],
        captions=captions or [],
    )


def test_plan_qa_finds_primary_gap_and_repeated_broll():
    plan = _plan(
        clips=[
            _clip("p1", asset_id="a", start=0, duration=4000),
            _clip("p2", asset_id="a", start=5000, duration=5000),
            _clip("b1", asset_id="b", start=1000, duration=1000, kind="overlay", track_index=1),
            _clip("b2", asset_id="b", start=3500, duration=1000, kind="overlay", track_index=1),
        ]
    )
    issues, checks = analyze_plan_quality(plan)
    codes = [issue["code"] for issue in issues]
    assert "timeline.primary_visual_gap" in codes
    assert "visual.repeated_broll_source" in codes
    assert next(check for check in checks if check["id"] == "timeline_continuity")["status"] == "warning"


def test_plan_qa_flags_caption_reading_rate_and_overlap():
    plan = _plan(
        clips=[_clip("p1", asset_id="a", start=0, duration=10000)],
        captions=[
            RenderCaption(
                id="c1",
                start=0,
                duration=1000,
                text="This caption contains far too many words to read comfortably",
                style={},
            ),
            RenderCaption(
                id="c2",
                start=500,
                duration=1500,
                text="Overlap",
                style={},
            ),
        ],
    )
    issues, _ = analyze_plan_quality(plan)
    codes = [issue["code"] for issue in issues]
    assert "captions.reading_rate" in codes
    assert "captions.overlap" in codes


def test_signal_parser_extracts_black_silence_and_volume():
    stderr = """
[blackdetect @ 0x1] black_start:1.2 black_end:2.1 black_duration:0.9
[silencedetect @ 0x2] silence_start: 4.000
[silencedetect @ 0x2] silence_end: 7.500 | silence_duration: 3.500
[Parsed_volumedetect_1 @ 0x3] mean_volume: -18.2 dB
[Parsed_volumedetect_1 @ 0x3] max_volume: -0.2 dB
"""
    parsed = parse_ffmpeg_signal_output(stderr)
    assert parsed["black_segments"][0]["duration_sec"] == 0.9
    assert parsed["silence_segments"][0]["start_sec"] == 4.0
    assert parsed["silence_segments"][0]["duration_sec"] == 3.5
    assert parsed["mean_volume_db"] == -18.2
    assert parsed["max_volume_db"] == -0.2



def test_export_qa_degrades_signal_analysis_failure_to_warning(monkeypatch, tmp_path):
    from services import export_qa

    plan = _plan(
        clips=[_clip("p1", asset_id="a", start=0, duration=10000)],
    )

    def fail(_path):
        raise RuntimeError("signal analyzer unavailable")

    monkeypatch.setattr(export_qa, "_run_signal_analysis", fail)
    report = export_qa.analyze_export(tmp_path / "render.mp4", plan)

    assert report["status"] == "warnings"
    issue = next(
        item
        for item in report["issues"]
        if item["code"] == "qa.signal_analysis_unavailable"
    )
    assert issue["severity"] == "warning"
    assert report["error_count"] == 0



def test_caption_out_of_bounds_uses_primary_visual_end_not_caption_extended_render():
    plan = _plan(
        clips=[_clip("p1", asset_id="a", start=0, duration=10000)],
        captions=[
            RenderCaption(
                id="late",
                start=9000,
                duration=2500,
                text="Runs past picture",
                style={},
            )
        ],
        duration=11500,
    )
    issues, _ = analyze_plan_quality(plan)
    issue = next(item for item in issues if item["code"] == "captions.out_of_bounds")
    assert issue["auto_fixable"] is True
    assert issue["evidence"]["visual_duration_sec"] == 10.0


def test_audio_level_warnings_are_not_marked_auto_fixable_yet():
    from services.export_qa import _signal_issues

    issues, _ = _signal_issues(
        {
            "black_segments": [],
            "silence_segments": [],
            "mean_volume_db": -40.0,
            "max_volume_db": -0.05,
        }
    )
    level_issues = [
        item
        for item in issues
        if item["code"] in {"audio.low_average_level", "audio.peak_near_zero"}
    ]
    assert len(level_issues) == 2
    assert all(item["auto_fixable"] is False for item in level_issues)



def test_mastering_qa_passes_within_loudness_and_peak_tolerance():
    from services.export_qa import _mastering_issues

    issues, checks = _mastering_issues(
        {
            "status": "applied",
            "target_lufs": -14.0,
            "target_true_peak_dbtp": -1.5,
            "target_lra": 11.0,
            "after": {
                "integrated_lufs": -14.2,
                "true_peak_dbtp": -1.55,
                "lra": 7.0,
            },
        }
    )
    assert issues == []
    assert checks[0]["id"] == "audio_mastering"
    assert checks[0]["status"] == "passed"


def test_mastering_qa_flags_loudness_and_true_peak_miss():
    from services.export_qa import _mastering_issues

    issues, checks = _mastering_issues(
        {
            "status": "applied",
            "target_lufs": -14.0,
            "target_true_peak_dbtp": -1.5,
            "after": {
                "integrated_lufs": -16.1,
                "true_peak_dbtp": -0.7,
                "lra": 6.0,
            },
        }
    )
    codes = {issue["code"] for issue in issues}
    assert "audio.mastering_loudness_miss" in codes
    assert "audio.mastering_peak_miss" in codes
    assert checks[0]["status"] == "warning"


def test_mastering_qa_accepts_no_signal_skip():
    from services.export_qa import _mastering_issues

    issues, checks = _mastering_issues(
        {
            "status": "skipped_no_signal",
            "target_lufs": -14.0,
            "target_true_peak_dbtp": -1.5,
            "after": None,
        }
    )
    assert issues == []
    assert checks[0]["status"] == "passed"



def test_caption_qa_distinguishes_independent_overlay_lanes():
    plan=_plan(clips=[_clip("p",asset_id="a",start=0,duration=10000)],captions=[
        RenderCaption(id="speech",start=0,duration=2000,text="Spoken words",
            style={"source":"transcript","timing_quality":"provider_word_timestamps"}),
        RenderCaption(id="title",start=0,duration=3000,text="Title",
            style={"source":"generated_overlay","vertical_position":"top"}),
        RenderCaption(id="disclosure",start=0,duration=3000,text="AI voice",
            style={"source":"voiceover_disclosure","vertical_position":"voiceover_label"})])
    issues,_=analyze_plan_quality(plan)
    assert not any(i["code"]=="captions.overlap" for i in issues)


def test_qa_does_not_offer_heuristic_retiming_of_measured_captions():
    plan=_plan(clips=[_clip("p",asset_id="a",start=0,duration=10000)],captions=[
        RenderCaption(id="speech",start=0,duration=2000,text="One"),
        RenderCaption(id="overlap",start=1000,duration=2000,text="Two",
            style={"source":"transcript","timing_quality":"provider_word_timestamps"}),
        RenderCaption(id="late",start=9000,duration=2000,text="End",
            style={"source":"narration_transcript"})])
    issues,_=analyze_plan_quality(plan)
    overlap=next(i for i in issues if i["code"]=="captions.overlap")
    late=next(i for i in issues if i["code"]=="captions.out_of_bounds")
    assert not overlap["auto_fixable"] and not late["auto_fixable"]

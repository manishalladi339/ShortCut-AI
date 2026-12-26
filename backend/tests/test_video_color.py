"""Exercise HDR normalization on generated tagged HLG/PQ footage."""
import subprocess

import pytest

from models.render_plan import RenderClip, RenderPlan
from services.media_probe import probe
from services.render_executor import execute
from services.storage import get_storage
from services.video_color import hdr_to_sdr_filter


@pytest.mark.parametrize("transfer", ["arib-std-b67", "smpte2084"])
def test_hdr_render_and_preview_preserve_compatible_hdr(tmp_path, transfer):
    key = f"tests/color/{transfer}.mp4"
    source = get_storage().local_path(key)
    source.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=s=160x90:r=10:d=1",
        "-vf", f"format=yuv420p10le,setparams=range=limited:color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc",
        "-c:v", "libx264", "-pix_fmt", "yuv420p10le",
        "-color_primaries", "bt2020", "-color_trc", transfer,
        "-colorspace", "bt2020nc", str(source),
    ], check=True, capture_output=True)
    assert probe(source)["color_transfer"] == transfer
    clip = RenderClip(
        clip_id="c", track_id="main", track_kind="video", track_index=0,
        asset_id="a", source_storage_key=key, timeline_start=0,
        duration=1000, source_start=0, source_duration=1000,
        playback_rate=1.0, volume=1.0,
        metadata={"_asset_kind": "video", "_transform": {}},
    )
    plan = RenderPlan(
        project_id="p", project_state_version=1, sequence_id="s",
        width=320, height=180, timebase_numerator=1000,
        timebase_denominator=1, duration_ticks=1000, clips=[clip],
    )
    for preview in [False, True]:
        output = tmp_path / f"output-{preview}.mp4"
        execute(plan, output, preview=preview)
        metadata = probe(output)
        assert metadata["color_transfer"] == transfer
        assert metadata["color_space"] == "bt2020nc"
        assert metadata["color_primaries"] == "bt2020"
        assert metadata["video_codec"] == "hevc"
        assert metadata["color_range"] == "tv"


def test_sdr_does_not_receive_hdr_tone_mapping():
    assert hdr_to_sdr_filter({"color_transfer": "bt709"}) == ""
    assert hdr_to_sdr_filter({}) == ""



@pytest.mark.parametrize("transfer", ["bt709", "arib-std-b67", "smpte2084"])
def test_ungraded_render_preserves_decoded_color_samples(tmp_path, transfer):
    """Actual decoded YUV fidelity, not just correct container metadata."""
    from array import array
    key = f"tests/color/fidelity-{transfer}.mp4"
    source = get_storage().local_path(key)
    source.parent.mkdir(parents=True, exist_ok=True)
    hdr = transfer in {"arib-std-b67", "smpte2084"}
    primaries, matrix = ("bt2020", "bt2020nc") if hdr else ("bt709", "bt709")
    pix = "yuv420p10le" if hdr else "yuv420p"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=s=160x90:r=30:d=1",
        "-vf", f"format={pix},setparams=range=limited:color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}",
        "-c:v", "libx264", "-crf", "12", "-pix_fmt", pix,
        "-color_primaries", primaries, "-color_trc", transfer,
        "-colorspace", matrix, "-color_range", "tv", str(source),
    ], check=True, capture_output=True)
    clip = RenderClip(clip_id="c", track_id="main", track_kind="video", track_index=0,
        asset_id="a", source_storage_key=key, timeline_start=0, duration=1000,
        source_start=0, source_duration=1000, playback_rate=1.0, volume=1.0,
        metadata={"_asset_kind":"video", "_transform":{}})
    plan = RenderPlan(project_id="p", project_state_version=1, sequence_id="s",
        width=160, height=90, timebase_numerator=1000, timebase_denominator=1,
        duration_ticks=1000, clips=[clip])
    output = tmp_path / "color.mp4"
    execute(plan, output)

    def samples(path):
        data = subprocess.check_output(["ffmpeg","-v","error","-i",str(path),
            "-frames:v","1","-pix_fmt",pix,"-f","rawvideo","-"])
        return array("H" if hdr else "B", data)

    original, rendered = samples(source), samples(output)
    assert len(original) == len(rendered) == 160*90*3//2
    peak = 1023 if hdr else 255
    # Tolerate lossy encoding, but not an unsolicited global color transform.
    for a,b in [(0,160*90),(160*90,160*90*5//4),(160*90*5//4,len(original))]:
        error = sum(abs(original[i]-rendered[i]) for i in range(a,b))/(b-a)/peak
        assert error < .035, (transfer, a, error)



@pytest.mark.parametrize("transfer", ["arib-std-b67", "smpte2084"])
def test_hdr_transition_keeps_native_transfer_and_stable_post_fade_colors(tmp_path, transfer):
    from array import array
    from models.render_plan import RenderTransition
    key = f"tests/color/fade-{transfer}.mp4"
    source = get_storage().local_path(key)
    source.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
        "color=c=orange:s=160x90:r=30:d=1",
        "-vf",f"format=yuv420p10le,setparams=range=limited:color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc",
        "-c:v","libx264","-crf","12","-pix_fmt","yuv420p10le",
        "-color_primaries","bt2020","-color_trc",transfer,"-colorspace","bt2020nc",
        "-color_range","tv",str(source)], check=True, capture_output=True)
    clip = RenderClip(clip_id="c",track_id="main",track_kind="video",track_index=0,
        asset_id="a",source_storage_key=key,timeline_start=0,duration=1000,
        source_start=0,source_duration=1000,playback_rate=1,volume=1,
        transition_in=RenderTransition(kind="fade",duration=250),
        metadata={"_asset_kind":"video","_transform":{}})
    plan = RenderPlan(project_id="p",project_state_version=1,sequence_id="s",
        width=160,height=90,timebase_numerator=1000,timebase_denominator=1,
        duration_ticks=1000,clips=[clip])
    output = tmp_path/"fade.mp4"
    execute(plan,output)
    assert probe(output)["color_transfer"] == transfer
    def samples(path, time):
        return array("H",subprocess.check_output(["ffmpeg","-v","error","-ss",str(time),
            "-i",str(path),"-frames:v","1","-pix_fmt","yuv420p10le","-f","rawvideo","-"]))
    original, rendered = samples(source,.6), samples(output,.6)
    assert len(original) == len(rendered) == 160*90*3//2
    assert sum(abs(a-b) for a,b in zip(original,rendered))/len(original)/1023 < .035
    assert sum(samples(output,0)[:160*90]) < sum(rendered[:160*90])


def test_mixed_hdr_transfer_is_not_incorrectly_tagged_as_single_native_space():
    from types import SimpleNamespace
    from services.video_color import native_hdr_transfer
    a = SimpleNamespace(source_storage_key="a",metadata={})
    b = SimpleNamespace(source_storage_key="b",metadata={})
    common = {"color_space":"bt2020nc","color_primaries":"bt2020","color_range":"tv"}
    assert native_hdr_transfer([a,b], {"a":{**common,"color_transfer":"arib-std-b67"},
                                     "b":{**common,"color_transfer":"smpte2084"}}) is None

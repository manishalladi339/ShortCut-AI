"""Exercise HDR normalization on generated tagged HLG/PQ footage."""
import subprocess

import pytest

from models.render_plan import RenderClip, RenderPlan
from services.media_probe import probe
from services.render_executor import execute
from services.storage import get_storage
from services.video_color import hdr_to_sdr_filter


@pytest.mark.parametrize("transfer", ["arib-std-b67", "smpte2084"])
def test_hdr_render_and_preview_preserve_compatible_hlg(tmp_path, transfer):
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
        hlg = transfer == "arib-std-b67"
        assert metadata["color_transfer"] == ("arib-std-b67" if hlg else "bt709")
        assert metadata["color_space"] == ("bt2020nc" if hlg else "bt709")
        assert metadata["color_primaries"] == ("bt2020" if hlg else "bt709")
        assert metadata["video_codec"] == ("hevc" if hlg else "h264")
        assert metadata["color_range"] == "tv"


def test_sdr_does_not_receive_hdr_tone_mapping():
    assert hdr_to_sdr_filter({"color_transfer": "bt709"}) == ""
    assert hdr_to_sdr_filter({}) == ""

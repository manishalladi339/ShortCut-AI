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


def test_fully_tagged_sdr_normalization_and_dolby_base_policy():
    from services.video_color import sdr_to_bt709_filter,dolby_base_compatible,color_policy
    sdr={"color_primaries":"smpte170m","color_transfer":"smpte170m","color_space":"smpte170m","color_range":"pc"}
    assert "rin=full" in sdr_to_bt709_filter(sdr) and "p=bt709" in sdr_to_bt709_filter(sdr)
    assert not sdr_to_bt709_filter({"color_primaries":"invalid:filter"})
    hlg={"color_primaries":"bt2020","color_transfer":"arib-std-b67","color_space":"bt2020nc","color_range":"tv",
         "dolby_vision":{"dv_profile":8,"dv_bl_signal_compatibility_id":4,"bl_present_flag":1}}
    assert dolby_base_compatible(hlg)
    assert not dolby_base_compatible({**hlg,"dolby_vision":{"dv_profile":5,"bl_present_flag":1,"dv_bl_signal_compatibility_id":0}})
    assert not dolby_base_compatible({**hlg,"dolby_vision":{}})
    assert not dolby_base_compatible({**hlg,"color_transfer":"smpte2084"})
    policy=color_policy({"a":sdr,"b":hlg},None)
    assert policy["hdr_tone_mapped_to_sdr"] and policy["dolby_vision_source_count"]==1
    assert not policy["dolby_vision_dynamic_metadata_preserved"] and policy["tagged_sdr_normalized_count"]==1


def test_mixed_tagged_sdr_and_hdr_use_common_color_space_without_unrequested_grade(tmp_path):
    from array import array
    from services.video_color import sdr_to_bt709_filter
    sources=[]
    for name,primaries,transfer,matrix,range_tag,pix in [
        ("sdr","smpte170m","smpte170m","smpte170m","pc","yuv420p"),
        ("hdr","bt2020","arib-std-b67","bt2020nc","tv","yuv420p10le")]:
        key=f"tests/color/mixed-{name}.mp4"
        path=get_storage().local_path(key)
        path.parent.mkdir(parents=True,exist_ok=True)
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=c=orange:s=160x90:r=30:d=1",
            "-vf",f"format={pix},setparams=range={'full' if range_tag=='pc' else 'limited'}:color_primaries={primaries}:color_trc={transfer}:colorspace={matrix}",
            "-c:v","libx264","-crf","10","-pix_fmt",pix,"-color_primaries",primaries,"-color_trc",transfer,
            "-colorspace",matrix,"-color_range",range_tag,str(path)],check=True,capture_output=True)
        sources.append((key,path))
    clips=[RenderClip(clip_id=f"c{i}",track_id="v",track_kind="video",track_index=0,
                asset_id=f"a{i}",source_storage_key=key,timeline_start=i*1000,duration=1000,
                source_start=0,source_duration=1000,playback_rate=1,volume=1,
                metadata={"_asset_kind":"video","_transform":{}}) for i,(key,_) in enumerate(sources)]
    plan=RenderPlan(project_id="p",project_state_version=1,sequence_id="s",width=160,height=90,
        timebase_numerator=1000,timebase_denominator=1,duration_ticks=2000,clips=clips)
    output=tmp_path/"mixed.mp4"
    result=execute(plan,output)
    assert probe(output)["color_transfer"]=="bt709" and probe(output)["color_range"]=="tv"
    assert result["color_policy"]["hdr_tone_mapped_to_sdr"]
    assert result["color_policy"]["tagged_sdr_normalized_count"]==1
    def frame(path,time,filter_chain=None):
        command=["ffmpeg","-v","error","-ss",str(time),"-i",str(path),"-frames:v","1"]
        if filter_chain:
            command+=["-vf",filter_chain]
        return array("B",subprocess.check_output(command+["-pix_fmt","yuv420p","-f","rawvideo","-"]))
    for i,(_,path) in enumerate(sources):
        expected_filter=sdr_to_bt709_filter(probe(path)) if i==0 else hdr_to_sdr_filter(probe(path))
        expected,actual=frame(path,.5,expected_filter),frame(output,i+.5)
        assert len(expected)==len(actual)==160*90*3//2
        for lo,hi in [(0,160*90),(160*90,160*90*5//4),(160*90*5//4,len(expected))]:
            assert sum(abs(expected[j]-actual[j]) for j in range(lo,hi))/(hi-lo)/255<.045


def test_early_color_preflight_rejects_only_incompatible_original_video():
    from services.video_color import source_color_error
    unsupported={"dolby_vision":{"dv_profile":5,"bl_present_flag":1,"dv_bl_signal_compatibility_id":0}}
    compatible={"dolby_vision":{"dv_profile":8,"bl_present_flag":1,"dv_bl_signal_compatibility_id":4},
                "color_transfer":"arib-std-b67","color_primaries":"bt2020"}
    assert source_color_error("video",unsupported)
    assert source_color_error("video",{"dolby_vision":{}})
    assert source_color_error("video",compatible) is None
    assert source_color_error("video",{}) is None
    assert source_color_error("video",None) is None
    assert source_color_error("audio",unsupported) is None


def test_delivery_color_verification_checks_every_tag():
    from services.video_color import delivery_color_mismatches
    for transfer in ("bt709","arib-std-b67","smpte2084"):
        hdr=transfer!="bt709"
        metadata={"color_transfer":transfer,"color_primaries":"bt2020" if hdr else "bt709",
                  "color_space":"bt2020nc" if hdr else "bt709","color_range":"tv"}
        policy={"output_transfer":transfer}
        assert delivery_color_mismatches(metadata,policy)==[]
        for key in metadata:
            assert delivery_color_mismatches({**metadata,key:"unknown"},policy)==[key]
    assert delivery_color_mismatches({},{"output_transfer":"unknown"})==["output_transfer"]

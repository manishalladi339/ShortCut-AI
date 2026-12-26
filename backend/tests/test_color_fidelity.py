import subprocess
from pathlib import Path

import numpy as np
from services.color_fidelity import compare_stats, color_stats, decode_frame, inspect_color_samples
from models.render_plan import RenderClip,RenderPlan
from services.media_probe import probe


def test_color_comparison_warns_on_dimming_or_saturation_not_stable_samples():
    source=np.array([.5,.48,.6,.12])
    assert compare_stats(source,source,source)["warning"] is False
    assert compare_stats(source,source,source+np.array([-.12,0,0,0]))["warning"]
    assert compare_stats(source,source,source+np.array([0,0,0,.07]))["warning"]
    assert compare_stats(source,source+np.array([.2,0,0,0]),source) is None


def test_decoded_color_sample_detects_render_drift_and_skips_artistic_grade(tmp_path):
    original=tmp_path/"source.mp4"
    changed=tmp_path/"changed.mp4"
    common=["-c:v","libx264","-pix_fmt","yuv420p","-color_primaries","bt709",
        "-color_trc","bt709","-colorspace","bt709","-color_range","tv"]
    tags="setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
        "color=c=orange:s=160x90:r=30:d=1","-vf",tags,*common,str(original)],check=True,capture_output=True)
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(original),
        "-vf","eq=brightness=-0.15:saturation=0.5,"+tags,*common,str(changed)],check=True,capture_output=True)
    clip=RenderClip(clip_id="c",track_id="t",track_kind="video",track_index=0,
        asset_id="a",source_storage_key="a.mp4",timeline_start=0,duration=1000,
        source_start=0,source_duration=1000,playback_rate=1,volume=1,metadata={"_asset_kind":"video"})
    plan=RenderPlan(project_id="p",project_state_version=1,sequence_id="s",width=160,height=90,
        timebase_numerator=1000,timebase_denominator=1,duration_ticks=1000,clips=[clip])
    paths={"a.mp4":original}
    colors={"a.mp4":probe(original)}
    from services.video_color import delivery_color_mismatches
    assert not delivery_color_mismatches(colors["a.mp4"],{"output_transfer":"bt709"}),colors
    good=inspect_color_samples(plan,paths,colors,original,"bt709")
    assert good["status"]=="sampled" and good["sample_count"]==1,good
    bad=inspect_color_samples(plan,paths,colors,changed,"bt709")
    assert bad["status"]=="warning"
    plan.clips[0].metadata["reference_color_grade"]="warm"
    assert inspect_color_samples(plan,paths,colors,changed,"bt709")["status"]=="not_evaluated"

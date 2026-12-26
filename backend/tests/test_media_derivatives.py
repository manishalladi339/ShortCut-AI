"""Generated-media coverage for real stream-aware ingestion derivatives."""
import subprocess
import pytest
from services.media_derivatives import generate, MediaDerivativeError
from services.media_probe import probe
from services.storage import get_storage


@pytest.mark.parametrize("with_audio,duration", [(False,2.0),(False,.2),(True,1.0)])
def test_video_derivatives_respect_actual_streams(tmp_path,with_audio,duration):
    source=tmp_path/"source.mp4"
    command=["ffmpeg","-v","error","-y","-f","lavfi","-i",
             f"color=c=blue:s=180x320:r=24:d={duration}"]
    if with_audio:
        command+=["-f","lavfi","-i",f"sine=frequency=440:duration={duration}","-c:a","aac","-shortest"]
    command+=["-c:v","libx264","-pix_fmt","yuv420p",str(source)]
    subprocess.run(command,check=True,capture_output=True)
    storage=get_storage()
    asset={"id":"fixture-"+tmp_path.name,"user_id":"derivative-tests","kind":"video"}
    try:
        result=generate(source_path=source,asset=asset,storage=storage,metadata=probe(source))
        assert set(result)==({"thumbnail","proxy","waveform"} if with_audio else {"thumbnail","proxy"})
        for row in result.values():
            assert storage.size(row["storage_key"])>0
        proxy=probe(storage.local_path(result["proxy"]["storage_key"]))
        assert bool(proxy["audio_codec"])==with_audio
    finally:
        storage.delete_prefix(f"users/{asset['user_id']}/derived/{asset['id']}")


def test_audio_only_file_cannot_be_ingested_as_video(tmp_path):
    source=tmp_path/"audio.wav"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                    "sine=frequency=440:duration=0.5",str(source)],check=True,capture_output=True)
    with pytest.raises(MediaDerivativeError,match="no video/image stream"):
        generate(source_path=source,asset={"id":"invalid","user_id":"derivative-tests","kind":"video"},
                 storage=get_storage(),metadata=probe(source))


def test_hdr_derivatives_and_vision_frames_use_normalized_sdr(tmp_path):
    from services.frame_sampler import extract_frames
    source=tmp_path/"hdr.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=c=orange:s=160x90:r=24:d=1",
        "-vf","format=yuv420p10le,setparams=range=limited:color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
        "-c:v","libx264","-pix_fmt","yuv420p10le","-color_primaries","bt2020","-color_trc","arib-std-b67",
        "-colorspace","bt2020nc","-color_range","tv",str(source)],check=True,capture_output=True)
    storage=get_storage()
    asset={"id":"hdr-"+tmp_path.name,"user_id":"derivative-tests","kind":"video"}
    try:
        metadata=probe(source)
        assert metadata["color_transfer"]=="arib-std-b67"
        result=generate(source_path=source,asset=asset,storage=storage,metadata=metadata)
        proxy=probe(storage.local_path(result["proxy"]["storage_key"]))
        assert proxy["color_transfer"]=="bt709" and proxy["color_space"]=="bt709"
        assert proxy["color_primaries"]=="bt709" and proxy["color_range"]=="tv"
        frames=extract_frames(source,tmp_path/"frames",scenes=[],duration_sec=1,max_frames=1)
        assert len(frames)==1 and frames[0]["path"].stat().st_size>0
        assert probe(source)["color_transfer"]=="arib-std-b67"
    finally:
        storage.delete_prefix(f"users/{asset['user_id']}/derived/{asset['id']}")

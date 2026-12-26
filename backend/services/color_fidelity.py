"""Bounded decoded sample comparison for eligible neutral, full-frame edits.

This detects gross unrequested luma/chroma shifts, not exact perceptual
equivalence. Skip altered, occluded, untagged or ambiguous source frames.
No media samples or pixels are persisted, and no external provider is called.
"""
from __future__ import annotations

import subprocess
import numpy as np
from core.config import settings
from services.video_color import sdr_analysis_filter, delivery_color_mismatches

SIZE=96
MAX_SAMPLES=2
LUMA_LIMIT=.065
CHROMA_LIMIT=.045


def decode_frame(path, time_sec, transfer, normalize=""):
    hdr=transfer!="bt709"
    pix="yuv420p10le" if hdr else "yuv420p"
    prefix=normalize+"," if normalize else ""
    result=subprocess.run([settings.FFMPEG_PATH,"-v","error","-ss",f"{time_sec:.6f}","-i",str(path),
        "-filter_threads","1","-frames:v","1","-vf",prefix+f"scale={SIZE}:{SIZE},format={pix}",
        "-an","-sn","-c:v","rawvideo","-threads:v","1","-pix_fmt",pix,"-f","rawvideo","pipe:1"],capture_output=True,timeout=12)
    if result.returncode or len(result.stdout)!=SIZE*SIZE*3//2*(2 if hdr else 1):
        return None
    samples=np.frombuffer(result.stdout,dtype="<u2" if hdr else np.uint8)
    return samples.astype(np.float32)/(1023 if hdr else 255)


def color_stats(frame, preview=False):
    """Full frame or the outer bands not covered by the moving watermark."""
    if frame is None:
        return None
    n=SIZE*SIZE
    y=frame[:n].reshape(SIZE,SIZE)
    u=frame[n:n+n//4].reshape(SIZE//2,SIZE//2)
    v=frame[n+n//4:].reshape(SIZE//2,SIZE//2)
    if preview:
        def bands(a):
            edge=max(1,int(a.shape[0]*.15))
            return np.concatenate((a[:edge].ravel(),a[-edge:].ravel()))
        y,u,v=map(bands,(y,u,v))
    return np.array([np.mean(y),np.mean(u),np.mean(v),
                     np.mean(np.hypot(u-.5,v-.5))],dtype=np.float64)


def compare_stats(before, after, rendered):
    """Require stable neighbouring source statistics before flagging a shift."""
    if before is None or after is None or rendered is None:
        return None
    if np.max(np.abs(before-after))>.035:
        return None
    delta=np.abs(rendered-(before+after)/2)
    return {"luma_shift":round(float(delta[0]),4),
            "chroma_shift":round(float(max(delta[1:])),4),
            "warning":bool(delta[0]>LUMA_LIMIT or max(delta[1:])>CHROMA_LIMIT)}


def inspect_color_samples(plan,source_paths,source_colors,output,transfer,preview=False):
    tps=plan.timebase_numerator/plan.timebase_denominator
    visuals=[c for c in plan.clips if c.track_kind in {"video","overlay"}]
    rows=[]
    attempts=0
    for clip in visuals:
        if attempts>=MAX_SAMPLES:
            break
        meta=clip.metadata or {}
        source=source_colors.get(clip.source_storage_key) or {}
        transform=meta.get("_transform") or {}
        if (clip.track_kind!="video" or meta.get("_asset_kind")=="image"
            or meta.get("reference_color_grade","natural")!="natural"
            or clip.playback_rate!=1 or clip.duration!=clip.source_duration
            or clip.duration<.6*tps or clip.transition_in or clip.transition_out
            or transform.get("keyframes") or abs(float(transform.get("scale",1))-1)>.0001
            or any(abs(float(transform.get(k,0)))>.0001 for k in ("position_x","position_y","rotation_deg"))
            or float(transform.get("opacity",1))!=1 or source.get("rotation_degrees") not in (None,0)):
            continue
        if not source.get("width") or not source.get("height"):
            continue
        if abs((source["width"]/source["height"])/(plan.width/plan.height)-1)>.005:
            continue
        normalize=""
        if delivery_color_mismatches(source,{"output_transfer":transfer}):
            if transfer!="bt709":
                continue
            normalize=sdr_analysis_filter(source)
            if not normalize:
                continue
        midpoint=clip.timeline_start+clip.duration//2
        if any(c is not clip and c.timeline_start<=midpoint<c.timeline_start+c.duration for c in visuals):
            continue
        if any(c.start-50<=midpoint<=c.start+c.duration+50 for c in plan.captions):
            continue
        attempts+=1
        source_time=(clip.source_start+midpoint-clip.timeline_start)/tps
        output_time=midpoint/tps
        try:
            before=color_stats(decode_frame(source_paths[clip.source_storage_key],max(0,source_time-.04),transfer,normalize),preview)
            after=color_stats(decode_frame(source_paths[clip.source_storage_key],source_time+.04,transfer,normalize),preview)
            actual=color_stats(decode_frame(output,output_time,transfer),preview)
            result=compare_stats(before,after,actual)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            result=None
        if result is not None:
            rows.append({"clip_id":clip.clip_id,"time_sec":round(output_time,3),**result})
    return {"status":"warning" if any(r["warning"] for r in rows) else "sampled" if rows else "not_evaluated",
            "sample_count":len(rows),"attempted_count":attempts,"samples":rows,
            "scope":"eligible neutral full-frame samples only"}

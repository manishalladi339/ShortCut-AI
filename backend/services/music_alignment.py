"""Align selected music to existing cuts without altering the video timeline.

Only actual measured audio onsets are scored. No extrapolated beat timestamps,
generated music, or source rights assumptions. An explicitly selected track is
required; a weak or unsupported rhythm leaves its original offset unchanged.
"""
from __future__ import annotations

import asyncio
import math
import subprocess
from bisect import bisect_left
from pathlib import Path
from tempfile import TemporaryDirectory

from core.config import settings
from services.beat_detection import estimate_beat_grid
from services.rhythm_detection import detect_rhythm_events
from services.storage import materialize

MAX_SCAN_SEC=125
MAX_SHIFT_SEC=1.0
TOLERANCE_SEC=.075


def optimize_music_start(cuts, onsets, *, start, duration, available):
    base={"status":"insufficient_rhythm_evidence","original_start_sec":start,
          "selected_start_sec":start,"matched_cuts":0,"total_cuts":0}
    if not all(math.isfinite(v) for v in (start,duration,available)) or start<0 or duration<=0 or start+duration>available+.001:
        return start,base
    cuts=sorted(set(float(c) for c in cuts if math.isfinite(c) and .1<c<duration-.1))
    onsets=sorted(set(float(t) for t in onsets if math.isfinite(t) and 0<=t<=available))
    base["total_cuts"]=len(cuts)
    if len(cuts)<2 or len(onsets)<4 or not estimate_beat_grid(onsets):
        return start,base
    lo=max(0.,start-MAX_SHIFT_SEC)
    hi=min(available-duration,start+MAX_SHIFT_SEC)
    if hi<lo:
        return start,base
    # Every candidate places one measured onset at an actual cut.
    offsets={start}
    for cut in cuts:
        a=bisect_left(onsets,lo+cut)
        b=bisect_left(onsets,hi+cut+1e-9)
        offsets.update(round(t-cut,6) for t in onsets[a:b] if lo<=t-cut<=hi)
    def score(offset):
        errors=[]
        for cut in cuts:
            t=offset+cut
            i=bisect_left(onsets,t)
            error=min((abs(onsets[j]-t) for j in (i-1,i) if 0<=j<len(onsets)),default=10.)
            errors.append(error)
        matched=sum(e<=TOLERANCE_SEC for e in errors)
        return matched,sum(min(e,.25) for e in errors)/len(errors)
    original_matches,original_error=score(start)
    chosen=min(offsets,key=lambda x:(-score(x)[0],score(x)[1],abs(x-start),x))
    matches,error=score(chosen)
    if matches<max(2,math.ceil(.6*len(cuts))):
        base.update(status="weak_cut_alignment",matched_cuts=original_matches)
        return start,base
    if matches==original_matches and original_error-error<.015:
        chosen=start
        matches,error=original_matches,original_error
    return chosen,{"status":"measured_onset_alignment","original_start_sec":start,
                   "selected_start_sec":chosen,"matched_cuts":matches,"total_cuts":len(cuts),
                   "original_matched_cuts":original_matches,"mean_capped_error_sec":round(error,4),
                   "tolerance_sec":TOLERANCE_SEC,"source":"measured_energy_onsets"}


def scan_onsets(asset, start, duration):
    if not asset.get("storage_key") or duration+2*MAX_SHIFT_SEC>MAX_SCAN_SEC:
        return []
    lo=max(0.,start-MAX_SHIFT_SEC)
    scan=min(float(asset.get("duration_sec") or 0)-lo,duration+2*MAX_SHIFT_SEC)
    if scan<=0:
        return []
    try:
        with materialize(asset["storage_key"],suffix=Path(asset["storage_key"]).suffix) as source:
            with TemporaryDirectory(prefix="shortcut-music-") as folder:
                wav=Path(folder)/"music.wav"
                result=subprocess.run([settings.FFMPEG_PATH,"-v","error","-ss",str(lo),"-i",str(source),
                    "-t",str(scan),"-vn","-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)],
                    capture_output=True,timeout=45)
                if result.returncode:
                    return []
                return [lo+float(e["time"]) for e in detect_rhythm_events(wav)]
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
        return []


async def align_music(asset,operations,*,start_tick,duration_ticks,ticks_per_second,onsets=None):
    start=start_tick/ticks_per_second
    duration=duration_ticks/ticks_per_second
    if onsets is None:
        onsets=await asyncio.to_thread(scan_onsets,asset,start,duration)
    cuts=[op["payload"]["timeline_start"]/ticks_per_second for op in operations
          if op["operation"]=="add_clip"]
    chosen,report=optimize_music_start(cuts,onsets,start=start,duration=duration,
                                       available=float(asset.get("duration_sec") or 0))
    tick=round(chosen*ticks_per_second)
    if tick+duration_ticks>round(float(asset.get("duration_sec") or 0)*ticks_per_second):
        return start_tick,{**report,"status":"source_range_unavailable","selected_start_sec":start}
    return tick,report

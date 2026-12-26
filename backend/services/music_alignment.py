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
    if not cuts or len(onsets)<4 or not estimate_beat_grid(onsets):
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
        matched=count_distinct_onset_matches([offset+cut for cut in cuts],onsets,TOLERANCE_SEC)
        return matched,sum(min(e,.25) for e in errors)/len(errors)
    original_matches,original_error=score(start)
    chosen=min(offsets,key=lambda x:(-score(x)[0],score(x)[1],abs(x-start),x))
    matches,error=score(chosen)
    if matches<max(min(2,len(cuts)),math.ceil(.6*len(cuts))):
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


async def align_music(asset,operations,*,start_tick,duration_ticks,ticks_per_second,onsets=None,retime_visuals=False):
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
    if retime_visuals:
        retime=retime_visual_cuts(operations,onsets,music_start_tick=tick,
                                 duration_ticks=duration_ticks,ticks_per_second=ticks_per_second)
        report["visual_retiming"]=retime
        if retime["status"]=="retimed_visual_cuts":
            measured=sorted(set(float(t) for t in onsets if math.isfinite(t)))
            cuts=[op["payload"]["timeline_start"]/ticks_per_second for op in operations
                  if op["operation"]=="add_clip" and op["payload"]["timeline_start"]>0]
            errors=[]
            for cut in cuts:
                pos=tick/ticks_per_second+cut
                i=bisect_left(measured,pos)
                errors.append(min((abs(measured[j]-pos) for j in (i-1,i) if 0<=j<len(measured)),default=10.))
            report.update(status="measured_onset_alignment",matched_cuts=count_distinct_onset_matches(
                              [tick/ticks_per_second+cut for cut in cuts],measured,TOLERANCE_SEC),
                          total_cuts=len(cuts),tolerance_sec=TOLERANCE_SEC,
                          mean_capped_error_sec=round(sum(min(e,.25) for e in errors)/max(1,len(errors)),4))
    return tick,report


def retime_visual_cuts(operations, onsets, *, music_start_tick, duration_ticks, ticks_per_second):
    """Optimize cut locations without changing source ranges or total duration.

    Only a contiguous, purely visual montage is eligible. The caller must
    separately require explicit consent and muted source audio. Limit every
    clip to a 5% speed change and every cut to 150 ms displacement. Dynamic
    programming chooses a globally feasible path across real onset ticks.
    """
    base={"status":"ineligible_visual_timeline","retimed_cuts":0}
    if not operations or any(o.get("operation")!="add_clip" for o in operations):
        return base
    clips=sorted((o["payload"] for o in operations),key=lambda c:c["timeline_start"])
    if not 2<=len(clips)<=80 or not math.isfinite(ticks_per_second) or ticks_per_second<=0:
        return base
    if any((c.get("metadata") or {}).get("source_kind")!="visual"
           or (c.get("metadata") or {}).get("preserve_all_source")
           or (c.get("metadata") or {}).get("required_visual_action")
           or c.get("transition_in") or c.get("transition_out")
           or c.get("playback_rate",1)!=1 or c.get("source_duration")!=c.get("duration")
           for c in clips):
        return base
    original=[0]+[c["timeline_start"]+c["duration"] for c in clips]
    if (original[-1]!=duration_ticks or any(c["timeline_start"]!=original[i]
          or c["duration"]<=0 for i,c in enumerate(clips))):
        return base
    times=sorted(set(float(t) for t in onsets if math.isfinite(t) and t>=0))
    if len(times)<4 or not estimate_beat_grid(times):
        return {"status":"insufficient_rhythm_evidence","retimed_cuts":0}
    beats=sorted(set(round(t*ticks_per_second)-music_start_tick for t in times))
    beats=[t for t in beats if 0<t<duration_ticks]
    cap=max(1,round(.15*ticks_per_second))
    tolerance=max(1,round(.025*ticks_per_second))
    def matched(t):
        i=bisect_left(beats,t)
        return any(abs(beats[j]-t)<=tolerance for j in (i-1,i) if 0<=j<len(beats))
    def boundary_options(t):
        a=bisect_left(beats,t-cap)
        b=bisect_left(beats,t+cap+1)
        return sorted(set([t]+sorted(beats[a:b],key=lambda v:(abs(v-t),v))[:8]))
    # Score first by matched internal cuts, then by total absolute displacement.
    # A bounded no-change path always exists for an eligible timeline.
    states={0:(0,0,[0])}
    for i,clip in enumerate(clips):
        terminal=i==len(clips)-1
        choices=[duration_ticks] if terminal else boundary_options(original[i+1])
        next_states={}
        for boundary in choices:
            candidates=[]
            for prev,(hits,cost,path) in states.items():
                duration=boundary-prev
                if duration<=0 or not .95<=clip["source_duration"]/duration<=1.05:
                    continue
                candidates.append((hits+(0 if terminal else int(matched(boundary))),
                                   cost+abs(boundary-original[i+1]),path+[boundary]))
            if candidates:
                next_states[boundary]=min(candidates,key=lambda row:(-row[0],row[1],row[2]))
        if not next_states:
            return base
        states=next_states
    hits,cost,path=states[duration_ticks]
    before=sum(matched(t) for t in original[1:-1])
    report={"status":"unchanged","retimed_cuts":0,"original_matched_cuts":before,
            "matched_cuts":before,"total_cuts":len(clips)-1,"tolerance_sec":.025}
    if hits<=before:
        return report
    for i,clip in enumerate(clips):
        start,end=path[i:i+2]
        duration=end-start
        if start!=clip["timeline_start"] or duration!=clip["duration"]:
            clip.setdefault("metadata",{})["music_retime_original_duration"]=clip["duration"]
            clip["metadata"]["music_retime_original_start"]=clip["timeline_start"]
            clip["timeline_start"]=start
            clip["duration"]=duration
            clip["playback_rate"]=clip["source_duration"]/duration
    return {**report,"status":"retimed_visual_cuts","matched_cuts":hits,
            "retimed_cuts":sum(a!=b for a,b in zip(original[1:-1],path[1:-1])),
            "max_cut_shift_sec":round(max(abs(a-b) for a,b in zip(original,path))/ticks_per_second,6)}


def count_distinct_onset_matches(cuts,onsets,tolerance):
    """Maximal chronological one-to-one matching of measured onset windows.

    Greedily consuming the earliest eligible onset is optimal for ordered
    equal-width time windows. A single transient cannot certify two cuts.
    """
    points=sorted(set(onsets))
    cursor=0
    matches=0
    for cut in sorted(set(cuts)):
        while cursor<len(points) and points[cursor]<cut-tolerance:
            cursor+=1
        if cursor<len(points) and points[cursor]<=cut+tolerance:
            matches+=1
            cursor+=1
    return matches

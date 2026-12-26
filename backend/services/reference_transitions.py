"""Measure simple boundary fades from authorized reference videos.

No scene pixels are retained or reused. A dark frame alone is not a fade:
require a near-black starting point, monotonic luma ramp, stable endpoint,
and matching spatial texture through the ramp. Other effects remain unknown.
"""
from __future__ import annotations

import asyncio
import math
import subprocess
from pathlib import Path

import numpy as np
from core.config import settings
from db.mongo import get_db
from services.storage import materialize
from services.transition_planning import bounded_fade_ticks

FPS=12
SCAN_SEC=2.0
W,H=64,36


def measure_fade(frames, fps=FPS):
    if len(frames)<9 or fps<=0:
        return None
    values=np.asarray(frames,dtype=np.float64)
    means=values.reshape(len(values),-1).mean(axis=1)
    endpoint=float(np.median(means[-3:]))
    if endpoint<45 or means[0]>min(18,endpoint*.15):
        return None
    if max(abs(means[-3:]-endpoint))>endpoint*.08:
        return None
    hits=np.where(means>=endpoint*.92)[0]
    if not len(hits):
        return None
    end=int(hits[0])
    duration=end/fps
    if not .25<=duration<=1.5 or end+2>=len(means):
        return None
    ramp=means[:end+1]
    if np.any(np.diff(ramp)<-endpoint*.045):
        return None
    if max(abs(means[end:]-endpoint))>endpoint*.12:
        return None
    target=values[end].ravel()
    target=target-target.mean()
    if np.std(target)<8:
        return None
    checked=0
    for i in range(1,end):
        if .25*endpoint<=means[i]<=.85*endpoint:
            current=values[i].ravel()
            current=current-current.mean()
            if np.std(current)<3 or np.corrcoef(current,target)[0,1]<.94:
                return None
            checked+=1
    if checked<2:
        return None
    return round(duration,3)


def decode_boundary(source,start,span):
    cmd=[settings.FFMPEG_PATH,"-v","error","-ss",str(start),"-i",str(source),"-t",str(span),
         "-an","-sn","-vf",f"fps={FPS},scale={W}:{H},format=gray",
         "-frames:v",str(math.ceil(span*FPS)),"-f","rawvideo","pipe:1"]
    out=subprocess.run(cmd,capture_output=True,timeout=25)
    if out.returncode or len(out.stdout)%(W*H):
        return []
    return np.frombuffer(out.stdout,dtype=np.uint8).reshape(-1,H,W)


def analyze_reference_boundaries(asset):
    duration=float(asset.get("duration_sec") or 0)
    if duration<4 or not asset.get("storage_key"):
        return {}
    try:
        with materialize(asset["storage_key"],suffix=Path(asset["storage_key"]).suffix) as source:
            opening=decode_boundary(source,0,SCAN_SEC)
            closing=decode_boundary(source,duration-SCAN_SEC,SCAN_SEC)
        return {"opening_fade_sec":measure_fade(opening),
                "closing_fade_sec":measure_fade(closing[::-1])}
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
        return {}


async def load_reference_boundaries(user_id, asset_ids):
    profiles=[]
    for asset_id in asset_ids:
        row=await get_db().assets.find_one({"id":asset_id,"user_id":user_id,
            "purpose":"reference","processing_status":"ready"},{"_id":0})
        if not row:
            return {}
        profiles.append(await asyncio.to_thread(analyze_reference_boundaries,row))
    result={}
    for name in ("opening_fade_sec","closing_fade_sec"):
        values=[p.get(name) for p in profiles]
        if values and all(v is not None for v in values) and max(values)-min(values)<=.25:
            result[name]=round(sum(values)/len(values),3)
    return result


def apply_boundary_fades(operations,profile,ticks_per_second):
    clips=sorted((op["payload"] for op in operations if op["operation"]=="add_clip"),
                 key=lambda c:c["timeline_start"])
    if not clips:
        return
    overlays=[op["payload"] for op in operations if op["operation"]=="add_broll_overlay"]
    for clip,side,key in ((clips[0],"in","opening_fade_sec"),(clips[-1],"out","closing_fade_sec")):
        if profile.get(key) is None or clip.get("transition_"+side):
            continue
        ticks,_=bounded_fade_ticks(clip_duration_ticks=clip["duration"],ticks_per_second=ticks_per_second,
                                  requested_fade_sec=min(1.5,float(profile[key])),clip_fraction_cap=.15)
        start=clip["timeline_start"] if side=="in" else clip["timeline_start"]+clip["duration"]-ticks
        end=start+ticks
        if any(o["timeline_start"]<end and o["timeline_start"]+o["duration"]>start for o in overlays):
            # Overlay footage could hide a primary boundary fade completely.
            # Keep the original B-roll rather than silently fading or moving it.
            continue
        if ticks:
            clip["transition_"+side]={"kind":"fade","duration":ticks}
            clip.setdefault("metadata",{})["reference_visual_only_fade_"+side]=True
            clip["metadata"]["reference_fade_"+side+"_sec"]=round(ticks/ticks_per_second,3)

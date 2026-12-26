"""Measure simple boundary fades from authorized reference videos.

No scene pixels are retained or reused. A dark frame alone is not a fade:
require a near-black starting point, monotonic luma ramp, stable endpoint,
and matching spatial texture through the ramp. Other effects remain unknown.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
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
         "-an","-sn","-filter_threads","1","-vf",f"fps={FPS},scale={W}:{H},format=gray",
         "-frames:v",str(math.ceil(span*FPS)),"-c:v","rawvideo","-threads:v","1","-f","rawvideo","pipe:1"]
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
            try:
                complete=decode_boundary(source,0,duration)
                dips=measure_internal_dips(complete,duration)
            except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
                dips=[]
        return {"opening_fade_sec":measure_fade(opening),
                "closing_fade_sec":measure_fade(closing[::-1]),"internal_dips":dips}
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
        return {}


async def load_reference_boundaries(user_id, asset_ids):
    if not 1<=len(asset_ids)<=3 or len(set(asset_ids))!=len(asset_ids):
        return {}
    from services.video_color import source_color_error
    db=get_db()
    rows=[]
    for asset_id in asset_ids:
        selector={"id":asset_id,"user_id":user_id,"purpose":"reference","processing_status":"ready"}
        row=await db.assets.find_one(selector,{"_id":0})
        if not row or source_color_error("video",row.get("media_metadata")):
            return {}
        rows.append((selector,row))
    profiles=[]
    for selector,row in rows:
        key=hashlib.sha256(json.dumps([2,row.get("id"),row.get("storage_key"),
            row.get("size_bytes"),row.get("duration_sec")],default=str).encode()).hexdigest()
        cache=row.get("reference_transition_cache") or {}
        if cache.get("key")==key and isinstance(cache.get("profile"),dict):
            profile=cache["profile"]
        else:
            profile=await asyncio.to_thread(analyze_reference_boundaries,row)
            if profile:
                saved=await db.assets.update_one(selector,{"$set":{"reference_transition_cache":{"key":key,"profile":profile}}})
                if not saved.matched_count:
                    return {}
        profiles.append(profile)
    result={}
    for name in ("opening_fade_sec","closing_fade_sec"):
        values=[p.get(name) for p in profiles]
        if values and all(v is not None for v in values) and max(values)-min(values)<=.25:
            result[name]=round(sum(values)/len(values),3)
    # Multiple references must agree on the relative locations and durations.
    groups=[p.get("internal_dips") or [] for p in profiles]
    if groups and groups[0] and all(len(g)==len(groups[0]) for g in groups):
        combined=[]
        for rows in zip(*groups):
            if (max(r["position"] for r in rows)-min(r["position"] for r in rows)<=.08
                and max(r["out_sec"] for r in rows)-min(r["out_sec"] for r in rows)<=.25
                and max(r["in_sec"] for r in rows)-min(r["in_sec"] for r in rows)<=.25):
                combined.append({k:round(sum(r[k] for r in rows)/len(rows),3)
                                 for k in ("position","out_sec","in_sec")})
        if combined:
            result["internal_dips"]=combined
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

    apply_internal_dips(clips,overlays,profile.get("internal_dips") or [],ticks_per_second)


def measure_internal_dips(frames,duration,fps=FPS):
    """Find up to two measured fade-to-black / fade-from-black cut patterns.

    A black frame alone or hard cut to black does not qualify. Both sides
    must independently match the existing texture/ramp test.
    """
    if not 4<=duration<=90 or fps<=0 or len(frames)<4*fps or len(frames)>math.ceil(90*fps)+1:
        return []
    frames=np.asarray(frames,dtype=np.float64)
    means=frames.reshape(len(frames),-1).mean(axis=1)
    dark=np.where(means<=18)[0]
    runs=[]
    for i in dark:
        if runs and i==runs[-1][-1]+1:
            runs[-1].append(int(i))
        else:
            runs.append([int(i)])
    result=[]
    window=round(2*fps)
    for run in runs:
        a,b=run[0],run[-1]
        if a<window-1 or b+window>len(frames) or len(run)>max(1,round(.35*fps)):
            continue
        before=measure_fade(frames[a-window+1:a+1][::-1],fps)
        after=measure_fade(frames[b:b+window],fps)
        if before is None or after is None:
            continue
        center=(a+b)/(2*fps)
        if result and center-result[-1]["position"]*duration<3:
            continue
        result.append({"position":round(center/duration,4),"out_sec":before,"in_sec":after})
        if len(result)==2:
            break
    return result


def apply_internal_dips(clips,overlays,dips,tps):
    """Adapt measured fade pairs to safe existing contiguous cut boundaries."""
    if len(clips)<2:
        return
    total=clips[-1]["timeline_start"]+clips[-1]["duration"]
    used=set()
    for dip in dips[:2]:
        position=float(dip["position"])
        if not .05<=position<=.95:
            continue
        target=position*total
        candidates=[]
        for i,(left,right) in enumerate(zip(clips,clips[1:])):
            cut=right["timeline_start"]
            if i in used or left["timeline_start"]+left["duration"]!=cut or left.get("transition_out") or right.get("transition_in"):
                continue
            if abs(cut-target)>min(.1*total,1.5*tps):
                continue
            before,_=bounded_fade_ticks(clip_duration_ticks=left["duration"],ticks_per_second=tps,
                     requested_fade_sec=min(1.5,float(dip["out_sec"])),clip_fraction_cap=.15)
            after,_=bounded_fade_ticks(clip_duration_ticks=right["duration"],ticks_per_second=tps,
                     requested_fade_sec=min(1.5,float(dip["in_sec"])),clip_fraction_cap=.15)
            if min(before,after)<round(.15*tps):
                continue
            if any(o["timeline_start"]<cut+after and o["timeline_start"]+o["duration"]>cut-before for o in overlays):
                continue
            candidates.append((abs(cut-target),i,before,after))
        if not candidates:
            continue
        _,i,before,after=min(candidates)
        used.add(i)
        for clip,side,ticks in ((clips[i],"out",before),(clips[i+1],"in",after)):
            clip["transition_"+side]={"kind":"fade","duration":ticks}
            metadata=clip.setdefault("metadata",{})
            metadata["reference_visual_only_fade_"+side]=True
            metadata["reference_fade_"+side+"_sec"]=round(ticks/tps,3)
            metadata["reference_internal_dip_"+side]=True

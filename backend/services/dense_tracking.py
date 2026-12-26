"""Local, evidence-gated single-subject tracking for reframing.

Use optical flow between decoded frames, checked against existing visual
anchors. This is not identity recognition. Lost tracks, occlusion, abrupt
motion, scene boundaries, unsafe crop geometry and uncompressible paths
return no crop rather than risking a bad reframe.
"""
from __future__ import annotations

import asyncio
import math
import subprocess
from pathlib import Path

import numpy as np

from core.config import settings
from services.reframing import _choose_subject
from services.storage import materialize

FPS=8
MAX_SECONDS=20
MAX_DIMENSION=480
MAX_KEYFRAMES=8


def _box_values(box):
    result=np.array([float(box[k]) for k in ("x","y","width","height")],dtype=float)
    x,y,w,h=result
    if not np.isfinite(result).all() or min(w,h)<=0 or min(x,y)<0 or x+w>1.00001 or y+h>1.00001:
        raise ValueError("Invalid tracking anchor")
    return result


def _iou(a,b):
    x=max(a[0],b[0]);y=max(a[1],b[1])
    w=max(0.,min(a[0]+a[2],b[0]+b[2])-x)
    h=max(0.,min(a[1]+a[3],b[1]+b[3])-y)
    intersection=w*h
    return intersection/max(1e-12,a[2]*a[3]+b[2]*b[3]-intersection)


def _step(previous,current,box):
    import cv2
    height,width=previous.shape
    x,y,w,h=box*np.array([width,height,width,height])
    if min(w,h)<18:
        return None
    # Track texture inside the measured subject, not the surrounding scene.
    mask=np.zeros_like(previous,dtype=np.uint8)
    left=max(0,round(x+.08*w));right=min(width,round(x+.92*w))
    top=max(0,round(y+.08*h));bottom=min(height,round(y+.92*h))
    mask[top:bottom,left:right]=255
    points=cv2.goodFeaturesToTrack(previous,maxCorners=80,qualityLevel=.015,minDistance=4,
                                  mask=mask,blockSize=5)
    if points is None or len(points)<8:
        return None
    next_points,status,_=cv2.calcOpticalFlowPyrLK(previous,current,points,None,
        winSize=(21,21),maxLevel=3)
    if next_points is None or status is None:
        return None
    back,back_status,_=cv2.calcOpticalFlowPyrLK(current,previous,next_points,None,
        winSize=(21,21),maxLevel=3)
    if back is None or back_status is None:
        return None
    old=points.reshape(-1,2);new=next_points.reshape(-1,2)
    delta=np.linalg.norm(back.reshape(-1,2)-old,axis=1)
    good=(status.reshape(-1)==1)&(back_status.reshape(-1)==1)&(delta<=1.5)
    good &= np.isfinite(new).all(axis=1)
    if int(good.sum())<8 or good.mean()<.5:
        return None
    matrix,inliers=cv2.estimateAffinePartial2D(old[good],new[good],method=cv2.RANSAC,
        ransacReprojThreshold=2.,maxIters=1000,confidence=.98)
    if matrix is None or inliers is None or inliers.mean()<.70 or not np.isfinite(matrix).all():
        return None
    scale=math.hypot(float(matrix[0,0]),float(matrix[1,0]))
    if not .88<=scale<=1.14:
        return None
    if abs(math.atan2(matrix[1,0],matrix[0,0]))>.14:
        return None
    # Require inliers to span the subject, not one tiny background corner.
    selected=old[good][inliers.reshape(-1)==1]
    if len(selected)<6 or np.ptp(selected[:,0])<.18*w or np.ptp(selected[:,1])<.18*h:
        return None
    center=matrix@np.array([x+w/2,y+h/2,1.])
    nw,nh=w*scale,h*scale
    if np.linalg.norm(center-np.array([x+w/2,y+h/2]))>max(width,height)*.13:
        return None
    output=np.array([(center[0]-nw/2)/width,(center[1]-nh/2)/height,nw/width,nh/height])
    if min(output[:2])<0 or output[0]+output[2]>1 or output[1]+output[3]>1:
        return None
    return output


def track_boxes(frames,anchors):
    """Propagate both ways from a real anchor and cross-check other anchors."""
    if len(frames)<3 or not anchors:
        return None
    if any(not 0<=i<len(frames) for i in anchors):
        return None
    known={i:_box_values(box) for i,box in anchors.items()}
    seed=min(known,key=lambda i:abs(i-(len(frames)-1)/2))
    tracked={seed:known[seed]}
    for direction in (-1,1):
        i=seed
        while 0<=i+direction<len(frames):
            j=i+direction
            estimate=_step(frames[i],frames[j],tracked[i])
            if estimate is None:
                return None
            if j in known:
                if _iou(estimate,known[j])<.55:
                    return None
                estimate=known[j]
            tracked[j]=estimate
            i=j
    # A complete trajectory must contain every decoded frame.
    return [tracked[i] for i in range(len(frames))]


def safe_crop_path(boxes, times, *, source_width,source_height,target_width,target_height,duration):
    if len(boxes)!=len(times) or len(boxes)<3 or duration<=0:
        return None
    contain=min(target_width/source_width,target_height/source_height)
    bw,bh=source_width*contain,source_height*contain
    scale=max(target_width/bw,target_height/bh)
    if scale>10:
        return None
    fw,fh=bw*scale,bh*scale
    positions=[]
    for box in boxes:
        x,y,w,h=box
        if w*fw>.94*target_width or h*fh>.96*target_height:
            return None
        min_left=max(target_width-fw,-x*fw)
        max_left=min(0.,target_width-(x+w)*fw)
        min_top=max(target_height-fh,-y*fh)
        max_top=min(0.,target_height-(y+h)*fh)
        if min_left>max_left or min_top>max_top:
            return None
        left=max(min_left,min(max_left,target_width/2-(x+w/2)*fw))
        top=max(min_top,min(max_top,target_height*.46-(y+h/2)*fh))
        positions.append([left-(target_width-fw)/2,top-(target_height-fh)/2])
    times=list(times)
    boxes=list(boxes)
    if times[0]>0:
        times.insert(0,0.);positions.insert(0,positions[0]);boxes.insert(0,boxes[0])
    if times[-1]<duration:
        times.append(duration);positions.append(positions[-1]);boxes.append(boxes[-1])
    if any(b<=a for a,b in zip(times,times[1:])):
        return None
    # Adaptive path simplification with a bounded interpolation error.
    pos=np.asarray(positions)
    indexes={0,len(times)-1}
    tolerance=max(2.,min(target_width,target_height)*.012)
    while True:
        worst=(0.,None)
        ordered=sorted(indexes)
        for a,b in zip(ordered,ordered[1:]):
            for i in range(a+1,b):
                alpha=(times[i]-times[a])/(times[b]-times[a])
                estimate=pos[a]+alpha*(pos[b]-pos[a])
                error=float(np.linalg.norm(pos[i]-estimate))
                if error>worst[0]:
                    worst=(error,i)
        if worst[0]<=tolerance:
            break
        if len(indexes)>=MAX_KEYFRAMES:
            return None
        indexes.add(worst[1])
    ordered=sorted(indexes)
    # Verify that interpolating the simplified path never clips any measured
    # box, even between the selected keyframes.
    for a,b in zip(ordered,ordered[1:]):
        for i in range(a,b+1):
            alpha=(times[i]-times[a])/(times[b]-times[a])
            estimate=pos[a]+alpha*(pos[b]-pos[a])
            left=(target_width-fw)/2+estimate[0];top=(target_height-fh)/2+estimate[1]
            x,y,w,h=boxes[i]
            if (left+x*fw<-.5 or top+y*fh<-.5 or
                left+(x+w)*fw>target_width+.5 or top+(y+h)*fh>target_height+.5):
                return None
    keys=[{"at":round(times[i]/duration,8),"scale":round(scale,6),
           "position_x":round(float(pos[i,0]),3),"position_y":round(float(pos[i,1]),3),
           "easing":"linear"} for i in ordered]
    if len({k["at"] for k in keys})!=len(keys):
        return None
    return {"scale":keys[0]["scale"],"position_x":keys[0]["position_x"],
            "position_y":keys[0]["position_y"],"rotation_deg":0.,"opacity":1.,
            "keyframes":keys}


def _decode(source,start,duration,width,height):
    ratio=min(1.,MAX_DIMENSION/max(width,height))
    w=max(2,round(width*ratio/2)*2);h=max(2,round(height*ratio/2)*2)
    cap=math.ceil(duration*FPS)+1
    command=[settings.FFMPEG_PATH,"-v","error","-ss",str(start),"-i",str(source),"-t",str(duration),
             "-an","-sn","-vf",f"fps={FPS},scale={w}:{h},format=gray",
             "-frames:v",str(cap),"-f","rawvideo","pipe:1"]
    result=subprocess.run(command,capture_output=True,timeout=min(60,settings.MEDIA_INTELLIGENCE_TIMEOUT_SEC))
    if result.returncode or len(result.stdout)%(w*h):
        return None
    frames=np.frombuffer(result.stdout,dtype=np.uint8).reshape(-1,h,w)
    if len(frames)<3 or abs(len(frames)/FPS-duration)>.4:
        return None
    return frames


def dense_reframe(record,asset,start,end,target_width,target_height):
    duration=end-start
    if not .5<=duration<=MAX_SECONDS or not asset.get("storage_key"):
        return None
    width,height=asset.get("width"),asset.get("height")
    if not width or not height:
        return None
    if any(start+.001<float(scene.get("start") or 0)<end-.001 for scene in record.get("scenes") or []):
        return None
    observations=[]
    for obs in record.get("visual_observations") or []:
        try:
            time=float(obs["time"])
            if not start<=time<end:
                continue
            chosen=_choose_subject(obs)
            if not chosen or chosen[1]!="single_visible_subject" or chosen[2]<.70:
                return None
            observations.append((time,chosen[0]["box"],chosen[2]))
        except (ValueError,TypeError,KeyError):
            return None
    if not observations:
        return None
    try:
        import cv2
        # Cap OpenCV parallelism in the small local-beta process.
        cv2.setNumThreads(1)
        with materialize(asset["storage_key"],suffix=Path(asset["storage_key"]).suffix) as path:
            from services.media_probe import probe
            source=probe(path)
            if source.get("rotation_degrees") not in (None,0,0.):
                return None
            frames=_decode(path,start,duration,width,height)
        if frames is None:
            return None
        anchors={}
        for time,box,confidence in observations:
            index=min(len(frames)-1,max(0,round((time-start)*FPS)))
            if index in anchors and _iou(_box_values(anchors[index]),_box_values(box))<.7:
                return None
            anchors[index]=box
        boxes=track_boxes(frames,anchors)
        if boxes is None:
            return None
        times=[min(duration,i/FPS) for i in range(len(boxes))]
        transform=safe_crop_path(boxes,times,source_width=width,source_height=height,
            target_width=target_width,target_height=target_height,duration=duration)
        if not transform:
            return None
        return {"transform":transform,"strategy":"dense_optical_flow_subject",
                "confidence":min(x[2] for x in observations),"observation_index":None,
                "observation_time":observations[0][0],"identity_claimed":False,
                "tracking_frame_count":len(boxes),"tracking_fps":FPS}
    except Exception:
        return None


async def refine_subject_reframe(record,asset,start,end,target_width,target_height):
    """Run CPU tracking off the request event loop; safe fallback stays bounded."""
    from services.reframing import build_reframe_suggestion
    try:
        dense=await asyncio.to_thread(dense_reframe,record,asset,start,end,target_width,target_height)
    except Exception:
        dense=None
    if dense:
        return dense
    fallback=build_reframe_suggestion(record=record,start=start,end=end,
        source_width=asset.get("width"),source_height=asset.get("height"),
        target_width=target_width,target_height=target_height)
    # If a real moving shot could not be tracked, avoid a one-anchor crop.
    if asset.get("storage_key") and end-start>2 and fallback and len(fallback["transform"].get("keyframes") or [])<2:
        return None
    return fallback

"""Representative-frame extraction for scene-aware visual intelligence."""
from __future__ import annotations

import subprocess
import math
from pathlib import Path

from core.config import settings
from services.media_probe import probe
from services.video_color import sdr_analysis_filter


class FrameSamplingError(RuntimeError):
    pass


def _run(command: list[str]) -> None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.MEDIA_INTELLIGENCE_TIMEOUT_SEC,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise FrameSamplingError(str(exc)) from exc
    if completed.returncode != 0:
        raise FrameSamplingError((completed.stderr or "frame extraction failed")[-3000:])


def representative_times(
    scenes: list[dict],
    *,
    duration_sec: float | None,
    max_frames: int,
) -> list[float]:
    if max_frames <= 0:
        return []
    duration = float(duration_sec or 0)
    if not math.isfinite(duration) or duration < 0:
        return []
    intervals = []
    for scene in scenes:
        try:
            start = float(scene.get("start") or 0)
            end = float(scene["end"]) if scene.get("end") is not None else start+.5
        except (TypeError, ValueError):
            continue
        if not math.isfinite(start) or not math.isfinite(end):
            continue
        start = max(0., start)
        if duration > 0:
            end = min(duration, end)
        if end > start:
            intervals.append((start,end))
    intervals = sorted(set(intervals))
    if not intervals:
        if duration <= 0:
            return []
        intervals = [(0., duration)]
    # Fill uncovered spans so an incomplete scene detector cannot discard
    # the beginning, end or a silent action between reported scenes.
    complete = []
    cursor = 0.
    for start,end in intervals:
        if start > cursor:
            complete.append((cursor,start))
        if end > max(cursor,start):
            complete.append((max(cursor,start),end))
        cursor = max(cursor,end)
    if duration > cursor:
        complete.append((cursor,duration))
    intervals = complete
    if len(intervals) > max_frames:
        midpoints = [(a+b)/2 for a,b in intervals]
        if max_frames == 1:
            center = (midpoints[0]+midpoints[-1])/2
            times = [min(midpoints,key=lambda t:abs(t-center))]
        else:
            # Cover source time, rather than evenly counting scene cuts.
            chosen = {0, len(midpoints)-1}
            for i in range(1,max_frames-1):
                target = midpoints[0]+i*(midpoints[-1]-midpoints[0])/(max_frames-1)
                index = min((j for j in range(len(midpoints)) if j not in chosen),
                            key=lambda j:(abs(midpoints[j]-target),j))
                chosen.add(index)
            times = [midpoints[i] for i in sorted(chosen)]
    else:
        # Spend spare frames inside long scenes; avoid sampling only a single
        # midpoint of a continuous cooking/demo action. Never exceed budget.
        counts = [1]*len(intervals)
        while sum(counts)<max_frames:
            index = max(range(len(intervals)),key=lambda i:(intervals[i][1]-intervals[i][0])/counts[i])
            start,end=intervals[index]
            if (end-start)/counts[index]<=2.0:
                break
            counts[index]+=1
        times = [start+(i+.5)*(end-start)/count
                 for (start,end),count in zip(intervals,counts) for i in range(count)]
    limit = max(0., duration-.05) if duration else None
    return sorted({round(max(0.,min(t,limit) if limit is not None else t),3) for t in times})


def extract_frames(
    source: Path,
    destination_dir: Path,
    *,
    scenes: list[dict],
    duration_sec: float | None,
    max_frames: int,
) -> list[dict]:
    destination_dir.mkdir(parents=True, exist_ok=True)
    observations: list[dict] = []
    normalization=sdr_analysis_filter(probe(source))
    prefix=normalization+"," if normalization else ""
    for index, timestamp in enumerate(
        representative_times(
            scenes,
            duration_sec=duration_sec,
            max_frames=max_frames,
        )
    ):
        output = destination_dir / f"frame-{index:03d}.jpg"
        _run(
            [
                settings.FFMPEG_PATH,
                "-y",
                "-ss",
                f"{timestamp:.3f}",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                prefix+"scale='min(960,iw)':-2",
                "-q:v",
                "3",
                str(output),
            ]
        )
        if output.is_file() and output.stat().st_size > 0:
            observations.append(
                {
                    "index": index,
                    "time": round(timestamp, 3),
                    "path": output,
                }
            )
    return observations


def extract_still_frame(source: Path, destination_dir: Path) -> list[dict]:
    """Decode one owned still image to the JPEG format used by vision."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    output = destination_dir / "still.jpg"
    _run([settings.FFMPEG_PATH, "-y", "-i", str(source), "-frames:v", "1",
          "-vf", "scale='min(960,iw)':-2", "-q:v", "3", str(output)])
    if not output.is_file() or output.stat().st_size <= 0:
        raise FrameSamplingError("Could not decode still image")
    return [{"index": 0, "time": 0.0, "path": output}]

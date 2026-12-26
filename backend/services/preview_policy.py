"""Server-owned draft render policy; never trust a client-supplied watermark flag."""
from copy import deepcopy
from models.render_plan import RenderPlan

PREVIEW_PRESET = "preview_480p"
# Keep a persistent label moving vertically inside the frame. The label is
# deliberately readable at phone size. ffmpeg drawtext is installed in the
# render image (fontconfig + Noto core); failure prevents publication.
WATERMARK_FILTER = (
    "drawtext=font='Noto Sans':text='ShortCut AI - PREVIEW ONLY':"
    "fontsize=w/20:fontcolor=white@0.78:box=1:boxcolor=black@0.36:"
    "boxborderw=5:x=(w-tw)/2:y=(h-th)*(.5+.27*sin(t/2))"
)


def preview_plan(plan: RenderPlan) -> RenderPlan:
    # Preserve composition and aspect ratio, never upscale small originals.
    factor = min(1.0, 480 / min(plan.width, plan.height),
                 854 / max(plan.width, plan.height))
    width = max(2, int(plan.width * factor) // 2 * 2)
    height = max(2, int(plan.height * factor) // 2 * 2)
    # Position coordinates are in canonical canvas pixels, not normalized
    # units. Scale them (including motion keyframes) without mutating the
    # approved full-resolution plan. Scale/rotation/opacity are unitless.
    sx, sy = width / plan.width, height / plan.height
    clips = []
    for clip in plan.clips:
        metadata = deepcopy(clip.metadata)
        transform = metadata.get("_transform")
        if transform:
            for point in [transform, *(transform.get("keyframes") or [])]:
                for axis, factor in (("position_x", sx), ("position_y", sy)):
                    if axis in point:
                        point[axis] = float(point[axis]) * factor
        clips.append(clip.model_copy(update={"metadata": metadata}))
    return plan.model_copy(update={"width": width, "height": height, "clips": clips})


def preview_approval_query(plan: RenderPlan, user_id: str, preview_id: str | None) -> dict:
    return {
        "id": preview_id,
        "user_id": user_id,
        "project_id": plan.project_id,
        "sequence_id": plan.sequence_id,
        "project_state_version": plan.project_state_version,
        "preset": PREVIEW_PRESET,
        "status": "completed",
        "qa_status": {"$ne": "failed"},
    }

"""Normalize tagged HDR sources for the SDR compositing and delivery pipeline."""
from __future__ import annotations

SDR_FRAME_TAGS = (
    "setparams=range=limited:color_primaries=bt709:"
    "color_trc=bt709:colorspace=bt709"
)
SDR_ENCODER_TAGS = (
    "-color_primaries", "bt709", "-color_trc", "bt709",
    "-colorspace", "bt709", "-color_range", "tv",
)


def hdr_to_sdr_filter(metadata: dict) -> str:
    """Tone-map HLG/PQ only; ordinary SDR receives no HDR or artistic grade.

    zscale uses the decoder's input color properties. The conversion must run
    before 8-bit RGB compositing, and the output must carry correct SDR tags.
    """
    if metadata.get("color_transfer") not in {"arib-std-b67", "smpte2084"}:
        return ""
    return (
        "zscale=t=linear:npl=100,format=gbrpf32le,"
        "zscale=p=bt709,tonemap=tonemap=mobius:desat=2,"
        "zscale=t=bt709:m=bt709:r=limited,format=yuv420p"
    )



HLG_FRAME_TAGS = (
    "setparams=range=limited:color_primaries=bt2020:"
    "color_trc=arib-std-b67:colorspace=bt2020nc"
)
HLG_ENCODER_TAGS = (
    "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
    "-colorspace", "bt2020nc", "-color_range", "tv", "-tag:v", "hvc1",
)


def preserve_hlg(clips, source_colors):
    """Use native HLG for compatible ungraded 10-bit HLG video-only plans.

    Mixed color spaces, stills, alpha effects, rotation and artistic grades
    currently use the SDR compositor. Dolby Vision dynamic metadata is not
    preserved; the compatible HLG base layer is retained.
    """
    if not clips:
        return False
    for clip in clips:
        metadata = source_colors.get(clip.source_storage_key, {})
        if (metadata.get("color_transfer") != "arib-std-b67"
                or metadata.get("color_primaries") != "bt2020"
                or metadata.get("color_space") != "bt2020nc"
                or metadata.get("color_range") != "tv"):
            return False
        if clip.metadata.get("_asset_kind") == "image":
            return False
        if clip.metadata.get("reference_color_grade", "natural") != "natural":
            return False
        transform = clip.metadata.get("_transform") or {}
        if float(transform.get("rotation_deg", 0)) or float(transform.get("opacity", 1)) != 1:
            return False
        if clip.transition_in or clip.transition_out:
            return False
    return True

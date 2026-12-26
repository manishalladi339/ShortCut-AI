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


PQ_FRAME_TAGS = HLG_FRAME_TAGS.replace("arib-std-b67", "smpte2084")
PQ_ENCODER_TAGS = tuple("smpte2084" if value == "arib-std-b67" else value
                        for value in HLG_ENCODER_TAGS)


def native_hdr_transfer(clips, source_colors):
    """Keep the tagged 10-bit base layer for compatible same-transfer HDR.

    Mixed transfer/primaries, still images, rotation, opacity and creative
    grades use the SDR pipeline. Fade and slide transitions can use the
    existing YUV alpha/position filters without a forced SDR conversion.
    Dynamic Dolby Vision and static mastering metadata are not reproduced.
    """
    if not clips:
        return None
    transfer = None
    for clip in clips:
        metadata = source_colors.get(clip.source_storage_key, {})
        current = metadata.get("color_transfer")
        if (current not in {"arib-std-b67", "smpte2084"}
                or metadata.get("color_primaries") != "bt2020"
                or metadata.get("color_space") != "bt2020nc"
                or metadata.get("color_range") != "tv"):
            return None
        if transfer and current != transfer:
            return None
        transfer = current
        if clip.metadata.get("_asset_kind") == "image":
            return None
        if clip.metadata.get("reference_color_grade", "natural") != "natural":
            return None
        transform = clip.metadata.get("_transform") or {}
        if float(transform.get("rotation_deg", 0)) or float(transform.get("opacity", 1)) != 1:
            return None
    return transfer


def preserve_hlg(clips, source_colors):
    """Compatibility helper for older callers."""
    return native_hdr_transfer(clips, source_colors) == "arib-std-b67"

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


# Only known FFmpeg/zscale enumerations are inserted in filters.
SDR_PRIMARIES={"bt709","bt470m","bt470bg","smpte170m","smpte240m","bt2020","smpte431","smpte432"}
SDR_TRANSFERS={"bt709","bt470m","bt470bg","smpte170m","smpte240m","iec61966-2-1","iec61966-2-4","bt2020-10","bt2020-12"}
SDR_MATRICES={"bt709","fcc","bt470bg","smpte170m","smpte240m","bt2020nc","bt2020c"}
HDR_TRANSFERS={"arib-std-b67","smpte2084"}


def sdr_to_bt709_filter(metadata):
    """Normalize fully tagged non-BT.709 SDR without an artistic grade.

    Unspecified or unsupported tags are not guessed here; the legacy SDR
    compatibility conversion remains for those inputs.
    """
    p,t,m,r=(metadata.get(k) for k in ("color_primaries","color_transfer","color_space","color_range"))
    if p not in SDR_PRIMARIES or t not in SDR_TRANSFERS or m not in SDR_MATRICES or r not in {"tv","pc"}:
        return ""
    if (p,t,m,r)==("bt709","bt709","bt709","tv"):
        return ""
    return (f"zscale=pin={p}:tin={t}:min={m}:rin={'full' if r=='pc' else 'limited'}:"
            "p=bt709:t=bt709:m=bt709:r=limited:dither=error_diffusion,format=yuv420p")


def dolby_base_compatible(metadata):
    """Allow only explicitly compatible, tagged base-layer signals.

    Editing/re-encoding cannot retain original dynamic Dolby Vision RPU
    metadata. Profile 5 and unknown/non-compatible base layers must not be
    interpreted as ordinary YUV, which can produce wildly incorrect colors.
    """
    if "dolby_vision" not in metadata:
        return True
    dv=metadata.get("dolby_vision") or {}
    compat=dv.get("dv_bl_signal_compatibility_id")
    transfer=metadata.get("color_transfer")
    if dv.get("bl_present_flag")!=1 or dv.get("dv_profile") not in {7,8}:
        return False
    if compat==1:
        return transfer=="smpte2084" and metadata.get("color_primaries")=="bt2020"
    if compat==4:
        return transfer=="arib-std-b67" and metadata.get("color_primaries")=="bt2020"
    if compat==2:
        return transfer in SDR_TRANSFERS and metadata.get("color_primaries") in SDR_PRIMARIES
    return False


def color_policy(source_colors,native_transfer):
    values=list(source_colors.values())
    hdr=sum(v.get("color_transfer") in HDR_TRANSFERS for v in values)
    dolby=sum("dolby_vision" in v for v in values)
    return {"output_transfer":native_transfer or "bt709",
            "source_video_count":len(values),"hdr_source_count":hdr,
            "dolby_vision_source_count":dolby,"dolby_vision_dynamic_metadata_preserved":False if dolby else None,
            "hdr_tone_mapped_to_sdr":bool(hdr and not native_transfer),
            "tagged_sdr_normalized_count":sum(bool(sdr_to_bt709_filter(v)) for v in values),
            "unknown_color_tags_count":sum(any(v.get(k) in {None,"unknown","unspecified"} for k in
                ("color_primaries","color_transfer","color_space","color_range")) for v in values)}


UNSUPPORTED_DOLBY_MESSAGE = ("This Dolby Vision video has no supported base layer. "
    "Choose a standard SDR, HLG or HDR10 copy before editing. The original file is unchanged.")


def source_color_error(kind, metadata):
    """Reject only known unsupported Dolby Vision, not ordinary untagged footage."""
    if kind=="video" and not dolby_base_compatible(metadata or {}):
        return UNSUPPORTED_DOLBY_MESSAGE
    return None


def sdr_analysis_filter(metadata):
    """Normalize only known tagged sources before producing SDR JPEG/proxy evidence."""
    return hdr_to_sdr_filter(metadata or {}) or sdr_to_bt709_filter(metadata or {})


def delivery_color_mismatches(metadata, policy):
    """Verify all declared output colour fields, not just transfer."""
    transfer=policy.get("output_transfer")
    if transfer not in {"bt709","arib-std-b67","smpte2084"}:
        return ["output_transfer"]
    expected={"color_transfer":transfer,"color_range":"tv",
              "color_primaries":"bt709" if transfer=="bt709" else "bt2020",
              "color_space":"bt709" if transfer=="bt709" else "bt2020nc"}
    return [key for key,value in expected.items() if metadata.get(key)!=value]

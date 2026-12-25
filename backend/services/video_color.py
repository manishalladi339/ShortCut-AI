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

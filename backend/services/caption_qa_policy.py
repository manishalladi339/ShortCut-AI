"""Shared caption QA safety rules; measured timing is not a repair guess."""
from __future__ import annotations


def can_retime(style):
    style = style or {}
    return (style.get("source") not in {
        "narration_transcript", "generated_overlay", "voiceover_disclosure"
    } and style.get("timing_quality") not in {
        "provider_word_timestamps", "provider_segment_timestamps",
        "provider_timestamps", "chunk_aligned", "local_asr_word_timestamps"
    })


def caption_lane(style):
    # Matches the independent positions of the ASS renderer. Higher/lower
    # speech captions remain one lane because multiple lines can collide.
    pos = str((style or {}).get("vertical_position") or "default").lower()
    if pos == "voiceover_label":
        return "disclosure"
    if pos == "top":
        return "top"
    return "speech"


def measured_long_caption_parts(cue, *, previous_end=-1, visual_end=None):
    """Split original-language text only at verified, non-overlapping word times.

    Translated words do not inherit source-language word timing. A moved or
    stretched cue whose saved spans no longer match its bounds is not eligible.
    No proportional allocation or padding is used for measured captions.
    """
    style=cue.get("style") or {}
    if (style.get("source") not in {"transcript","narration_transcript"} or
        style.get("timing_quality") not in {"provider_word_timestamps","local_asr_word_timestamps"} or
        style.get("caption_granularity")=="word"):
        return []
    if style.get("output_language") not in {None,"original",style.get("original_language")}:
        return []
    text=" ".join(str(cue.get("text") or "").split())
    if len(text)<=120 or (style.get("original_text") is not None and
                         " ".join(str(style["original_text"]).split())!=text):
        return []
    spans=style.get("measured_word_spans")
    if not isinstance(spans,list) or not 2<=len(spans)<=200:
        return []
    start=cue.get("start")
    duration=cue.get("duration")
    if type(start) is not int or type(duration) is not int or duration<=0:
        return []
    end=start+duration
    last=start
    words=[]
    for span in spans:
        if (not isinstance(span,dict) or set(span)!={"start","end","text"} or
            type(span["start"]) is not int or type(span["end"]) is not int or
            not last<=span["start"]<span["end"]<=end or
            not isinstance(span["text"],str) or not span["text"].strip() or len(span["text"])>120):
            return []
        last=span["end"]
        words.append(" ".join(span["text"].split()))
    if spans[0]["start"]!=start or last!=end or " ".join(words)!=text:
        return []
    if start<previous_end or (visual_end is not None and end>visual_end):
        return []
    groups=[]
    current=[]
    for span in spans:
        if current and len(" ".join(x["text"] for x in current+[span]))>90:
            groups.append(current)
            current=[]
        current.append(span)
    if current:
        groups.append(current)
    if len(groups)<2:
        return []
    return [{"start":g[0]["start"],"duration":g[-1]["end"]-g[0]["start"],
             "text":" ".join(x["text"] for x in g),
             "measured_word_spans":[dict(x) for x in g]} for g in groups]

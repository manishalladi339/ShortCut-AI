"""Independent checks of structured edit requirements, without paid AI calls.

This checks the proposed timeline rather than trusting the planner's summary.
It cannot prove that the language adapter interpreted free text correctly,
that translated text is faithful, or that the resulting story is compelling.
"""
from __future__ import annotations
import math


def inspect_requirements(*, operations, body, ticks_per_second, expected_full_sources=None):
    issues = []
    def issue(code, message, severity="error"):
        if not any(row["code"] == code for row in issues):
            issues.append({"code":code,"message":message,"severity":severity})

    prefs = body.output_languages
    video = [op["payload"] for op in operations if op["operation"] == "add_clip"]
    visual = [op["payload"] for op in operations if op["operation"] in {"add_clip","add_broll_overlay"}]
    captions = [op["payload"] for op in operations if op["operation"] == "add_caption"]
    speech = [c for c in captions if (c.get("style") or {}).get("source") not in
              {"generated_overlay","voiceover_disclosure"}]
    overlays = [c for c in captions if (c.get("style") or {}).get("source") == "generated_overlay"]
    narration = [op["payload"] for op in operations if op["operation"] == "add_voiceover"]
    music = [op["payload"] for op in operations if op["operation"] == "add_music_bed"]
    end = max((c["timeline_start"]+c["duration"] for c in video), default=0)
    actual_duration = end/ticks_per_second
    if not video or end <= 0:
        issue("intent.empty_timeline","No playable source footage was selected.")
    if body.preserve_all_source:
        ordered=sorted(video,key=lambda c:c["timeline_start"])
        cursor=0
        seen=[]
        for clip in ordered:
            meta=clip.get("metadata") or {}
            if (not meta.get("preserve_all_source") or clip.get("source_start")!=0
                or clip.get("source_duration")!=clip.get("duration") or clip.get("playback_rate",1)!=1
                or clip["timeline_start"]!=cursor or clip.get("transition_in") or clip.get("transition_out")
                or meta.get("reframe")):
                issue("intent.preserve_source","Full-source editing must retain complete footage, source order and original timing.")
            seen.append((clip.get("asset_id"),clip.get("source_duration")))
            cursor+=clip["duration"]
        if len(visual)!=len(video) or len({a for a,_ in seen})!=len(seen):
            issue("intent.preserve_source","Full-source editing must not duplicate or obscure original footage.")
        if expected_full_sources is not None and seen!=list(expected_full_sources):
            issue("intent.preserve_source","One or more original sources were omitted, shortened or reordered.")
    if body.required_visual_action:
        for clip in visual:
            meta=clip.get("metadata") or {}
            bounds=meta.get("strict_action_range")
            if (meta.get("required_visual_action")!=body.required_visual_action or
                not isinstance(bounds,list) or len(bounds)!=2 or
                not all(type(x) in (int,float) and math.isfinite(x) for x in bounds) or
                clip.get("source_start",0)<round(bounds[0]*ticks_per_second) or
                clip.get("source_start",0)+clip.get("source_duration",0)>round(bounds[1]*ticks_per_second)+1):
                issue("intent.action_only","Selected footage is not contained in the verified sampled action range.")
    if body.exact_duration and end != round(body.target_duration_sec*ticks_per_second):
        issue("intent.exact_duration","The requested exact duration cannot be achieved with this grounded edit. Try a different duration or allow an approximate edit.")
    elif abs(actual_duration-body.target_duration_sec) > max(2.,body.target_duration_sec*.15):
        issue("intent.duration_variance",
              "The edit duration differs from the requested target; review the actual length.", "warning")
    if body.exact_cut_count is not None:
        ordered=sorted(video,key=lambda clip:clip["timeline_start"])
        contiguous=bool(ordered) and ordered[0]["timeline_start"]==0 and all(
            a["timeline_start"]+a["duration"]==b["timeline_start"] for a,b in zip(ordered,ordered[1:]))
        if not contiguous or len(ordered)-1!=body.exact_cut_count:
            issue("intent.exact_cut_count","The requested number of primary cuts could not be achieved without inventing or arbitrarily splitting footage.")
    if not body.include_captions and speech:
        issue("intent.unrequested_captions","Speech subtitles were added despite the request to disable them.")
    if body.include_captions and not speech and any((c.get("metadata") or {}).get("source_kind")=="transcript" or (c.get("metadata") or {}).get("speech_source") for c in video):
        issue("intent.missing_captions","No speech subtitles could be produced from the available analysis.", "warning")
    if body.include_captions and prefs.caption_language != "original":
        for cue in speech:
            style = cue.get("style") or {}
            if style.get("output_language") != prefs.caption_language and style.get("original_language") != prefs.caption_language:
                issue("intent.caption_language","A spoken subtitle lacks the requested language provenance.")
    if body.include_captions and prefs.caption_granularity=="word":
        narration_words=prefs.caption_source=="narration" or (prefs.caption_source=="auto" and bool(prefs.voiceover_language))
        expected_source="narration_transcript" if narration_words else "transcript"
        expected_timing="local_asr_word_timestamps" if narration_words else "provider_word_timestamps"
        if not speech:
            issue("intent.word_captions_missing","No measured word-level subtitles were produced.")
        previous_end=-1
        for cue in sorted(speech,key=lambda c:(c["start"],c["duration"])):
            style=cue.get("style") or {}
            if (style.get("source")!=expected_source or style.get("timing_quality")!=expected_timing
                or style.get("caption_granularity")!="word" or len(str(cue.get("text") or "").split())!=1
                or cue["start"]<previous_end
                or (prefs.caption_language!="original" and style.get("original_language")!=prefs.caption_language)):
                issue("intent.word_captions_unverified","Word subtitles must use measured, non-overlapping timing in the actual speech language.")
            previous_end=max(previous_end,cue["start"]+cue["duration"])
    if not body.reference_color_grading and any((c.get("metadata") or {}).get("reference_color_grade","natural") != "natural" for c in visual):
        issue("intent.unrequested_grade","A colour grade was applied without permission.")
    if not body.smart_reframe and any((c.get("metadata") or {}).get("reframe") for c in visual):
        issue("intent.unrequested_reframe","Automatic reframing was applied despite being disabled.")
    if any((c.get("metadata") or {}).get("audio_cleanup","off") != body.audio_cleanup for c in video):
        issue("intent.audio_cleanup","The source noise reduction setting contradicts the request.")
    expected = {"preserve":1., "mute":0., "duck":.25}[prefs.original_audio]
    if any(not math.isclose(float(c.get("volume",1.)),expected,abs_tol=1e-6) for c in video):
        issue("intent.source_audio","Source clip volume contradicts the original-audio setting.")
    if bool(prefs.voiceover_language) != bool(narration):
        issue("intent.voiceover","Narration was added or omitted contrary to the request.")
    if prefs.voiceover_language and any((c.get("metadata") or {}).get("output_language") != prefs.voiceover_language for c in narration):
        issue("intent.voiceover_language","The narration language does not match the request.")
    if bool(prefs.overlay_request) != bool(overlays):
        issue("intent.overlay","On-screen text was added or omitted contrary to the request.")
    if prefs.overlay_request and any((c.get("style") or {}).get("output_language") != prefs.overlay_language for c in overlays):
        issue("intent.overlay_language","The on-screen text language does not match the request.")
    if prefs.overlay_text is not None and (len(overlays)!=1 or overlays[0].get("text")!=prefs.overlay_text):
        issue("intent.literal_overlay","The exact title text supplied by the creator was changed.")
    if bool(body.music_asset_id) != bool(music) or any(c.get("asset_id") != body.music_asset_id for c in music):
        issue("intent.music","The proposed music differs from the selected music asset.")
    if body.music_beat_sync and not any((c.get("metadata") or {}).get("music_alignment",{}).get("status")=="measured_onset_alignment" for c in music):
        issue("intent.music_alignment","Reliable beat alignment was unavailable; original music timing is retained.", "warning")
    retimed=[c for c in video if "music_retime_original_duration" in (c.get("metadata") or {})]
    if retimed and not body.music_retime_visuals:
        issue("intent.unrequested_visual_retime","Visual beat retiming was applied without explicit permission.")
    for clip in retimed:
        meta=clip["metadata"]
        duration=clip["duration"]
        rate=float(clip.get("playback_rate",1))
        if (not body.music_retime_visuals or body.output_languages.original_audio!="mute"
            or meta.get("source_kind")!="visual" or clip.get("volume",1)!=0
            or not .95<=rate<=1.05 or duration<=0
            or not math.isclose(rate,clip.get("source_duration",0)/duration,abs_tol=1e-6)
            or abs(clip["timeline_start"]-meta.get("music_retime_original_start",0))>round(.15*ticks_per_second)
            or abs(clip["timeline_start"]+duration-meta.get("music_retime_original_start",0)-meta.get("music_retime_original_duration",0))>round(.15*ticks_per_second)):
            issue("intent.invalid_visual_retime","Beat retiming exceeds the supported muted visual speed or cut displacement limits.")
    if body.music_retime_visuals and not retimed:
        issue("intent.visual_retime_unavailable","No safe visual cut adjustment improved the measured beat alignment; original timing was retained.","warning")
    reference_fades = [(c, side) for c in video for side in ("in","out")
                       if (c.get("metadata") or {}).get("reference_visual_only_fade_"+side)]
    if not body.reference_transitions and reference_fades:
        issue("intent.unrequested_reference_transition","A reference fade was applied without permission.")
    if body.reference_transitions:
        if not reference_fades:
            issue("intent.reference_transitions","No reliable matching boundary fade was detected or safely applied; other effects are unsupported.", "warning")
        for clip,side in reference_fades:
            transition=clip.get("transition_"+side) or {}
            cut=clip["timeline_start"] if side=="in" else clip["timeline_start"]+clip["duration"]
            boundary=cut==0 if side=="in" else cut==end
            internal=(clip.get("metadata") or {}).get("reference_internal_dip_"+side)
            opposite="out" if side=="in" else "in"
            if internal:
                # A dip is an atomic pair at an existing contiguous cut.
                paired=[other for other,other_side in reference_fades
                        if other is not clip and other_side==opposite
                        and (other.get("metadata") or {}).get("reference_internal_dip_"+opposite)
                        and (other["timeline_start"] if opposite=="in" else other["timeline_start"]+other["duration"])==cut]
                boundary=0<cut<end and len(paired)==1
            duration=transition.get("duration",0)
            invalid=(not boundary or transition.get("kind")!="fade" or type(duration) is not int
                or not 0<duration<=max(1,int(clip["duration"]*.15))
                or duration>max(1,round(1.5*ticks_per_second)))
            if not invalid:
                start=cut if side=="in" else cut-duration
                stop=start+duration
                invalid=any(o["timeline_start"]<stop and o["timeline_start"]+o["duration"]>start
                            for o in visual if o not in video)
            if invalid:
                issue("intent.invalid_reference_transition","Reference fade does not match the supported visual boundary policy.")
    for cue in captions:
        if cue["start"] < 0 or cue["duration"] <= 0 or cue["start"]+cue["duration"] > end:
            issue("intent.caption_bounds","A caption falls outside the primary edited video.")
    return {"status":"failed" if any(i["severity"]=="error" for i in issues) else
            "warnings" if issues else "passed", "actual_duration_sec":round(actual_duration,3),
            "target_duration_sec":body.target_duration_sec, "issues":issues}

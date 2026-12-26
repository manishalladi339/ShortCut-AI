from services.speech_captions import source_caption_cues


def test_words_follow_compacted_clips_without_captioning_removed_speech():
    words = [
        {"start": .2, "end": .6, "text": "Hello"},
        {"start": .7, "end": 1.1, "text": "world."},
        {"start": 2.2, "end": 2.6, "text": "removed"},
        {"start": 4.2, "end": 4.6, "text": "Next"},
        {"start": 4.7, "end": 5.1, "text": "sentence."},
    ]
    cues = source_caption_cues(record={"words": words}, source_ranges=[
        {"start": 0, "end": 2}, {"start": 4, "end": 6}],
        timeline_start=1000, ticks_per_second=1000)
    assert [(c["start"], c["duration"], c["text"]) for c in cues] == [
        (1200, 900, "Hello world."), (3200, 900, "Next sentence.")]


def test_long_speech_becomes_short_measured_phrases():
    words = [{"start": i*.5, "end": i*.5+.35, "text": str(i)}
             for i in range(16)]
    cues = source_caption_cues(record={"words": words}, source_ranges=[
        {"start": 0, "end": 8}], timeline_start=0, ticks_per_second=1000)
    assert len(cues) > 1
    assert " ".join(c["text"] for c in cues) == " ".join(str(i) for i in range(16))
    assert all(c["duration"] <= 2500 for c in cues)
    assert all(a["start"]+a["duration"] <= b["start"] for a,b in zip(cues,cues[1:]))


def test_segment_fallback_does_not_invent_timing_or_include_cut_text():
    segments = [{"start": .1, "end": .9, "text": "Kept"},
                {"start": 1, "end": 3, "text": "Cut across gap"},
                {"start": 4.2, "end": 5, "text": "Also kept"}]
    cues = source_caption_cues(record={"segments": segments}, source_ranges=[
        {"start": 0, "end": 2}, {"start": 4, "end": 6}],
        timeline_start=0, ticks_per_second=1000)
    assert [c["text"] for c in cues] == ["Kept", "Also kept"]
    assert cues[1]["start"] == 2200
    assert all(c["timing_quality"] == "provider_segment_timestamps" for c in cues)


def test_missing_measured_speech_does_not_create_static_caption():
    assert source_caption_cues(record={}, source_ranges=[{"start": 0, "end": 20}],
                               timeline_start=0, ticks_per_second=1000) == []



def test_partial_boundary_words_are_not_dropped():
    words = [
        {"start": .1, "end": .8, "text": "Hello"},
        {"start": .9, "end": 1.2, "text": "there"},
        {"start": 1.3, "end": 2.1, "text": "friend"},
        {"start": 2.2, "end": 2.6, "text": "removed"},
    ]
    cues = source_caption_cues(record={"words": words}, source_ranges=[
        {"start": .6, "end": 1.5}], timeline_start=0, ticks_per_second=1000)
    assert " ".join(c["text"] for c in cues) == "Hello there friend"
    assert all(0 <= c["start"] < c["start"] + c["duration"] <= 900 for c in cues)


def test_overlapping_measured_phrases_keep_words():
    words = [
        {"start": .1, "end": .9, "text": "Hi."},
        {"start": .2, "end": .5, "text": "there"},
    ]
    cues = source_caption_cues(record={"words": words}, source_ranges=[
        {"start": 0, "end": 1}], timeline_start=0, ticks_per_second=1000)
    assert " ".join(c["text"] for c in cues) == "Hi. there"

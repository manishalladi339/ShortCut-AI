from services.speech_quality import protect_speech_ranges, verified_source_cues, SpeechQualityError
import pytest


def test_outer_boundaries_never_expand_into_another_highlight():
    record = {"words": [{"start": 0, "end": .7, "text": "partial"},
                         {"start": .8, "end": 1.1, "text": "keep"},
                         {"start": 1.5, "end": 2.3, "text": "partial"}]}
    ranges = protect_speech_ranges(record, [{"start": .3, "end": 2}])
    assert ranges == [{"start": .7, "end": 1.5}]
    cues = verified_source_cues(record=record, source_ranges=ranges,
                                timeline_start=0, ticks_per_second=1000)
    assert [c["text"] for c in cues] == ["keep"]


def test_silence_detector_cannot_remove_measured_speech():
    record = {"words": [{"start": .2, "end": .5, "text": "one"},
                         {"start": 1.9, "end": 2.4, "text": "two"},
                         {"start": 4.2, "end": 4.8, "text": "three"}]}
    ranges = protect_speech_ranges(record, [{"start": 0, "end": 2},
                                            {"start": 4, "end": 5}])
    assert ranges == [{"start": 0, "end": 5}]
    cues = verified_source_cues(record=record, source_ranges=ranges,
                                timeline_start=0, ticks_per_second=1000)
    assert " ".join(c["text"] for c in cues) == "one two three"


def test_true_silence_remains_removable():
    record = {"words": [{"start": .2, "end": .5, "text": "one"},
                         {"start": 4.2, "end": 4.8, "text": "two"}]}
    ranges = [{"start": 0, "end": 2}, {"start": 4, "end": 5}]
    assert protect_speech_ranges(record, ranges) == ranges
    cues = verified_source_cues(record=record, source_ranges=ranges,
                                timeline_start=1000, ticks_per_second=1000)
    assert [c["start"] for c in cues] == [1200, 3200]


def test_coarse_timestamp_cannot_be_split_without_evidence():
    record = {"segments": [{"start": 0, "end": 8, "text": "One complete segment."}]}
    assert protect_speech_ranges(record, [{"start": 1, "end": 7}]) == []
    with pytest.raises(SpeechQualityError):
        verified_source_cues(record=record, source_ranges=[{"start": 1, "end": 7}],
                             timeline_start=0, ticks_per_second=1000)


def test_coverage_gate_rejects_missing_words(monkeypatch):
    import services.speech_quality as quality
    monkeypatch.setattr(quality, "source_caption_cues", lambda **kwargs: [])
    with pytest.raises(SpeechQualityError):
        quality.verified_source_cues(record={"words": [{"start": 0, "end": .5, "text": "word"}]},
                                     source_ranges=[{"start": 0, "end": 1}],
                                     timeline_start=0, ticks_per_second=1000)


def test_chained_overlapping_word_boundaries():
    record = {"words": [{"start": 0, "end": 1, "text": "a"},
                         {"start": .9, "end": 1.4, "text": "b"},
                         {"start": 2, "end": 3, "text": "c"}]}
    assert protect_speech_ranges(record, [{"start": .5, "end": 2.5}]) == [
        {"start": 1.4, "end": 2}]


def test_original_word_by_word_uses_measured_times_after_compaction():
    record={"words":[{"start":.2,"end":.5,"text":"ఉప్పు"},
                     {"start":.6,"end":.9,"text":"వేయండి"},
                     {"start":4.2,"end":4.6,"text":"కలపండి"}]}
    cues=verified_source_cues(record=record,source_ranges=[{"start":0,"end":1},{"start":4,"end":5}],
                              timeline_start=0,ticks_per_second=1000,granularity="word")
    assert [(c["start"],c["duration"],c["text"]) for c in cues]==[
        (200,300,"ఉప్పు"),(600,300,"వేయండి"),(1200,400,"కలపండి")]


def test_word_mode_rejects_coarse_or_overlapping_timing():
    for record in (
        {"segments":[{"start":0,"end":1,"text":"Two words"}]},
        {"words":[{"start":0,"end":.8,"text":"One"},{"start":.5,"end":1,"text":"Two"}]},
    ):
        with pytest.raises(SpeechQualityError):
            verified_source_cues(record=record,source_ranges=[{"start":0,"end":1}],
                                 timeline_start=0,ticks_per_second=1000,granularity="word")

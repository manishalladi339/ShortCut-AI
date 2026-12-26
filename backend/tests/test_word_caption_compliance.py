import copy
import pytest
from models.ai_plan import CreateAIEditPlanRequest
from services.instruction_compliance import inspect_requirements


def test_independent_word_caption_gate_rejects_phrase_and_overlapping_words():
    body=CreateAIEditPlanRequest(target_duration_sec=5,
        output_languages={"caption_language":"en","caption_granularity":"word"})
    ops=[{"operation":"add_clip","payload":{"timeline_start":0,"duration":5000}},
         {"operation":"add_caption","payload":{"start":100,"duration":200,"text":"Add",
          "style":{"source":"transcript","timing_quality":"provider_word_timestamps",
                   "caption_granularity":"word","original_language":"en"}}},
         {"operation":"add_caption","payload":{"start":350,"duration":200,"text":"salt",
          "style":{"source":"transcript","timing_quality":"provider_word_timestamps",
                   "caption_granularity":"word","original_language":"en"}}}]
    def check(operations):
        return inspect_requirements(operations=operations,body=body,ticks_per_second=1000)
    assert check(ops)["status"]=="passed"
    for mutation in ("phrase","overlap","fake_time","translated"):
        broken=copy.deepcopy(ops)
        cue=broken[2]["payload"]
        if mutation=="phrase":cue["text"]="add salt"
        if mutation=="overlap":cue["start"]=200
        if mutation=="fake_time":cue["style"]["timing_quality"]="estimated"
        if mutation=="translated":cue["style"]["original_language"]="te"
        assert any(i["code"]=="intent.word_captions_unverified" for i in check(broken)["issues"])
    assert check(ops[:1])["status"]=="failed"

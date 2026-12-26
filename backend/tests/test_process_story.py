from services.process_story import select_process_candidates


def candidate(asset, start, end, kind, score=.7):
    return {"asset_id":asset,"start":start,"end":end,"source_kind":kind,
            "final_score":score}


def test_mixed_recipe_covers_silent_steps_and_preserves_import_order():
    assets = {"intro":{"created_at":"1","duration_sec":8},
              "chop":{"created_at":"2","duration_sec":10},
              "cook":{"created_at":"3","duration_sec":10},
              "result":{"created_at":"4","duration_sec":5}}
    rows = [candidate("result",0,4,"visual",.4),
            candidate("intro",0,4,"transcript",.99),
            candidate("cook",1,5,"transcript",.8),
            candidate("chop",1,5,"visual",.5)]
    result = select_process_candidates(rows,assets,target_duration_sec=16,
                                       max_clips=4,min_clip_sec=2,max_clip_sec=8)
    assert [r["asset_id"] for r in result] == ["intro","chop","cook","result"]


def test_process_does_not_silently_omit_a_source_for_impossible_budget():
    assets={"a":{},"b":{}}
    rows=[candidate("a",0,4,"visual"),candidate("b",0,4,"transcript")]
    assert select_process_candidates(rows,assets,target_duration_sec=7,max_clips=2,
                                     min_clip_sec=2,max_clip_sec=6) == []


def test_process_uses_temporally_distinct_grounded_actions():
    assets={"a":{"duration_sec":40}}
    rows=[candidate("a",0,4,"visual",.8),candidate("a",2,6,"transcript",.7),
          candidate("a",18,22,"transcript",.8),candidate("a",36,40,"visual",.8)]
    result=select_process_candidates(rows,assets,target_duration_sec=12,max_clips=3,
                                     min_clip_sec=2,max_clip_sec=8)
    assert [(r["start"],r["end"]) for r in result] == [(0,4),(18,22),(36,40)]


def test_process_reserves_budget_for_later_sources():
    assets={"a":{"created_at":"1"},"b":{"created_at":"2"}}
    rows=[candidate("a",0,8,"transcript",.99),candidate("a",9,12,"visual",.4),
          candidate("b",0,4,"visual",.5)]
    result=select_process_candidates(rows,assets,target_duration_sec=7,max_clips=2,
                                     min_clip_sec=2,max_clip_sec=8)
    assert [r["end"]-r["start"] for r in result] == [3,4]

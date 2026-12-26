from services.visual_story import build_visual_story_candidates, chronological_visual_narrative


def observation(asset, index=0, time=2):
    return {
        "asset_id": asset, "intelligence_id": "record-" + asset,
        "observation_index": index, "time": time,
        "description": "A visible cooking step", "vector": [1.0, 0.0],
    }


def test_visual_ranges_grounded_and_no_fake_speech():
    assets = {
        "a": {"kind": "video", "duration_sec": 3},
        "b": {"kind": "image", "duration_sec": 3},
        "c": {"kind": "video", "duration_sec": 1},
    }
    candidates = build_visual_story_candidates(
        [observation("a", time=3), observation("b"), observation("c")],
        assets, [1.0, 0.0], min_clip_sec=2, max_clip_sec=5,
    )
    assert len(candidates) == 1
    c = candidates[0]
    assert (c["start"], c["end"]) == (0, 3)
    assert c["source_kind"] == "visual"
    assert not c["speakers"] and c["primary_speaker"] is None


def test_visual_order_follows_import_time_not_random_asset_id():
    assets = {
        "z": {"kind": "video", "duration_sec": 10, "created_at": "2026-01-01"},
        "a": {"kind": "video", "duration_sec": 10, "created_at": "2026-01-02"},
    }
    c = build_visual_story_candidates(
        [observation("a"), observation("z", 1, 8), observation("z")],
        assets, [1.0, 0.0], min_clip_sec=2, max_clip_sec=5,
    )
    n = chronological_visual_narrative(c, assets)
    assert n["ordered_keys"] == ["z:0", "z:1", "a:0"]
    assert n["caption_suggestion"] == ""


def test_still_image_is_grounded_in_a_single_observation():
    assets = {"photo": {"kind":"image", "duration_sec":None}}
    rows = build_visual_story_candidates([observation("photo", time=0)], assets, [1.0,0.0], min_clip_sec=2, max_clip_sec=5)
    assert len(rows) == 1
    assert rows[0]["start"] == 0 and rows[0]["end"] == 4
    assert rows[0]["source_kind"] == "visual" and not rows[0]["speakers"]

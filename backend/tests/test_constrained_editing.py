"""Tests for localized Create-With-Me planning and safe mutation."""
from services.constrained_editing import (
    apply_constrained_operations,
    build_constrained_proposal,
)


def _state():
    return {
        "project_id": "project-1",
        "user_id": "user-1",
        "version": 4,
        "active_sequence_id": "seq",
        "created_at": "2026-09-16T00:00:00+00:00",
        "updated_at": "2026-09-16T00:00:00+00:00",
        "sequences": [
            {
                "id": "seq",
                "name": "Main",
                "width": 1080,
                "height": 1920,
                "timebase": {"numerator": 1000, "denominator": 1},
                "tracks": [
                    {
                        "id": "video",
                        "kind": "video",
                        "name": "Video",
                        "locked": False,
                        "muted": False,
                        "clips": [
                            {
                                "id": "primary",
                                "asset_id": "a",
                                "timeline_start": 0,
                                "duration": 20000,
                                "source_start": 0,
                                "source_duration": 20000,
                                "metadata": {"ai_plan_id": "plan"},
                            }
                        ],
                    },
                    {
                        "id": "overlay",
                        "kind": "overlay",
                        "name": "Overlay",
                        "locked": False,
                        "muted": False,
                        "clips": [
                            {
                                "id": "broll-1",
                                "asset_id": "b",
                                "timeline_start": 2000,
                                "duration": 3000,
                                "source_start": 0,
                                "source_duration": 3000,
                                "metadata": {"ai_plan_id": "plan", "broll": True},
                            },
                            {
                                "id": "broll-2",
                                "asset_id": "b",
                                "timeline_start": 15000,
                                "duration": 3000,
                                "source_start": 3000,
                                "source_duration": 3000,
                                "metadata": {"ai_plan_id": "plan", "broll": True},
                            },
                        ],
                    },
                    {
                        "id": "audio",
                        "kind": "audio",
                        "name": "Audio",
                        "locked": False,
                        "muted": False,
                        "clips": [
                            {
                                "id": "music",
                                "asset_id": "m",
                                "timeline_start": 0,
                                "duration": 20000,
                                "source_start": 0,
                                "source_duration": 20000,
                                "volume": 0.12,
                                "metadata": {"ai_plan_id": "plan", "music_bed": True},
                            }
                        ],
                    },
                ],
                "captions": [
                    {
                        "id": "cap-1",
                        "start": 1000,
                        "duration": 3000,
                        "text": "First caption",
                        "style": {"source": "transcript"},
                    },
                    {
                        "id": "cap-2",
                        "start": 12000,
                        "duration": 3000,
                        "text": "Second caption",
                        "style": {"source": "transcript"},
                    },
                ],
            }
        ],
    }


def test_caption_change_is_scoped_and_preserves_story_clips():
    state = _state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Make the captions smaller in the first 5 seconds",
    )
    assert proposal["interpreted_intents"] == ["restyle_captions"]
    assert proposal["scope_start_sec"] == 0
    assert proposal["scope_end_sec"] == 5
    assert len(proposal["operations"]) == 1
    assert proposal["operations"][0]["payload"]["caption_id"] == "cap-1"

    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    sequence = changed["sequences"][0]
    assert sequence["captions"][0]["style"]["size_scale"] == 0.85
    assert "size_scale" not in sequence["captions"][1]["style"]
    video = next(track for track in sequence["tracks"] if track["id"] == "video")
    assert video["clips"][0]["id"] == "primary"
    assert video["clips"][0]["duration"] == 20000


def test_remove_broll_only_removes_overlays_inside_scope():
    state = _state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Remove B-roll from the intro",
    )
    assert proposal["scope_end_sec"] == 10
    assert len(proposal["operations"]) == 1

    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    overlay = next(
        track for track in changed["sequences"][0]["tracks"] if track["id"] == "overlay"
    )
    assert [clip["id"] for clip in overlay["clips"]] == ["broll-2"]


def test_lower_music_keeps_non_music_tracks_untouched():
    state = _state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Lower the music",
    )
    assert proposal["interpreted_intents"] == ["lower_music"]
    assert len(proposal["operations"]) == 1

    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    music = next(
        track for track in changed["sequences"][0]["tracks"] if track["id"] == "audio"
    )["clips"][0]
    assert music["volume"] == 0.06
    assert changed["sequences"][0]["tracks"][0]["clips"][0]["id"] == "primary"


def test_primary_cut_pacing_request_is_supported():
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=_state(),
        instruction="Make the first ten seconds faster",
    )
    assert proposal["interpreted_intents"] == ["tighten_pacing"]
    assert proposal["scope_start_sec"] == 0
    assert proposal["scope_end_sec"] == 10
    assert proposal["operations"][0]["operation"] == "retime_scope"
    assert proposal["operations"][0]["payload"]["scope_end"] == 10000



def test_scoped_edit_never_mutates_an_item_that_crosses_the_scope_boundary():
    state = _state()
    overlay = next(
        track for track in state["sequences"][0]["tracks"] if track["id"] == "overlay"
    )
    overlay["clips"][0]["timeline_start"] = 9000
    overlay["clips"][0]["duration"] = 3000
    overlay["clips"][0]["source_duration"] = 3000

    try:
        build_constrained_proposal(
            project_id="project-1",
            user_id="user-1",
            state=state,
            instruction="Remove B-roll from the intro",
        )
    except ValueError as exc:
        assert "no matching timeline items" in str(exc)
    else:
        raise AssertionError("boundary-crossing B-roll must be preserved")


def test_local_music_request_does_not_change_a_full_length_music_bed():
    state=_state()
    proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",state=state,
                                        instruction="Lower the music in the intro")
    from models.constrained_edit import ConstrainedEditOperation
    assert ConstrainedEditOperation(**proposal["operations"][0]).operation=="scope_music_volume"
    changed=apply_constrained_operations(state=state,operations=proposal["operations"])
    music=next(t for t in changed["sequences"][0]["tracks"] if t["id"]=="audio")["clips"]
    assert [(x["timeline_start"],x["duration"],x["source_start"],x["source_duration"],x["volume"]) for x in music]==[
        (0,10000,0,10000,.06),(10000,10000,10000,10000,.12)]
    assert state["sequences"][0]["tracks"][2]["clips"][0]["volume"]==.12


def _speaker_state():
    state = _state()
    sequence = state["sequences"][0]
    video = next(track for track in sequence["tracks"] if track["id"] == "video")
    video["clips"] = [
        {
            "id": "p1",
            "asset_id": "a",
            "timeline_start": 0,
            "duration": 5000,
            "source_start": 0,
            "source_duration": 5000,
            "metadata": {
                "ai_plan_id": "plan",
                "primary_speaker": "speaker_0",
            },
        },
        {
            "id": "p2",
            "asset_id": "a",
            "timeline_start": 5000,
            "duration": 5000,
            "source_start": 5000,
            "source_duration": 5000,
            "metadata": {
                "ai_plan_id": "plan",
                "primary_speaker": "speaker_1",
            },
        },
        {
            "id": "p3",
            "asset_id": "a",
            "timeline_start": 10000,
            "duration": 5000,
            "source_start": 10000,
            "source_duration": 5000,
            "metadata": {
                "ai_plan_id": "plan",
                "primary_speaker": "speaker_0",
            },
        },
    ]
    overlay = next(track for track in sequence["tracks"] if track["id"] == "overlay")
    overlay["clips"] = [
        {
            "id": "speaker-b-broll",
            "asset_id": "b",
            "timeline_start": 6000,
            "duration": 2500,
            "source_start": 0,
            "source_duration": 2500,
            "metadata": {"ai_plan_id": "plan", "broll": True},
        },
        {
            "id": "after-broll",
            "asset_id": "b",
            "timeline_start": 11000,
            "duration": 2000,
            "source_start": 2500,
            "source_duration": 2000,
            "metadata": {"ai_plan_id": "plan", "broll": True},
        },
    ]
    audio = next(track for track in sequence["tracks"] if track["id"] == "audio")
    audio["clips"][0]["duration"] = 15000
    audio["clips"][0]["source_duration"] = 15000
    sequence["captions"] = [
        {
            "id": "speaker-a-caption",
            "start": 1000,
            "duration": 3000,
            "text": "Speaker A",
            "style": {"source": "transcript", "ai_plan_id": "plan"},
        },
        {
            "id": "speaker-b-caption",
            "start": 5500,
            "duration": 3500,
            "text": "Speaker B",
            "style": {"source": "transcript", "ai_plan_id": "plan"},
        },
        {
            "id": "speaker-a-after",
            "start": 11000,
            "duration": 2500,
            "text": "Speaker A returns",
            "style": {"source": "transcript", "ai_plan_id": "plan"},
        },
    ]
    return state


def test_remove_speaker_b_ripples_all_synchronized_tracks():
    state = _speaker_state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Remove Speaker B",
    )
    assert proposal["interpreted_intents"] == ["remove_speaker_1"]
    assert len(proposal["operations"]) == 1
    operation = proposal["operations"][0]
    assert operation["operation"] == "remove_speaker_ripple"
    assert operation["component"] == "story"
    assert operation["payload"]["clip_ids"] == ["p2"]

    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    sequence = changed["sequences"][0]
    video = next(track for track in sequence["tracks"] if track["id"] == "video")
    assert [clip["id"] for clip in video["clips"]] == ["p1", "p3"]
    assert [clip["timeline_start"] for clip in video["clips"]] == [0, 5000]

    overlay = next(track for track in sequence["tracks"] if track["id"] == "overlay")
    assert [clip["id"] for clip in overlay["clips"]] == ["after-broll"]
    assert overlay["clips"][0]["timeline_start"] == 6000

    audio = next(track for track in sequence["tracks"] if track["id"] == "audio")
    assert audio["clips"][0]["duration"] == 10000
    assert audio["clips"][0]["source_duration"] == 10000

    assert [cue["id"] for cue in sequence["captions"]] == [
        "speaker-a-caption",
        "speaker-a-after",
    ]
    assert sequence["captions"][1]["start"] == 6000


def test_speaker_removal_refuses_locked_track_that_would_lose_sync():
    state = _speaker_state()
    audio = next(
        track for track in state["sequences"][0]["tracks"] if track["id"] == "audio"
    )
    audio["locked"] = True
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Remove Speaker B",
    )

    try:
        apply_constrained_operations(
            state=state,
            operations=proposal["operations"],
        )
    except ValueError as exc:
        assert "locked" in str(exc)
        assert "lose sync" in str(exc)
    else:
        raise AssertionError("locked synchronized track must block ripple editing")


def test_scoped_speaker_removal_only_selects_fully_contained_primary_clips():
    state = _speaker_state()
    try:
        build_constrained_proposal(
            project_id="project-1",
            user_id="user-1",
            state=state,
            instruction="Remove Speaker B from the first 4 seconds",
        )
    except ValueError as exc:
        assert "no matching timeline items" in str(exc)
    else:
        raise AssertionError("speaker outside the scope should not be removed")



def test_replace_broll_preserves_exact_timeline_slot():
    state = _state()
    operation = {
        "id": "replace-1",
        "operation": "replace_broll",
        "component": "broll",
        "payload": {
            "sequence_id": "seq",
            "track_id": "overlay",
            "clip_id": "broll-1",
            "asset_id": "replacement-video",
            "source_start": 4000,
            "source_duration": 3000,
            "source_intelligence_id": "intel-replacement",
            "source_observation_index": 2,
            "relevance_score": 0.91,
            "replacement_query": "factory footage",
        },
        "reason": "Grounded semantic replacement",
    }

    changed = apply_constrained_operations(state=state, operations=[operation])
    overlay = next(
        track for track in changed["sequences"][0]["tracks"] if track["id"] == "overlay"
    )
    replaced = next(clip for clip in overlay["clips"] if clip["id"] == "broll-1")
    assert replaced["timeline_start"] == 2000
    assert replaced["duration"] == 3000
    assert replaced["asset_id"] == "replacement-video"
    assert replaced["source_start"] == 4000
    assert replaced["source_duration"] == 3000
    assert replaced["metadata"]["semantic_replacement"] is True
    assert replaced["metadata"]["replacement_from_asset_id"] == "b"
    assert replaced["metadata"]["source_intelligence_id"] == "intel-replacement"
    untouched = next(clip for clip in overlay["clips"] if clip["id"] == "broll-2")
    assert untouched["asset_id"] == "b"
    assert untouched["timeline_start"] == 15000


def test_replace_broll_refuses_timeline_duration_change():
    state = _state()
    operation = {
        "id": "replace-1",
        "operation": "replace_broll",
        "component": "broll",
        "payload": {
            "sequence_id": "seq",
            "track_id": "overlay",
            "clip_id": "broll-1",
            "asset_id": "replacement-video",
            "source_start": 0,
            "source_duration": 2500,
        },
        "reason": "Invalid duration",
    }
    try:
        apply_constrained_operations(state=state, operations=[operation])
    except ValueError as exc:
        assert "exact timeline-slot duration" in str(exc)
    else:
        raise AssertionError("B-roll replacement must preserve target duration")


def test_additional_semantic_operation_builds_reviewable_proposal():
    state = _state()
    extra = {
        "id": "semantic-1",
        "operation": "replace_broll",
        "component": "broll",
        "payload": {
            "sequence_id": "seq",
            "track_id": "overlay",
            "clip_id": "broll-1",
            "asset_id": "replacement-video",
            "source_start": 0,
            "source_duration": 3000,
        },
        "reason": "Semantic alternative",
    }
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Replace B-roll in the intro",
        additional_intents=["replace_broll"],
        additional_operations=[extra],
    )
    assert proposal["interpreted_intents"] == ["replace_broll"]
    assert proposal["operations"] == [extra]
    assert "primary story clips" in proposal["preserve_rules"][-1]



def test_repair_caption_preserves_text_and_replaces_one_cue_with_reviewed_parts():
    state = _state()
    sequence = state["sequences"][0]
    sequence["captions"] = [
        {
            "id": "cap",
            "start": 1000,
            "duration": 3000,
            "text": "One caption becomes two parts",
            "style": {"source": "transcript"},
        }
    ]
    operation = {
        "id": "qa-1",
        "operation": "repair_caption",
        "component": "captions",
        "payload": {
            "sequence_id": "seq",
            "caption_id": "cap",
            "replacements": [
                {
                    "id": "qa-a",
                    "start": 1200,
                    "duration": 1200,
                    "text": "One caption",
                    "style": {"source": "transcript", "qa_repaired": True},
                },
                {
                    "id": "qa-b",
                    "start": 2400,
                    "duration": 1400,
                    "text": "becomes two parts",
                    "style": {"source": "transcript", "qa_repaired": True},
                },
            ],
        },
        "reason": "Repair QA caption",
    }

    changed = apply_constrained_operations(state=state, operations=[operation])
    cues = changed["sequences"][0]["captions"]
    assert [cue["id"] for cue in cues] == ["qa-a", "qa-b"]
    assert " ".join(cue["text"] for cue in cues) == "One caption becomes two parts"
    assert cues[0]["start"] == 1200
    assert cues[1]["start"] == 2400


def test_repair_caption_refuses_text_rewrite():
    state = _state()
    sequence = state["sequences"][0]
    sequence["captions"] = [
        {
            "id": "cap",
            "start": 1000,
            "duration": 3000,
            "text": "Keep these exact words",
            "style": {},
        }
    ]
    operation = {
        "id": "qa-1",
        "operation": "repair_caption",
        "component": "captions",
        "payload": {
            "sequence_id": "seq",
            "caption_id": "cap",
            "replacements": [
                {
                    "id": "qa-a",
                    "start": 1000,
                    "duration": 3000,
                    "text": "Different words",
                    "style": {},
                }
            ],
        },
        "reason": "Invalid rewrite",
    }
    try:
        apply_constrained_operations(state=state, operations=[operation])
    except ValueError as exc:
        assert "preserve the original caption text" in str(exc)
    else:
        raise AssertionError("QA repair must not rewrite caption text")



def test_caption_pop_animation_is_reviewable_and_scoped():
    state = _state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Make the captions pop in the first 5 seconds",
    )
    assert proposal["interpreted_intents"] == ["restyle_captions"]
    assert len(proposal["operations"]) == 1
    operation = proposal["operations"][0]
    assert operation["payload"]["caption_id"] == "cap-1"
    assert operation["payload"]["style"]["animation"] == "pop"

    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    captions = changed["sequences"][0]["captions"]
    assert captions[0]["style"]["animation"] == "pop"
    assert "animation" not in captions[1]["style"]


def test_social_caption_instruction_sets_social_preset():
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=_state(),
        instruction="Use bold social captions",
    )
    assert proposal["operations"]
    assert all(
        operation["payload"]["style"]["preset"] == "social"
        for operation in proposal["operations"]
    )


def test_static_caption_instruction_disables_existing_animation():
    state = _state()
    for cue in state["sequences"][0]["captions"]:
        cue["style"]["animation"] = "pop"
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Make the captions static",
    )
    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    assert all(
        cue["style"]["animation"] == "none"
        for cue in changed["sequences"][0]["captions"]
    )



def test_push_in_motion_is_reviewable_and_preserves_clip_timing():
    state = _state()
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Add a subtle push-in to this shot",
        scope_start_sec=0,
        scope_end_sec=20,
    )
    assert proposal["interpreted_intents"] == ["push_in"]
    assert len(proposal["operations"]) == 1
    operation = proposal["operations"][0]
    assert operation["operation"] == "set_motion_keyframes"
    assert operation["component"] == "story"
    assert operation["payload"]["motion_preset"] == "push_in"
    assert len(operation["payload"]["keyframes"]) == 2

    before = state["sequences"][0]["tracks"][0]["clips"][0]
    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    after = changed["sequences"][0]["tracks"][0]["clips"][0]

    assert after["timeline_start"] == before["timeline_start"]
    assert after["duration"] == before["duration"]
    assert after["source_start"] == before["source_start"]
    assert after["source_duration"] == before["source_duration"]
    assert after["transform"]["keyframes"][0]["at"] == 0.0
    assert after["transform"]["keyframes"][-1]["at"] == 1.0
    assert after["transform"]["keyframes"][-1]["scale"] > after["transform"]["keyframes"][0]["scale"]
    assert after["metadata"]["motion_preset"] == "push_in"


def test_remove_motion_clears_only_keyframes():
    state = _state()
    clip = state["sequences"][0]["tracks"][0]["clips"][0]
    clip["transform"] = {
        "scale": 1.3,
        "position_x": 24.0,
        "position_y": -12.0,
        "rotation_deg": 0.0,
        "opacity": 1.0,
        "keyframes": [
            {
                "at": 0.0,
                "scale": 1.3,
                "position_x": 24.0,
                "position_y": -12.0,
                "easing": "ease_in_out",
            },
            {
                "at": 1.0,
                "scale": 1.4,
                "position_x": 24.0,
                "position_y": -12.0,
                "easing": "ease_in_out",
            },
        ],
    }
    proposal = build_constrained_proposal(
        project_id="project-1",
        user_id="user-1",
        state=state,
        instruction="Remove the motion from this shot",
        scope_start_sec=0,
        scope_end_sec=20,
    )
    changed = apply_constrained_operations(
        state=state,
        operations=proposal["operations"],
    )
    after = changed["sequences"][0]["tracks"][0]["clips"][0]
    assert after["transform"]["scale"] == 1.3
    assert after["transform"]["position_x"] == 24.0
    assert after["transform"]["position_y"] == -12.0
    assert after["transform"]["keyframes"] == []
    assert after["metadata"]["motion_preset"] == "static"


def test_motion_refuses_clip_that_crosses_requested_scope_boundary():
    try:
        build_constrained_proposal(
            project_id="project-1",
            user_id="user-1",
            state=_state(),
            instruction="Add a slow push-in",
            scope_start_sec=0,
            scope_end_sec=5,
        )
    except ValueError as exc:
        assert "no matching timeline items" in str(exc)
    else:
        raise AssertionError("motion must not leak outside the approved scope")


def test_middle_range_prompt_changes_only_matching_caption():
    state=_state()
    for instruction in ("Make captions smaller between 10 and 20 seconds",
                        "Make captions smaller from 00:10 to 00:20",
                        "Make captions smaller 10–20 seconds"):
        proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",state=state,instruction=instruction)
        assert (proposal["scope_start_sec"],proposal["scope_end_sec"])==(10,20)
        assert [op["payload"]["caption_id"] for op in proposal["operations"]]==["cap-2"]


def test_unresolved_or_invalid_scope_never_falls_back_to_whole_video():
    import pytest
    for instruction in ("Make captions smaller at 12 seconds",
                        "Make captions smaller in that section",
                        "Make captions smaller between 15 and 5 seconds",
                        "Make captions smaller between 30 and 40 seconds",
                        "Make captions smaller from 1 to 4 seconds and from 3 to 5 seconds"):
        with pytest.raises(ValueError):
            build_constrained_proposal(project_id="project-1",user_id="user-1",state=_state(),instruction=instruction)


def test_remove_subtitles_does_not_remove_title_or_synthetic_disclosure():
    state=_state()
    seq=state["sequences"][0]
    for name in ("generated_overlay","voiceover_disclosure"):
        seq["captions"].append({"id":name,"start":0,"duration":1000,"text":"Label","style":{"source":name}})
    proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",state=state,instruction="Remove captions")
    result=apply_constrained_operations(state=state,operations=proposal["operations"])
    assert {c["id"] for c in result["sequences"][0]["captions"]}=={"generated_overlay","voiceover_disclosure"}


def test_negated_mutations_are_not_treated_as_positive_edits():
    import pytest
    for instruction in ("Don't remove captions","Do not lower music",
                        "Never remove B-roll","Don't make captions smaller"):
        with pytest.raises(ValueError):
            build_constrained_proposal(project_id="project-1",user_id="user-1",state=_state(),instruction=instruction)


def test_multi_range_caption_prompt_preserves_gap_and_other_components():
    state=_state()
    state["sequences"][0]["captions"].append({"id":"gap","start":6000,"duration":1000,
        "text":"Do not change","style":{"source":"transcript"}})
    for instruction in ("Make captions smaller in 1–4 seconds and 12–15 seconds",
                        "Make captions smaller from 1 to 4 seconds and from 12 to 15 seconds"):
        proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",state=state,instruction=instruction)
        assert [op["payload"]["caption_id"] for op in proposal["operations"]]==["cap-1","cap-2"]
        assert "1.00s–4.00s" in proposal["summary"] and "12.00s–15.00s" in proposal["summary"]
        updated=apply_constrained_operations(state=state,operations=proposal["operations"])
        cues={c["id"]:c for c in updated["sequences"][0]["captions"]}
        assert cues["cap-1"]["style"]["size_scale"]==.85 and cues["cap-2"]["style"]["size_scale"]==.85
        assert "size_scale" not in cues["gap"]["style"]
        assert updated["sequences"][0]["tracks"][0]["clips"][0]["duration"]==20000


def test_new_variant_creates_empty_independent_sequence_without_altering_original():
    from models.project_state import ProjectStateDocument
    from models.constrained_edit import ConstrainedEditOperation
    state=ProjectStateDocument(**_state()).model_dump()
    proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",state=state,
        instruction="Make a completely new variant while preserving this reel")
    assert ConstrainedEditOperation(**proposal["operations"][0]).operation=="create_variant"
    result=apply_constrained_operations(state=state,operations=proposal["operations"])
    assert result["sequences"][0]==state["sequences"][0]
    assert len(result["sequences"])==2
    variant=result["sequences"][1]
    assert variant["id"]==result["active_sequence_id"] and variant["metadata"]["variant_of"]=="seq"
    assert not variant["captions"] and all(not track["clips"] for track in variant["tracks"])
    assert len(state["sequences"])==1


def test_exact_multilingual_revisions_use_same_reviewed_operations_without_ai():
    from services.edit_intent_language import direct_edit_instruction
    for locale,phrase in [("en","Make captions smaller."),("hi","कैप्शन छोटे करो"),
        ("te","క్యాప్షన్లు చిన్నగా చేయండి"),("ta","கேப்ஷன்களை சிறியதாக்குங்க"),
        ("kn","ಕ್ಯಾಪ್ಷನ್ ಚಿಕ್ಕದಾಗಿಸಿ"),("ml","ക്യാപ്ഷൻ ചെറുതാക്കൂ")]:
        command,review=direct_edit_instruction(phrase,locale)
        assert command=="make captions smaller" and phrase in review
        proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",
            state=_state(),instruction=command)
        assert proposal["interpreted_intents"]==["restyle_captions"]
        assert all(o["component"]=="captions" for o in proposal["operations"])
    for locale,phrase in [("en","Lower the music"),("hi","म्यूजिक कम करो"),
        ("te","మ్యూజిక్ తగ్గించండి"),("ta","மியூசிக்கை குறைங்க"),
        ("kn","ಮ್ಯೂಸಿಕ್ ಕಡಿಮೆ ಮಾಡಿ"),("ml","മ്യൂസിക് കുറയ്ക്കൂ")]:
        command,_=direct_edit_instruction(phrase,locale)
        proposal=build_constrained_proposal(project_id="project-1",user_id="user-1",
            state=_state(),instruction=command)
        assert proposal["interpreted_intents"]==["lower_music"]
        assert all(o["component"]=="music" for o in proposal["operations"])


def test_direct_commands_never_ignore_negation_scope_or_compound_instructions():
    from services.edit_intent_language import direct_edit_instruction
    for phrase in ("Do not lower the music","Lower the music and remove captions",
                   "Make captions smaller in the intro","Lower the music from 5 to 10 seconds",
                   "Maybe lower the music?","Lower the music, but not on reel 2"):
        assert direct_edit_instruction(phrase,"en") is None
    assert direct_edit_instruction("మ్యూజిక్ తగ్గించండి కానీ మొదట్లో కాదు","te") is None
    assert direct_edit_instruction("Make captions smaller","te") is None


def test_user_replacing_reference_fade_clears_only_that_sides_audio_override():
    state=_state()
    clip=state["sequences"][0]["tracks"][0]["clips"][0]
    clip["metadata"].update(reference_visual_only_fade_in=True,reference_fade_in_sec=.5,
                            reference_visual_only_fade_out=True,reference_fade_out_sec=.5)
    clip["transition_in"]={"kind":"fade","duration":500}
    clip["transition_out"]={"kind":"fade","duration":500}
    op={"operation":"set_clip_transition","component":"story","payload":{
        "sequence_id":"seq","track_id":"video","clip_id":"primary",
        "transition_in":{"kind":"fade","duration":300}}}
    updated=apply_constrained_operations(state=state,operations=[op])
    after=updated["sequences"][0]["tracks"][0]["clips"][0]
    assert after["transition_in"]["duration"]==300
    assert "reference_visual_only_fade_in" not in after["metadata"]
    assert "reference_fade_in_sec" not in after["metadata"]
    assert after["metadata"]["reference_visual_only_fade_out"]
    assert clip["metadata"]["reference_visual_only_fade_in"]

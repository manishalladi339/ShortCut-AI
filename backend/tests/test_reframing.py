"""Tests for evidence-gated subject-aware reframing."""
from services.reframing import (
    build_reframe_suggestion,
    calculate_reframe_transform,
)


def _observation(*, people_count=1, subjects=None):
    return {
        "index": 2,
        "time": 5.0,
        "people_count": people_count,
        "subjects": subjects or [],
    }


def test_landscape_single_subject_gets_portrait_cover_crop():
    record = {
        "visual_observations": [
            _observation(
                subjects=[
                    {
                        "label": "person_1",
                        "box": {
                            "x": 0.68,
                            "y": 0.12,
                            "width": 0.20,
                            "height": 0.70,
                        },
                        "prominence": 0.82,
                        "speaking_likelihood": 0.9,
                    }
                ]
            )
        ]
    }
    result = build_reframe_suggestion(
        record=record,
        start=2.0,
        end=8.0,
        source_width=1920,
        source_height=1080,
        target_width=1080,
        target_height=1920,
    )

    assert result is not None
    assert result["strategy"] == "single_visible_subject"
    assert result["identity_claimed"] is False
    assert result["confidence"] == 0.82
    assert result["transform"]["scale"] > 3.0
    assert result["transform"]["position_x"] < 0
    assert result["observation_index"] == 2


def test_ambiguous_two_person_frame_is_not_reframed():
    record = {
        "visual_observations": [
            _observation(
                people_count=2,
                subjects=[
                    {
                        "label": "left_person",
                        "box": {"x": 0.05, "y": 0.1, "width": 0.35, "height": 0.8},
                        "prominence": 0.8,
                        "speaking_likelihood": 0.68,
                    },
                    {
                        "label": "right_person",
                        "box": {"x": 0.55, "y": 0.1, "width": 0.35, "height": 0.8},
                        "prominence": 0.8,
                        "speaking_likelihood": 0.61,
                    },
                ],
            )
        ]
    }
    result = build_reframe_suggestion(
        record=record,
        start=0.0,
        end=10.0,
        source_width=1920,
        source_height=1080,
        target_width=1080,
        target_height=1920,
    )
    assert result is None


def test_clear_visible_speaking_cue_can_reframe_multi_person_frame():
    record = {
        "visual_observations": [
            _observation(
                people_count=2,
                subjects=[
                    {
                        "label": "left_person",
                        "box": {"x": 0.03, "y": 0.08, "width": 0.25, "height": 0.82},
                        "prominence": 0.8,
                        "speaking_likelihood": 0.91,
                    },
                    {
                        "label": "right_person",
                        "box": {"x": 0.58, "y": 0.1, "width": 0.32, "height": 0.78},
                        "prominence": 0.75,
                        "speaking_likelihood": 0.42,
                    },
                ],
            )
        ]
    }
    result = build_reframe_suggestion(
        record=record,
        start=0.0,
        end=10.0,
        source_width=1920,
        source_height=1080,
        target_width=1080,
        target_height=1920,
    )
    assert result is not None
    assert result["strategy"] == "visible_speaking_cue"
    assert result["confidence"] == 0.91
    assert result["subject_label"] == "left_person"


def test_observation_must_be_inside_source_range():
    record = {
        "visual_observations": [
            {
                **_observation(
                    subjects=[
                        {
                            "label": "person",
                            "box": {
                                "x": 0.3,
                                "y": 0.1,
                                "width": 0.4,
                                "height": 0.8,
                            },
                            "prominence": 0.9,
                        }
                    ]
                ),
                "time": 12.0,
            }
        ]
    }
    result = build_reframe_suggestion(
        record=record,
        start=0.0,
        end=8.0,
        source_width=1920,
        source_height=1080,
        target_width=1080,
        target_height=1920,
    )
    assert result is None


def test_transform_never_exposes_canvas_outside_scaled_media():
    transform = calculate_reframe_transform(
        source_width=1920,
        source_height=1080,
        target_width=1080,
        target_height=1920,
        box={"x": 0.0, "y": 0.0, "width": 0.10, "height": 0.25},
    )
    assert transform is not None

    contain = min(1080 / 1920, 1920 / 1080)
    base_width = 1920 * contain
    base_height = 1080 * contain
    final_width = base_width * transform["scale"]
    final_height = base_height * transform["scale"]
    default_left = (1080 - final_width) / 2
    default_top = (1920 - final_height) / 2
    actual_left = default_left + transform["position_x"]
    actual_top = default_top + transform["position_y"]

    assert actual_left <= 0.001
    assert actual_top <= 0.001
    assert actual_left + final_width >= 1079.999
    assert actual_top + final_height >= 1919.999


def test_portrait_already_framed_subject_can_remain_unchanged():
    result = calculate_reframe_transform(
        source_width=1080,
        source_height=1920,
        target_width=1080,
        target_height=1920,
        box={"x": 0.3, "y": 0.1, "width": 0.4, "height": 0.72},
    )
    assert result is None



def _moving_observation(t, x, *, people=1):
    return {"index": int(t*10), "time":t, "people_count":people,
            "subjects":[{"label":"visible","box":{"x":x,"y":.2,"width":.12,"height":.6},
                         "prominence":.9,"speaking_likelihood":.9}]}


def test_motion_reframe_follows_sampled_subject_and_preserves_canvas():
    from models.project_state import ClipTransform
    observations = [_moving_observation(0,.3),_moving_observation(1,.4),
                    _moving_observation(2,.5),_moving_observation(3,.6)]
    result = build_reframe_suggestion(record={"visual_observations":observations},
        start=0,end=3,source_width=1920,source_height=1080,target_width=1080,target_height=1920)
    assert result["strategy"] == "sampled_subject_motion"
    assert result["identity_claimed"] is False
    transform = ClipTransform(**result["transform"])
    assert len(transform.keyframes) == 4
    assert transform.keyframes[0].position_x > transform.keyframes[-1].position_x
    for obs,k in zip(observations,transform.keyframes):
        width=1080*k.scale
        left=(1080-width)/2+k.position_x
        box=obs["subjects"][0]["box"]
        assert left <= .01 and left+width >= 1079.99
        assert left+box["x"]*width >= -.01
        assert left+(box["x"]+box["width"])*width <= 1080.01


def test_sparse_or_ambiguous_motion_does_not_force_crop():
    for observations in [
        [_moving_observation(0,.3),_moving_observation(5,.5),_moving_observation(10,.6)],
        [_moving_observation(0,.3),_moving_observation(1,.5,people=2),_moving_observation(2,.6)],
        [_moving_observation(0,.3),{"time":1,"index":1,"subjects":[]},_moving_observation(2,.6)],
    ]:
        result = build_reframe_suggestion(record={"visual_observations":observations},
            start=0,end=observations[-1]["time"],source_width=1920,source_height=1080,
            target_width=1080,target_height=1920)
        assert result is None


def test_wide_subject_falls_back_instead_of_cutting_off_body():
    assert calculate_reframe_transform(source_width=1920,source_height=1080,
        target_width=1080,target_height=1920,
        box={"x":.1,"y":.1,"width":.5,"height":.8}) is None


def test_static_crop_retains_complete_box_after_optional_zoom():
    box={"x":.64,"y":.25,"width":.3,"height":.28}
    result=calculate_reframe_transform(source_width=1920,source_height=1080,
        target_width=1080,target_height=1920,box=box)
    assert result is not None
    w=1080*result["scale"]
    left=(1080-w)/2+result["position_x"]
    assert left+box["x"]*w>=-.01
    assert left+(box["x"]+box["width"])*w<=1080.01


def test_scene_cut_disallows_motion_interpolation():
    record={"visual_observations":[_moving_observation(0,.3),_moving_observation(1,.4),
             _moving_observation(2,.5)],"scenes":[{"start":0,"end":1.5},{"start":1.5,"end":2}]}
    assert build_reframe_suggestion(record=record,start=0,end=2,source_width=1920,
        source_height=1080,target_width=1080,target_height=1920) is None

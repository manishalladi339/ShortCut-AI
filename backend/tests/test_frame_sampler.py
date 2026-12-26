"""Representative frame-time selection tests."""
from services.frame_sampler import representative_times


def test_representative_times_allocate_extra_samples_inside_long_scenes():
    scenes = [
        {"start": 0.0, "end": 10.0},
        {"start": 10.0, "end": 20.0},
    ]
    assert representative_times(scenes, duration_sec=20.0, max_frames=10) == [1.,3.,5.,7.,9.,11.,13.,15.,17.,19.]


def test_representative_times_downsample_deterministically():
    scenes = [
        {"start": float(i * 10), "end": float((i + 1) * 10)}
        for i in range(10)
    ]
    times = representative_times(scenes, duration_sec=100.0, max_frames=3)
    assert times == [5.0, 45.0, 95.0]


def test_short_continuous_action_uses_available_motion_evidence():
    times=representative_times([{"start":0,"end":6}],duration_sec=6,max_frames=6)
    assert times==[1.,3.,5.]


def test_missing_scene_ranges_do_not_hide_intro_or_result():
    times=representative_times([{"start":4,"end":6}],duration_sec=10,max_frames=5)
    assert times==[1.,3.,5.,7.,9.]


def test_sampling_budget_and_bounds_for_hour_long_source():
    times=representative_times([{"start":0,"end":3600}],duration_sec=3600,max_frames=6)
    assert times==[300.,900.,1500.,2100.,2700.,3300.]


def test_empty_invalid_and_short_media():
    assert representative_times([],duration_sec=0,max_frames=6)==[]
    assert representative_times([],duration_sec=.01,max_frames=6)==[0.]
    assert representative_times([{"start":"bad","end":2}],duration_sec=2,max_frames=6)==[1.]

import numpy as np

from services.dense_tracking import track_boxes, safe_crop_path


def fixture():
    rng=np.random.default_rng(42)
    texture=rng.integers(0,256,(36,30),dtype=np.uint8)
    frames=[]
    for i in range(10):
        frame=np.full((90,160),80,dtype=np.uint8)
        x=40+2*i
        frame[25:61,x:x+30]=texture
        frames.append(frame)
    anchors={i:{"x":(40+2*i)/160,"y":25/90,"width":30/160,"height":36/90} for i in (0,9)}
    return frames,anchors


def test_tracking_follows_texture_and_checks_end_anchor():
    frames,anchors=fixture()
    boxes=track_boxes(frames,anchors)
    assert boxes is not None
    assert len(boxes)==len(frames)
    for i,box in enumerate(boxes):
        assert abs(box[0]-(40+2*i)/160)<.02
    path=safe_crop_path(boxes,[i/8 for i in range(10)],source_width=160,source_height=90,
                        target_width=90,target_height=160,duration=1.25)
    assert path is not None
    assert 2<=len(path["keyframes"])<=8
    assert path["keyframes"][0]["at"]==0
    assert path["keyframes"][-1]["at"]==1
    assert path["keyframes"][0]["position_x"]>path["keyframes"][-1]["position_x"]


def test_tracking_rejects_occlusion_and_conflicting_anchor():
    frames,anchors=fixture()
    frames[4]=np.zeros_like(frames[4])
    assert track_boxes(frames,anchors) is None
    frames,anchors=fixture()
    anchors[9]["x"]=.75
    assert track_boxes(frames,anchors) is None


def test_crop_rejects_subject_wider_than_output():
    boxes=[np.array([.1,.1,.8,.4]) for _ in range(3)]
    assert safe_crop_path(boxes,[0,.5,1],source_width=160,source_height=90,
                          target_width=90,target_height=160,duration=1) is None

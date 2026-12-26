"""API integration tests for constrained Create-With-Me editing."""


def _project_payload():
    return {
        "title": "TEST_Constrained_Edit",
        "content_type": "podcast",
        "creation_mode": "create_with_me",
        "target_platforms": ["ig_reels"],
    }


def _create_project_with_caption(api_url, session, headers):
    project = session.post(
        f"{api_url}/projects",
        json=_project_payload(),
        headers=headers,
    ).json()
    state = session.get(
        f"{api_url}/projects/{project['id']}/state",
        headers=headers,
    ).json()
    added = session.post(
        f"{api_url}/projects/{project['id']}/operations",
        headers=headers,
        json={
            "expected_version": state["version"],
            "operation": "add_caption",
            "payload": {
                "sequence_id": state["active_sequence_id"],
                "start": 0,
                "duration": 5000,
                "text": "Grounded caption",
                "style": {"source": "transcript"},
            },
        },
    )
    assert added.status_code == 200, added.text
    return project, added.json()


def test_constrained_caption_edit_previews_then_applies_atomically(
    api_url, session, fresh_user
):
    headers = fresh_user["auth_headers"]
    project, state = _create_project_with_caption(api_url, session, headers)

    preview = session.post(
        f"{api_url}/projects/{project['id']}/constrained-edits",
        headers=headers,
        json={"instruction": "Remove captions from the intro"},
    )
    assert preview.status_code == 200, preview.text
    proposal = preview.json()
    assert proposal["project_state_version"] == state["version"]
    assert proposal["interpreted_intents"] == ["remove_captions"]
    assert len(proposal["operations"]) == 1
    assert proposal["operations"][0]["operation"] == "remove_caption"

    applied = session.post(
        f"{api_url}/projects/{project['id']}/constrained-edits/{proposal['id']}/apply",
        headers=headers,
        json={
            "expected_version": state["version"],
            "operation_ids": [proposal["operations"][0]["id"]],
        },
    )
    assert applied.status_code == 200, applied.text
    next_state = applied.json()
    assert next_state["version"] == state["version"] + 1
    assert next_state["sequences"][0]["captions"] == []

    listed = session.get(
        f"{api_url}/projects/{project['id']}/constrained-edits",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json()[0]["status"] == "applied"


def test_constrained_edit_rejects_stale_timeline(api_url, session, fresh_user):
    headers = fresh_user["auth_headers"]
    project, state = _create_project_with_caption(api_url, session, headers)

    preview = session.post(
        f"{api_url}/projects/{project['id']}/constrained-edits",
        headers=headers,
        json={"instruction": "Make captions smaller"},
    )
    assert preview.status_code == 200, preview.text
    proposal = preview.json()

    renamed = session.post(
        f"{api_url}/projects/{project['id']}/operations",
        headers=headers,
        json={
            "expected_version": state["version"],
            "operation": "rename_sequence",
            "payload": {
                "sequence_id": state["active_sequence_id"],
                "name": "Changed after AI preview",
            },
        },
    )
    assert renamed.status_code == 200

    stale = session.post(
        f"{api_url}/projects/{project['id']}/constrained-edits/{proposal['id']}/apply",
        headers=headers,
        json={"expected_version": proposal["project_state_version"]},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "project_state.version_conflict"


def test_unsupported_primary_cut_instruction_leaves_state_untouched(
    api_url, session, fresh_user
):
    headers = fresh_user["auth_headers"]
    project, state = _create_project_with_caption(api_url, session, headers)

    response = session.post(
        f"{api_url}/projects/{project['id']}/constrained-edits",
        headers=headers,
        json={"instruction": "Make the intro faster"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "constrained_edit.unsupported_or_empty"

    after = session.get(
        f"{api_url}/projects/{project['id']}/state",
        headers=headers,
    )
    assert after.status_code == 200
    assert after.json()["version"] == state["version"]
    assert after.json()["sequences"][0]["captions"][0]["text"] == "Grounded caption"



def test_conversation_history_is_sequence_scoped_and_versioned(api_url, session, fresh_user):
    headers=fresh_user["auth_headers"]
    project,state=_create_project_with_caption(api_url,session,headers)
    base=f"{api_url}/projects/{project['id']}/constrained-edits"
    sid=state["active_sequence_id"]
    result=session.post(base,headers=headers,json={"instruction":"Make captions smaller","sequence_id":sid})
    assert result.status_code==200,result.text
    proposal=result.json()
    assert proposal["sequence_id"]==sid
    history=session.get(base,headers=headers,params={"sequence_id":sid})
    assert history.status_code==200,history.text
    assert [p["id"] for p in history.json()]==[proposal["id"]]
    assert session.get(base,headers=headers,params={"sequence_id":"another-reel"}).json()==[]
    applied=session.post(base+"/"+proposal["id"]+"/apply",headers=headers,
                         json={"expected_version":state["version"]})
    assert applied.status_code==200,applied.text
    row=session.get(base,headers=headers,params={"sequence_id":sid}).json()[0]
    assert row["status"]=="applied"
    assert row["applied_project_state_version"]==applied.json()["version"]


def test_durable_undo_redo_targets_are_scoped_and_version_safe(api_url,session,fresh_user):
    headers=fresh_user["auth_headers"]
    project,state=_create_project_with_caption(api_url,session,headers)
    base=f"{api_url}/projects/{project['id']}"
    sid=state["active_sequence_id"]
    response=session.post(base+"/constrained-edits",headers=headers,json={"instruction":"Remove captions"})
    assert response.status_code==200,response.text
    proposal=response.json()
    applied=session.post(base+"/constrained-edits/"+proposal["id"]+"/apply",headers=headers,
                         json={"expected_version":state["version"]}).json()
    def targets():
        res=session.get(base+"/edit-navigation",headers=headers,params={"sequence_id":sid})
        assert res.status_code==200,res.text
        return res.json()
    assert targets()=={"version":applied["version"],"undo_version":state["version"],"redo_version":None}
    undo=session.post(base+f"/versions/{state['version']}/restore",headers=headers,
                      json={"expected_version":applied["version"]}).json()
    assert undo["sequences"][0]["captions"]
    assert targets()=={"version":undo["version"],"undo_version":None,"redo_version":applied["version"]}
    redo=session.post(base+f"/versions/{applied['version']}/restore",headers=headers,
                      json={"expected_version":undo["version"]}).json()
    assert redo["sequences"][0]["captions"]==[]
    assert targets()=={"version":redo["version"],"undo_version":state["version"],"redo_version":None}
    changed=session.post(base+"/operations",headers=headers,json={"expected_version":redo["version"],
        "operation":"rename_sequence","payload":{"sequence_id":sid,"name":"New name"}}).json()
    assert targets()=={"version":changed["version"],"undo_version":None,"redo_version":None}


def test_telugu_direct_caption_revision_requires_review_and_preserves_timing(api_url,session,fresh_user):
    headers=fresh_user["auth_headers"]
    project,state=_create_project_with_caption(api_url,session,headers)
    original=state["sequences"][0]["captions"][0]
    response=session.post(f"{api_url}/projects/{project['id']}/constrained-edits",headers=headers,
        json={"instruction":"క్యాప్షన్లు చిన్నగా చేయండి","locale":"te"})
    assert response.status_code==200,response.text
    proposal=response.json()
    assert proposal["normalized_instruction"]=="make captions smaller"
    assert proposal["localized_interpretation"]
    assert proposal["interpreted_intents"]==["restyle_captions"]
    unchanged=session.get(f"{api_url}/projects/{project['id']}/state",headers=headers).json()
    assert unchanged["version"]==state["version"]
    applied=session.post(f"{api_url}/projects/{project['id']}/constrained-edits/{proposal['id']}/apply",
        headers=headers,json={"expected_version":state["version"]})
    assert applied.status_code==200,applied.text
    cue=applied.json()["sequences"][0]["captions"][0]
    assert cue["style"]["size_scale"]==.85
    assert (cue["text"],cue["start"],cue["duration"])==(original["text"],original["start"],original["duration"])


def test_identical_pending_request_reuses_proposal_but_not_after_state_changes(api_url,session,fresh_user):
    headers=fresh_user["auth_headers"]
    project,state=_create_project_with_caption(api_url,session,headers)
    url=f"{api_url}/projects/{project['id']}/constrained-edits"
    request={"instruction":"Make captions smaller","locale":"en"}
    one=session.post(url,headers=headers,json=request)
    two=session.post(url,headers=headers,json=request)
    assert one.status_code==two.status_code==200,(one.text,two.text)
    assert one.json()["id"]==two.json()["id"]
    scoped=session.post(url,headers=headers,json={**request,"scope_start_sec":0,"scope_end_sec":5})
    assert scoped.status_code==200,scoped.text
    assert scoped.json()["id"]!=one.json()["id"]
    applied=session.post(url+"/"+one.json()["id"]+"/apply",headers=headers,
        json={"expected_version":state["version"]})
    assert applied.status_code==200,applied.text
    new=session.post(url,headers=headers,json=request)
    assert new.status_code==200,new.text
    assert new.json()["id"]!=one.json()["id"]
    assert new.json()["project_state_version"]==applied.json()["version"]


def test_concurrent_identical_revision_does_not_run_second_preparation(monkeypatch):
    import asyncio
    import pytest
    from types import SimpleNamespace
    from fastapi import HTTPException
    from pymongo.errors import DuplicateKeyError
    from routers import constrained_edits as routes
    from models.constrained_edit import CreateConstrainedEditRequest

    async def exercise():
        entered=asyncio.Event()
        release=asyncio.Event()
        calls=[]
        held={}
        class Locks:
            async def update_one(self,selector,update,upsert=False):
                if selector["_id"] in held:
                    raise DuplicateKeyError("already running")
                held[selector["_id"]]=update["$set"]["token"]
            async def delete_one(self,selector):
                assert held[selector["_id"]]==selector["token"]
                del held[selector["_id"]]
        class Proposals:
            async def find_one(self,*args,**kwargs):
                return None
        async def state(*args):
            return {"version":1,"active_sequence_id":"s","sequences":[{"id":"s"}]}
        async def prepare(*args):
            calls.append(1)
            entered.set()
            await release.wait()
            return "first result"
        monkeypatch.setattr(routes,"get_db",lambda:SimpleNamespace(
            ai_analysis_locks=Locks(),ai_constrained_edit_proposals=Proposals()))
        monkeypatch.setattr(routes,"_get_or_create_state",state)
        monkeypatch.setattr(routes,"_prepare_locked_edit",prepare)
        body=CreateConstrainedEditRequest(instruction="Make captions smaller",locale="en")
        first=asyncio.create_task(routes.create_constrained_edit("p",body,{"id":"u"}))
        await entered.wait()
        try:
            with pytest.raises(HTTPException) as exc:
                await routes.create_constrained_edit("p",body,{"id":"u"})
            assert exc.value.status_code==409
            assert exc.value.detail["error"]["code"]=="edit.in_progress"
            assert len(calls)==1
        finally:
            release.set()
            assert await first=="first result"
        assert not held
    asyncio.run(exercise())

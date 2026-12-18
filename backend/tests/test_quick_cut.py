def test_quick_cut_rejects_missing_asset_without_mutating_state(api_url, session, fresh_user):
    headers = fresh_user["auth_headers"]
    project = session.post(f"{api_url}/projects", headers=headers, json={
        "title": "Quick cut safety", "content_type": "vlog", "creation_mode": "create_for_me",
    }).json()
    path = f"{api_url}/projects/{project['id']}"
    before = session.get(path + "/state", headers=headers).json()
    r = session.post(path + "/quick-cut", headers=headers, json={
        "expected_version": before["version"], "asset_ids": ["not-an-owned-ready-asset"],
    })
    assert r.status_code == 409, r.text
    after = session.get(path + "/state", headers=headers).json()
    assert after["version"] == before["version"]
    assert after["sequences"] == before["sequences"]

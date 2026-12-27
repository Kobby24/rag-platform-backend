"""Users and projects must never see each other's data."""

from fake_supabase import SERVICE_KEY


def sources(reply):
    return [source["source"] for source in reply.json()["sources"]]


def test_each_project_only_searches_its_own_files(ann, bob, upload, ask):
    keys = [ann.create("One"), ann.create("Two"), bob.create("One")]
    keys = [reply.json()["api_key"] for reply in keys]
    for key, name in zip(keys, ["ann-1.txt", "ann-2.txt", "bob.txt"]):
        assert upload(key, name).status_code == 200
    assert [sources(ask(key)) for key in keys] == [["ann-1.txt"], ["ann-2.txt"], ["bob.txt"]]


def test_a_broken_database_filter_does_not_leak(ann, bob, upload, ask, supabase, ai):
    upload(ann.create("One").json()["api_key"], "private.txt", b"Ann's secret")
    key = bob.create("One").json()["api_key"]
    supabase.ignore_filter = True
    assert sources(ask(key)) == []
    assert ai.calls == []


def test_users_only_list_their_own_projects(ann, bob):
    ann.create("Shop")
    ann.create("Blog")
    bob.create("Shop")
    assert ann.project_names() == ["Blog", "Shop"]
    assert bob.project_names() == ["Shop"]


def test_users_cannot_touch_each_others_projects(api, ann, bob, upload):
    project = ann.create("Shop").json()
    upload(project["api_key"])
    path = f"/api/v1/projects/{project['id']}"
    as_bob = {**bob.headers, "X-Project-Id": project["id"]}
    replies = [
        api.delete(path, headers=bob.headers),
        api.post(f"{path}/replace-key", headers=bob.headers),
        api.get(f"{path}/files", headers=bob.headers),
        api.delete(f"{path}/files", params={"name": "notes.txt"}, headers=bob.headers),
        api.post("/api/v1/chat", headers=as_bob, json={"message": "hi"}),
        api.post("/api/v1/upload", headers=as_bob, files={"file": ("a.txt", b"hi")}),
    ]
    assert [reply.status_code for reply in replies] == [404] * 6
    assert ann.files(project) == ["notes.txt"]


def test_logins_never_change_who_the_database_sees(ann, bob, upload, ask, supabase):
    key = ann.create("Shop").json()["api_key"]
    upload(key)
    ask(key)
    assert set(supabase.database_logins) == {f"Bearer {SERVICE_KEY}"}

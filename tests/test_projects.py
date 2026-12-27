import keys


def test_keys_are_shown_once_and_stored_as_hashes(api, ann, supabase, ask):
    project = ann.create("Shop").json()
    stored = supabase.tables["api_keys"][0]["key_string"]
    assert stored.startswith("sha256:") and project["api_key"] not in str(supabase.tables)
    assert project["api_key"] not in api.get("/api/v1/projects", headers=ann.headers).text
    assert ask(project["api_key"]).status_code == 200
    assert ask(stored).status_code == 403


def test_keys_made_before_hashing_still_work(ann, supabase, ask):
    ann.create("Shop")
    supabase.tables["api_keys"][0]["key_string"] = "sk_live_old"
    assert ask("sk_live_old").status_code == 200
    assert ask("sk_live_wrong").status_code == 403


def test_replacing_a_key_keeps_the_files(api, ann, upload, ask):
    project = ann.create("Shop").json()
    upload(project["api_key"])
    path = f"/api/v1/projects/{project['id']}/replace-key"
    new_key = api.post(path, headers=ann.headers).json()["api_key"]
    assert ask(project["api_key"]).status_code == 403
    assert ask(new_key).json()["sources"] == [{"source": "notes.txt", "page": None}]


def test_deleting_a_project_deletes_only_its_files(api, ann, upload, supabase):
    shop, blog = ann.create("Shop").json(), ann.create("Blog").json()
    upload(shop["api_key"], "shop.txt")
    upload(blog["api_key"], "blog.txt")
    api.delete(f"/api/v1/projects/{shop['id']}", headers=ann.headers)
    assert ann.project_names() == ["Blog"]
    left = [row["metadata"]["source"] for row in supabase.tables["documents"]]
    assert left == ["blog.txt"]


def test_project_names(ann, monkeypatch):
    assert ann.create("Shop").status_code == 200
    assert ann.create(" shop ").status_code == 409
    assert ann.create("  ").status_code == 422
    assert ann.create("x" * 81).status_code == 422
    monkeypatch.setattr(keys, "MAX_PROJECTS_PER_USER", 1)
    assert "up to 1 projects" in ann.create("Blog").json()["detail"]


def test_dashboard_can_use_a_project_without_its_key(api, ann):
    project = ann.create("Shop").json()
    headers = {**ann.headers, "X-Project-Id": project["id"]}
    files = {"file": ("a.md", b"# Hello")}
    assert api.post("/api/v1/upload", headers=headers, files=files).status_code == 200
    reply = api.post("/api/v1/chat", headers=headers, json={"message": "hi"})
    assert reply.json()["sources"] == [{"source": "a.md", "page": None}]

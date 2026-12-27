import files
import limits


def key_for(user):
    return user.create("Shop").json()["api_key"]


def test_uploading_the_same_name_replaces_the_file(ann, upload, supabase):
    key = key_for(ann)
    upload(key, data=b"old text")
    upload(key, data=b"new text")
    assert [row["content"] for row in supabase.tables["documents"]] == ["new text"]


def test_a_failed_upload_keeps_the_old_version(ann, upload, supabase, ai):
    key = key_for(ann)
    upload(key, data=b"old text")
    ai.error = RuntimeError("429 RESOURCE_EXHAUSTED secret detail")
    reply = upload(key, data=b"new text")
    assert reply.status_code == 503 and "busy" in reply.json()["detail"]
    assert [row["content"] for row in supabase.tables["documents"]] == ["old text"]


def test_deleting_one_file(api, ann, upload):
    project = ann.create("Shop").json()
    upload(project["api_key"], "a, b (1).txt")
    upload(project["api_key"], "keep.txt")
    path = f"/api/v1/projects/{project['id']}/files"
    api.delete(path, params={"name": "a, b (1).txt"}, headers=ann.headers)
    assert ann.files(project) == ["keep.txt"]


def test_file_checks(ann, upload, monkeypatch):
    key = key_for(ann)
    assert upload(key, "a.docx").status_code == 415
    assert upload(key, "a.pdf", b"not a pdf").status_code == 422
    assert upload(key, "a.txt", b"  ").status_code == 422
    assert upload(key, "a.txt", b"\xff\xfe\x00").status_code == 422
    assert upload(key, "../../evil.txt").json()["file"] == "evil.txt"
    assert upload(key, "long.txt", b"word " * 300_000).status_code == 413
    monkeypatch.setattr(files, "MAX_CHUNKS_PER_PROJECT", 1)
    assert "full" in upload(key, "b.txt").json()["detail"]


def test_huge_requests_are_refused(api, ann, upload):
    key = key_for(ann)
    # Without a declared size, the server has to count while it reads.
    streamed = api.post(
        "/api/v1/upload",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "multipart/form-data; boundary=x",
        },
        content=(b"x" * 1_000_000 for _ in range(12)),
    )
    for reply in (upload(key, "big.txt", b"x" * (limits.MAX_FILE_BYTES + 200_000)), streamed):
        assert reply.status_code == 413
        assert reply.headers["access-control-allow-origin"] == "*"


def test_no_files_means_no_ai_call(ann, ask, ai):
    reply = ask(key_for(ann)).json()
    assert "couldn't find anything" in reply["reply"] and reply["sources"] == []
    assert ai.calls == []


def test_chat_remembers_the_conversation(ann, upload, ask, ai):
    key = key_for(ann)
    upload(key)
    history = [
        {"role": "user", "content": "What is plan A?"},
        {"role": "assistant", "content": "It is cheap."},
    ]
    assert ask(key, "And plan B?", history=history).json()["reply"] == "An answer."
    assert ai.searches == ["What is plan A?\nAnd plan B?"]
    contents = ai.calls[0]["contents"]
    assert [item.role for item in contents] == ["user", "model", "user"]
    assert "Some notes." in contents[-1].parts[0].text


def test_chat_message_limits(ann, ask):
    key = key_for(ann)
    assert ask(key, "").status_code == 422
    assert ask(key, "x" * 4001).status_code == 422
    turn = {"role": "user", "content": "x"}
    assert ask(key, history=[turn] * 11).status_code == 422
    assert ask(key, history=[{"role": "system", "content": "x"}]).status_code == 422


def test_ai_failure_is_readable_and_hides_details(ann, upload, ask, ai):
    key = key_for(ann)
    upload(key)
    ai.error = RuntimeError("secret detail")
    reply = ask(key)
    assert reply.status_code == 503 and "secret" not in reply.text
    assert reply.headers["access-control-allow-origin"] == "*"


def test_chat_rate_limit_is_per_user(ann, bob, ask):
    key = key_for(ann)
    codes = [ask(key).status_code for _ in range(limits.CHATS_PER_MINUTE + 1)]
    assert codes[-2:] == [200, 429]
    assert ask(key_for(bob)).status_code == 200

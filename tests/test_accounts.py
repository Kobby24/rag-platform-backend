import core


def login(api, email="ann@example.com", password="password1"):
    return api.post("/api/auth/login", json={"email": email, "password": password})


def test_sign_up_then_login(api):
    account = {"email": "new@example.com", "password": "password1"}
    assert "check your email" in api.post("/api/auth/register", json=account).json()["message"]
    assert login(api, "new@example.com").json()["access_token"]


def test_login_errors(api, ann):
    assert login(api, password="wrong-one").status_code == 401
    reply = login(api, password="unverified")
    assert reply.status_code == 403 and "verify your email" in reply.json()["detail"]


def test_login_attempts_are_limited(api, bob):
    codes = [login(api, password="guess").status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]
    assert login(api, "bob@example.com").status_code == 200


def test_refresh(api, ann, supabase):
    supabase.sessions.clear()
    assert api.get("/api/v1/projects", headers=ann.headers).status_code == 401
    body = {"refresh_token": ann.session["refresh_token"]}
    token = api.post("/api/auth/refresh", json=body).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert api.get("/api/v1/projects", headers=headers).status_code == 200
    assert api.post("/api/auth/refresh", json=body).status_code == 401


def test_password_reset(api, ann, supabase):
    body = {"email": "ann@example.com"}
    known = api.post("/api/auth/forgot-password", json=body).json()
    unknown = api.post("/api/auth/forgot-password", json={"email": "no@example.com"}).json()
    assert known == unknown
    # A code challenge would tie the link to a request that is already over.
    assert not supabase.reset_emails[0].get("code_challenge")

    link = supabase.new_session("ann@example.com")
    body = {
        "access_token": link["access_token"],
        "refresh_token": link["refresh_token"],
        "password": "new-password",
    }
    assert api.post("/api/auth/reset-password", json=body | {"password": "x"}).status_code == 422
    assert api.post("/api/auth/reset-password", json=body).status_code == 200
    assert login(api).status_code == 401
    assert login(api, password="new-password").status_code == 200
    supabase.sessions.clear()
    assert api.post("/api/auth/reset-password", json=body).status_code == 401


def test_an_outage_does_not_log_people_out(api, ann, supabase):
    supabase.down = True
    reply = api.get("/api/v1/projects", headers=ann.headers)
    assert reply.status_code == 503
    assert login(api).status_code == 503


def test_unexpected_errors_are_readable_by_browsers(api, monkeypatch):
    def crash(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(core, "verify_api_key", crash)
    headers = {"Authorization": "Bearer sk_live_x"}
    reply = api.post("/api/v1/chat", headers=headers, json={"message": "hi"})
    assert reply.status_code == 500 and "secret" not in reply.text
    assert reply.headers["access-control-allow-origin"] == "*"


def test_health(api):
    assert api.get("/health").json() == {"status": "ok"}
    assert api.head("/health").status_code == 200


def test_public_keys_are_recognised():
    from fake_supabase import encode

    assert core.is_public_key("sb_publishable_x")
    assert core.is_public_key(f"x.{encode({'role': 'anon'})}.x")
    assert not core.is_public_key(f"x.{encode({'role': 'service_role'})}.x")
    assert not core.is_public_key("sb_secret_x")

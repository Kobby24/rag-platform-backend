import os
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

ROOT = Path(__file__).parent
sys.path[:0] = [str(ROOT.parent), str(ROOT)]

from fake_supabase import SERVICE_KEY, FakeSupabase  # noqa: E402

os.environ.update(
    SUPABASE_URL="https://test.supabase.co", SUPABASE_KEY=SERVICE_KEY, GEMINI_API_KEY="x"
)
os.environ.pop("SENTRY_DSN", None)

fake = FakeSupabase()
# Every outgoing request goes to the fake, so tests can never reach a real service.
httpx.HTTPTransport.handle_request = lambda self, request: fake.handle(request)

import core  # noqa: E402


class FakeAI:
    """Stands in for both the embedding model and the chat model."""

    def reset(self):
        self.error = None
        self.calls = []
        self.searches = []

    def _check(self):
        if self.error:
            raise self.error

    def embed_documents(self, texts):
        self._check()
        return [[0.1, 0.2] for _ in texts]

    def embed_query(self, text):
        self._check()
        self.searches.append(text)
        return [0.1, 0.2]

    def generate_content(self, **request):
        self._check()
        self.calls.append(request)
        return SimpleNamespace(text="An answer.")


fake_ai = FakeAI()
core.embeddings = fake_ai
core.client = SimpleNamespace(models=fake_ai)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from limits import rate_limiter  # noqa: E402


@pytest.fixture(autouse=True)
def clean():
    fake.reset()
    fake_ai.reset()
    rate_limiter.reset()


@pytest.fixture
def supabase():
    return fake


@pytest.fixture
def ai():
    return fake_ai


@pytest.fixture
def api():
    return TestClient(main.app, headers={"Origin": "https://example.com"})


class User:
    def __init__(self, api, email):
        self.api, self.email = api, email
        fake.passwords[email] = "password1"
        self.session = api.post(
            "/api/auth/login", json={"email": email, "password": "password1"}
        ).json()
        self.headers = {"Authorization": f"Bearer {self.session['access_token']}"}

    def create(self, name):
        return self.api.post(
            "/api/v1/generate-key", headers=self.headers, json={"project_name": name}
        )

    def project_names(self):
        reply = self.api.get("/api/v1/projects", headers=self.headers).json()
        return [project["name"] for project in reply["projects"]]

    def files(self, project):
        reply = self.api.get(f"/api/v1/projects/{project['id']}/files", headers=self.headers)
        return [item["name"] for item in reply.json()["files"]]


@pytest.fixture
def ann(api):
    return User(api, "ann@example.com")


@pytest.fixture
def bob(api):
    return User(api, "bob@example.com")


@pytest.fixture
def upload(api):
    def send(key, name="notes.txt", data=b"Some notes."):
        return api.post(
            "/api/v1/upload",
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (name, data)},
        )

    return send


@pytest.fixture
def ask(api):
    def send(key, message="What do the notes say?", **extra):
        return api.post(
            "/api/v1/chat",
            headers={"Authorization": f"Bearer {key}"},
            json={"message": message, **extra},
        )

    return send

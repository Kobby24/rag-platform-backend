import base64
import hashlib
import json
import logging
import os
from contextlib import contextmanager

import httpx
import sentry_sdk
from fastapi import FastAPI, Header, HTTPException, Security
from fastapi.security.api_key import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from supabase import Client, ClientOptions, create_client
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.responses import JSONResponse
from supabase_auth.errors import AuthApiError, AuthRetryableError
import google.genai as genai
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from limits import MAX_FILE_BYTES

# Environment
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

logger = logging.getLogger("uvicorn.error")

# Error alerts, only if SENTRY_DSN is set. Users' documents, messages and keys are not sent.
if os.environ.get("SENTRY_DSN"):
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
    )


def new_supabase_client() -> Client:
    # HTTP/1.1 because requests now run in parallel threads, and sharing one
    # HTTP/2 connection between threads is unreliable in httpx.
    return create_client(
        SUPABASE_URL,
        SUPABASE_KEY,
        ClientOptions(
            auto_refresh_token=False,
            # Email links must work without data kept from the request that sent them.
            flow_type="implicit",
            persist_session=False,
            httpx_client=httpx.Client(timeout=60, follow_redirects=True),
        ),
    )


# Shared client for database work. Never log a user in on this client: that would
# make every later query, for everyone, run as that user. Use auth_client() instead.
supabase: Client = new_supabase_client()


@contextmanager
def auth_client():
    """A throwaway client for calls that create a user session."""
    temporary = new_supabase_client()
    try:
        yield temporary.auth
    finally:
        temporary.options.httpx_client.close()


def is_public_key(key: str) -> bool:
    """True for Supabase's publishable/anon key, which row level security restricts."""
    if key.startswith("sb_publishable_"):
        return True
    try:
        payload = key.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return claims.get("role") == "anon"
    except (IndexError, ValueError, AttributeError):
        return False


if is_public_key(SUPABASE_KEY):
    logger.warning(
        "SUPABASE_KEY is the public (anon) key. Set it to the service_role or secret "
        "key, or database requests will fail when row level security is on."
    )

client = genai.Client(api_key=GEMINI_API_KEY)
embeddings = GoogleGenerativeAIEmbeddings(
    model="models/gemini-embedding-001", google_api_key=GEMINI_API_KEY
)



class UnexpectedErrors:
    """Turn a crash into a normal reply.

    This sits inside the CORS layer. Without it, browsers may not read the
    reply and users only see "Failed to fetch".
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = False

        async def track(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, track)
        except Exception:
            if scope["type"] != "http" or started:
                raise
            logger.exception("Unexpected error in %s %s", scope["method"], scope["path"])
            reply = JSONResponse(
                {"detail": "Something went wrong on our side. Please try again."}, 500
            )
            await reply(scope, receive, send)


app = FastAPI(title="RAG-as-a-Service Engine")
# The limit leaves room for the form data around an uploaded file.
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_FILE_BYTES + 100_000)
app.add_middleware(UnexpectedErrors)
# Added last so that it is the outer layer. Any site may call the API with a key;
# logins are sent as a header, never as cookies, so credentials stay off.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"status": "ok"}


# API Key header helper + verifier
api_key_header = APIKeyHeader(name="Authorization", auto_error=False)

KEY_PREFIX = "sk_live_"


def hash_key(api_key: str) -> str:
    """What the database stores. Keys are long and random, so a plain hash is enough."""
    return "sha256:" + hashlib.sha256(api_key.encode()).hexdigest()


def bearer_token(header: str | None) -> str:
    return (header or "").removeprefix("Bearer ").strip()


def verify_api_key(api_key: str) -> dict:
    # The prefix check stops a stored hash from being used as if it were a key.
    if not api_key.startswith(KEY_PREFIX):
        raise HTTPException(status_code=403, detail="Invalid API Key")
    # Keys made before hashing are stored as they are until db/hash_keys.sql is run.
    for stored in (hash_key(api_key), api_key):
        rows = supabase.table("api_keys").select("*").eq("key_string", stored).execute().data
        if rows:
            return rows[0]
    raise HTTPException(status_code=403, detail="Invalid API Key")


def find_project(user_id: str, project_id: str) -> dict:
    """Return this user's project, or answer 404."""
    rows = (
        supabase.table("api_keys")
        .select("*")
        .eq("user_id", user_id)
        .eq("tenant_id", project_id)
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Project not found.")
    return rows[0]


def current_project(
    token: str = Security(api_key_header),
    x_project_id: str | None = Header(default=None),
) -> dict:
    """The project a request is for.

    Apps send a project's API key. The dashboard sends the user's login and
    X-Project-Id, so it never needs the key.
    """
    if not bearer_token(token):
        raise HTTPException(status_code=401, detail="API Key missing")
    if x_project_id:
        return find_project(verify_user(token), x_project_id)
    return verify_api_key(bearer_token(token))


def is_rejected_login(error: Exception) -> bool:
    """True if Supabase refused the login, False for rate limits and outages."""
    status = getattr(error, "status", None)
    return isinstance(error, AuthApiError) and status is not None and (
        400 <= status < 500 and status != 429
    )


def verify_user(token: str = Security(api_key_header)) -> str:
    """Return the id of the logged-in user, or answer 401."""
    clean_token = bearer_token(token)
    if not clean_token:
        raise HTTPException(status_code=401, detail="Please log in.")
    try:
        # Passing the token checks it without storing a session on the shared client.
        response = supabase.auth.get_user(clean_token)
    except (AuthApiError, AuthRetryableError, httpx.HTTPError) as e:
        if is_rejected_login(e):
            raise HTTPException(
                status_code=401, detail="Your session has expired. Please log in again."
            )
        raise HTTPException(
            status_code=503, detail="Login could not be checked. Please try again."
        )
    if not response or not response.user:
        raise HTTPException(
            status_code=401, detail="Your session has expired. Please log in again."
        )
    return response.user.id

import base64
import json
import logging
import os
from contextlib import contextmanager

import httpx
from fastapi import FastAPI, HTTPException, Security
from fastapi.security.api_key import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from supabase import Client, ClientOptions, create_client
from supabase_auth.errors import AuthApiError, AuthRetryableError
import google.genai as genai
from langchain_google_genai import GoogleGenerativeAIEmbeddings

# Environment
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

logger = logging.getLogger("uvicorn.error")


def new_supabase_client() -> Client:
    # HTTP/1.1 because requests now run in parallel threads, and sharing one
    # HTTP/2 connection between threads is unreliable in httpx.
    return create_client(
        SUPABASE_URL,
        SUPABASE_KEY,
        ClientOptions(
            auto_refresh_token=False,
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

# FastAPI app + CORS
app = FastAPI(title="RAG-as-a-Service Engine")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Key header helper + verifier
api_key_header = APIKeyHeader(name="Authorization", auto_error=False)


def verify_api_key(api_key: str = Security(api_key_header)):
    if not api_key:
        raise HTTPException(status_code=401, detail="API Key missing")
    # normalize
    clean_key = api_key.replace("Bearer ", "").strip()
    response = (
        supabase.table("api_keys").select("*").eq("key_string", clean_key).execute()
    )
    if not getattr(response, "data", None):
        raise HTTPException(status_code=403, detail="Invalid API Key")
    return response.data[0]


def is_rejected_login(error: Exception) -> bool:
    """True if Supabase refused the login, False for rate limits and outages."""
    status = getattr(error, "status", None)
    return isinstance(error, AuthApiError) and status is not None and (
        400 <= status < 500 and status != 429
    )


def verify_user(token: str = Security(api_key_header)) -> str:
    """Return the id of the logged-in user, or answer 401."""
    clean_token = (token or "").replace("Bearer ", "").strip()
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

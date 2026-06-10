import os
from fastapi import FastAPI, HTTPException,Security
from fastapi.security.api_key import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from supabase import create_client, Client
import google.genai as genai
from langchain_google_genai import GoogleGenerativeAIEmbeddings

# Environment
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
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


async def verify_api_key(api_key: str = Security(api_key_header)):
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

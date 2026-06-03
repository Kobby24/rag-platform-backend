import os
import json
import uuid
from fastapi import FastAPI, Form, UploadFile, File, Depends, HTTPException, Security
from fastapi.security.api_key import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# AI & Supabase
import google.genai as genai
from supabase import create_client, Client
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.vectorstores import SupabaseVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document

app = FastAPI(title="RAG-as-a-Service Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 1. Environment Variables
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
client = genai.Client(api_key=GEMINI_API_KEY)
embeddings = GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001", google_api_key=GEMINI_API_KEY)

# 2. Authentication Middleware
api_key_header = APIKeyHeader(name="Authorization", auto_error=False)

async def verify_api_key(api_key: str = Security(api_key_header)):
    if not api_key:
        raise HTTPException(status_code=401, detail="API Key missing")
    clean_key = api_key.replace("Bearer ", "").strip()
    
    # Check Supabase for the key
    response = supabase.table("api_keys").select("*").eq("key_string", clean_key).execute()
    if not response.data:
        raise HTTPException(status_code=403, detail="Invalid API Key")
    return response.data[0] # Returns the developer dict

# 3. Routes
class ChatRequest(BaseModel):
    message: str

@app.post("/api/v1/chat")
async def chat(payload: ChatRequest, developer: dict = Depends(verify_api_key)):
    tenant_id = developer["tenant_id"]
    
    # Search Supabase for this tenant's docs
    vector_store = SupabaseVectorStore(client=supabase, embedding=embeddings, table_name="documents")
    results = vector_store.similarity_search(payload.message, filter={"tenant_id": tenant_id}, k=3)
    
    context = "\n\n".join([doc.page_content for doc in results])
    
    prompt = f"You are a helpful assistant. Use this context strictly:\n{context}\n\nUser: {payload.message}"
    response = client.models.generate_content(model='gemini-2.5-flash', contents=prompt)
    
    return {"reply": response.text}

@app.post("/api/v1/upload")
async def upload(file: UploadFile = File(...), developer: dict = Depends(verify_api_key)):
    tenant_id = developer["tenant_id"]
    temp_path = f"temp_{file.filename}"
    
    with open(temp_path, "wb") as f:
        f.write(await file.read())
        
    loader = PyPDFLoader(temp_path)
    docs = loader.load()
    
    # Inject the tenant_id into the metadata of every chunk before saving
    for doc in docs:
        doc.metadata["tenant_id"] = tenant_id
        
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
    chunks = splitter.split_documents(docs)
    
    # Save to Supabase
    vector_store = SupabaseVectorStore(client=supabase, embedding=embeddings, table_name="documents")
    vector_store.add_documents(chunks)
    
    os.remove(temp_path)
    return {"message": f"Saved {len(chunks)} chunks for {developer['developer_name']}"}
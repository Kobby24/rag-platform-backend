import os
import json
import uuid
from fastapi import Form, UploadFile, File, Depends, HTTPException, Security
from pydantic import BaseModel

# AI & Supabase
import google.genai as genai
from supabase import create_client, Client
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.vectorstores import SupabaseVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document

from core import app, supabase, client, embeddings, verify_api_key
import auth
import keys


# 3. Routes
class ChatRequest(BaseModel):
    message: str


@app.post("/api/v1/chat")
async def chat(payload: ChatRequest, developer: dict = Depends(verify_api_key)):
    tenant_id = developer["tenant_id"]

    # Search Supabase for this tenant's docs
    vector_store = SupabaseVectorStore(
        client=supabase, embedding=embeddings, table_name="documents"
    )
    results = vector_store.similarity_search(
        payload.message, filter={"tenant_id": tenant_id}, k=3
    )

    context = "\n\n".join([doc.page_content for doc in results])

    prompt = f"You are a helpful assistant. Use this context strictly:\n{context}\n\nUser: {payload.message}"
    response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)

    return {"reply": response.text}


@app.post("/api/v1/upload")
async def upload(
    file: UploadFile = File(...), developer: dict = Depends(verify_api_key)
):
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
    vector_store = SupabaseVectorStore(
        client=supabase, embedding=embeddings, table_name="documents"
    )
    vector_store.add_documents(chunks)

    os.remove(temp_path)
    return {"message": f"Saved {len(chunks)} chunks for {developer['developer_name']}"}

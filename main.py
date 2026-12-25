from fastapi import UploadFile, File, Depends, HTTPException

# AI & Supabase
from langchain_community.vectorstores import SupabaseVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter

from core import app, supabase, client, embeddings, verify_api_key
from documents import (
    UnreadableFile,
    UnsupportedFileType,
    list_sources,
    read_document,
)
from models import ChatRequest
import auth
import keys


# Routes are plain functions, not async, because they call blocking libraries.
# FastAPI runs plain functions in threads, so one slow request does not hold up others.
@app.post("/api/v1/chat")
def chat(payload: ChatRequest, developer: dict = Depends(verify_api_key)):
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

    return {"reply": response.text, "sources": list_sources(results)}


@app.post("/api/v1/upload")
def upload(
    file: UploadFile = File(...), developer: dict = Depends(verify_api_key)
):
    tenant_id = developer["tenant_id"]

    try:
        docs = read_document(file.filename, file.file.read())
    except UnsupportedFileType as e:
        raise HTTPException(status_code=415, detail=str(e))
    except UnreadableFile as e:
        raise HTTPException(status_code=422, detail=str(e))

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

    return {"message": f"Saved {len(chunks)} chunks for {developer['developer_name']}"}

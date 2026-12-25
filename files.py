"""Uploaded files. Each file is stored as chunks in the documents table."""

from collections import Counter

from fastapi import Depends, File, HTTPException, Query, UploadFile
from langchain_text_splitters import RecursiveCharacterTextSplitter

from core import app, current_project, embeddings, find_project, supabase, verify_user
from documents import UnreadableFile, UnsupportedFileType, display_name, read_document
from errors import ai_errors, database_errors
from limits import (
    MAX_CHUNKS_PER_FILE,
    MAX_CHUNKS_PER_PROJECT,
    MAX_FILE_BYTES,
    MAX_FILE_MB,
    limit_upload,
)
from store import vector_store

PAGE_SIZE = 1000  # Supabase returns at most this many rows at a time.
SAVED_AT_ONCE = 100


def project_chunks(project_id: str):
    return supabase.table("documents").select("id", count="exact", head=True).eq(
        "metadata->>tenant_id", project_id
    )


def delete_chunks(project_id: str, filename: str) -> None:
    # Older uploads were stored under a "temp_" file name.
    for source in (filename, f"temp_{filename}"):
        (
            supabase.table("documents")
            .delete()
            .eq("metadata->>tenant_id", project_id)
            .eq("metadata->>source", source)
            .execute()
        )


@app.post("/api/v1/upload")
def upload(file: UploadFile = File(...), project: dict = Depends(current_project)):
    """Add a file to a project. A file with the same name is replaced."""
    limit_upload(project.get("user_id") or project["tenant_id"])
    project_id = project["tenant_id"]
    filename = display_name(file.filename)

    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413, detail=f"Files can be up to {MAX_FILE_MB} MB."
        )
    try:
        docs = read_document(filename, data)
    except UnsupportedFileType as e:
        raise HTTPException(status_code=415, detail=str(e))
    except UnreadableFile as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Label every chunk with its project. Searches only look at matching labels.
    for doc in docs:
        doc.metadata["tenant_id"] = project_id

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
    chunks = splitter.split_documents(docs)
    if len(chunks) > MAX_CHUNKS_PER_FILE:
        raise HTTPException(
            status_code=413,
            detail="This file has too much text. Split it into smaller files.",
        )
    with database_errors("The file could not be saved."):
        if (project_chunks(project_id).execute().count or 0) + len(chunks) > MAX_CHUNKS_PER_PROJECT:
            raise HTTPException(
                status_code=413,
                detail="This project is full. Delete some files or create another project.",
            )

    # Do the step most likely to fail before touching the file's old version.
    with ai_errors("read the file"):
        vectors = embeddings.embed_documents([chunk.page_content for chunk in chunks])

    with database_errors("The file could not be saved. Please upload it again."):
        delete_chunks(project_id, filename)
        try:
            store = vector_store()
            for start in range(0, len(chunks), SAVED_AT_ONCE):
                end = start + SAVED_AT_ONCE
                store.add_vectors(vectors[start:end], chunks[start:end])
        except Exception:
            delete_chunks(project_id, filename)  # Do not leave half a file behind.
            raise

    return {
        "message": f"Saved {len(chunks)} chunks for {project['developer_name']}",
        "file": filename,
    }


@app.get("/api/v1/projects/{project_id}/files")
def list_files(project_id: str, user_id: str = Depends(verify_user)):
    with database_errors("Your files could not be loaded."):
        find_project(user_id, project_id)
        counts = Counter()
        for start in range(0, MAX_CHUNKS_PER_PROJECT + PAGE_SIZE, PAGE_SIZE):
            rows = (
                supabase.table("documents")
                .select("source:metadata->>source")
                .eq("metadata->>tenant_id", project_id)
                .order("id")
                .range(start, start + PAGE_SIZE - 1)
                .execute()
                .data
            )
            for row in rows:
                name = display_name(row["source"] or "").removeprefix("temp_")
                counts[name] += 1
            if len(rows) < PAGE_SIZE:
                break
    return {
        "files": [
            {"name": name, "chunks": counts[name]}
            for name in sorted(counts, key=str.casefold)
        ]
    }


@app.delete("/api/v1/projects/{project_id}/files")
def delete_file(
    project_id: str,
    name: str = Query(min_length=1, max_length=500),
    user_id: str = Depends(verify_user),
):
    with database_errors("The file could not be deleted."):
        find_project(user_id, project_id)
        delete_chunks(project_id, name)
    return {"message": "File deleted."}

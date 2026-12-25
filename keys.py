"""Projects. Each row in api_keys is one project: its name, its key and its owner.

tenant_id identifies the project and labels its documents, so it stays the same
when the key is replaced.
"""

import secrets
from contextlib import contextmanager

from fastapi import Depends, HTTPException

from core import app, logger, supabase, verify_user
from models import GenerateKeyRequest

MAX_NAME_LENGTH = 80


def new_api_key() -> str:
    return f"sk_live_{secrets.token_urlsafe(32)}"


@contextmanager
def database_errors(message: str):
    """Log the real error and show users a safe one."""
    try:
        yield
    except HTTPException:
        raise
    except Exception:
        logger.exception(message)
        raise HTTPException(status_code=500, detail=f"{message} Please try again.")


def to_project(row: dict) -> dict:
    return {
        "id": row["tenant_id"],
        "name": row["developer_name"],
        "api_key": row["key_string"],
        "created_at": row.get("created_at"),
    }


def user_projects(user_id: str) -> list[dict]:
    rows = supabase.table("api_keys").select("*").eq("user_id", user_id).execute().data
    return sorted(rows, key=lambda row: str(row.get("created_at") or ""), reverse=True)


def require_project(user_id: str, project_id: str) -> None:
    """Answer 404 unless this project belongs to this user."""
    rows = (
        supabase.table("api_keys")
        .select("tenant_id")
        .eq("user_id", user_id)
        .eq("tenant_id", project_id)
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Project not found.")


@app.get("/api/v1/projects")
def list_projects(user_id: str = Depends(verify_user)):
    with database_errors("Your projects could not be loaded."):
        return {"projects": [to_project(row) for row in user_projects(user_id)]}


@app.post("/api/v1/generate-key")
def generate_api_key(
    request: GenerateKeyRequest, user_id: str = Depends(verify_user)
):
    name = request.project_name.strip()
    if not name or len(name) > MAX_NAME_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Use a project name between 1 and {MAX_NAME_LENGTH} characters.",
        )

    with database_errors("The project could not be created."):
        taken = {row["developer_name"].casefold() for row in user_projects(user_id)}
        if name.casefold() in taken:
            raise HTTPException(
                status_code=409,
                detail=f'You already have a project called "{name}". Choose another name.',
            )

        row = {
            "key_string": new_api_key(),
            "tenant_id": f"tenant_{user_id}_{secrets.token_hex(4)}",
            "developer_name": name,
            "user_id": user_id,
        }
        supabase.table("api_keys").insert(row).execute()

    return {
        "message": "Key generated successfully",
        "api_key": row["key_string"],
        "project": name,
        "id": row["tenant_id"],
    }


@app.post("/api/v1/projects/{project_id}/replace-key")
def replace_key(project_id: str, user_id: str = Depends(verify_user)):
    """Give a project a new key. The old key stops working; documents are kept."""
    with database_errors("The key could not be replaced."):
        require_project(user_id, project_id)
        api_key = new_api_key()
        (
            supabase.table("api_keys")
            .update({"key_string": api_key})
            .eq("user_id", user_id)
            .eq("tenant_id", project_id)
            .execute()
        )
    return {"id": project_id, "api_key": api_key}


@app.delete("/api/v1/projects/{project_id}")
def delete_project(project_id: str, user_id: str = Depends(verify_user)):
    """Delete a project, its key and all its documents."""
    with database_errors("The project could not be deleted."):
        require_project(user_id, project_id)
        # Documents first: if this fails, the project is still listed and can be retried.
        supabase.table("documents").delete().eq(
            "metadata->>tenant_id", project_id
        ).execute()
        (
            supabase.table("api_keys")
            .delete()
            .eq("user_id", user_id)
            .eq("tenant_id", project_id)
            .execute()
        )
    return {"message": "Project deleted."}

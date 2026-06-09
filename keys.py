import secrets
from fastapi import HTTPException, Security
from fastapi.security.api_key import APIKeyHeader
from core import app, supabase
from models import GenerateKeyRequest


@app.post("/api/v1/generate-key")
async def generate_api_key(
    request: GenerateKeyRequest,
    # This requires the user to pass the JWT they got from logging in
    token: str = Security(APIKeyHeader(name="Authorization")),
):
    try:
        # 1. Verify the user's JWT with Supabase to ensure they are logged in
        clean_token = token.replace("Bearer ", "").strip()
        user_response = supabase.auth.get_user(clean_token)
        user_id = user_response.user.id

        # 2. Generate a secure, random API Key prefix
        new_api_key = f"sk_live_{secrets.token_urlsafe(32)}"
        tenant_id = f"tenant_{user_id}_{secrets.token_hex(4)}"

        # 3. Save the new key to our PostgreSQL database
        supabase.table("api_keys").insert(
            {
                "key_string": new_api_key,
                "tenant_id": tenant_id,
                "developer_name": request.project_name,
                "user_id": user_id,  # Link the key to this specific user account
            }
        ).execute()

        return {
            "message": "Key generated successfully",
            "api_key": new_api_key,
            "project": request.project_name,
        }

    except Exception as e:
        # Print the exact error to your terminal
        print(f"DEBUG ERROR: {e}") 
        
        # Temporarily return the exact error to Postman
        raise HTTPException(
            status_code=500, detail=f"Actual Error: {str(e)}"
        )

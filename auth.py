from fastapi import HTTPException
from core import app, supabase
from models import UserCredentials


@app.post("/api/auth/register")
async def register_user(credentials: UserCredentials):
    try:
        response = supabase.auth.sign_up(
            {"email": credentials.email, "password": credentials.password}
        )

        if not getattr(response, "user", None):
            raise HTTPException(status_code=400, detail="Registration failed.")

        return {
            "message": "Registration successful. Please check your email to verify."
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/auth/login")
async def login_user(credentials: UserCredentials):
    try:
        response = supabase.auth.sign_in_with_password(
            {"email": credentials.email, "password": credentials.password}
        )

        return {
            "access_token": response.session.access_token,
            "user_id": response.user.id,
        }
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

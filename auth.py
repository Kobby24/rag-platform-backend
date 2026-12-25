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

        # Supabase returns a session only when email confirmation is turned off.
        session = getattr(response, "session", None)
        if session:
            return {
                "message": "Registration successful.",
                "access_token": session.access_token,
                "user_id": response.user.id,
            }

        return {
            "message": "Registration successful. Please check your email to verify."
        }
    except HTTPException:
        raise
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
    except Exception as e:
        if "email not confirmed" in str(e).lower():
            raise HTTPException(
                status_code=403,
                detail="Please verify your email first. Check your inbox for the link.",
            )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

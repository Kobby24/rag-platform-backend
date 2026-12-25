from fastapi import HTTPException

from core import app, auth_client, is_rejected_login, logger
from models import RefreshRequest, UserCredentials


def session_response(session) -> dict:
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "user_id": session.user.id,
    }


@app.post("/api/auth/register")
def register_user(credentials: UserCredentials):
    try:
        with auth_client() as auth:
            response = auth.sign_up(
                {"email": credentials.email, "password": credentials.password}
            )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not response.user:
        raise HTTPException(status_code=400, detail="Registration failed.")

    # Supabase returns a session only when email confirmation is turned off.
    if response.session:
        return {"message": "Registration successful."} | session_response(
            response.session
        )

    return {"message": "Registration successful. Please check your email to verify."}


@app.post("/api/auth/login")
def login_user(credentials: UserCredentials):
    try:
        with auth_client() as auth:
            response = auth.sign_in_with_password(
                {"email": credentials.email, "password": credentials.password}
            )
        return session_response(response.session)
    except Exception as e:
        if "email not confirmed" in str(e).lower():
            raise HTTPException(
                status_code=403,
                detail="Please verify your email first. Check your inbox for the link.",
            )
        raise HTTPException(status_code=401, detail="Invalid email or password.")


@app.post("/api/auth/refresh")
def refresh_login(request: RefreshRequest):
    """Swap a refresh token for a new login, so users stay signed in past an hour."""
    try:
        with auth_client() as auth:
            response = auth.refresh_session(request.refresh_token)
        return session_response(response.session)
    except Exception as e:
        if is_rejected_login(e):
            raise HTTPException(
                status_code=401, detail="Your session has expired. Please log in again."
            )
        logger.exception("Could not refresh a session")
        raise HTTPException(
            status_code=503, detail="Login could not be renewed. Please try again."
        )

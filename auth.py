from fastapi import HTTPException, Request

from core import app, auth_client, is_rejected_login, logger
from limits import limit_email, limit_login
from models import (
    ForgotPasswordRequest,
    RefreshRequest,
    ResetPasswordRequest,
    UserCredentials,
)


def session_response(session) -> dict:
    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "user_id": session.user.id,
    }


@app.post("/api/auth/register")
def register_user(credentials: UserCredentials, request: Request):
    limit_email(request, credentials.email)
    try:
        with auth_client() as auth:
            response = auth.sign_up(
                {"email": credentials.email, "password": credentials.password}
            )
    except Exception as e:
        # Supabase's own message explains problems such as a weak password.
        if is_rejected_login(e):
            raise HTTPException(status_code=400, detail=str(e))
        logger.exception("Could not register a user")
        raise HTTPException(
            status_code=503, detail="Sign up is not available right now. Please try again."
        )

    if not response.user:
        raise HTTPException(status_code=400, detail="Registration failed.")

    # Supabase returns a session only when email confirmation is turned off.
    if response.session:
        return {"message": "Registration successful."} | session_response(
            response.session
        )

    return {"message": "Registration successful. Please check your email to verify."}


@app.post("/api/auth/login")
def login_user(credentials: UserCredentials, request: Request):
    limit_login(request, credentials.email)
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
        if is_rejected_login(e):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        logger.exception("Could not log a user in")
        raise HTTPException(
            status_code=503, detail="Login is not available right now. Please try again."
        )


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


@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request):
    """Email a reset link. It opens the Site URL set in Supabase."""
    limit_email(request, body.email)
    try:
        with auth_client() as auth:
            auth.reset_password_for_email(body.email)
    except Exception as e:
        logger.exception("Could not send a password reset email")
        if not is_rejected_login(e):
            raise HTTPException(
                status_code=503, detail="The email could not be sent. Please try again."
            )
    # The same answer either way, so this cannot be used to find out who has an account.
    return {
        "message": "If that email has an account, we have sent a link to reset the password."
    }


@app.post("/api/auth/reset-password")
def reset_password(body: ResetPasswordRequest):
    """Set a new password with the tokens from the emailed link."""
    with auth_client() as auth:
        try:
            auth.set_session(body.access_token, body.refresh_token)
        except Exception:
            raise HTTPException(
                status_code=401,
                detail="This reset link has expired or was already used. Request a new one.",
            )
        try:
            auth.update_user({"password": body.password})
        except Exception as e:
            # Supabase's own message explains problems such as reusing the old password.
            if is_rejected_login(e):
                raise HTTPException(status_code=422, detail=str(e))
            logger.exception("Could not reset a password")
            raise HTTPException(
                status_code=503,
                detail="The password could not be changed. Please try again.",
            )
    return {"message": "Your password has been changed. Please log in."}

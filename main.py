"""Start the server with: uvicorn main:app

Routes are plain functions, not async, because they call blocking libraries.
FastAPI runs plain functions in threads, so one slow request does not hold up others.
"""

from core import app

# Importing these modules adds their routes to the app.
import auth
import chat
import files
import keys

__all__ = ["app", "auth", "chat", "files", "keys"]

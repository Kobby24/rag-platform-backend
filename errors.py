"""Log the real error and show users a safe one."""

from contextlib import contextmanager

from fastapi import HTTPException

from core import logger


@contextmanager
def database_errors(message: str):
    try:
        yield
    except HTTPException:
        raise
    except Exception:
        logger.exception(message)
        if "again" not in message:
            message += " Please try again."
        raise HTTPException(status_code=500, detail=message)


@contextmanager
def ai_errors(action: str):
    try:
        yield
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("The AI service could not %s", action)
        text = str(e)
        if "RESOURCE_EXHAUSTED" in text or "429" in text:
            detail = "The AI service is busy right now. Please try again in a minute."
        else:
            detail = f"The AI service could not {action}. Please try again."
        raise HTTPException(status_code=503, detail=detail)

"""Errors the dashboard shows under a particular form field."""
from fastapi import HTTPException, status


def field_error(field: str, message: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    """The same shape as FastAPI's validation errors, so the form puts `message` under `field`
    (the frontend reads loc, never the wording)."""
    return HTTPException(status_code, [{"loc": ["body", field], "msg": message, "type": "value_error"}])

import uuid

from fastapi import Header, Request


def workspace(x_workspace_id: uuid.UUID = Header()) -> uuid.UUID:
    """Anonymous isolation: each browser keeps a random ID. Not a replacement for login."""
    return x_workspace_id


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

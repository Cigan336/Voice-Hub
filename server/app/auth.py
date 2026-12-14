import secrets
from fastapi import Depends, HTTPException, Request, WebSocket, status


def _extract_bearer(header_value: str | None) -> str | None:
    if not header_value:
        return None
    parts = header_value.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip()


def is_token_valid(candidate: str | None, expected: str) -> bool:
    if not expected or not candidate:
        return False
    return secrets.compare_digest(candidate, expected)


def verify_http_token(request: Request) -> None:
    expected: str = request.app.state.settings.api_token
    token = _extract_bearer(request.headers.get("Authorization"))
    if not is_token_valid(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing bearer token",
        )


def verify_ws_token(websocket: WebSocket) -> bool:
    expected: str = websocket.app.state.settings.api_token
    token = _extract_bearer(websocket.headers.get("Authorization"))
    if not token:
        token = websocket.query_params.get("token")
    return is_token_valid(token, expected)

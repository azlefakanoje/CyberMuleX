"""Request-body size limit (ASGI middleware).

Without a limit, any client (including an unauthenticated one) could send an arbitrarily large body that the
API reads and parses in full before validation rejects it. This middleware stops that early:
  * a declared Content-Length above the limit is answered with 413 before any of the body is read;
  * a body without a length (chunked) is counted while it streams and stopped with 413 once it passes the
    limit, so it is never held in memory beyond that point.
The largest legitimate request (a 4,000-character note) is far below the default (Settings.max_request_body_bytes).
"""
from __future__ import annotations

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TOO_LARGE_DETAIL = "Request body too large."


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers") or ():
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = -1
                if declared < 0:
                    await JSONResponse({"detail": "Invalid Content-Length header."}, status_code=400)(scope, receive, send)
                    return
                if declared > self.max_bytes:
                    await JSONResponse({"detail": TOO_LARGE_DETAIL}, status_code=413)(scope, receive, send)
                    return
                break

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # Raised while the endpoint reads its body; FastAPI passes HTTPException through unchanged.
                    raise HTTPException(status_code=413, detail=TOO_LARGE_DETAIL)
            return message

        await self.app(scope, limited_receive, send)

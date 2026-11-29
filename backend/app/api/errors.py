"""Public API errors and request correlation."""

import logging
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException

from app.schemas.common import RoboBaseModel

logger = logging.getLogger(__name__)


class ErrorBody(RoboBaseModel):
    code: str
    message: str
    request_id: str
    details: Any = None


class ErrorEnvelope(RoboBaseModel):
    error: ErrorBody


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str, *, headers=None, details=None):
        super().__init__(status, message, headers)
        self.code = code
        self.details = details


def install_errors(app: FastAPI) -> None:
    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = uuid4().hex
        started = perf_counter()
        response = await call_next(request)
        duration_ms = (perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Server-Timing"] = f"app;dur={duration_ms:.2f}"
        if request.url.path.startswith("/api/v1/"):
            route = getattr(request.scope.get("route"), "path", "unmatched")
            logger.log(
                logging.WARNING if response.status_code >= 500 else logging.DEBUG,
                "request_id=%s method=%s route=%s status=%d duration_ms=%.2f",
                request.state.request_id,
                request.method,
                route,
                response.status_code,
                duration_ms,
            )
        return response

    def render(request, status, code, message, details=None, headers=None):
        error = {
            "code": code,
            "message": message,
            "requestId": request.state.request_id,
            "details": details,
        }
        return JSONResponse({"error": error}, status, headers=headers)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return render(
            request,
            exc.status_code,
            getattr(exc, "code", "HTTP_ERROR"),
            exc.detail,
            getattr(exc, "details", None),
            exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        fields = [{"location": list(error["loc"]), "type": error["type"]} for error in exc.errors()]
        return render(request, 422, "INVALID_INPUT", "Request validation failed.", fields)

    async def unavailable(request, exc):
        return render(request, 503, "STORAGE_UNAVAILABLE", "Storage is temporarily unavailable.")

    app.add_exception_handler(PyMongoError, unavailable)
    app.add_exception_handler(RedisError, unavailable)


class BodyLimit:
    """Bound incoming bodies, including chunked requests, before JSON parsing."""

    def __init__(self, app, maximum: int):
        self.app = app
        self.maximum = maximum

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunks.extend(message.get("body", b""))
            if len(chunks) > self.maximum:
                request_id = uuid4().hex
                response = JSONResponse(
                    {
                        "error": {
                            "code": "BODY_TOO_LARGE",
                            "message": "Request is too large.",
                            "requestId": request_id,
                            "details": None,
                        }
                    },
                    413,
                    headers={"X-Request-ID": request_id},
                )
                await response(scope, receive, send)
                return
            if not message.get("more_body"):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(chunks), "more_body": False}

        await self.app(scope, replay, send)

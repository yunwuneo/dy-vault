import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.security.redaction import redact_mapping, redact_text

logger = logging.getLogger(__name__)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any]


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None,
        *, headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.headers = headers
        self.code = code
        self.message = message
        self.details = details if isinstance(details, dict) else {}


def _response(error: AppError, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        headers=headers if headers is not None else error.headers,
        content={
            "error": {
                "code": error.code,
                "message": redact_text(error.message),
                "details": redact_mapping(jsonable_encoder(error.details)),
            }
        },
    )


def is_storage_request(request: Request) -> bool:
    path = request.url.path.removeprefix(request.scope.get("root_path", "").rstrip("/"))
    return path == "/api/v1/storage" or path.startswith("/api/v1/storage/")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_request: Request, error: AppError) -> JSONResponse:
        return _response(error)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException) -> JSONResponse:
        code = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
        return _response(
            AppError(
                error.status_code, code.get(error.status_code, "HTTP_ERROR"), str(error.detail)
            ),
            headers=error.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
        # Custom validators can interpolate submitted values in messages and context.
        issues = [
            {
                "loc": issue["loc"][:-1] if issue["type"] == "extra_forbidden" else issue["loc"],
                "type": issue["type"],
            }
            for issue in error.errors()
        ]
        return _response(
            AppError(422, "VALIDATION_ERROR", "Request validation failed", {"issues": issues})
        )

    @app.exception_handler(Exception)
    async def unknown_error(_request: Request, error: Exception) -> JSONResponse:
        logger.error("Unhandled application error (%s)", type(error).__name__)
        headers = {"Cache-Control": "no-store"} if is_storage_request(_request) else None
        return _response(AppError(500, "INTERNAL_ERROR", "Internal server error"), headers)

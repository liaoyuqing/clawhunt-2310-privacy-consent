"""ASGI entry point for the privacy policy and consent service."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .db import get_engine
from .iam_stub import IdentityError
from .mini_auth import router as mini_auth_router
from .privacy.router import router as privacy_router
from .privacy.service import PrivacyError

app = FastAPI(
    title="Member space mini program privacy API",
    version="1.0.0",
    description="Privacy policy versions, consent status and append-only consent records.",
)
app.include_router(privacy_router)
app.include_router(mini_auth_router)


@app.exception_handler(PrivacyError)
async def privacy_error_handler(_: Request, exc: PrivacyError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


@app.exception_handler(IdentityError)
async def identity_error_handler(_: Request, exc: IdentityError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


@app.get("/healthz")
def healthz() -> dict:
    with get_engine().connect() as connection:
        connection.execute(text("select 1"))
    return {"status": "ok"}

"""Google ID token and optional authorization-code sign-in routes."""

from __future__ import annotations

import logging
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.backend import AuthMount
from fast_domain.auth.csrf import validate_cookie_login_origin
from fast_domain.auth.google import GoogleIdentityError, verify_google_id_token
from fast_domain.auth.google_signin import (
    complete_google_login,
    exchange_authorization_code,
    raise_google_identity_error,
)
from fast_domain.auth.rate_limit import (
    build_ip_login_rate_limit_subject,
    build_rate_limit_response,
    check_login_rate_limit,
    record_login_failure,
)
from fast_domain.auth.schemas import (
    ErrorResponse,
    GoogleAuthCodeRequest,
    GoogleIDTokenRequest,
    RateLimitErrorResponse,
    TokenResponse,
)

logger = logging.getLogger(__name__)

GOOGLE_CODE_INVALID = "GOOGLE_CODE_INVALID"
GOOGLE_PKCE_REQUIRED = "GOOGLE_PKCE_REQUIRED"
GOOGLE_REDIRECT_URI_NOT_ALLOWED = "GOOGLE_REDIRECT_URI_NOT_ALLOWED"
GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE = "GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE"


def create_google_router(
    mount: AuthMount,
    *,
    path: str,
    allow_signup: bool,
    signup_role: str,
    client_id: str,
    client_secret: str | None = None,
    allowed_redirect_uris: list[str] | None = None,
    require_pkce: bool | None = None,
    require_nonce: bool | None = None,
) -> APIRouter:
    """Create Google ID token and optional authorization-code sign-in routes.

    ``require_pkce`` / ``require_nonce`` left as ``None`` fall back to the
    global ``google_require_pkce`` / ``google_require_nonce`` at request time,
    so a caller that omits them never silently disables a global requirement.
    """
    router = APIRouter()

    @router.post(
        path,
        dependencies=[Depends(validate_cookie_login_origin)],
        response_model=TokenResponse,
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid Google ID token"},
            403: {"model": ErrorResponse, "description": "Google account rejected"},
            503: {"model": ErrorResponse, "description": "Google JWKS unavailable"},
            429: {
                "model": RateLimitErrorResponse,
                "description": "Too many failed sign-in attempts",
            },
        },
        summary="Google ID token sign-in",
        description="Signs in or provisions a user with a Google Identity Services credential.",
    )
    async def google_id_token_login(
        payload: GoogleIDTokenRequest,
        request: Request,
        response: Response,
        session: AsyncSession = Depends(get_async_db_session),
    ) -> TokenResponse | JSONResponse:
        auth_config = load_auth_runtime().auth
        rate_limit_subject = build_ip_login_rate_limit_subject(request, auth_config)
        rate_limit_decision = await check_login_rate_limit(
            rate_limit_subject,
            auth_config,
        )
        if rate_limit_decision is not None:
            return build_rate_limit_response(rate_limit_decision, auth_config)

        try:
            identity = await verify_google_id_token(
                payload.id_token,
                auth_config=auth_config,
                expected_nonce=payload.nonce,
                client_id=client_id,
                require_nonce=require_nonce,
            )
        except GoogleIdentityError as exc:
            await raise_google_identity_error(
                exc,
                rate_limit_subject=rate_limit_subject,
                auth_config=auth_config,
            )

        return await complete_google_login(
            identity,
            response=response,
            session=session,
            auth_config=auth_config,
            mount=mount,
            rate_limit_subject=rate_limit_subject,
            allow_signup=allow_signup,
            signup_role=signup_role,
        )

    if client_secret:
        @router.post(
            f"{path}/code",
            dependencies=[Depends(validate_cookie_login_origin)],
            response_model=TokenResponse,
            status_code=status.HTTP_200_OK,
            responses={
                400: {
                    "model": ErrorResponse,
                    "description": "Invalid Google authorization code",
                },
                403: {"model": ErrorResponse, "description": "Google account rejected"},
                503: {
                    "model": ErrorResponse,
                    "description": "Google token endpoint unavailable",
                },
                429: {
                    "model": RateLimitErrorResponse,
                    "description": "Too many failed sign-in attempts",
                },
            },
            summary="Google authorization code sign-in",
            description="Signs in or provisions a user with a Google OAuth authorization code.",
        )
        async def google_auth_code_login(
            payload: GoogleAuthCodeRequest,
            request: Request,
            response: Response,
            session: AsyncSession = Depends(get_async_db_session),
        ) -> TokenResponse | JSONResponse:
            auth_config = load_auth_runtime().auth
            rate_limit_subject = build_ip_login_rate_limit_subject(request, auth_config)
            rate_limit_decision = await check_login_rate_limit(
                rate_limit_subject,
                auth_config,
            )
            if rate_limit_decision is not None:
                return build_rate_limit_response(rate_limit_decision, auth_config)
            if payload.redirect_uri not in (allowed_redirect_uris or []):
                await record_login_failure(rate_limit_subject, auth_config)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=GOOGLE_REDIRECT_URI_NOT_ALLOWED,
                )
            effective_require_pkce = (
                auth_config.google_require_pkce if require_pkce is None else require_pkce
            )
            if effective_require_pkce and (
                payload.code_verifier is None
                or re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", payload.code_verifier) is None
            ):
                await record_login_failure(rate_limit_subject, auth_config)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=GOOGLE_PKCE_REQUIRED,
                )
            exchange_data = {
                "grant_type": "authorization_code",
                "code": payload.code,
                "redirect_uri": payload.redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            }
            if payload.code_verifier:
                exchange_data["code_verifier"] = payload.code_verifier
            try:
                token_response, token_payload = await exchange_authorization_code(
                    auth_config.google_token_endpoint,
                    exchange_data,
                )
            except httpx.RequestError as exc:
                logger.info(
                    "Google token endpoint unavailable",
                    extra={"error_type": type(exc).__name__},
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE,
                ) from exc
            if token_response.status_code >= 500:
                logger.info(
                    "Google token endpoint unavailable",
                    extra={"status_code": token_response.status_code},
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE,
                )
            if token_response.status_code >= 400:
                error_code = (
                    token_payload.get("error") if token_payload is not None else None
                )
                logger.info(
                    "Google authorization code rejected",
                    extra={"google_error": error_code},
                )
                await record_login_failure(rate_limit_subject, auth_config)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=GOOGLE_CODE_INVALID,
                )
            try:
                id_token = token_payload["id_token"]
            except (KeyError, TypeError) as exc:
                await record_login_failure(rate_limit_subject, auth_config)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=GOOGLE_CODE_INVALID,
                ) from exc
            try:
                identity = await verify_google_id_token(
                    id_token,
                    auth_config=auth_config,
                    expected_nonce=payload.nonce,
                    client_id=client_id,
                    require_nonce=require_nonce,
                )
            except GoogleIdentityError as exc:
                await raise_google_identity_error(
                    exc,
                    rate_limit_subject=rate_limit_subject,
                    auth_config=auth_config,
                )
            return await complete_google_login(
                identity,
                response=response,
                session=session,
                auth_config=auth_config,
                mount=mount,
                rate_limit_subject=rate_limit_subject,
                allow_signup=allow_signup,
                signup_role=signup_role,
            )

    return router


__all__ = [
    "GOOGLE_CODE_INVALID",
    "GOOGLE_PKCE_REQUIRED",
    "GOOGLE_REDIRECT_URI_NOT_ALLOWED",
    "GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE",
    "create_google_router",
]

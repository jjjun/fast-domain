"""Google ID token and optional authorization-code sign-in routes."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Any, NoReturn

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from repom.database import get_async_db_session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import AuthMount, apply_login_cookie, get_jwt_strategy
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_HTTP_TIMEOUT_SECONDS,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentity,
    GoogleIdentityError,
    verify_google_id_token,
)
from fast_domain.auth.jwt import FastDomainJWTStrategy, get_token_expiration_metadata
from fast_domain.auth.manager import get_password_helper
from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.normalization import (
    derive_display_name,
    normalize_email,
    normalize_role,
)
from fast_domain.auth.rate_limit import (
    LoginRateLimitSubject,
    build_ip_login_rate_limit_subject,
    build_rate_limit_response,
    check_login_rate_limit,
    record_login_failure,
    record_login_success,
)
from fast_domain.auth.schemas import (
    ErrorResponse,
    GoogleAuthCodeRequest,
    GoogleIDTokenRequest,
    RateLimitErrorResponse,
    TokenResponse,
)
from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_async_httpx_client

logger = logging.getLogger(__name__)

GOOGLE_ACCOUNT_NOT_REGISTERED = "GOOGLE_ACCOUNT_NOT_REGISTERED"
GOOGLE_ACCOUNT_INACTIVE = "GOOGLE_ACCOUNT_INACTIVE"
GOOGLE_ACCOUNT_ROLE_NOT_ALLOWED = "GOOGLE_ACCOUNT_ROLE_NOT_ALLOWED"
GOOGLE_CODE_INVALID = "GOOGLE_CODE_INVALID"
GOOGLE_REDIRECT_URI_NOT_ALLOWED = "GOOGLE_REDIRECT_URI_NOT_ALLOWED"
GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE = "GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE"


async def _exchange_authorization_code(
    token_endpoint: str,
    exchange_data: dict[str, str],
) -> tuple[httpx.Response, Any]:
    async with build_routed_async_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=GOOGLE_HTTP_TIMEOUT_SECONDS,
    ) as http_client:
        token_response = await http_client.post(token_endpoint, data=exchange_data)
    if token_response.status_code >= 500:
        return token_response, None
    try:
        return token_response, token_response.json()
    except ValueError:
        return token_response, None


async def _resolve_google_user(
    session: AsyncSession,
    *,
    subject: str,
    email: str,
    tenant: str,
) -> tuple[User | None, OAuthAccount | None]:
    link = await session.scalar(
        select(OAuthAccount).where(
            OAuthAccount.tenant == tenant,
            OAuthAccount.provider == "google",
            OAuthAccount.subject == subject,
        )
    )
    if link is not None:
        return await session.get(User, link.user_id), link

    normalized_email = normalize_email(email)
    user = await session.scalar(
        select(User).where(
            User.tenant == tenant,
            User.email == normalized_email,
        )
    )
    if user is None:
        return None, None

    link = OAuthAccount(
        user_id=user.id,
        tenant=tenant,
        provider="google",
        subject=subject,
        email=normalized_email,
    )
    session.add(link)
    return user, link


async def _complete_google_login(
    identity: GoogleIdentity,
    *,
    response: Response,
    session: AsyncSession,
    auth_config: AuthConfig,
    mount: AuthMount,
    rate_limit_subject: LoginRateLimitSubject,
    allow_signup: bool,
    signup_role: str,
    normalized_sign_in_roles: frozenset[str] | None,
) -> TokenResponse:
    provisioned = False
    normalized_email = normalize_email(identity.email)
    for attempt in range(3):
        try:
            user, link = await _resolve_google_user(
                session,
                subject=identity.subject,
                email=normalized_email,
                tenant=mount.tenant,
            )
            created = False
            if user is None:
                if not allow_signup:
                    await record_login_failure(rate_limit_subject, auth_config)
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=GOOGLE_ACCOUNT_NOT_REGISTERED,
                    )
                user = User(
                    email=normalized_email,
                    hashed_password=get_password_helper().hash(secrets.token_urlsafe(48)),
                    is_active=True,
                    is_superuser=False,
                    is_verified=True,
                    role=normalize_role(signup_role),
                    display_name=derive_display_name(normalized_email, identity.name),
                    tenant=mount.tenant,
                )
                session.add(user)
                await session.flush()
                link = OAuthAccount(
                    user_id=user.id,
                    tenant=mount.tenant,
                    provider="google",
                    subject=identity.subject,
                    email=normalized_email,
                )
                session.add(link)
                created = True
            if not user.is_active:
                await session.rollback()
                await record_login_failure(rate_limit_subject, auth_config)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=GOOGLE_ACCOUNT_INACTIVE,
                )
            if (
                normalized_sign_in_roles is not None
                and normalize_role(user.role) not in normalized_sign_in_roles
            ):
                await session.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=GOOGLE_ACCOUNT_ROLE_NOT_ALLOWED,
                )
            now = datetime.now(timezone.utc)
            if link is not None:
                link.email = normalized_email
                link.last_login_at = now
                session.add(link)
            await session.commit()
            await session.refresh(user)
            provisioned = created
            break
        except IntegrityError:
            await session.rollback()
            if attempt == 2:
                raise
    if provisioned:
        logger.info(
            "Google account provisioned",
            extra={"user_id": user.id, "role": user.role},
        )
    await record_login_success(rate_limit_subject, auth_config)
    strategy = get_jwt_strategy(mount.tenant)
    if isinstance(strategy, FastDomainJWTStrategy):
        token, expiration_metadata = await strategy.write_token_with_metadata(user)
    else:
        token = await strategy.write_token(user)
        expiration_metadata = get_token_expiration_metadata(token)
    apply_login_cookie(response, token, mount)
    csrf_token = issue_csrf_token(token) if auth_config.enable_cookie else None
    if csrf_token:
        response.headers[CSRF_HEADER_NAME] = csrf_token
        response.set_cookie(
            key=mount.csrf_cookie_name,
            value=csrf_token,
            max_age=auth_config.csrf_token_ttl_seconds,
            httponly=False,
            secure=auth_config.cookie_secure,
            samesite=auth_config.cookie_samesite,
        )
    logger.debug("Google ID token sign-in succeeded", extra={"sub": identity.subject})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        csrf_token=csrf_token,
        **expiration_metadata,
    )


async def _raise_google_identity_error(
    error: GoogleIdentityError,
    *,
    rate_limit_subject: LoginRateLimitSubject,
    auth_config: AuthConfig,
) -> NoReturn:
    if error.reason == GOOGLE_JWKS_UNAVAILABLE:
        error_status = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        await record_login_failure(rate_limit_subject, auth_config)
        error_status = (
            status.HTTP_403_FORBIDDEN
            if error.reason in {GOOGLE_EMAIL_NOT_VERIFIED, GOOGLE_DOMAIN_NOT_ALLOWED}
            else status.HTTP_400_BAD_REQUEST
        )
    raise HTTPException(status_code=error_status, detail=error.reason) from error


def create_google_router(
    mount: AuthMount,
    *,
    path: str,
    allow_signup: bool,
    signup_role: str,
    client_id: str,
    sign_in_roles: frozenset[str] | None = None,
    client_secret: str | None = None,
    allowed_redirect_uris: list[str] | None = None,
) -> APIRouter:
    """Create Google ID token and optional authorization-code sign-in routes."""
    router = APIRouter()
    normalized_sign_in_roles = (
        frozenset(normalize_role(role) for role in sign_in_roles)
        if sign_in_roles is not None
        else None
    )

    @router.post(
        path,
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
        auth_config = load_auth_config_or_default().auth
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
            )
        except GoogleIdentityError as exc:
            await _raise_google_identity_error(
                exc,
                rate_limit_subject=rate_limit_subject,
                auth_config=auth_config,
            )

        return await _complete_google_login(
            identity,
            response=response,
            session=session,
            auth_config=auth_config,
            mount=mount,
            rate_limit_subject=rate_limit_subject,
            allow_signup=allow_signup,
            signup_role=signup_role,
            normalized_sign_in_roles=normalized_sign_in_roles,
        )

    if client_secret:
        @router.post(
            f"{path}/code",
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
            auth_config = load_auth_config_or_default().auth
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
                token_response, token_payload = await _exchange_authorization_code(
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
                )
            except GoogleIdentityError as exc:
                await _raise_google_identity_error(
                    exc,
                    rate_limit_subject=rate_limit_subject,
                    auth_config=auth_config,
                )
            return await _complete_google_login(
                identity,
                response=response,
                session=session,
                auth_config=auth_config,
                mount=mount,
                rate_limit_subject=rate_limit_subject,
                allow_signup=allow_signup,
                signup_role=signup_role,
                normalized_sign_in_roles=normalized_sign_in_roles,
            )

    return router


__all__ = [
    "GOOGLE_CODE_INVALID",
    "GOOGLE_REDIRECT_URI_NOT_ALLOWED",
    "GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE",
    "create_google_router",
]

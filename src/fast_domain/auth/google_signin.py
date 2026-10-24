"""Google sign-in service: identity resolution, provisioning, and login completion.

Split out of ``api/routes/google.py`` so the route module only wires HTTP
handlers to this service; every function here takes explicit arguments
(session, mount, auth config, identity, rate-limit subject, signup settings)
and does not read global config.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Any, NoReturn

import httpx
from fastapi import HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.backend import (
    AuthMount,
    apply_csrf_cookie,
    apply_login_cookie,
    get_jwt_strategy,
)
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_HTTP_TIMEOUT_SECONDS,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentity,
    GoogleIdentityError,
)
from fast_domain.auth.jwt import FastDomainJWTStrategy, get_token_expiration_metadata
from fast_domain.auth.manager import hash_password_async
from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.normalization import (
    derive_display_name,
    normalize_email,
    normalize_role,
)
from fast_domain.auth.rate_limit import (
    LoginRateLimitSubject,
    record_login_failure,
    record_login_success,
)
from fast_domain.auth.reclaim import reclaim_unverified_user_async
from fast_domain.auth.schemas import TokenResponse
from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_async_httpx_client
from fast_domain.exceptions import is_unique_violation

logger = logging.getLogger(__name__)

GOOGLE_ACCOUNT_NOT_REGISTERED = "GOOGLE_ACCOUNT_NOT_REGISTERED"
GOOGLE_ACCOUNT_INACTIVE = "GOOGLE_ACCOUNT_INACTIVE"


async def exchange_authorization_code(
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


async def resolve_google_user(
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

    return user, None


async def complete_google_login(
    identity: GoogleIdentity,
    *,
    response: Response,
    session: AsyncSession,
    auth_config: AuthConfig,
    mount: AuthMount,
    rate_limit_subject: LoginRateLimitSubject,
    allow_signup: bool,
    signup_role: str,
) -> TokenResponse:
    provisioned = False
    reclaimed_account = False
    reclaimed_account_branch = None
    normalized_email = normalize_email(identity.email)
    for attempt in range(3):
        try:
            user, link = await resolve_google_user(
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
                    hashed_password=await hash_password_async(secrets.token_urlsafe(48)),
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
            branch = "existing_link" if link is not None else "email_match"
            reclaimed = await reclaim_unverified_user_async(user)
            if reclaimed:
                session.add(user)
            if link is None:
                link = OAuthAccount(
                    user_id=user.id,
                    tenant=mount.tenant,
                    provider="google",
                    subject=identity.subject,
                    email=normalized_email,
                )
                session.add(link)
            now = datetime.now(timezone.utc)
            if link is not None:
                link.email = normalized_email
                link.last_login_at = now
                session.add(link)
            await session.commit()
            await session.refresh(user)
            provisioned = created
            reclaimed_account = reclaimed
            reclaimed_account_branch = branch if reclaimed else None
            break
        except IntegrityError as exc:
            await session.rollback()
            if attempt == 2 or not is_unique_violation(exc):
                raise
    if provisioned:
        logger.info(
            "Google account provisioned",
            extra={"user_id": user.id, "role": user.role},
        )
    if reclaimed_account:
        logger.info(
            "Google account reclaimed",
            extra={
                "user_id": user.id,
                "tenant": user.tenant,
                "branch": reclaimed_account_branch,
            },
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
        apply_csrf_cookie(response, csrf_token, mount)
    logger.debug("Google ID token sign-in succeeded", extra={"sub": identity.subject})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        csrf_token=csrf_token,
        **expiration_metadata,
    )


async def raise_google_identity_error(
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


__all__ = [
    "GOOGLE_ACCOUNT_INACTIVE",
    "GOOGLE_ACCOUNT_NOT_REGISTERED",
    "complete_google_login",
    "exchange_authorization_code",
    "raise_google_identity_error",
    "resolve_google_user",
]

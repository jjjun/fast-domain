"""Credential reclaim helpers for verified external identities."""

from __future__ import annotations

import secrets

from fast_domain.auth.manager import get_password_helper, hash_password_async
from fast_domain.auth.models import User, revoke_user_tokens


def reclaim_unverified_user(user: User) -> bool:
    """Invalidate existing credentials and mark an unverified account verified."""
    if user.is_verified:
        return False

    revoke_user_tokens(user)
    user.hashed_password = get_password_helper().hash(secrets.token_urlsafe(48))
    user.is_verified = True
    return True


async def reclaim_unverified_user_async(user: User) -> bool:
    """Async variant of ``reclaim_unverified_user`` that hashes off the event loop."""
    if user.is_verified:
        return False

    revoke_user_tokens(user)
    user.hashed_password = await hash_password_async(secrets.token_urlsafe(48))
    user.is_verified = True
    return True

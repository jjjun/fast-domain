"""JWKS route."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Response, status

from fast_domain.auth.jwt import public_key_to_jwk


def create_jwks_router(
    *,
    enabled: bool,
    path: str,
    cache_control: str,
    algorithm: str,
    public_key: str | None,
    key_id: str | None,
    algorithm_is_asymmetric: Callable[[str], bool],
) -> APIRouter:
    """Create the JWKS route when public asymmetric JWT configuration is available."""
    router = APIRouter()
    if not (enabled and public_key and algorithm_is_asymmetric(algorithm)):
        return router

    @router.get(
        path,
        status_code=status.HTTP_200_OK,
        tags=["Authentication"],
        summary="JSON Web Key Set",
        description="Returns public signing keys for access token verification.",
    )
    async def jwks(response: Response) -> dict:
        response.headers["Cache-Control"] = cache_control
        return {
            "keys": [
                public_key_to_jwk(
                    public_key,
                    algorithm=algorithm,
                    key_id=key_id,
                )
            ]
        }

    return router


__all__ = ["create_jwks_router"]

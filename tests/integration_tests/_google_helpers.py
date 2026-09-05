"""Shared fixtures and client builders for the Google sign-in test modules."""

import pytest
from fastapi import FastAPI

from fast_domain.auth.google import GoogleIdentity
from fast_domain.auth.rate_limit import reset_login_rate_limit_store


@pytest.fixture(autouse=True)
def reset_rate_limit_store():
    reset_login_rate_limit_store()
    yield
    reset_login_rate_limit_store()


def _google_identity(
    *,
    subject="google-subject",
    email="test@test.com",
    name="Test User",
):
    return GoogleIdentity(
        subject=subject,
        email=email,
        email_verified=True,
        hd=None,
        name=name,
        picture=None,
    )


def _configured_google_client(
    auth_client_factory,
    test_config,
    *,
    auth_overrides=None,
):
    from fast_domain.auth.api.routes import create_auth_router

    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_enable": True,
        "google_allow_signup": False,
        "google_allow_signup_in_production": False,
        "google_signup_role": None,
        "google_client_id": "google-client-id",
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    test_config.auth.enable = True
    for key, value in auth_config.items():
        setattr(test_config.auth, key, value)

    app = FastAPI()
    app.include_router(create_auth_router())
    return auth_client_factory(app, auth_config=auth_config)


def _configured_google_profile_client(
    auth_client_factory,
    test_config,
    *,
    profiles,
    auth_overrides=None,
):
    from fast_domain.auth.api.routes import create_auth_router

    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_enable": False,
        "google_allow_signup": False,
        "google_client_id": "global-google-client-id",
        "google_signup_profiles": profiles,
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    test_config.auth.enable = True
    for key, value in auth_config.items():
        setattr(test_config.auth, key, value)

    app = FastAPI()
    app.include_router(create_auth_router())
    return auth_client_factory(app, auth_config=auth_config)

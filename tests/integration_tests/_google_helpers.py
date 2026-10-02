"""Shared fixtures and client builders for the Google sign-in test modules."""

from fast_domain.auth.google import GoogleIdentity
from fast_domain.testing import default_google_profile
from tests.support.auth import build_auth_app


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
    profile_overrides=None,
):
    profile = default_google_profile(**(profile_overrides or {}))
    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_client_id": "google-client-id",
        "google_signup_profiles": [profile],
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(app, auth_config=auth_config)


def _configured_google_profile_client(
    auth_client_factory,
    test_config,
    *,
    profiles,
    auth_overrides=None,
):
    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_client_id": "global-google-client-id",
        "google_signup_profiles": profiles,
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(app, auth_config=auth_config)

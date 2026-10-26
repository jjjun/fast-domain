"""Unit tests for off-event-loop password hashing and ``UserManager.authenticate``."""

import asyncio
import threading
import time
import weakref
from types import SimpleNamespace

import pytest
from fastapi_users import exceptions

from fast_domain.auth import manager
from fast_domain.auth.manager import (
    get_password_helper,
    get_user_manager_for,
    hash_password_async,
    verify_and_update_password_async,
)
from fast_domain.auth.models import User
from fast_domain.auth.reclaim import reclaim_unverified_user_async
from fast_domain.auth.schemas import UserCreate

EMAIL = "hashing@example.com"
PASSWORD = "password123"


@pytest.fixture(autouse=True)
def _auth_secret(test_config):
    test_config.auth.secret_key = "test-auth-password-hashing-secret"


@pytest.fixture
def hashing_threads(monkeypatch):
    """Record the threads that run ``PasswordHelper.hash`` and ``verify_and_update``."""
    helper = get_password_helper()
    threads: list[threading.Thread] = []
    real_hash = helper.hash
    real_verify_and_update = helper.verify_and_update

    def recording_hash(password):
        threads.append(threading.current_thread())
        return real_hash(password)

    def recording_verify_and_update(password, hashed_password):
        threads.append(threading.current_thread())
        return real_verify_and_update(password, hashed_password)

    monkeypatch.setattr(helper, "hash", recording_hash)
    monkeypatch.setattr(helper, "verify_and_update", recording_verify_and_update)
    return threads


async def _manager_with_user(async_db_test):
    user_manager = await get_user_manager_for("default")(session=async_db_test)
    user = await user_manager.create(
        UserCreate(email=EMAIL, password=PASSWORD, display_name="Hashing User", role="user")
    )
    return user_manager, user


def _credentials(username=EMAIL, password=PASSWORD):
    return SimpleNamespace(username=username, password=password)


async def test_create_hashes_once_off_the_event_loop(async_db_test, hashing_threads):
    user_manager = await get_user_manager_for("default")(session=async_db_test)

    user = await user_manager.create(
        UserCreate(email=EMAIL, password=PASSWORD, display_name="Hashing User", role="user")
    )

    assert len(hashing_threads) == 1
    assert hashing_threads[0] is not threading.current_thread()
    verified, _ = get_password_helper().verify_and_update(PASSWORD, user.hashed_password)
    assert verified is True


async def test_create_with_existing_email_fails_before_hashing(async_db_test, hashing_threads):
    user_manager, _ = await _manager_with_user(async_db_test)
    hashing_threads.clear()

    with pytest.raises(exceptions.UserAlreadyExists):
        await user_manager.create(
            UserCreate(email=EMAIL, password=PASSWORD, display_name="Duplicate", role="user")
        )

    assert hashing_threads == []


async def test_authenticate_accepts_correct_password_off_the_event_loop(
    async_db_test, hashing_threads
):
    user_manager, user = await _manager_with_user(async_db_test)
    hashing_threads.clear()

    authenticated = await user_manager.authenticate(_credentials())

    assert authenticated is not None
    assert authenticated.id == user.id
    assert hashing_threads
    assert threading.main_thread() not in hashing_threads
    assert threading.current_thread() not in hashing_threads


async def test_authenticate_rejects_wrong_password(async_db_test):
    user_manager, _ = await _manager_with_user(async_db_test)

    assert await user_manager.authenticate(_credentials(password="wrong-password")) is None


async def test_authenticate_unknown_email_still_hashes_off_the_event_loop(
    async_db_test, hashing_threads
):
    user_manager = await get_user_manager_for("default")(session=async_db_test)

    assert await user_manager.authenticate(_credentials(username="nobody@example.com")) is None

    assert len(hashing_threads) == 1
    assert hashing_threads[0] is not threading.current_thread()


async def test_authenticate_stores_upgraded_hash(async_db_test, monkeypatch):
    user_manager, user = await _manager_with_user(async_db_test)
    monkeypatch.setattr(
        get_password_helper(),
        "verify_and_update",
        lambda password, hashed_password: (True, "upgraded-hash"),
    )

    authenticated = await user_manager.authenticate(_credentials())

    assert authenticated is not None
    await async_db_test.refresh(user)
    assert user.hashed_password == "upgraded-hash"


async def test_authenticate_returns_none_for_unsupported_hash_format(async_db_test):
    user_manager, user = await _manager_with_user(async_db_test)
    user.hashed_password = "$2b$12$" + "a" * 53
    async_db_test.add(user)
    await async_db_test.commit()

    assert await user_manager.authenticate(_credentials()) is None


async def test_hash_password_async_does_not_block_the_event_loop(monkeypatch):
    helper = get_password_helper()

    def slow_hash(password):
        time.sleep(0.3)
        return "slow-hash"

    monkeypatch.setattr(helper, "hash", slow_hash)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker_task = asyncio.create_task(ticker())
    try:
        assert await hash_password_async("secret") == "slow-hash"
    finally:
        ticker_task.cancel()

    # A blocked loop would not have run the ticker at all during the 0.3 s hash.
    assert ticks >= 5


async def test_password_hashing_concurrency_is_capped(monkeypatch):
    helper = get_password_helper()
    limit = 2
    monkeypatch.setattr(manager, "PASSWORD_HASH_CONCURRENCY", limit)
    monkeypatch.setattr(manager, "_password_hash_semaphores", weakref.WeakKeyDictionary())
    lock = threading.Lock()
    running = 0
    peak = 0

    def tracked(*args):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return "hash"

    monkeypatch.setattr(helper, "hash", tracked)
    monkeypatch.setattr(helper, "verify_and_update", lambda *args: (tracked(), None))

    await asyncio.gather(
        *[hash_password_async("secret") for _ in range(6)],
        *[verify_and_update_password_async("secret", "hash") for _ in range(6)],
    )

    assert peak == limit


async def test_reclaim_unverified_user_async_hashes_off_the_event_loop(hashing_threads):
    user = User(
        email="reclaim-async@example.com",
        hashed_password="old-hash",
        display_name="Reclaim User",
        role="user",
        tenant="default",
        is_verified=False,
    )
    old_token_version = user.token_version

    assert await reclaim_unverified_user_async(user) is True

    assert user.is_verified is True
    assert user.hashed_password != "old-hash"
    assert user.token_version != old_token_version
    assert len(hashing_threads) == 1
    assert hashing_threads[0] is not threading.current_thread()


async def test_reclaim_unverified_user_async_skips_verified_user(hashing_threads):
    user = User(
        email="verified-async@example.com",
        hashed_password="old-hash",
        display_name="Verified User",
        role="user",
        tenant="default",
        is_verified=True,
    )

    assert await reclaim_unverified_user_async(user) is False

    assert user.hashed_password == "old-hash"
    assert hashing_threads == []

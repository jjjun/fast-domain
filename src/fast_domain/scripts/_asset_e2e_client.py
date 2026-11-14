"""Shared HTTP primitives for asset runtime E2E scripts."""

from __future__ import annotations

import json
import time
from typing import Any, Iterable

import httpx


class CheckFailure(RuntimeError):
    """Raised when a runtime E2E assertion fails."""


DEFAULT_DOWNLOAD_STATUS_POLL_INTERVAL_SECONDS = 2.0


def parse_json_stdout(stdout: str) -> dict[str, Any]:
    """Read the final JSON object emitted by a task command."""
    for line in reversed(stdout.splitlines()):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    raise CheckFailure("task stdout did not contain a JSON object")


def require_status(
    response: httpx.Response,
    expected: int | Iterable[int],
    *,
    label: str,
) -> None:
    expected_set = {expected} if isinstance(expected, int) else set(expected)
    if response.status_code in expected_set:
        return
    raise CheckFailure(
        f"{label} failed: expected HTTP {sorted(expected_set)}, "
        f"got {response.status_code}: {response.text[:1000]}"
    )


def json_object(response: httpx.Response, *, label: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as exc:
        raise CheckFailure(f"{label} did not return JSON") from exc
    if not isinstance(data, dict):
        raise CheckFailure(f"{label} JSON response must be an object")
    return data


def item(data: dict[str, Any], *, label: str) -> dict[str, Any]:
    result = data.get("item")
    if not isinstance(result, dict):
        raise CheckFailure(f"{label} response did not include item object")
    return result


def post_login(client: httpx.Client, *, email: str, password: str) -> httpx.Response:
    """POST the admin credentials to `/auth/login`, never following a redirect.

    A redirect answer is returned to the caller as-is, so the password form is not
    re-sent to wherever the server points. This overrides the client's own
    `follow_redirects` setting for the login request only.
    """
    return client.post(
        "/auth/login",
        data={"username": email, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


def login(client: httpx.Client, *, email: str, password: str) -> None:
    response = post_login(client, email=email, password=password)
    require_status(response, 200, label="login")
    access_token = json_object(response, label="login").get("access_token")
    if isinstance(access_token, str) and access_token:
        client.headers["Authorization"] = f"Bearer {access_token}"


def fetch_runtime_info(client: httpx.Client) -> tuple[dict[str, Any], str]:
    """Fetch `/info` and return (assets_info, app.root_path)."""
    response = client.get("/info", params={"include_assets_fs": "false"})
    require_status(response, 200, label="runtime info")
    data = json_object(response, label="runtime info")
    app_info = data.get("app", {}) if isinstance(data.get("app"), dict) else {}
    assets_info = data.get("assets", {}) if isinstance(data.get("assets"), dict) else {}
    return assets_info, app_info.get("root_path", "")


def run_task_sync(
    client: httpx.Client,
    *,
    task_name: str,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    response = client.post(
        f"/tasks/{task_name}/run",
        params={"mode": "sync"},
        json={"parameters": parameters},
    )
    require_status(response, 200, label=f"run task {task_name}")
    data = json_object(response, label=f"run task {task_name}")
    if data.get("status") != "success":
        raise CheckFailure(
            f"task {task_name} did not succeed: "
            f"{data.get('error_type', '')} {data.get('error_message', '')}"
        )
    return data


def get_asset_item(client: httpx.Client, *, asset_id: int) -> dict[str, Any]:
    response = client.get(f"/assets/items/{asset_id}")
    require_status(response, 200, label=f"read asset {asset_id}")
    return item(
        json_object(response, label=f"read asset {asset_id}"),
        label=f"read asset {asset_id}",
    )


def wait_for_download_status(
    client: httpx.Client,
    *,
    asset_id: int,
    terminal_statuses: Iterable[str],
    timeout_seconds: float,
    poll_interval_seconds: float = DEFAULT_DOWNLOAD_STATUS_POLL_INTERVAL_SECONDS,
) -> dict[str, Any]:
    """Poll an asset until its download_status reaches a terminal value or times out."""
    terminal = set(terminal_statuses)
    deadline = time.monotonic() + timeout_seconds
    while True:
        current = get_asset_item(client, asset_id=asset_id)
        status = current.get("download_status")
        if status in terminal:
            return current
        if time.monotonic() >= deadline:
            raise CheckFailure(
                f"asset {asset_id} download_status did not reach {sorted(terminal)} "
                f"within {timeout_seconds:g}s: last status={status} "
                f"error={current.get('download_error')}"
            )
        time.sleep(poll_interval_seconds)


def probe_media_url(client: httpx.Client, *, url: str, max_bytes: int) -> int:
    total = 0
    with client.stream("GET", url) as response:
        require_status(response, 200, label=f"media GET {url}")
        for chunk in response.iter_bytes(chunk_size=min(max_bytes, 8192)):
            if chunk:
                total += len(chunk)
                if total >= max_bytes:
                    break
    if total <= 0:
        raise CheckFailure(f"media endpoint returned no bytes: {url}")
    return total


def soft_delete_asset(client: httpx.Client, *, asset_id: int) -> None:
    require_status(client.delete(f"/assets/items/{asset_id}"), 200, label=f"soft delete asset {asset_id}")


def purge_asset(client: httpx.Client, *, asset_id: int) -> dict[str, Any]:
    data = run_task_sync(
        client,
        task_name="assets.purge",
        parameters={"asset_ids": str(asset_id), "retention_days": 0},
    )
    return parse_json_stdout(str(data.get("stdout", "")))


def verify_purge_result(
    result: dict[str, Any], *, asset_id: int, require_file_deleted: bool = True
) -> None:
    if result.get("retention_days") != 0:
        raise CheckFailure(f"purge did not use retention_days=0: {result}")
    matching = [
        result_item
        for result_item in result.get("results", [])
        if isinstance(result_item, dict) and result_item.get("asset_id") == asset_id
    ]
    if not matching:
        raise CheckFailure(f"purge result did not include asset_id={asset_id}: {result}")
    if matching[0].get("status") != "purged":
        raise CheckFailure(f"asset_id={asset_id} was not purged: {matching[0]}")
    if require_file_deleted and matching[0].get("file_deleted") is not True:
        raise CheckFailure(f"asset_id={asset_id} did not report file_deleted=true")


def cleanup_asset(
    client: httpx.Client,
    *,
    asset_id: int,
    soft_deleted: bool,
    purge: bool,
    keep_on_failure: bool,
    require_file_deleted: bool = True,
) -> bool:
    if keep_on_failure:
        return soft_deleted
    if not soft_deleted:
        soft_delete_asset(client, asset_id=asset_id)
        soft_deleted = True
        print(f"      soft-deleted asset_id={asset_id}")
    if purge:
        purge_result = purge_asset(client, asset_id=asset_id)
        verify_purge_result(
            purge_result, asset_id=asset_id, require_file_deleted=require_file_deleted
        )
        print(f"      purged asset_id={asset_id}")
    return soft_deleted
